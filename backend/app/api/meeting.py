"""
Meeting Record API endpoints
"""
import asyncio
from app.models.base import now_cn
import json
import logging
from io import BytesIO
import re
from typing import Optional
from uuid import UUID, uuid4
from datetime import date, datetime
from pathlib import Path

import httpx
from fastapi import APIRouter, Depends, Query, UploadFile, File, Form
from fastapi.responses import FileResponse, RedirectResponse, StreamingResponse
from sqlalchemy import delete
from sqlmodel import Session, select

from app.core.database import get_session, engine
from app.core.auth import require_permission
from app.core.exceptions import NotFoundException, AtlasException, ValidationException
from app.core.response import success_response
from app.core.config import settings
from app.core.storage import save_file, get_file, delete_file, get_download_url
from app.models.iam import User, UserStatus
from app.models.beli import BeliPolicy, DailyAttendanceRoster
from app.schemas.text import nonblank_text
from app.models.meeting import MeetingRecord, MeetingTranscriptSegment, MeetingStatus, MeetingType
from app.models.kb import KBDocument, KBDocumentStatus
from app.schemas.meeting import (
    MeetingCreateResponse, MeetingResponse, MeetingListResponse,
    MeetingStatusResponse, TranscriptSegmentResponse, MeetingMetadataUpdate,
    TranscriptBatchUpdate, SpeakerMappingUpdate, SummarizeRequest, AttendanceRosterUpdate,
)
from app.services.asr_service import submit_asr_task
from app.services.beli import (active_attendance_people, capture_attendance_snapshot, daily_attendance_roster,
    expected_attendance_people, lock_attendance_policy, reconcile_attendance, uses_daily_attendance_roster)
from app.services.document_parser import extract_text

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/meeting", tags=["Meeting"])

MAX_TRANSCRIPT_DOCUMENT_SIZE = 20 * 1024 * 1024
TRANSCRIPT_DOCUMENT_TYPES = {
    "application/pdf": "application/pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}
TRANSCRIPT_DOCUMENT_SUFFIX_TYPES = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}
METADATA_LABELS = {
    "会议标题",
    "会议主题",
    "会议时间",
    "会议日期",
    "会议地点",
    "参会人",
    "参会人员",
    "主持人",
    "记录人",
}
SPEAKER_LINE_RE = re.compile(
    r"^\s*(?:[-*•\d]+[.、)]\s*)?"
    r"(?:\[(?P<bracket_time>[^\]]{4,32})\]\s*)?"
    r"(?:(?P<time>\d{1,2}:\d{2}(?::\d{2})?(?:\.\d+)?"
    r"(?:\s*(?:-|~|～|至|到)\s*\d{1,2}:\d{2}(?::\d{2})?(?:\.\d+)?)?)\s+)?"
    r"(?P<speaker>(?:讲话人|说话人|发言人|speaker|SPEAKER)[\s_-]*\d+|[^:：\s]{1,24})"
    r"\s*(?:(?P<separator>[:：])|(?P<post_time>\d{1,2}:\d{2}(?::\d{2})?(?:\.\d+)?"
    r"(?:\s*(?:-|~|～|至|到)\s*\d{1,2}:\d{2}(?::\d{2})?(?:\.\d+)?)?))"
    r"\s*(?P<content>.*)$",
    re.IGNORECASE,
)
SPEAKER_HEADER_RE = re.compile(
    r"^\s*(?:[-*•\d]+[.、)]\s*)?"
    r"(?P<speaker>(?:讲话人|说话人|发言人|speaker|SPEAKER)[\s_-]*\d+)"
    r"\s*$",
    re.IGNORECASE,
)
TIME_TOKEN_RE = re.compile(r"\d{1,2}:\d{2}(?::\d{2})?(?:\.\d+)?")


# ─── Helpers ─────────────────────────────────────────────────────────────────

def _enrich_meeting(meeting: MeetingRecord, session: Session) -> MeetingResponse:
    """Build MeetingResponse with resolved creator name."""
    creator = session.get(User, meeting.created_by)
    data = MeetingResponse.model_validate(meeting)
    data.creator_name = creator.display_name if creator else None
    return data


def _lock_meeting(session, meeting_id):
    return session.exec(select(MeetingRecord).where(MeetingRecord.id == meeting_id)
                        .with_for_update().execution_options(populate_existing=True)).first()


def _uses_daily_roster(meeting, policy):
    return meeting.meeting_type == MeetingType.MORNING and uses_daily_attendance_roster(policy, meeting.meeting_date)


def _roster_response(session, meeting, roster, people):
    suggested = set(capture_attendance_snapshot(session, meeting)["present_user_ids"])
    return success_response({
        "enabled": True,
        "day": meeting.meeting_date,
        "version": roster.version if roster else 0,
        "settled_version": roster.settled_version if roster else None,
        "needs_confirmation": roster is None or roster.people.keys() != people.keys(),
        "people": [
            {"user_id": uid, **person, "suggested_present": uid in suggested}
            for uid, person in sorted(people.items(), key=lambda item: (item[1]["name"], item[0]))
        ],
    })


def _build_meeting_summary_user_message(
    meeting: MeetingRecord,
    transcript_text: str,
    custom_prompt: Optional[str],
    attendees_list: list[str],
    previous_summary: Optional[str] = None,
) -> str:
    """Build the user prompt context for meeting summary generation."""
    meeting_date = meeting.meeting_date.isoformat() if meeting.meeting_date else "未填写"
    metadata_lines = [
        "会议基础信息：",
        f"会议标题：{meeting.title}",
        f"会议日期：{meeting_date}",
    ]
    attendees = [name.strip() for name in attendees_list if name and name.strip()]
    if attendees:
        metadata_lines.append(f"参会人员：{'、'.join(attendees)}")

    user_message_parts = ["\n".join(metadata_lines)]
    if previous_summary:
        user_message_parts.append(f"上次会议纪要（供参考对比）：\n{previous_summary}\n\n---")
    if transcript_text:
        user_message_parts.append(f"会议转写文稿：\n{transcript_text}")
    if custom_prompt and not transcript_text:
        # For text-only meetings, the custom prompt IS the meeting content.
        user_message_parts.append(f"会议记录：\n{custom_prompt}")
    return "\n\n".join(user_message_parts)


def _normalize_transcript_content_type(file: UploadFile) -> str:
    content_type = (file.content_type or "").split(";", 1)[0].strip().lower()
    suffix = Path(file.filename or "").suffix.lower()
    if content_type in TRANSCRIPT_DOCUMENT_TYPES:
        return TRANSCRIPT_DOCUMENT_TYPES[content_type]
    if suffix in TRANSCRIPT_DOCUMENT_SUFFIX_TYPES:
        return TRANSCRIPT_DOCUMENT_SUFFIX_TYPES[suffix]
    raise ValidationException("会议文稿仅支持 Word（.docx）或 PDF 格式")


def _parse_time_value(value: str | None) -> Optional[float]:
    if not value:
        return None
    parts = value.split(":")
    try:
        if len(parts) == 2:
            minutes, seconds = parts
            return int(minutes) * 60 + float(seconds)
        if len(parts) == 3:
            hours, minutes, seconds = parts
            return int(hours) * 3600 + int(minutes) * 60 + float(seconds)
    except ValueError:
        return None
    return None


def _parse_time_range(raw: str | None) -> tuple[Optional[float], Optional[float]]:
    if not raw:
        return None, None
    tokens = TIME_TOKEN_RE.findall(raw)
    if not tokens:
        return None, None
    start = _parse_time_value(tokens[0])
    end = _parse_time_value(tokens[1]) if len(tokens) > 1 else None
    return start, end


def _speaker_id_for_label(label: str, aliases: dict[str, str], mapping: dict[str, str]) -> str:
    label = " ".join((label or "").strip().split())
    for left, right in [("'", "'"), ('"', '"'), ('“', '”'), ('‘', '’')]:
        if label.startswith(left) and label.endswith(right) and len(label) > 2:
            label = label[1:-1].strip()
            break
    compact = re.sub(r"\s+", "", label)
    numbered = re.match(r"^(讲话人|说话人|发言人|speaker|SPEAKER)[_-]?(\d+)$", compact, re.IGNORECASE)
    if numbered:
        speaker_id = f"speaker_{int(numbered.group(2))}"
        mapping.setdefault(speaker_id, f"讲话人{int(numbered.group(2))}")
        aliases[label] = speaker_id
        return speaker_id

    if label in aliases:
        return aliases[label]

    speaker_id = f"speaker_{len(aliases) + 1}"
    aliases[label] = speaker_id
    mapping.setdefault(speaker_id, label)
    return speaker_id


def _segment_duration(content: str) -> float:
    return max(1.0, min(12.0, len(content or "") / 8))


def _parse_transcript_text(text: str) -> tuple[list[dict], dict[str, str]]:
    """Parse speaker-labelled transcript text into meeting segments."""
    normalized_text = (text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not normalized_text:
        return [], {}

    segments: list[dict] = []
    speaker_aliases: dict[str, str] = {}
    speaker_mapping: dict[str, str] = {}
    current: Optional[dict] = None
    pending_unlabelled_lines: list[str] = []
    saw_speaker_label = False

    def close_current() -> None:
        nonlocal current
        if not current:
            return
        current["content"] = current["content"].strip()
        if current["content"]:
            if current["end_time"] <= current["start_time"]:
                current["end_time"] = current["start_time"] + _segment_duration(current["content"])
            current["segment_index"] = len(segments)
            segments.append(current)
        current = None

    def open_segment(speaker_label: str, content: str, time_text: str | None = None) -> None:
        nonlocal current, saw_speaker_label
        close_current()
        if not saw_speaker_label:
            pending_unlabelled_lines.clear()
        saw_speaker_label = True
        speaker_id = _speaker_id_for_label(speaker_label, speaker_aliases, speaker_mapping)
        start, end = _parse_time_range(time_text)
        fallback_start = segments[-1]["end_time"] if segments else 0.0
        current = {
            "segment_index": len(segments),
            "speaker_id": speaker_id,
            "start_time": float(start if start is not None else fallback_start),
            "end_time": float(end if end is not None else (start if start is not None else fallback_start)),
            "content": (content or "").strip(),
            "has_time": start is not None,
        }

    for raw_line in normalized_text.split("\n"):
        line = raw_line.strip()
        if not line:
            close_current()
            continue

        # Quoted dialogue lines sometimes wrap the entire "name: content" entry.
        for left, right in [("'", "'"), ('"', '"'), ('“', '”'), ('‘', '’')]:
            if line.startswith(left) and line.endswith(right):
                candidate = line[1:-1].strip()
                candidate_match = SPEAKER_LINE_RE.match(candidate)
                if candidate_match and not candidate_match.group("speaker").endswith(right):
                    line = candidate
                break

        match = SPEAKER_LINE_RE.match(line)
        if match and match.group("speaker").strip() in METADATA_LABELS:
            continue
        if match:
            speaker_label = match.group("speaker").strip()
            open_segment(
                speaker_label,
                match.group("content") or "",
                match.group("time") or match.group("bracket_time") or match.group("post_time"),
            )
            continue

        header_match = SPEAKER_HEADER_RE.match(line)
        if header_match:
            open_segment(header_match.group("speaker").strip(), "")
            continue

        if current:
            current["content"] = f"{current['content']}\n{line}".strip()
        elif not saw_speaker_label and not segments:
            pending_unlabelled_lines.append(line)
        else:
            current = {
                "segment_index": len(segments),
                "speaker_id": "speaker_1",
                "start_time": segments[-1]["end_time"] if segments else 0.0,
                "end_time": segments[-1]["end_time"] if segments else 0.0,
                "content": line,
                "has_time": False,
            }
            speaker_mapping.setdefault("speaker_1", "讲话人1")

    close_current()

    if not segments and pending_unlabelled_lines:
        content = "\n".join(pending_unlabelled_lines).strip()
        if content:
            speaker_mapping.setdefault("speaker_1", "讲话人1")
            segments.append({
                "segment_index": 0,
                "speaker_id": "speaker_1",
                "start_time": 0.0,
                "end_time": _segment_duration(content),
                "content": content,
                "has_time": False,
            })

    for index, segment in enumerate(segments):
        segment["segment_index"] = index

    return segments, speaker_mapping


def _load_transcript_segments(session: Session, meeting_id: UUID) -> list[MeetingTranscriptSegment]:
    return session.exec(
        select(MeetingTranscriptSegment)
        .where(MeetingTranscriptSegment.meeting_id == meeting_id)
        .order_by(MeetingTranscriptSegment.segment_index)
    ).all()


def _serialize_transcript_segments(segments: list[MeetingTranscriptSegment]) -> list[dict]:
    return [TranscriptSegmentResponse.model_validate(segment).model_dump() for segment in segments]


def _coerce_uuid(value) -> Optional[UUID]:
    if isinstance(value, UUID):
        return value
    if value is None:
        return None
    try:
        return UUID(str(value))
    except (TypeError, ValueError):
        return None


def _attendee_names_from_speakers(segments: list[MeetingTranscriptSegment], speaker_mapping: dict | None) -> list[str]:
    names: list[str] = []
    seen: set[str] = set()
    mapping = speaker_mapping or {}
    for segment in segments:
        speaker_id = (segment.speaker_id or "").strip()
        if not speaker_id:
            continue
        label = str(mapping.get(speaker_id) or speaker_id).strip()
        if label and label not in seen:
            names.append(label)
            seen.add(label)
    return names


def _replace_transcript_segments(
    meeting_id: UUID,
    data: TranscriptBatchUpdate,
    session: Session,
) -> list[MeetingTranscriptSegment]:
    existing_segments = _load_transcript_segments(session, meeting_id)
    existing_by_id = {segment.id: segment for segment in existing_segments}
    payload_existing_ids: set[UUID] = set()

    for index, item in enumerate(data.segments):
        segment_id = _coerce_uuid(item.id)
        segment = existing_by_id.get(segment_id) if segment_id else None
        if segment is None:
            start_time = item.start_time if item.start_time is not None else 0.0
            end_time = item.end_time if item.end_time is not None else start_time
            segment = MeetingTranscriptSegment(
                meeting_id=meeting_id,
                segment_index=index,
                speaker_id=item.speaker_id or "speaker_1",
                start_time=start_time,
                end_time=end_time,
                content=item.content,
            )
        else:
            payload_existing_ids.add(segment.id)
            segment.segment_index = index
            segment.content = item.content
            if item.speaker_id is not None:
                segment.speaker_id = item.speaker_id
            if item.start_time is not None:
                segment.start_time = item.start_time
            if item.end_time is not None:
                segment.end_time = item.end_time
            segment.updated_at = now_cn()
        session.add(segment)

    for segment in existing_segments:
        if segment.id not in payload_existing_ids:
            session.delete(segment)

    session.flush()
    return _load_transcript_segments(session, meeting_id)


async def _run_asr(meeting_id: UUID):
    """Background task: run ASR on uploaded audio, save transcript segments."""
    try:
        with Session(engine) as session:
            meeting = session.get(MeetingRecord, meeting_id)
            if not meeting:
                logger.error("Meeting %s not found for ASR", meeting_id)
                return

            # Call ASR service (auto-splits large files into chunks)
            result = await submit_asr_task(meeting.audio_stored_name, meeting.audio_content_type)

            if result.get("error"):
                logger.error("ASR failed for meeting %s: %s", meeting_id, result["error"])
                meeting.status = MeetingStatus.FAILED
                session.add(meeting)
                session.commit()
                return

            # Parse segments and create records
            segments = result.get("segments", [])
            if not segments:
                logger.warning("ASR returned 0 segments for meeting %s", meeting_id)
                meeting.status = MeetingStatus.FAILED
                session.add(meeting)
                session.commit()
                return

            old_segments = session.exec(
                select(MeetingTranscriptSegment).where(MeetingTranscriptSegment.meeting_id == meeting_id)
            ).all()
            for old_segment in old_segments:
                session.delete(old_segment)
            session.flush()

            for seg in segments:
                segment = MeetingTranscriptSegment(
                    meeting_id=meeting.id,
                    segment_index=seg.get("segment_index", 0),
                    speaker_id=seg.get("speaker_id", ""),
                    start_time=seg.get("start_time", 0.0),
                    end_time=seg.get("end_time", 0.0),
                    content=seg.get("content", ""),
                )
                session.add(segment)

            duration_seconds = result.get("duration_seconds")
            if duration_seconds is not None:
                meeting.duration_seconds = int(duration_seconds)
            meeting.status = MeetingStatus.TRANSCRIBED
            meeting.speaker_mapping = {}
            meeting.speaker_user_mapping = {}
            session.flush()
            meeting.attendees = _attendee_names_from_speakers(_load_transcript_segments(session, meeting.id), meeting.speaker_mapping or {})
            session.add(meeting)
            session.commit()
            logger.info("ASR completed for meeting %s, %d segments", meeting_id, len(segments))

    except Exception as e:
        logger.exception("ASR background task failed for meeting %s: %s", meeting_id, e)
        try:
            with Session(engine) as session:
                meeting = session.get(MeetingRecord, meeting_id)
                if meeting:
                    meeting.status = MeetingStatus.FAILED
                    session.add(meeting)
                    session.commit()
        except Exception:
            pass


# ─── 1. Upload audio & create meeting ────────────────────────────────────────

async def _read_transcript_document(file):
    if not file.filename:
        raise ValidationException("文稿文件名不能为空")
    content_type = _normalize_transcript_content_type(file)
    file_data = await file.read(MAX_TRANSCRIPT_DOCUMENT_SIZE + 1)
    if not file_data:
        raise ValidationException("文稿文件不能为空")
    if len(file_data) > MAX_TRANSCRIPT_DOCUMENT_SIZE:
        raise ValidationException("文稿文件不能超过 20MB")
    try:
        text = extract_text(file_data, content_type, file.filename)
    except Exception:
        logger.warning("Failed to extract meeting transcript document")
        raise ValidationException("文稿解析失败，请确认文件为可复制文字的 Word/PDF")
    parsed = _parse_transcript_text(text)
    if not parsed[0]:
        raise ValidationException("文稿中未解析到有效转写内容")
    return parsed


def _apply_transcript_import(meeting, parsed, session):
    segments, mapping = parsed
    session.add(meeting)
    session.flush()
    session.exec(delete(MeetingTranscriptSegment).where(MeetingTranscriptSegment.meeting_id == meeting.id))
    for item in segments:
        session.add(MeetingTranscriptSegment(meeting_id=meeting.id,
            **{key: item[key] for key in ("segment_index", "speaker_id", "start_time", "end_time", "content")}))
    session.flush()
    meeting.speaker_mapping = mapping
    # A replacement document has a new speaker roster; old ID bindings cannot be reused.
    meeting.speaker_user_mapping = {}
    meeting.attendees = _attendee_names_from_speakers(_load_transcript_segments(session, meeting.id), mapping)
    if any(segment.get("has_time") for segment in segments):
        meeting.duration_seconds = int(max(segment["end_time"] for segment in segments)) or None
    elif not meeting.audio_stored_name:
        meeting.duration_seconds = None
    meeting.summary = None
    meeting.summary_generation_id = None
    meeting.status = MeetingStatus.TRANSCRIBED
    meeting.updated_at = now_cn()
    session.add(meeting)


@router.post("/records", response_model=dict)
async def create_meeting(
    title: str = Form(...),
    meeting_type: str = Form(default="morning"),
    meeting_date: Optional[str] = Form(default=None),
    file: Optional[UploadFile] = File(default=None),
    transcript_file: Optional[UploadFile] = File(default=None),
    session: Session = Depends(get_session),
    current_user: User = Depends(require_permission("meeting.write")),
):
    """Create a meeting, optionally importing a transcript in the same transaction."""
    try:
        title = nonblank_text(title)
    except ValueError:
        raise ValidationException("请输入会议标题，不能只包含空白字符")
    if file is not None and transcript_file is not None:
        raise ValidationException("创建会议时请选择音频或文稿，不可同时上传")
    parsed_transcript = await _read_transcript_document(transcript_file) if transcript_file is not None else None
    # Validate meeting_type
    valid_types = [t.value for t in MeetingType]
    if meeting_type not in valid_types:
        meeting_type = MeetingType.MORNING.value

    # Parse meeting_date
    parsed_date = date.today()
    if meeting_date:
        try:
            parsed_date = date.fromisoformat(meeting_date)
        except ValueError:
            parsed_date = date.today()

    has_audio = file is not None and file.filename
    if has_audio:
        file_data = await file.read()
        if not file_data:
            raise ValidationException("音频文件不能为空")

    if has_audio:
        original_name = file.filename or "audio"
        content_type = file.content_type or "audio/mpeg"
        ext = Path(original_name).suffix or ".mp3"
        stored_name = f"{uuid4().hex}{ext}"
        save_file("meeting-audio", stored_name, file_data, content_type)

        meeting = MeetingRecord(
            title=title,
            meeting_type=meeting_type,
            meeting_date=parsed_date,
            audio_file_name=original_name,
            audio_stored_name=stored_name,
            audio_content_type=content_type,
            audio_file_size=len(file_data),
            status=MeetingStatus.UPLOADING,
            created_by=current_user.id,
        )
        session.add(meeting)
        session.commit()
        session.refresh(meeting)

        meeting.status = MeetingStatus.TRANSCRIBING
        session.add(meeting)
        session.commit()
        session.refresh(meeting)

        asyncio.ensure_future(_run_asr(meeting.id))
    else:
        # No audio: create meeting ready for manual input
        meeting = MeetingRecord(
            title=title,
            meeting_type=meeting_type,
            meeting_date=parsed_date,
            status=MeetingStatus.TRANSCRIBED,
            created_by=current_user.id,
        )
        if parsed_transcript is not None:
            _apply_transcript_import(meeting, parsed_transcript, session)
        else:
            session.add(meeting)
        session.commit()
        session.refresh(meeting)

    resp = MeetingCreateResponse.model_validate(meeting)
    return success_response(resp.model_dump())


@router.get("/employees")
def meeting_employees(session: Session = Depends(get_session),
                      current_user: User = Depends(require_permission("meeting.write"))):
    users = session.exec(select(User).where(User.status == UserStatus.ACTIVE)
                         .order_by(User.display_name, User.username, User.id)).all()
    return success_response([{"id": user.id, "display_name": user.display_name, "username": user.username}
                             for user in users])


@router.get("/transcript-template")
def transcript_template(current_user: User = Depends(require_permission("meeting.write"))):
    from docx import Document
    document = Document()
    document.add_heading("会议文稿", 0)
    document.add_paragraph("会议标题：项目早会")
    document.add_paragraph("会议日期：2026-10-21")
    document.add_paragraph("讲话人1：今天完成接口联调。")
    document.add_paragraph("讲话人2：今天进行回归测试。")
    document.add_paragraph("[00:10-00:15] 讲话人1：下午一起验收。")
    buffer = BytesIO()
    document.save(buffer)
    buffer.seek(0)
    return StreamingResponse(buffer,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": 'attachment; filename="meeting-transcript-template.docx"'})


# ─── 1b. Upload audio to existing meeting ──────────────────────────────────

@router.post("/records/{meeting_id}/upload-audio", response_model=dict)
async def upload_audio(
    meeting_id: UUID,
    file: UploadFile = File(...),
    session: Session = Depends(get_session),
    current_user: User = Depends(require_permission("meeting.write")),
):
    """Upload audio to an existing meeting that has no audio yet."""
    meeting = _lock_meeting(session, meeting_id)
    if not meeting:
        raise NotFoundException("未找到会议记录")
    if meeting.audio_stored_name:
        raise AtlasException("该会议已有音频文件，无法重复上传")
    if meeting.status in (MeetingStatus.UPLOADING, MeetingStatus.TRANSCRIBING, MeetingStatus.ARCHIVED):
        raise AtlasException("处理中或已归档的会议不能上传音频", code=409)

    file_data = await file.read()
    if not file_data:
        raise AtlasException("音频文件不能为空")

    original_name = file.filename or "audio"
    content_type = file.content_type or "audio/mpeg"
    ext = Path(original_name).suffix or ".mp3"
    stored_name = f"{uuid4().hex}{ext}"
    save_file("meeting-audio", stored_name, file_data, content_type)

    meeting.audio_file_name = original_name
    meeting.audio_stored_name = stored_name
    meeting.audio_content_type = content_type
    meeting.audio_file_size = len(file_data)
    meeting.status = MeetingStatus.TRANSCRIBING
    meeting.summary_generation_id = None
    meeting.updated_at = now_cn()
    session.add(meeting)
    session.commit()
    session.refresh(meeting)

    asyncio.ensure_future(_run_asr(meeting.id))

    return success_response(_enrich_meeting(meeting, session).model_dump())


@router.post("/records/{meeting_id}/retranscribe", response_model=dict)
async def retranscribe_audio(
    meeting_id: UUID,
    session: Session = Depends(get_session),
    current_user: User = Depends(require_permission("meeting.write")),
):
    """Re-run ASR for a meeting's existing audio."""
    meeting = _lock_meeting(session, meeting_id)
    if not meeting:
        raise NotFoundException("未找到会议记录")
    if not meeting.audio_stored_name:
        raise AtlasException("该会议没有音频文件，无法重新转写")
    if meeting.status in (MeetingStatus.UPLOADING, MeetingStatus.TRANSCRIBING):
        raise AtlasException("音频正在处理中，请稍后再试")

    meeting.status = MeetingStatus.TRANSCRIBING
    meeting.summary_generation_id = None
    meeting.updated_at = now_cn()
    session.add(meeting)
    session.commit()
    session.refresh(meeting)

    asyncio.ensure_future(_run_asr(meeting.id))

    return success_response(_enrich_meeting(meeting, session).model_dump())


@router.post("/records/{meeting_id}/upload-transcript", response_model=dict)
async def upload_transcript_document(
    meeting_id: UUID,
    file: UploadFile = File(...),
    session: Session = Depends(get_session),
    current_user: User = Depends(require_permission("meeting.write")),
):
    """Upload an already-recognized Word/PDF transcript and import its segments."""
    meeting = _lock_meeting(session, meeting_id)
    if not meeting:
        raise NotFoundException("未找到会议记录")
    if meeting.status in (MeetingStatus.UPLOADING, MeetingStatus.TRANSCRIBING):
        raise AtlasException("会议正在处理中，请稍后再上传文稿")
    if meeting.status == MeetingStatus.ARCHIVED:
        raise AtlasException("已归档会议不能替换文稿")
    parsed = await _read_transcript_document(file)
    _apply_transcript_import(meeting, parsed, session)
    session.commit()
    session.refresh(meeting)

    return success_response({
        "meeting": _enrich_meeting(meeting, session).model_dump(),
        "segments": len(parsed[0]),
        "speakers": parsed[1],
    })


# ─── 1c. Update attendees ──────────────────────────────────────────────────

@router.patch("/records/{meeting_id}/attendees", response_model=dict)
async def update_attendees(
    meeting_id: UUID,
    data: dict,
    session: Session = Depends(get_session),
    current_user: User = Depends(require_permission("meeting.write")),
):
    """Update meeting attendees list."""
    meeting = session.get(MeetingRecord, meeting_id)
    if not meeting:
        raise NotFoundException("未找到会议记录")

    meeting.attendees = data.get("attendees", [])
    meeting.updated_at = now_cn()
    session.add(meeting)
    session.commit()
    session.refresh(meeting)

    return success_response(_enrich_meeting(meeting, session).model_dump())


# ─── 2. List meetings (paginated) ────────────────────────────────────────────

@router.get("/records", response_model=dict)
async def list_meetings(
    skip: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    status: Optional[str] = Query(None),
    meeting_type: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    session: Session = Depends(get_session),
    current_user: User = Depends(require_permission("meeting.read")),
):
    """Get paginated list of meeting records."""
    query = select(MeetingRecord)
    if status:
        query = query.where(MeetingRecord.status == status)
    if meeting_type:
        query = query.where(MeetingRecord.meeting_type == meeting_type)
    if search:
        search_pattern = f"%{search}%"
        from sqlalchemy import or_, cast, String, func, text
        query = query.where(
            or_(
                MeetingRecord.title.ilike(search_pattern),
                cast(MeetingRecord.meeting_date, String).ilike(search_pattern),
                func.json_search(MeetingRecord.attendees, "one", search_pattern) != None,
            )
        )
    query = query.order_by(MeetingRecord.created_at.desc())

    total = len(session.exec(query).all())
    meetings = session.exec(query.offset(skip).limit(limit)).all()

    items = [_enrich_meeting(m, session).model_dump() for m in meetings]
    return success_response({"items": items, "total": total, "skip": skip, "limit": limit})


# ─── 3. Meeting detail ───────────────────────────────────────────────────────

@router.get("/records/{meeting_id}", response_model=dict)
async def get_meeting(
    meeting_id: UUID,
    session: Session = Depends(get_session),
    current_user: User = Depends(require_permission("meeting.read")),
):
    """Get meeting record by ID."""
    meeting = session.get(MeetingRecord, meeting_id)
    if not meeting:
        raise NotFoundException("未找到会议记录")
    return success_response(_enrich_meeting(meeting, session).model_dump())


@router.patch("/records/{meeting_id}", response_model=dict)
def update_meeting(
    meeting_id: UUID,
    body: MeetingMetadataUpdate,
    session: Session = Depends(get_session),
    current_user: User = Depends(require_permission("meeting.write")),
):
    """Update basic meeting details without moving a historical attendance record."""
    fields = body.model_dump(exclude_none=True)
    if not fields:
        raise ValidationException("至少需要提供一个会议基本信息字段")
    meeting = _lock_meeting(session, meeting_id)
    if not meeting:
        raise NotFoundException("未找到会议记录")
    changes = {key: value for key, value in fields.items() if value != getattr(meeting, key)}
    if changes:
        if meeting.status == MeetingStatus.ARCHIVED:
            raise AtlasException("已归档会议不能修改基本信息", code=409)
        if (meeting.summary or meeting.attendance_snapshot is not None
                or meeting.status == MeetingStatus.SUMMARIZED) and {"meeting_date", "meeting_type"} & changes.keys():
            raise AtlasException("会议已有纪要或考勤记录，不能修改日期或类型", code=409)
        for key, value in changes.items():
            setattr(meeting, key, value)
        meeting.summary_generation_id = None
        meeting.updated_at = now_cn()
        session.add(meeting)
        session.commit()
    return success_response(_enrich_meeting(meeting, session).model_dump())


# ─── 4. Delete meeting ───────────────────────────────────────────────────────

@router.delete("/records/{meeting_id}", response_model=dict)
async def delete_meeting(
    meeting_id: UUID,
    session: Session = Depends(get_session),
    current_user: User = Depends(require_permission("meeting.write")),
):
    """Delete meeting record, its transcript segments, and audio file."""
    policy = lock_attendance_policy(session)
    meeting = _lock_meeting(session, meeting_id)
    if not meeting:
        raise NotFoundException("未找到会议记录")

    # Delete child rows at the database level so MySQL applies the FK-safe order
    # before deleting the parent meeting record.
    session.exec(
        delete(MeetingTranscriptSegment).where(MeetingTranscriptSegment.meeting_id == meeting_id)
    )
    session.flush()

    # Delete audio file
    if meeting.audio_stored_name:
        try:
            delete_file("meeting-audio", meeting.audio_stored_name)
        except Exception:
            pass

    day = meeting.meeting_date
    session.delete(meeting)
    session.flush()
    if day and policy and not policy.roster_starts_on:
        reconcile_attendance(session, day)
    session.commit()
    return success_response({"message": "会议记录已删除"})


# ─── 5. Meeting status ───────────────────────────────────────────────────────

@router.get("/records/{meeting_id}/status", response_model=dict)
async def get_meeting_status(
    meeting_id: UUID,
    session: Session = Depends(get_session),
    current_user: User = Depends(require_permission("meeting.read")),
):
    """Get current status of a meeting record."""
    meeting = session.get(MeetingRecord, meeting_id)
    if not meeting:
        raise NotFoundException("未找到会议记录")
    return success_response(MeetingStatusResponse(
        id=meeting.id,
        status=meeting.status,
        asr_task_id=meeting.asr_task_id,
    ).model_dump())


# ─── 6. Get transcript ───────────────────────────────────────────────────────

@router.get("/records/{meeting_id}/transcript", response_model=dict)
async def get_transcript(
    meeting_id: UUID,
    session: Session = Depends(get_session),
    current_user: User = Depends(require_permission("meeting.read")),
):
    """Get transcript segments for a meeting, ordered by segment index."""
    meeting = session.get(MeetingRecord, meeting_id)
    if not meeting:
        raise NotFoundException("未找到会议记录")

    return success_response(_serialize_transcript_segments(_load_transcript_segments(session, meeting_id)))


# ─── 7. Batch update transcript segments ─────────────────────────────────────

@router.patch("/records/{meeting_id}/transcript", response_model=dict)
async def update_transcript(
    meeting_id: UUID,
    data: TranscriptBatchUpdate,
    session: Session = Depends(get_session),
    current_user: User = Depends(require_permission("meeting.write")),
):
    """Batch update transcript segment contents."""
    meeting = session.get(MeetingRecord, meeting_id)
    if not meeting:
        raise NotFoundException("未找到会议记录")

    if data.replace:
        segments = _replace_transcript_segments(meeting_id, data, session)
    else:
        for update in data.segments:
            segment_id = _coerce_uuid(update.id)
            if not segment_id:
                continue
            segment = session.get(MeetingTranscriptSegment, segment_id)
            if segment and segment.meeting_id == meeting_id:
                segment.content = update.content
                if update.speaker_id is not None:
                    segment.speaker_id = update.speaker_id
                if update.start_time is not None:
                    segment.start_time = update.start_time
                if update.end_time is not None:
                    segment.end_time = update.end_time
                segment.updated_at = now_cn()
                session.add(segment)
        segments = _load_transcript_segments(session, meeting_id)

    meeting.attendees = _attendee_names_from_speakers(segments, meeting.speaker_mapping or {})
    meeting.updated_at = now_cn()
    session.add(meeting)
    session.commit()
    session.refresh(meeting)
    return success_response({
        "message": "转写内容已更新",
        "segments": _serialize_transcript_segments(segments),
        "meeting": _enrich_meeting(meeting, session).model_dump(),
    })


# ─── 8. Update speaker mapping ───────────────────────────────────────────────

@router.put("/records/{meeting_id}/speakers", response_model=dict)
async def update_speakers(
    meeting_id: UUID,
    data: SpeakerMappingUpdate,
    session: Session = Depends(get_session),
    current_user: User = Depends(require_permission("meeting.write")),
):
    """Update speaker ID to name mapping."""
    meeting = session.get(MeetingRecord, meeting_id)
    if not meeting:
        raise NotFoundException("未找到会议记录")

    old_mapping = meeting.speaker_mapping or {}
    old_bindings = meeting.speaker_user_mapping or {}
    mapping = {sid: name.strip() for sid, name in data.speaker_mapping.items()}
    bindings = data.speaker_user_mapping
    if bindings is None:
        bindings = {sid: uid for sid, uid in old_bindings.items()
                    if sid in mapping and mapping[sid] == old_mapping.get(sid)}
    if set(bindings) - set(mapping):
        raise ValidationException("员工绑定必须对应已有说话人")
    normalized = {}
    for sid, uid in bindings.items():
        if uid is None:
            normalized[sid] = None
            continue
        employee = session.get(User, UUID(str(uid)))
        if not employee or (employee.status != UserStatus.ACTIVE and str(old_bindings.get(sid)) != str(uid)):
            raise ValidationException("请选择有效的在职员工")
        normalized[sid] = str(employee.id)
        mapping[sid] = employee.display_name
    meeting.speaker_mapping = mapping
    meeting.speaker_user_mapping = normalized
    meeting.attendees = _attendee_names_from_speakers(_load_transcript_segments(session, meeting_id), meeting.speaker_mapping)
    meeting.updated_at = now_cn()
    session.add(meeting)
    session.commit()
    session.refresh(meeting)
    return success_response(_enrich_meeting(meeting, session).model_dump())


# ─── 9. AI summarize (SSE) ───────────────────────────────────────────────────

@router.get("/records/{meeting_id}/attendance-roster", response_model=dict)
def get_daily_attendance_roster(
    meeting_id: UUID,
    session: Session = Depends(get_session),
    current_user: User = Depends(require_permission("meeting.write")),
):
    meeting = session.get(MeetingRecord, meeting_id)
    if not meeting:
        raise NotFoundException("未找到会议记录")
    policy = session.exec(select(BeliPolicy)).first()
    if not _uses_daily_roster(meeting, policy):
        return success_response({"enabled": False})
    roster = daily_attendance_roster(session, meeting.meeting_date)
    people = active_attendance_people(session, roster.people) if roster else expected_attendance_people(session, meeting.meeting_date)
    return _roster_response(session, meeting, roster, people)


@router.put("/records/{meeting_id}/attendance-roster", response_model=dict)
def save_daily_attendance_roster(
    meeting_id: UUID,
    body: AttendanceRosterUpdate,
    session: Session = Depends(get_session),
    current_user: User = Depends(require_permission("meeting.write")),
):
    policy = lock_attendance_policy(session)
    meeting = _lock_meeting(session, meeting_id)
    if not meeting:
        raise NotFoundException("未找到会议记录")
    if not _uses_daily_roster(meeting, policy):
        raise ValidationException("此会议日期未启用出勤名单结算")
    day = meeting.meeting_date
    roster = daily_attendance_roster(session, day, lock=True)
    if body.version != (roster.version if roster else 0):
        raise AtlasException("出勤名单已更新，请重新加载后再编辑", code=409)
    if roster:
        expected = active_attendance_people(session, roster.people, lock=True)
    else:
        expected = expected_attendance_people(session, day, lock=True)
    submitted = {str(person.user_id): person.status for person in body.people}
    if len(submitted) != len(body.people) or submitted.keys() != expected.keys():
        raise ValidationException("请核对应到名单，并确认每名员工的出勤状态")
    if submitted and all(status == "absent" for status in submitted.values()) and not body.confirm_all_absent:
        raise ValidationException("请再次确认全员缺席")
    people = {uid: {**expected[uid], "status": status} for uid, status in submitted.items()}
    if roster is None:
        roster = DailyAttendanceRoster(day=day, people=people)
    elif roster.people != people:
        roster.version += 1
        roster.people = people
        roster.updated_at = now_cn()
    session.add(roster)
    result = _roster_response(session, meeting, roster, people)
    session.commit()
    return result


# Legacy clients append these preset instructions to the manual notes field.
SUMMARY_PRESETS = (
    '这是一次早会/站会，请重点关注：每人昨日完成事项、今日计划、遇到的阻塞问题。',
    '这是一次周会，请重点总结：本周各人工作进展、下周计划、需要协调的事项。',
    '这是一次复盘会议，请按照"做得好的、做得不好的、改进措施"三个方面来总结。',
    '这是一次头脑风暴，请重点记录：提出的创意点子、讨论的可行性、最终筛选的方案。',
    '请用简洁的要点列表格式生成纪要，不需要长段落描述。',
)


@router.post("/records/{meeting_id}/summarize", response_model=None)
async def summarize_meeting(
    meeting_id: UUID,
    body: Optional[SummarizeRequest] = None,
    session: Session = Depends(get_session),
    current_user: User = Depends(require_permission("meeting.write")),
):
    """Generate AI meeting summary via SSE streaming."""
    policy = lock_attendance_policy(session)
    meeting = _lock_meeting(session, meeting_id)
    if not meeting:
        raise NotFoundException("未找到会议记录")
    if meeting.status in (MeetingStatus.UPLOADING, MeetingStatus.TRANSCRIBING):
        raise AtlasException("会议正在转写，请等待转写完成后再生成总结", code=409)
    if (body and body.require_confirmed_attendance and policy and not policy.roster_starts_on
            and meeting.meeting_type == MeetingType.MORNING and meeting.meeting_date
            and meeting.meeting_date >= policy.starts_on):
        raise AtlasException("当前早会使用旧考勤规则，请在会议详情页核对考勤后生成总结", code=409)
    roster_version = None
    roster = None
    roster_day = meeting.meeting_date
    if _uses_daily_roster(meeting, policy):
        roster = daily_attendance_roster(session, roster_day, lock=True)
        if not roster or not body or body.attendance_roster_version != roster.version:
            raise AtlasException("请确认并保存最新的当日早会考勤名单后，再生成总结", code=409)
        if active_attendance_people(session, roster.people, lock=True) != roster.people:
            raise AtlasException("在职人员已变更，请重新确认并保存考勤名单", code=409)
        roster_version = roster.version

    # Build full transcript text
    segments = session.exec(
        select(MeetingTranscriptSegment)
        .where(MeetingTranscriptSegment.meeting_id == meeting_id)
        .order_by(MeetingTranscriptSegment.segment_index)
    ).all()

    custom_prompt = body.prompt if body and body.prompt else None

    if custom_prompt and not custom_prompt.strip():
        raise AtlasException("自定义提示词不能只有空白，请清空或填写有效内容")
    if segments:
        segments = [seg for seg in segments if (seg.content or "").strip()]
        if not segments:
            raise AtlasException("转写正文不能为空，请补充会议内容")
    else:
        notes = custom_prompt or ""
        for preset in SUMMARY_PRESETS:
            notes = notes.replace(preset, "")
        if not notes.strip():
            raise AtlasException("请填写本次会议记录，不能仅使用预设或上次纪要")

    speaker_mapping = meeting.speaker_mapping or {}
    attendees_list = list(meeting.attendees or [])

    if segments:
        lines = []
        for seg in segments:
            speaker_name = speaker_mapping.get(seg.speaker_id, seg.speaker_id)
            lines.append(f"{speaker_name}: {seg.content}")
        transcript_text = "\n".join(lines)
        # Also extract attendees from speaker_mapping if not manually set
        if not attendees_list:
            attendees_list = [name for name in speaker_mapping.values() if name and name.strip()]
    else:
        transcript_text = ""
    if roster is not None:
        attendees_list = [person["name"] for person in roster.people.values() if person["status"] == "present"]

    # Store meeting_id for the generator closure
    m_id = meeting.id

    if segments:
        system_prompt = "你是专业的会议纪要生成助手。请根据以下会议转写文稿，生成结构化的会议纪要，包括：会议概要、讨论要点、决策事项、待办事项。如果会议基础信息包含会议日期，请将其作为会议时间/日期依据，不要写“时间未注明”。"
        if custom_prompt:
            system_prompt += f"\n\n额外要求：{custom_prompt}"
    else:
        # No transcript — use custom prompt as the meeting content
        system_prompt = "你是专业的会议纪要生成助手。请根据用户提供的会议记录，生成结构化的会议纪要，包括：会议概要、讨论要点、决策事项、待办事项。如果会议基础信息包含会议日期，请将其作为会议时间/日期依据，不要写“时间未注明”。"

    # Build user message with optional previous meeting context
    previous_summary = None
    previous_meeting_id = body.previous_meeting_id if body else None
    if previous_meeting_id:
        prev_meeting = session.get(MeetingRecord, previous_meeting_id)
        if prev_meeting and prev_meeting.summary:
            previous_summary = prev_meeting.summary
    user_message = _build_meeting_summary_user_message(
        meeting,
        transcript_text,
        custom_prompt,
        attendees_list,
        previous_summary,
    )
    attendance_snapshot = capture_attendance_snapshot(session, meeting) if policy and not policy.roster_starts_on else None
    generation_id = uuid4()
    meeting.summary_generation_id = generation_id
    session.add(meeting)
    if roster is not None:
        roster.generation_id = generation_id
        session.add(roster)
    # Release the meeting lock before waiting on the external streaming service.
    session.commit()

    async def generate():
        full_text = ""
        completed = False
        url = f"{settings.LITELLM_BASE_URL}/chat/completions"
        payload = {
            "model": settings.LITELLM_MODEL,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_message},
            ],
            "stream": True,
        }
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {settings.LITELLM_API_KEY}",
        }

        try:
            async with httpx.AsyncClient(timeout=120.0) as client:
                async with client.stream("POST", url, json=payload, headers=headers) as resp:
                    resp.raise_for_status()
                    async for line in resp.aiter_lines():
                        if not line.startswith("data: "):
                            continue
                        raw = line[6:]
                        if raw.strip() == "[DONE]":
                            completed = True
                            break
                        try:
                            chunk = json.loads(raw)
                            if chunk.get("error"):
                                raise AtlasException("AI 服务返回错误，请重试")
                            delta = chunk.get("choices", [{}])[0].get("delta", {})
                            text = delta.get("content", "")
                            if text:
                                full_text += text
                                yield f"data: {json.dumps({'text': text}, ensure_ascii=False)}\n\n"
                        except (json.JSONDecodeError, IndexError, KeyError):
                            continue
        except Exception as e:
            logger.exception("LLM streaming failed: %s", e)
            yield f"data: {json.dumps({'error': 'AI 纪要服务请求失败，请重试'}, ensure_ascii=False)}\n\n"

        # Partial streams must not replace the confirmed summary or attendance.
        if completed and full_text.strip():
            try:
                with Session(engine) as db:
                    if attendance_snapshot is not None or roster_version is not None:
                        lock_attendance_policy(db)
                    m = _lock_meeting(db, m_id)
                    current = daily_attendance_roster(db, roster_day, lock=True) if roster_version is not None else None
                    roster_unchanged = roster_version is None or (
                        current and current.version == roster_version and current.generation_id == generation_id
                        and active_attendance_people(db, current.people, lock=True) == current.people
                    )
                    saved = m and m.summary_generation_id == generation_id and roster_unchanged
                    if saved:
                        m.summary = full_text
                        if m.status != MeetingStatus.ARCHIVED:
                            m.status = MeetingStatus.SUMMARIZED
                        saved_status = m.status
                        if attendance_snapshot is not None:
                            m.attendance_snapshot = attendance_snapshot
                        m.updated_at = now_cn()
                        db.add(m)
                        if current:
                            current.settled_version = roster_version
                            current.settled_people = current.people.copy()
                            db.add(current)
                        db.flush()
                        if current or attendance_snapshot is not None:
                            reconcile_attendance(db, roster_day)
                        db.commit()
                if not saved:
                    yield f"data: {json.dumps({'error': '考勤名单、总结请求或会议已变更，本次结果未保存'}, ensure_ascii=False)}\n\n"
                else:
                    yield f"data: {json.dumps({'saved': True, 'status': saved_status})}\n\n"
            except Exception as e:
                logger.error("Failed to save summary: %s", e)
                yield f"data: {json.dumps({'error': '会议纪要保存失败，请重试'}, ensure_ascii=False)}\n\n"
        else:
            logger.warning("Empty or incomplete summary for meeting %s — not persisting", m_id)
            yield f"data: {json.dumps({'error': 'AI 纪要生成失败：未获取到完整内容，请重试'}, ensure_ascii=False)}\n\n"

        yield "data: [DONE]\n\n"

    return StreamingResponse(generate(), media_type="text/event-stream")


# ─── 10. Archive to KB ───────────────────────────────────────────────────────

@router.post("/records/{meeting_id}/archive", response_model=dict)
async def archive_meeting(
    meeting_id: UUID,
    session: Session = Depends(get_session),
    current_user: User = Depends(require_permission("meeting.write")),
):
    """Archive meeting transcript + summary to the knowledge base."""
    from app.services.kb_pipeline import process_document

    meeting = session.get(MeetingRecord, meeting_id)
    if not meeting:
        raise NotFoundException("未找到会议记录")

    # Build full transcript text
    segments = session.exec(
        select(MeetingTranscriptSegment)
        .where(MeetingTranscriptSegment.meeting_id == meeting_id)
        .order_by(MeetingTranscriptSegment.segment_index)
    ).all()

    speaker_mapping = meeting.speaker_mapping or {}
    lines = []
    for seg in segments:
        speaker_name = speaker_mapping.get(seg.speaker_id, seg.speaker_id)
        lines.append(f"{speaker_name}: {seg.content}")
    transcript_text = "\n".join(lines)

    # Combine transcript and summary
    content_parts = [f"会议标题：{meeting.title}\n"]
    if meeting.summary:
        content_parts.append(f"会议纪要：\n{meeting.summary}\n")
    content_parts.append(f"会议转写：\n{transcript_text}")
    full_content = "\n".join(content_parts)

    # Save as a .txt file
    stored_name = f"meeting_{meeting.id.hex}.txt"
    file_bytes = full_content.encode("utf-8")
    save_file("kb-documents", stored_name, file_bytes, "text/plain")

    # Create KBDocument
    kb_doc = KBDocument(
        title=f"会议记录 - {meeting.title}",
        file_name=f"{meeting.title}.txt",
        stored_name=stored_name,
        content_type="text/plain",
        file_size=len(file_bytes),
        storage_directory="kb-documents",
        status=KBDocumentStatus.PROCESSING,
        uploaded_by=current_user.id,
        source_type="meeting_archive",
        source_id=meeting.id,
    )
    session.add(kb_doc)
    session.commit()
    session.refresh(kb_doc)

    # Update meeting
    meeting.status = MeetingStatus.ARCHIVED
    meeting.archived_document_id = kb_doc.id
    meeting.updated_at = now_cn()
    session.add(meeting)
    session.commit()
    session.refresh(meeting)

    # Kick off document processing pipeline in background
    asyncio.ensure_future(process_document(kb_doc.id))

    return success_response(_enrich_meeting(meeting, session).model_dump())


# ─── 11. Temp audio for ASR (no auth, UUID-based access) ─────────────────────

@router.get("/asr-audio/{stored_name}")
async def serve_asr_audio(stored_name: str):
    """Serve audio file for ASR service to fetch. No auth required —
    stored_name is a UUID so it's unguessable."""
    if not stored_name or "/" in stored_name or ".." in stored_name:
        raise NotFoundException("Invalid filename")

    try:
        _, local_path = get_file("meeting-audio", stored_name)
    except FileNotFoundError:
        raise NotFoundException("音频文件不存在")

    return FileResponse(
        path=local_path,
        media_type="application/octet-stream",
    )


# ─── 12. Serve audio file ────────────────────────────────────────────────────

@router.get("/records/{meeting_id}/audio")
async def get_audio(
    meeting_id: UUID,
    session: Session = Depends(get_session),
    current_user: User = Depends(require_permission("meeting.read")),
):
    """Serve audio file or redirect to TOS pre-signed URL."""
    meeting = session.get(MeetingRecord, meeting_id)
    if not meeting:
        raise NotFoundException("未找到会议记录")

    if not meeting.audio_stored_name:
        raise NotFoundException("音频文件不存在")

    # Try TOS pre-signed URL first
    url = get_download_url("meeting-audio", meeting.audio_stored_name)
    if url:
        return RedirectResponse(url)

    # Fall back to local file
    try:
        _, local_path = get_file("meeting-audio", meeting.audio_stored_name)
    except FileNotFoundError:
        raise NotFoundException("音频文件不存在")

    return FileResponse(
        path=local_path,
        media_type=meeting.audio_content_type or "application/octet-stream",
        filename=meeting.audio_file_name,
    )
