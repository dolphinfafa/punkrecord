"""
Meeting record schemas
"""
from datetime import date, datetime
from typing import Optional, List, Dict, Literal
from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field

from app.models.meeting import MeetingType
from app.schemas.text import NonBlankText


class MeetingCreateResponse(BaseModel):
    id: UUID
    title: str
    meeting_type: str = "morning"
    meeting_date: Optional[date] = None
    status: str
    created_at: datetime

    class Config:
        from_attributes = True


class MeetingResponse(BaseModel):
    id: UUID
    title: str
    meeting_type: str = "morning"
    meeting_date: Optional[date] = None
    audio_file_name: str
    audio_content_type: str
    audio_file_size: int
    duration_seconds: Optional[int] = None
    status: str
    asr_task_id: Optional[str] = None
    speaker_mapping: dict = {}
    speaker_user_mapping: Optional[dict] = None
    attendees: Optional[list] = None
    summary: Optional[str] = None
    created_by: UUID
    creator_name: Optional[str] = None
    archived_document_id: Optional[UUID] = None
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


class MeetingListResponse(BaseModel):
    items: List[MeetingResponse]
    total: int
    skip: int
    limit: int


class TranscriptSegmentResponse(BaseModel):
    id: UUID
    meeting_id: UUID
    segment_index: int
    speaker_id: str
    start_time: float
    end_time: float
    content: str

    class Config:
        from_attributes = True


class TranscriptSegmentUpdate(BaseModel):
    id: Optional[UUID | str] = None
    content: str = ""
    speaker_id: Optional[str] = None
    start_time: Optional[float] = None
    end_time: Optional[float] = None
    segment_index: Optional[int] = None


class TranscriptBatchUpdate(BaseModel):
    segments: List[TranscriptSegmentUpdate]
    replace: bool = False


class SpeakerMappingUpdate(BaseModel):
    speaker_mapping: Dict[str, str]
    speaker_user_mapping: Optional[Dict[str, Optional[UUID]]] = None


class MeetingStatusResponse(BaseModel):
    id: UUID
    status: str
    asr_task_id: Optional[str] = None


class MeetingMetadataUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: Optional[NonBlankText] = Field(default=None, max_length=255)
    meeting_type: Optional[MeetingType] = None
    meeting_date: Optional[date] = None


class SummarizeRequest(BaseModel):
    prompt: Optional[str] = None
    previous_meeting_id: Optional[UUID] = None
    attendance_roster_version: Optional[int] = Field(default=None, ge=1)
    require_confirmed_attendance: bool = False


class AttendanceRosterEntry(BaseModel):
    user_id: UUID
    status: Literal["present", "absent"]


class AttendanceRosterUpdate(BaseModel):
    version: int = Field(ge=0)
    people: list[AttendanceRosterEntry]
    confirm_all_absent: bool = False
