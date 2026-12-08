"""
PunkRecord MCP server (Streamable HTTP).

Exposes a curated set of PunkRecord operations as MCP tools so AI clients
(Claude Desktop/Code, Cursor, Cherry Studio, ...) can act on the user's behalf.

Auth: the client sends `Authorization: Bearer pat_xxx` (a PunkRecord Agent Token).
Each tool forwards that token to the local REST API in-process, so permissions,
notifications and all business rules stay identical to the web app — zero logic
duplication.
"""
import base64
import binascii
from datetime import date
import json
import logging
from pathlib import PurePath
from typing import Annotated, Optional
from urllib.parse import unquote
from uuid import UUID

import httpx
from mcp.server.fastmcp import FastMCP, Context
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import Field

from app.core.config import settings
from app.models.meeting import MeetingType
from app.schemas.meeting import MeetingMetadataUpdate, SummarizeRequest
from app.schemas.text import NonBlankText

logger = logging.getLogger(__name__)

# streamable_http_path="/" so mounting at /api/v1/mcp serves the endpoint exactly there.
# Disable DNS-rebinding Host/Origin checks: this is a public, token-authenticated
# endpoint reached through nginx/Caddy under various hostnames (otherwise the SDK
# returns "421 Invalid Host header" for any non-localhost Host).
mcp = FastMCP(
    "punkrecord",
    stateless_http=True,
    streamable_http_path="/",
    transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
)


class AuthError(Exception):
    """Raised when the MCP request lacks a valid PunkRecord Agent Token."""


def _extract_token(ctx: Context) -> str:
    """Pull the `pat_` Agent Token out of the request's Authorization header."""
    auth = None
    try:
        request = ctx.request_context.request
        if request is not None:
            auth = request.headers.get("authorization") or request.headers.get("Authorization")
    except Exception:  # pragma: no cover - defensive
        auth = None

    if not auth:
        raise AuthError(
            "缺少 Authorization 头。请在 MCP 客户端配置 "
            "'Authorization: Bearer pat_你的PunkRecord密钥'。"
        )

    token = auth[7:].strip() if auth[:7].lower() == "bearer " else auth.strip()
    if not token.startswith("pat_"):
        raise AuthError("无效的 API Key（应为 pat_ 开头的 PunkRecord Agent Token）。")
    return token


async def _call(
    ctx: Context,
    method: str,
    path: str,
    *,
    params: Optional[dict] = None,
    json: Optional[dict] = None,
    files: Optional[dict] = None,
    data: Optional[dict] = None,
):
    """Forward the call to the local REST API with the caller's token."""
    token = _extract_token(ctx)
    url = settings.INTERNAL_API_BASE_URL.rstrip("/") + path
    headers = {"Authorization": f"Bearer {token}"}

    async with httpx.AsyncClient(timeout=60.0) as client:
        resp = await client.request(method, url, params=params, json=json, files=files, data=data, headers=headers)
    return _rest_payload(resp)


def _rest_payload(resp: httpx.Response):
    try:
        body = resp.json()
    except Exception:
        if resp.status_code >= 400:
            raise RuntimeError(f"请求失败（HTTP {resp.status_code}）")
        return {"raw": resp.text}

    if resp.status_code >= 400:
        msg = None
        if isinstance(body, dict):
            msg = body.get("message") or body.get("detail")
        raise RuntimeError(str(msg) if msg else f"请求失败（HTTP {resp.status_code}）")

    # REST envelope is {code, message, data}; return the payload.
    if isinstance(body, dict) and "data" in body:
        return body["data"]
    return body


async def _download_file(ctx: Context, path: str) -> dict:
    """Download a protected REST file using the caller's token and return base64."""
    token = _extract_token(ctx)
    url = settings.INTERNAL_API_BASE_URL.rstrip("/") + path
    headers = {"Authorization": f"Bearer {token}"}

    async with httpx.AsyncClient(timeout=60.0, follow_redirects=True) as client:
        resp = await client.get(url, headers=headers)

    if resp.status_code >= 400:
        msg = None
        try:
            body = resp.json()
            if isinstance(body, dict):
                msg = body.get("message") or body.get("detail")
        except Exception:
            msg = None
        raise RuntimeError(str(msg) if msg else f"下载失败（HTTP {resp.status_code}）")

    return {
        "file_name": _filename_from_disposition(resp.headers.get("content-disposition")),
        "content_type": resp.headers.get("content-type") or "application/octet-stream",
        "size": len(resp.content),
        "content_base64": base64.b64encode(resp.content).decode("ascii"),
    }


def _filename_from_disposition(value: Optional[str]) -> Optional[str]:
    if not value:
        return None
    params = {}
    for part in value.split(";")[1:]:
        key, sep, raw_val = part.strip().partition("=")
        if not sep:
            continue
        params[key.lower()] = raw_val.strip().strip('"')
    filename_ext = params.get("filename*")
    if filename_ext:
        if filename_ext.lower().startswith("utf-8''"):
            return unquote(filename_ext[7:])
        return unquote(filename_ext)
    return params.get("filename")


def _first_header_value(value: Optional[str]) -> Optional[str]:
    if not value:
        return None
    return value.split(",", 1)[0].strip() or None


def _api_base_from_public_mcp_url() -> Optional[str]:
    raw = (settings.MCP_PUBLIC_URL or "").strip().rstrip("/")
    if not raw:
        return None
    if raw.endswith("/api/v1/mcp"):
        return raw[: -len("/mcp")]
    if raw.endswith("/mcp"):
        base = raw[: -len("/mcp")].rstrip("/")
        return base if base.endswith("/api/v1") else f"{base}/api/v1"
    return raw if raw.endswith("/api/v1") else f"{raw}/api/v1"


def _api_base_from_request(ctx: Context) -> str:
    request = None
    try:
        request = ctx.request_context.request
    except Exception:  # pragma: no cover - defensive
        request = None

    if request is None:
        return "/api/v1"

    proto = _first_header_value(request.headers.get("x-forwarded-proto")) or request.url.scheme
    host = (
        _first_header_value(request.headers.get("x-forwarded-host"))
        or request.headers.get("host")
        or request.url.netloc
    )
    origin = f"{proto}://{host}"

    path = getattr(request.url, "path", "") or ""
    prefix = ""
    marker = "/api/v1/mcp"
    if marker in path:
        prefix = path.split(marker, 1)[0].rstrip("/")
    if not prefix:
        prefix = (_first_header_value(request.headers.get("x-forwarded-prefix")) or "").rstrip("/")

    if prefix.endswith("/api/v1"):
        return f"{origin}{prefix}"
    if prefix.endswith("/api"):
        return f"{origin}{prefix}/v1"
    if prefix and prefix != "/":
        return f"{origin}{prefix}/api/v1"
    return f"{origin}/api/v1"


def _api_base(ctx: Context) -> str:
    return _api_base_from_public_mcp_url() or _api_base_from_request(ctx)


def _absolute_api_url(ctx: Context, path: str) -> str:
    if path.startswith("http://") or path.startswith("https://"):
        return path
    normalized = "/" + path.lstrip("/")
    if normalized.startswith("/api/v1/"):
        normalized = normalized[len("/api/v1") :]
    return f"{_api_base(ctx).rstrip('/')}{normalized}"


def _with_authenticated_download_url(ctx: Context, item: dict, path: str) -> dict:
    url = _absolute_api_url(ctx, path)
    return {
        **item,
        "download_path": path,
        "api_download_url": url,
        "download_url": url,
        "requires_auth": True,
        "auth_note": "下载时使用调用 MCP 时相同的 Authorization Bearer Token。",
    }


def _enrich_todo_image_urls(ctx: Context, image: dict) -> dict:
    if not isinstance(image, dict):
        return image
    path = image.get("download_path")
    if not path:
        return image
    return _with_authenticated_download_url(ctx, image, path)


def _project_id_for_bug_images(todo: dict) -> Optional[str]:
    link = todo.get("link") if isinstance(todo, dict) else None
    if not isinstance(link, dict):
        link = {}
    project_id = link.get("project_id")
    if project_id:
        return str(project_id)
    if todo.get("source_type") == "project_task" and todo.get("source_id"):
        return str(todo["source_id"])
    return None


def _enrich_bug_image_urls(ctx: Context, image: dict, project_id: Optional[str]) -> dict:
    if not isinstance(image, dict) or not project_id:
        return image
    attachment_id = image.get("attachment_id") or image.get("id")
    if not attachment_id:
        return image
    path = f"/project/projects/{project_id}/attachments/{attachment_id}/download"
    return _with_authenticated_download_url(ctx, image, path)


def _enrich_todo_media_urls(ctx: Context, data: dict) -> dict:
    if not isinstance(data, dict):
        return data
    link = data.get("link")
    if not isinstance(link, dict):
        return data

    enriched_link = dict(link)
    todo_images = enriched_link.get("todo_images")
    if isinstance(todo_images, list):
        enriched_link["todo_images"] = [_enrich_todo_image_urls(ctx, item) for item in todo_images]

    project_id = _project_id_for_bug_images(data)
    bug_images = enriched_link.get("bug_images")
    if isinstance(bug_images, list):
        enriched_link["bug_images"] = [_enrich_bug_image_urls(ctx, item, project_id) for item in bug_images]
    if isinstance(enriched_link.get("bug_image"), dict):
        enriched_link["bug_image"] = _enrich_bug_image_urls(ctx, enriched_link["bug_image"], project_id)

    return {**data, "link": enriched_link}


def _enrich_todo_list_media_urls(ctx: Context, data):
    if isinstance(data, list):
        return [_enrich_todo_media_urls(ctx, item) for item in data]
    if isinstance(data, dict):
        for key in ("items", "todos", "results"):
            if isinstance(data.get(key), list):
                return {**data, key: [_enrich_todo_media_urls(ctx, item) for item in data[key]]}
    return data


def _attachment_urls(contract_id: str, attachment_id: str) -> dict:
    base = f"/api/v1/contract/contracts/{contract_id}/attachments/{attachment_id}"
    return {
        "view_path": f"{base}/view",
        "download_path": f"{base}/download",
    }


def _attach_contract_urls(contract_id: str, attachment: dict) -> dict:
    if not isinstance(attachment, dict):
        return attachment
    attachment_id = attachment.get("id")
    if attachment_id:
        return {**attachment, **_attachment_urls(contract_id, attachment_id)}
    return attachment


# ─── Read tools ───────────────────────────────────────────────────────────────

@mcp.tool()
async def get_me(ctx: Context) -> dict:
    """获取当前 API Key 对应的用户信息与权限（id、姓名、permissions 等）。建议先调用以确认身份。"""
    return await _call(ctx, "GET", "/auth/me")


@mcp.tool()
async def list_my_todos(ctx: Context, status: Optional[str] = None, page_size: int = 20) -> dict:
    """查看我的待办任务列表。status 可选：open/in_progress/pending_review/done/blocked/dismissed。"""
    data = await _call(ctx, "GET", "/todo/my", params={"status": status, "page_size": page_size})
    return _enrich_todo_list_media_urls(ctx, data)


@mcp.tool()
async def get_todo(ctx: Context, todo_id: str) -> dict:
    """查看某个任务的详情（含 link.todo_images/link.bug_images 图片元数据与下载 URL）。"""
    data = await _call(ctx, "GET", f"/todo/{todo_id}")
    return _enrich_todo_media_urls(ctx, data)


@mcp.tool()
async def list_todo_images(ctx: Context, todo_id: str) -> dict:
    """列出某个任务的全部图片（含 api_download_url；下载需携带同一 Authorization 头）。"""
    data = await _call(ctx, "GET", f"/todo/{todo_id}/images")
    if isinstance(data, dict) and isinstance(data.get("images"), list):
        return {**data, "images": [_enrich_todo_image_urls(ctx, item) for item in data["images"]]}
    return data


@mcp.tool()
async def get_todo_image(ctx: Context, todo_id: str, image_id: str) -> dict:
    """读取某个待办图片的文件内容，返回 content_base64、content_type、size，适合 MCP 客户端直接接收图片。"""
    file_data = await _download_file(ctx, f"/todo/{todo_id}/images/{image_id}/download")
    file_data["file_name"] = file_data.get("file_name") or f"todo-image-{image_id}"
    return {"todo_id": todo_id, "image_id": image_id, **file_data}


@mcp.tool()
async def get_bug_image(ctx: Context, project_id: str, attachment_id: str) -> dict:
    """读取某个 Bug 配图的文件内容（Bug 配图是项目附件），返回 content_base64、content_type、size。"""
    file_data = await _download_file(ctx, f"/project/projects/{project_id}/attachments/{attachment_id}/download")
    file_data["file_name"] = file_data.get("file_name") or f"bug-image-{attachment_id}"
    return {"project_id": project_id, "attachment_id": attachment_id, **file_data}


@mcp.tool()
async def list_my_leaves(ctx: Context, status: Optional[str] = None) -> dict:
    """查看我的请假记录。status 可选：pending/approved/rejected。"""
    return await _call(ctx, "GET", "/todo/leaves/my", params={"status": status})


@mcp.tool()
async def list_projects(ctx: Context, status: Optional[str] = None, page_size: int = 20) -> dict:
    """查看项目列表。status 可选：active/archived 等。"""
    return await _call(ctx, "GET", "/project/projects", params={"status": status, "page_size": page_size})


@mcp.tool()
async def get_project(ctx: Context, project_id: str) -> dict:
    """查看项目详情。"""
    return await _call(ctx, "GET", f"/project/projects/{project_id}")


@mcp.tool()
async def list_project_todos(ctx: Context, project_id: str) -> dict:
    """查看某个项目下的全部任务。"""
    data = await _call(ctx, "GET", f"/project/projects/{project_id}/todos")
    return _enrich_todo_list_media_urls(ctx, data)


@mcp.tool()
async def search_project_bugs(ctx: Context, project_id: str, title: str = "", page: int = 1) -> dict:
    """在当前项目所有端按标题模糊查询 Bug，返回分页结果和图片 URL。"""
    data = await _call(ctx, "GET", f"/project/projects/{project_id}/bugs",
                       params={"title": title, "page": page, "page_size": 30})
    return _enrich_todo_list_media_urls(ctx, data)


@mcp.tool()
async def list_contracts(ctx: Context, status: Optional[str] = None, page_size: int = 20) -> dict:
    """查看合同列表（需 contract.read 权限）。"""
    return await _call(ctx, "GET", "/contract/contracts", params={"status": status, "page_size": page_size})


@mcp.tool()
async def get_contract(ctx: Context, contract_id: str) -> dict:
    """查看合同详情（需 contract.read 权限），返回基础信息和附件元数据。"""
    data = await _call(ctx, "GET", f"/contract/contracts/{contract_id}")
    if isinstance(data, dict):
        attachments = data.get("attachments") or []
        data["attachments"] = [_attach_contract_urls(contract_id, item) for item in attachments]
    return data


@mcp.tool()
async def list_contract_attachments(ctx: Context, contract_id: str) -> dict:
    """列出某个合同的附件（PDF/图片），返回 view_path/download_path 供查看或下载。"""
    attachments = await _call(ctx, "GET", f"/contract/contracts/{contract_id}/attachments")
    if isinstance(attachments, list):
        return {
            "items": [_attach_contract_urls(contract_id, item) for item in attachments],
            "total": len(attachments),
        }
    return attachments


@mcp.tool()
async def list_counterparties(ctx: Context, page_size: int = 20) -> dict:
    """查看交易方（对手方）列表。"""
    return await _call(ctx, "GET", "/contract/counterparties", params={"page_size": page_size})


@mcp.tool()
async def list_transactions(
    ctx: Context,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    account_id: Optional[str] = None,
    txn_direction: Optional[str] = None,
    status: Optional[str] = None,
    page: int = 1,
    page_size: int = 20,
) -> dict:
    """查看财务交易记录（需 finance.read 权限）。

    - 日期格式：YYYY-MM-DD。
    - txn_direction：in / out。
    - status：unreconciled / completed / reconciled / voided；voided 表示作废交易。
    - account_id：财务账户 UUID，可先用 list_accounts 获取。
    """
    return await _call(
        ctx, "GET", "/finance/transactions",
        params={
            "date_from": date_from,
            "date_to": date_to,
            "account_id": account_id,
            "txn_direction": txn_direction,
            "status": status,
            "page": page,
            "page_size": page_size,
        },
    )


@mcp.tool()
async def search_kb(ctx: Context, query: str, top_k: int = 5) -> dict:
    """在企业知识库做语义搜索（需 kb.read 权限）。"""
    return await _call(ctx, "POST", "/kb/search", json={"query": query, "top_k": top_k})


@mcp.tool()
async def list_meetings(ctx: Context, search: Optional[str] = None, page_size: int = 10) -> dict:
    """查看会议记录列表（需 meeting.read 权限）。search 可按标题/参会人搜索。"""
    return await _call(ctx, "GET", "/meeting/records", params={"search": search, "page_size": page_size})


@mcp.tool()
async def get_meeting(ctx: Context, meeting_id: str) -> dict:
    """查看会议详情（需 meeting.read 权限），包含音频状态、说话人映射、纪要等。"""
    return await _call(ctx, "GET", f"/meeting/records/{meeting_id}")


@mcp.tool()
async def get_meeting_transcript(ctx: Context, meeting_id: str) -> dict:
    """查看会议转写分段（需 meeting.read 权限）。"""
    segments = await _call(ctx, "GET", f"/meeting/records/{meeting_id}/transcript")
    if isinstance(segments, list):
        return {"items": segments, "total": len(segments)}
    return segments


# ─── Write tools ──────────────────────────────────────────────────────────────

@mcp.tool()
async def create_todo(
    ctx: Context,
    title: str,
    assignee_user_id: str,
    due_at: str,
    estimated_hours: float = 0,
    priority: str = "p2",
    description: Optional[str] = None,
    project_name: Optional[str] = None,
    project_id: Optional[str] = None,
    dev_type: Optional[str] = None,
    tags: Optional[list[str]] = None,
) -> dict:
    """创建任务。

    - assignee_user_id：执行人用户 UUID（可先用 get_me 或 list 接口获取）。
    - priority：p0-p3（默认 p2）；due_at 截止时间必填，estimated_hours 预计小时数默认 0，允许非负数。
    - 只有正数工时且已验收完成的任务才进入独立贝利审核。
    - 关联项目（任选其一）：project_name（项目名精确匹配）或 project_id；
      dev_type 任务类型：dev_backend/dev_frontend/dev_ui/dev_product/other。
    - tags：标签数组。
    """
    link: dict = {}
    if project_id:
        link["project_id"] = project_id
    if project_name:
        link["project_name"] = project_name
    if dev_type:
        link["dev_type"] = dev_type

    body: dict = {"title": title, "assignee_user_id": assignee_user_id, "priority": priority,
                  "estimated_hours": estimated_hours}
    if due_at:
        body["due_at"] = due_at
    if description:
        body["description"] = description
    if tags:
        body["tags"] = tags
    if link:
        body["link"] = link
    data = await _call(ctx, "POST", "/todo", json=body)
    return _enrich_todo_media_urls(ctx, data)


@mcp.tool()
async def update_todo(
    ctx: Context,
    todo_id: str,
    title: Optional[str] = None,
    description: Optional[str] = None,
    notes: Optional[str] = None,
    priority: Optional[str] = None,
    due_at: Optional[str] = None,
    estimated_hours: Optional[float] = None,
    start_at: Optional[str] = None,
    assignee_user_id: Optional[str] = None,
    tags: Optional[list[str]] = None,
    project_name: Optional[str] = None,
    project_id: Optional[str] = None,
    dev_type: Optional[str] = None,
) -> dict:
    """编辑待办事项（需 todo.write 权限，且当前用户必须有权访问该任务）。

    - todo_id：待办 UUID，可先用 list_my_todos 或 get_todo 获取。
    - priority：p0-p3；due_at/start_at：ISO 时间；estimated_hours：非负小时数，最多两位小数，0 不参与贝利审核。
    - 可修改标题、描述、备注、负责人、标签及项目关联信息。
    - 只传需要修改的字段；未传字段保持不变。
    """
    body: dict = {}
    optional_fields = {
        "title": title,
        "description": description,
        "notes": notes,
        "priority": priority,
        "due_at": due_at,
        "estimated_hours": estimated_hours,
        "start_at": start_at,
        "assignee_user_id": assignee_user_id,
        "tags": tags,
    }
    body.update({key: value for key, value in optional_fields.items() if value is not None})

    link: dict = {}
    if project_name is not None:
        link["project_name"] = project_name
    if project_id is not None:
        link["project_id"] = project_id
    if dev_type is not None:
        link["dev_type"] = dev_type
    if link:
        body["link"] = link

    if not body:
        raise RuntimeError("至少需要提供一个要修改的字段。")

    data = await _call(ctx, "PATCH", f"/todo/{todo_id}", json=body)
    return _enrich_todo_media_urls(ctx, data)


@mcp.tool()
async def create_bug(
    ctx: Context,
    title: str,
    due_at: str,
    estimated_hours: float = 0,
    project_name: Optional[str] = None,
    project_id: Optional[str] = None,
    description: Optional[str] = None,
    actual_result: Optional[str] = None,
    expected_result: Optional[str] = None,
    reproduce_steps: Optional[str] = None,
    priority: str = "p2",
    assignee_user_id: Optional[str] = None,
) -> dict:
    """在项目中创建一个 Bug（会同时出现在项目任务与「Bug 管理」）。

    - 必须关联项目：project_name（精确匹配）或 project_id 二选一。
    - due_at 截止时间必填；estimated_hours 默认 0，正数工时且验收完成后才进入贝利审核。
    - actual_result（实际表现）/expected_result（期望行为）/reproduce_steps（复现步骤）选填。
    - assignee_user_id 缺省时分配给当前 API Key 对应用户。
    - 通过打 tags=["bug"] 与 link.type="bug" 使其被识别为 Bug。
    """
    if not project_name and not project_id:
        raise RuntimeError("创建 Bug 必须指定 project_name 或 project_id")

    if not assignee_user_id:
        me = await _call(ctx, "GET", "/auth/me")
        assignee_user_id = me.get("id") if isinstance(me, dict) else None

    link: dict = {"type": "bug"}
    if project_id:
        link["project_id"] = project_id
    if project_name:
        link["project_name"] = project_name
    if actual_result:
        link["actual_result"] = actual_result
    if expected_result:
        link["expected_result"] = expected_result
    if reproduce_steps:
        link["reproduce_steps"] = reproduce_steps

    body: dict = {
        "title": title,
        "due_at": due_at,
        "estimated_hours": estimated_hours,
        "assignee_user_id": assignee_user_id,
        "priority": priority,
        "tags": ["bug"],
        "link": link,
    }
    if description:
        body["description"] = description
    data = await _call(ctx, "POST", "/todo", json=body)
    return _enrich_todo_media_urls(ctx, data)


@mcp.tool()
async def start_todo(ctx: Context, todo_id: str) -> dict:
    """开始任务（open → in_progress）。"""
    data = await _call(ctx, "POST", f"/todo/{todo_id}/start")
    return _enrich_todo_media_urls(ctx, data)


@mcp.tool()
async def submit_todo(ctx: Context, todo_id: str) -> dict:
    """提交任务完成（有审核人则进入待审核，否则直接完成）。"""
    data = await _call(ctx, "POST", f"/todo/{todo_id}/submit")
    return _enrich_todo_media_urls(ctx, data)


@mcp.tool()
async def block_todo(ctx: Context, todo_id: str, blocked_reason: str) -> dict:
    """阻塞任务，需说明原因。"""
    data = await _call(ctx, "POST", f"/todo/{todo_id}/block", json={"blocked_reason": blocked_reason})
    return _enrich_todo_media_urls(ctx, data)


@mcp.tool()
async def dismiss_todo(ctx: Context, todo_id: str, dismiss_reason: Optional[str] = None) -> dict:
    """忽略任务，可附原因。"""
    data = await _call(ctx, "POST", f"/todo/{todo_id}/dismiss", json={"dismiss_reason": dismiss_reason})
    return _enrich_todo_media_urls(ctx, data)


# ─── Review tools (team tasks awaiting my review) ─────────────────────────────

@mcp.tool()
async def list_tasks_to_review(ctx: Context) -> dict:
    """查看团队任务中【需要我审核】的任务（下属上报完成、待我审批的 pending_review 任务）。"""
    me = await _call(ctx, "GET", "/auth/me")
    my_id = me.get("id") if isinstance(me, dict) else None
    data = await _call(
        ctx, "GET", "/todo/team",
        params={"status": "pending_review", "reviewed_by_user_id": my_id, "page_size": 50},
    )
    return _enrich_todo_list_media_urls(ctx, data)


@mcp.tool()
async def approve_todo(ctx: Context, todo_id: str, comment: Optional[str] = None) -> dict:
    """审核通过某个待我审核的任务（pending_review → done）。comment 为可选审批意见。"""
    data = await _call(ctx, "POST", f"/todo/{todo_id}/approve", json={"comment": comment})
    return _enrich_todo_media_urls(ctx, data)


@mcp.tool()
async def reject_todo(ctx: Context, todo_id: str, comment: str) -> dict:
    """审核驳回某个待我审核的任务（打回为未开始 open）。comment 为驳回理由（必填）。"""
    data = await _call(ctx, "POST", f"/todo/{todo_id}/reject", json={"comment": comment})
    return _enrich_todo_media_urls(ctx, data)


@mcp.tool()
async def create_leave(
    ctx: Context, leave_type: str, start_at: str, end_at: str, reason: Optional[str] = None
) -> dict:
    """提交请假申请。

    - leave_type：annual/maternity/marriage/personal/sick。
    - 时间格式：上午用 T10:00:00/T12:00:00，下午用 T14:00:00/T19:00:00。
      例：请一天 start_at=2026-06-10T10:00:00，end_at=2026-06-10T19:00:00。
    """
    body = {"leave_type": leave_type, "start_at": start_at, "end_at": end_at}
    if reason:
        body["reason"] = reason
    return await _call(ctx, "POST", "/todo/leaves", json=body)


@mcp.tool()
async def list_leaves_to_review(ctx: Context) -> list:
    """查看待我审批的独立请假单，不包含在任务审核队列中。"""
    return await _call(ctx, "GET", "/todo/leaves/team/pending")


@mcp.tool()
async def approve_leave(ctx: Context, leave_id: str) -> dict:
    """批准独立请假单；扣减假期并重算相关早会考勤，不修改待办状态。"""
    return await _call(ctx, "POST", f"/todo/leaves/{leave_id}/approve")


@mcp.tool()
async def reject_leave(ctx: Context, leave_id: str, comment: str) -> dict:
    """驳回独立请假单，comment 为驳回理由；不修改待办状态。"""
    return await _call(ctx, "POST", f"/todo/leaves/{leave_id}/reject", json={"comment": comment})


# ─── Contract write tools ─────────────────────────────────────────────────────

@mcp.tool()
async def upload_contract_attachment(
    ctx: Context,
    contract_id: str,
    file_name: str,
    content_base64: str,
    content_type: str = "application/pdf",
) -> dict:
    """上传合同附件（需 contract.write 权限）。

    - contract_id：合同 UUID。
    - file_name：原始文件名，后缀应为 .pdf 或图片格式。
    - content_base64：文件内容的 Base64 字符串。
    - content_type：application/pdf 或 image/png/image/jpeg 等。
    单个文件大小仍受 REST 接口 20MB 限制。
    """
    if not file_name:
        raise RuntimeError("file_name 不能为空。")
    try:
        file_bytes = base64.b64decode(content_base64, validate=True)
    except Exception as exc:
        raise RuntimeError("content_base64 不是有效的 Base64 文件内容。") from exc
    if not file_bytes:
        raise RuntimeError("文件内容不能为空。")

    files = {"file": (file_name, file_bytes, content_type)}
    attachment = await _call(
        ctx,
        "POST",
        f"/contract/contracts/{contract_id}/attachments",
        files=files,
    )
    if isinstance(attachment, dict):
        return _attach_contract_urls(contract_id, attachment)
    return attachment


@mcp.tool()
async def delete_contract_attachment(ctx: Context, contract_id: str, attachment_id: str) -> dict:
    """删除某个合同附件（需 contract.write 权限）。"""
    return await _call(ctx, "DELETE", f"/contract/contracts/{contract_id}/attachments/{attachment_id}")


@mcp.tool()
async def create_meeting(
    ctx: Context,
    title: Annotated[NonBlankText, Field(max_length=255)],
    meeting_type: MeetingType = MeetingType.OTHER,
    meeting_date: Optional[date] = None,
) -> dict:
    """创建会议记录并返回会议 ID（需 meeting.write 权限）。

    传入 title、meeting_type（morning/weekly/project/review/brainstorm/other，默认 other）和可选的
    meeting_date（YYYY-MM-DD）。创建后用返回的 id 调用 upload_meeting_audio 或 upload_meeting_transcript。
    """
    form = {"title": title, "meeting_type": meeting_type.value}
    if meeting_date is not None:
        form["meeting_date"] = meeting_date.isoformat()
    return await _call(ctx, "POST", "/meeting/records", data=form)


@mcp.tool()
async def update_meeting(
    ctx: Context,
    meeting_id: UUID,
    title: Optional[NonBlankText] = None,
    meeting_type: Optional[MeetingType] = None,
    meeting_date: Optional[date] = None,
) -> dict:
    """修改会议标题、类型或日期（需 meeting.write 权限）。

    只修改传入的字段，不改文稿或考勤。已归档会议不可修改；已有纪要或旧考勤快照时不可更改日期或类型。
    """
    body = MeetingMetadataUpdate(title=title, meeting_type=meeting_type, meeting_date=meeting_date)
    return await _call(ctx, "PATCH", f"/meeting/records/{meeting_id}",
                       json=body.model_dump(mode="json", exclude_none=True))


_AUDIO_UPLOAD_TYPES = {
    ".mp3": "audio/mpeg", ".wav": "audio/wav", ".m4a": "audio/mp4", ".mp4": "audio/mp4",
    ".aac": "audio/aac", ".ogg": "audio/ogg", ".opus": "audio/ogg", ".flac": "audio/flac",
    ".wma": "audio/x-ms-wma", ".amr": "audio/amr", ".webm": "audio/webm",
}


def _inline_meeting_file(content_base64: str, max_mib: int) -> bytes:
    max_bytes = max_mib * 1024 * 1024
    too_large = f"文件超过 MCP 内联上传上限 {max_mib} MiB，请通过 multipart 接口直接上传。"
    if len(content_base64) > ((max_bytes + 2) // 3) * 4:
        raise RuntimeError(too_large)
    try:
        content = base64.b64decode(content_base64, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise RuntimeError("content_base64 不是有效的 Base64 文件内容。") from exc
    if not content:
        raise RuntimeError("文件内容不能为空。")
    if len(content) > max_bytes:
        raise RuntimeError(too_large)
    return content


@mcp.tool()
async def upload_meeting_audio(
    ctx: Context,
    meeting_id: UUID,
    file_name: Optional[str] = None,
    content_base64: Optional[str] = None,
) -> dict:
    """上传会议录音并启动转写（需 meeting.write 权限）。

    小文件传 file_name 和原文件的 content_base64（上限 10 MiB，不支持文件路径或远程 URL）。
    较大文件仅传 meeting_id 获取直传地址；客户端使用同一 Agent Token，以 multipart/form-data 的 file 字段 POST。
    上传后可用 get_meeting 查询，状态为 transcribed 后再生成纪要；failed 可检查原因或调用 retranscribe_meeting。
    """
    path = f"/meeting/records/{meeting_id}/upload-audio"
    if file_name is None and content_base64 is None:
        _extract_token(ctx)
        return {"upload_url": _absolute_api_url(ctx, path), "upload_path": f"/api/v1{path}",
                "method": "POST", "field": "file", "requires_auth": True}
    if not file_name or content_base64 is None or any(ch in file_name for ch in '/\\\r\n\0'):
        raise RuntimeError("请同时提供文件名（不含路径）及 content_base64。")
    content_type = _AUDIO_UPLOAD_TYPES.get(PurePath(file_name).suffix.lower())
    if not content_type:
        raise RuntimeError("不支持该录音格式，请上传 MP3、WAV、M4A 或其他常见音频格式。")
    content = _inline_meeting_file(content_base64, 10)
    return await _call(ctx, "POST", path, files={"file": (file_name, content, content_type)})


@mcp.tool()
async def generate_meeting_summary(
    ctx: Context,
    meeting_id: UUID,
    prompt: Optional[str] = None,
    previous_meeting_id: Optional[UUID] = None,
    attendance_roster_version: Annotated[Optional[int], Field(ge=1)] = None,
) -> dict:
    """生成并保存会议纪要，返回完整文本（需 meeting.write 权限）。

    等转写完成或文稿导入后调用；没有转写时可用 prompt 提供完整会议记录。previous_meeting_id 可引用上次纪要。
    如为启用考勤的早会，必须先由人员确认并保存当日名单，再明确提供 attendance_roster_version；
    成功生成可能触发当日贝利结算。请勿根据录音或文稿自动猜测考勤。若请求超时，先用 get_meeting 核对是否已保存。
    """
    body = SummarizeRequest(prompt=prompt, previous_meeting_id=previous_meeting_id,
                            attendance_roster_version=attendance_roster_version, require_confirmed_attendance=True)
    root = settings.INTERNAL_API_BASE_URL.rstrip("/")
    token = _extract_token(ctx)
    url = f"{root}/meeting/records/{meeting_id}/summarize"
    parts = []
    saved_status = None
    done = False
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(150.0, connect=10.0)) as client:
            async with client.stream("POST", url, json=body.model_dump(mode="json", exclude_none=True),
                                     headers={"Authorization": f"Bearer {token}", "Accept": "text/event-stream"}) as response:
                if response.status_code >= 400:
                    await response.aread()
                    _rest_payload(response)
                if response.headers.get("content-type", "").split(";", 1)[0] != "text/event-stream":
                    raise RuntimeError("会议纪要接口未返回有效的事件流。")
                async for line in response.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    payload = line[5:].strip()
                    if payload == "[DONE]":
                        done = True
                        break
                    event = json.loads(payload)
                    if not isinstance(event, dict):
                        raise RuntimeError("会议纪要接口未返回有效的事件。")
                    if event.get("error"):
                        raise RuntimeError(str(event["error"]))
                    if isinstance(event.get("text"), str):
                        parts.append(event["text"])
                    if event.get("saved") is True:
                        saved_status = event.get("status")
    except (httpx.HTTPError, json.JSONDecodeError) as exc:
        raise RuntimeError("会议纪要请求中断，请先查询会议详情确认是否保存。") from exc

    summary = "".join(parts)
    if not done or not saved_status or not summary.strip():
        raise RuntimeError("未收到完整的纪要保存确认，请查询会议详情。")
    return {"id": str(meeting_id), "status": saved_status, "summary": summary}


@mcp.tool()
async def retranscribe_meeting(ctx: Context, meeting_id: str) -> dict:
    """重新转写已有音频的会议（需 meeting.write 权限）。

    新 ASR 成功后会替换当前转写分段；如果 ASR 失败，旧分段会保留。
    """
    return await _call(ctx, "POST", f"/meeting/records/{meeting_id}/retranscribe")


@mcp.tool()
async def upload_meeting_transcript(
    ctx: Context,
    meeting_id: str,
    file_name: str,
    content_base64: str,
    content_type: Optional[str] = None,
) -> dict:
    """上传已识别会议文稿（Word .docx 或 PDF，上限 20 MiB），替换会议转写分段（需 meeting.write 权限）。"""
    if not file_name:
        raise RuntimeError("file_name 不能为空。")
    file_bytes = _inline_meeting_file(content_base64, 20)

    return await _call(
        ctx,
        "POST",
        f"/meeting/records/{meeting_id}/upload-transcript",
        files={"file": (file_name, file_bytes, content_type or "application/octet-stream")},
    )


# ─── Finance write tools ──────────────────────────────────────────────────────

# 允许批量写入时直接透传给 REST 层的字段（白名单，避免误传无关键值）。
_TXN_ALLOWED_FIELDS = {
    "account_id", "our_entity_id", "txn_type", "txn_direction", "amount",
    "currency", "txn_date", "counterparty_id", "employee_user_id",
    "contract_id", "purpose", "channel", "reference_no", "reconcile_status",
}


@mcp.tool()
async def list_accounts(ctx: Context, page: int = 1, page_size: int = 50) -> dict:
    """查看财务账户列表（需 finance.read 权限）。

    返回各账户的 id、名称、币种、当前余额等。批量写入交易前，先用本工具
    拿到目标账户的 account_id（create_transactions 的必填字段）。
    """
    return await _call(
        ctx, "GET", "/finance/accounts",
        params={"page": page, "page_size": page_size},
    )


@mcp.tool()
async def create_transactions(ctx: Context, transactions: list[dict]) -> dict:
    """批量写入财务交易明细（需 finance.write 权限）。一次提交多条，逐条创建，互不影响。

    transactions：交易对象数组，每个对象支持以下字段：
    - account_id（必填）：账户 UUID，可先用 list_accounts 获取。
    - amount（必填）：金额，正数。
    - txn_date（必填）：交易日期，格式 YYYY-MM-DD。
    - txn_type：receipt（收款）/ payment（付款，默认）/ reimbursement（报销）。
    - txn_direction：in / out。省略时按 txn_type 自动推断
      （receipt→in，payment/reimbursement→out）。
    - currency：币种，默认 CNY。
    - counterparty_id：交易方 UUID（收/付款用，可用 list_counterparties 获取）。
    - employee_user_id：报销人 UUID（仅 reimbursement 用）。
    - contract_id：关联合同 UUID（选填，会自动更新合同待收/待付金额）。
    - purpose：用途/摘要；channel：渠道；reference_no：流水号；
      reconcile_status：unreconciled（默认）/ completed / reconciled。

    示例 transactions：
      [{"account_id": "...", "amount": 1200, "txn_date": "2026-06-24",
        "txn_type": "payment", "purpose": "办公用品采购"}]

    返回 {total, created, failed, results}，results 按输入顺序逐条给出
    {index, success, id|error}，便于定位失败行。
    """
    if not isinstance(transactions, list):
        raise RuntimeError("transactions 必须是交易对象数组。")
    if not transactions:
        raise RuntimeError("transactions 不能为空，至少传入一条交易。")

    results: list[dict] = []
    created = 0
    for index, raw in enumerate(transactions):
        if not isinstance(raw, dict):
            results.append({"index": index, "success": False, "error": "该条不是有效的交易对象。"})
            continue

        # 仅透传白名单字段，并按 txn_type 兜底推断 txn_direction（REST 层会再次校正）。
        body = {k: v for k, v in raw.items() if k in _TXN_ALLOWED_FIELDS and v is not None}
        if not body.get("txn_direction"):
            txn_type = body.get("txn_type", "payment")
            body["txn_direction"] = "in" if txn_type == "receipt" else "out"

        try:
            data = await _call(ctx, "POST", "/finance/transactions", json=body)
            txn_id = data.get("id") if isinstance(data, dict) else None
            results.append({"index": index, "success": True, "id": txn_id})
            created += 1
        except Exception as exc:  # 单条失败不中断整批
            results.append({"index": index, "success": False, "error": str(exc)})

    return {
        "total": len(transactions),
        "created": created,
        "failed": len(transactions) - created,
        "results": results,
    }


@mcp.tool()
async def void_transaction(ctx: Context, txn_id: str) -> dict:
    """作废一条财务交易（需 finance.write 权限）。

    作废后交易仍会保留并可通过 list_transactions(status="voided") 查询，
    但不再计入账户余额；如有关联合同，会同步回退合同待收/待付金额。
    """
    return await _call(ctx, "POST", f"/finance/transactions/{txn_id}/void")


@mcp.tool()
async def unvoid_transaction(ctx: Context, txn_id: str) -> dict:
    """恢复一条已作废的财务交易（需 finance.write 权限）。"""
    return await _call(ctx, "POST", f"/finance/transactions/{txn_id}/unvoid")


@mcp.tool()
async def delete_voided_transaction(ctx: Context, txn_id: str) -> dict:
    """永久删除一条已作废的财务交易（需 finance.write 权限）。

    仅允许删除 voided=true 的交易；正常交易必须先调用 void_transaction 作废，
    再调用本工具删除，避免误删有效流水。
    """
    return await _call(ctx, "DELETE", f"/finance/transactions/{txn_id}")
