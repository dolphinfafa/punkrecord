"""Meeting tool integration with actual MCP and REST over disposable SQLite."""
import asyncio
import base64
import json
from collections import deque
from datetime import date, datetime
from io import BytesIO
from types import SimpleNamespace
from uuid import UUID, uuid4

import httpx
import pytest
import pytest_asyncio
from docx import Document
from fastapi import FastAPI
from PyPDF2 import PdfWriter
from PyPDF2.generic import DecodedStreamObject, DictionaryObject, NameObject
from sqlmodel import Session, SQLModel, create_engine, select
from sse_starlette.sse import AppStatus

from app.api import mcp_server as tools, meeting
from app.core.config import settings
from app.core.database import get_session
from app.core.exceptions import AtlasException
from app.main import atlas_exception_handler
from app.models.beli import BeliLedger, BeliPolicy, DailyAttendanceRoster
from app.models.iam import Permission, Role, RolePermission, ScopeType, User, UserRole
from app.models.meeting import MeetingRecord, MeetingStatus
from app.models.shared import AgentToken

DAY = "2026-10-15"


@pytest.fixture
def integration(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path}/meetings.sqlite", hide_parameters=True)
    SQLModel.metadata.create_all(engine)
    monkeypatch.setattr(settings, "ENFORCE_RBAC", True)
    monkeypatch.setattr(settings, "INTERNAL_API_BASE_URL", "http://rest.test/api/v1")
    monkeypatch.setattr(settings, "MCP_PUBLIC_URL", "https://mcp.test/punkrecord/api/v1/mcp/")
    monkeypatch.setattr(meeting, "engine", engine)
    uploaded = []
    monkeypatch.setattr(meeting, "save_file", lambda directory, filename, data, mime: uploaded.append((directory, filename, data, mime)))
    tokens = {"writer": "pat_" + uuid4().hex, "reader": "pat_" + uuid4().hex}
    with Session(engine) as session:
        writer = User(display_name="Writer", username="test_writer")
        session.add(writer)
        session.flush()
        reader = User(display_name="Reader", username="test_reader", manager_user_id=writer.id,
                      created_at=datetime(2020, 1, 1))
        silent = User(display_name="Silent", username="test_silent", manager_user_id=writer.id,
                      created_at=datetime(2020, 1, 1))
        session.add_all([reader, silent, BeliPolicy(starts_on=date(2020, 1, 1))])
        session.flush()
        for user, key, actions in [(writer, "writer", ["read", "write"]), (reader, "reader", ["read"])]:
            role = Role(code=key, name=key)
            session.add(role)
            session.flush()
            session.add_all([UserRole(user_id=user.id, role_id=role.id, scope_type=ScopeType.GLOBAL),
                             AgentToken(user_id=user.id, token=tokens[key])])
            for action in actions:
                code = f"meeting.{action}"
                perm = session.exec(select(Permission).where(Permission.code == code)).first()
                if not perm:
                    perm = Permission(code=code, name=code, module="meeting")
                    session.add(perm)
                    session.flush()
                session.add(RolePermission(role_id=role.id, permission_id=perm.id))
        absent_id = silent.id
        session.commit()

    rest = FastAPI()
    rest.include_router(meeting.router, prefix="/api/v1")
    rest.add_exception_handler(AtlasException, atlas_exception_handler)

    def session_dependency():
        with Session(engine) as session:
            yield session

    rest.dependency_overrides[get_session] = session_dependency

    def rest_client(**kwargs):
        return httpx.AsyncClient(transport=httpx.ASGITransport(app=rest), base_url="http://rest.test", **kwargs)

    monkeypatch.setattr(tools, "httpx", SimpleNamespace(AsyncClient=rest_client, Timeout=httpx.Timeout, HTTPError=httpx.HTTPError))
    yield SimpleNamespace(engine=engine, rest_client=rest_client, tokens=tokens, uploaded=uploaded, absent_id=absent_id)
    engine.dispose()


def encoded(data):
    return base64.b64encode(data).decode("ascii")


def docx_base64():
    document = Document()
    document.add_paragraph("讲话人1：完成开发联调。")
    document.add_paragraph("讲话人2：明天检查结果。")
    buffer = BytesIO()
    document.save(buffer)
    return encoded(buffer.getvalue())


def pdf_base64():
    writer = PdfWriter()
    writer.add_blank_page(width=595, height=842)
    page = writer.pages[0]
    name = NameObject
    page[name("/Resources")] = DictionaryObject({name("/Font"): DictionaryObject({
        name("/F1"): DictionaryObject({name("/Type"): name("/Font"), name("/Subtype"): name("/Type1"),
                                       name("/BaseFont"): name("/Helvetica")}),
    })})
    stream = DecodedStreamObject()
    stream.set_data(b"BT /F1 12 Tf 72 720 Td (Speaker 1: Synthetic PDF notes) Tj ET")
    page[name("/Contents")] = stream
    buffer = BytesIO()
    writer.write(buffer)
    return encoded(buffer.getvalue())


@pytest_asyncio.fixture
async def stop_sse_watcher(monkeypatch):
    yield
    # ASGITransport does not send Uvicorn's shutdown signal to the SSE watcher.
    monkeypatch.setattr(AppStatus, "should_exit", True)
    await asyncio.sleep(0.55)


@pytest.mark.asyncio
async def test_meeting_workflow_via_mcp(integration, monkeypatch, stop_sse_watcher):
    asr_ready = asyncio.Event()

    async def asr(stored_name, content_type):
        await asr_ready.wait()
        assert stored_name.endswith(".wav") and content_type == "audio/wav"
        return {"segments": [{"speaker_id": "speaker_1", "content": "Synthetic audio transcript"}]}

    monkeypatch.setattr(meeting, "submit_asr_task", asr)
    outcomes = deque()
    upstream_calls = []

    def llm_response(request):
        upstream_calls.append(json.loads(request.content))
        texts, complete = outcomes.popleft() if outcomes else (["概要：", "已完成联调。"], True)
        events = ["data: " + json.dumps({"choices": [{"delta": {"content": text}}]}) + "\n\n" for text in texts]
        if complete:
            events.append("data: [DONE]\n\n")
        return httpx.Response(200, text="".join(events), headers={"content-type": "text/event-stream"})

    monkeypatch.setattr(meeting, "httpx", SimpleNamespace(AsyncClient=lambda **kwargs: httpx.AsyncClient(
        transport=httpx.MockTransport(llm_response), **kwargs)))

    mcp = FastAPI()
    mcp.mount("/api/v1/mcp", tools.mcp.streamable_http_app())
    async with tools.mcp.session_manager.run(), httpx.AsyncClient(
        transport=httpx.ASGITransport(app=mcp), base_url="http://mcp.test",
    ) as mcp_client:
        async def rpc(method, params, role="writer"):
            headers = {"Accept": "application/json, text/event-stream"}
            if role:
                headers["Authorization"] = f"Bearer {integration.tokens.get(role, role)}"
            response = await mcp_client.post("/api/v1/mcp/", headers=headers, json={
                "jsonrpc": "2.0", "id": 1, "method": method, "params": params,
            })
            assert response.status_code == 200, response.text
            if response.headers["content-type"].startswith("text/event-stream"):
                return next(json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: "))["result"]
            return response.json()["result"]

        async def tool(name, role="writer", error=None, **arguments):
            result = await rpc("tools/call", {"name": name, "arguments": arguments}, role)
            if error:
                assert result["isError"] and error in result["content"][0]["text"], result
                return None
            assert not result.get("isError"), result
            return result["structuredContent"] if "structuredContent" in result else json.loads(result["content"][0]["text"])

        listed = await rpc("tools/list", {})
        assert {"create_meeting", "update_meeting", "upload_meeting_audio", "generate_meeting_summary"} <= {
            spec["name"] for spec in listed["tools"]}
        await tool("create_meeting", role=None, error="Authorization", title="No token")
        await tool("create_meeting", role="pat_invalid", error="Invalid Agent Token", title="Invalid token")
        await tool("create_meeting", role="reader", error="meeting.write", title="Denied")
        created = await tool("create_meeting", title="  Audio meeting  ", meeting_date=DAY)
        assert created["title"] == "Audio meeting" and created["meeting_type"] == "other"
        record_id = created["id"]
        with Session(integration.engine) as session:
            assert len(session.exec(select(MeetingRecord)).all()) == 1
        await tool("update_meeting", role="reader", error="meeting.write", meeting_id=record_id, title="Denied")
        await tool("update_meeting", error="至少需要提供", meeting_id=record_id)
        await tool("update_meeting", error="请输入有效文本", meeting_id=record_id, title=" ")
        assert (await tool("update_meeting", meeting_id=record_id, title="Audio review", meeting_type="review"))["meeting_date"] == DAY
        updated = await tool("update_meeting", meeting_id=record_id, meeting_date="2026-10-16")
        assert updated["title"] == "Audio review" and updated["meeting_type"] == "review"

        link = await tool("upload_meeting_audio", meeting_id=record_id)
        assert link["upload_url"] == f"https://mcp.test/punkrecord/api/v1/meeting/records/{record_id}/upload-audio"
        assert link["method"] == "POST" and link["field"] == "file" and link["requires_auth"]
        params = {"meeting_id": record_id, "file_name": "fixture.wav", "content_base64": encoded(b"synthetic audio bytes")}
        await tool("upload_meeting_audio", role="reader", error="meeting.write", **params)
        assert not integration.uploaded
        assert (await tool("upload_meeting_audio", **params))["status"] == "transcribing"
        assert integration.uploaded[0][2:] == (b"synthetic audio bytes", "audio/wav")
        await tool("upload_meeting_audio", error="无法重复上传", **params)
        await tool("generate_meeting_summary", error="正在转写", meeting_id=record_id, prompt="Do not summarize early")
        asr_ready.set()
        for _ in range(20):
            status = (await tool("get_meeting", meeting_id=record_id))["status"]
            if status == "transcribed":
                break
            await asyncio.sleep(0.01)
        assert status == "transcribed"
        await tool("generate_meeting_summary", role="reader", error="meeting.write", meeting_id=record_id)
        result = await tool("generate_meeting_summary", meeting_id=record_id)
        assert result == {"id": record_id, "status": "summarized", "summary": "概要：已完成联调。"}
        context = upstream_calls[-1]["messages"][1]["content"]
        assert "Synthetic audio transcript" in context and "2026-10-16" in context
        await tool("update_meeting", error="不能修改日期或类型", meeting_id=record_id, meeting_date=DAY)

        pdf_meeting = await tool("create_meeting", title="PDF notes", meeting_date=DAY)
        pdf = await tool("upload_meeting_transcript", meeting_id=pdf_meeting["id"],
                         file_name="minutes.pdf", content_base64=pdf_base64())
        assert pdf["segments"] == 1 and pdf["meeting"]["status"] == "transcribed"
        await tool("generate_meeting_summary", meeting_id=pdf_meeting["id"])
        assert "Synthetic PDF notes" in upstream_calls[-1]["messages"][1]["content"]

        morning = await tool("create_meeting", title="Morning notes", meeting_type="morning", meeting_date=DAY)
        morning_id = morning["id"]
        imported = await tool("upload_meeting_transcript", meeting_id=morning_id,
                              file_name="minutes.docx", content_base64=docx_base64())
        assert imported["segments"] == 2 and set(imported["speakers"].values()) == {"讲话人1", "讲话人2"}
        await tool("generate_meeting_summary", error="旧考勤规则", meeting_id=morning_id)
        with Session(integration.engine) as session:
            assert not session.exec(select(BeliLedger)).all()
            session.exec(select(BeliPolicy)).one().roster_starts_on = date.fromisoformat(DAY)
            session.commit()
        await tool("generate_meeting_summary", error="请确认并保存", meeting_id=morning_id)
        roster_path = f"/api/v1/meeting/records/{morning_id}/attendance-roster"
        async with integration.rest_client(headers={"Authorization": f"Bearer {integration.tokens['writer']}"}) as rest_client:
            roster = (await rest_client.get(roster_path)).json()["data"]
            people = [{"user_id": person["user_id"], "status": "absent" if person["user_id"] == str(integration.absent_id)
                       else "present"} for person in roster["people"]]
            response = await rest_client.put(roster_path, json={"version": roster["version"], "people": people})
        assert response.status_code == 200, response.text
        version = response.json()["data"]["version"]
        await tool("generate_meeting_summary", error="请确认并保存", meeting_id=morning_id, attendance_roster_version=version + 1)
        outcomes.append((["Incomplete summary"], False))
        await tool("generate_meeting_summary", error="未获取到完整内容", meeting_id=morning_id, attendance_roster_version=version)
        with Session(integration.engine) as session:
            assert not session.exec(select(BeliLedger)).all()
            assert session.exec(select(DailyAttendanceRoster)).one().settled_version is None
        second = await tool("generate_meeting_summary", meeting_id=morning_id, attendance_roster_version=version,
                            previous_meeting_id=record_id)
        assert second["summary"] == "概要：已完成联调。"
        context = upstream_calls[-1]["messages"][1]["content"]
        assert "完成开发联调" in context and "上次会议纪要" in context
        assert (await tool("get_meeting", role="reader", meeting_id=morning_id))["summary"] == second["summary"]
        with Session(integration.engine) as session:
            charges = session.exec(select(BeliLedger)).all()
            assert [(row.user_id, int(row.amount)) for row in charges if row.kind == "attendance"] == [(integration.absent_id, -500)]
            assert session.exec(select(DailyAttendanceRoster)).one().settled_version == version


@pytest.mark.asyncio
@pytest.mark.parametrize("name, data, reason", [
    ("../clip.mp3", "YQ==", "不含路径"), ("clip.txt", "YQ==", "不支持"),
    ("clip.mp3", "data:audio/mpeg;base64,YQ==", "不是有效"), ("clip.mp3", "", "不能为空"),
    ("clip.mp3", None, "请同时提供"),
])
async def test_inline_audio_rejects_invalid_data_before_forwarding(name, data, reason):
    with pytest.raises(RuntimeError, match=reason):
        await tools.upload_meeting_audio(object(), uuid4(), name, data)


def test_inline_size_limit():
    assert len(tools._inline_meeting_file(encoded(b"a" * (1024 * 1024)), 1)) == 1024 * 1024
    for length in (1024 * 1024 + 1, 1024 * 1024 + 10):
        with pytest.raises(RuntimeError, match="multipart"):
            tools._inline_meeting_file(encoded(b"a" * length), 1)


@pytest.mark.asyncio
async def test_metadata_cancels_inflight_summary_and_archived_is_locked(integration, monkeypatch):
    entered, ready = asyncio.Event(), asyncio.Event()

    async def gated_model(request):
        entered.set()
        await ready.wait()
        return httpx.Response(200, text='data: {"choices":[{"delta":{"content":"Stale"}}]}\n\ndata: [DONE]\n\n')

    monkeypatch.setattr(meeting, "httpx", SimpleNamespace(AsyncClient=lambda **kwargs: httpx.AsyncClient(
        transport=httpx.MockTransport(gated_model), **kwargs)))
    async with integration.rest_client(headers={"Authorization": f"Bearer {integration.tokens['writer']}"}) as client:
        response = await client.post("/api/v1/meeting/records", data={"title": "Draft", "meeting_type": "project"})
        record_id = response.json()["data"]["id"]
        path = f"/api/v1/meeting/records/{record_id}"
        generation = asyncio.create_task(client.post(path + "/summarize", json={"prompt": "Synthetic notes"}))
        try:
            await asyncio.wait_for(entered.wait(), 2)
            updated = await client.patch(path, json={"meeting_date": DAY})
            assert updated.status_code == 200 and updated.json()["data"]["meeting_date"] == DAY
        finally:
            ready.set()
            result = await generation
        assert "本次结果未保存" in result.text and '"saved"' not in result.text
        with Session(integration.engine) as session:
            record = session.get(MeetingRecord, UUID(record_id))
            assert record.summary is None
            record.status = MeetingStatus.ARCHIVED
            session.commit()
        assert (await client.patch(path, json={"title": "Changed"})).status_code == 409
