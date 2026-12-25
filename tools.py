import os
from typing import Literal
from urllib.parse import quote, urlsplit

import requests
from fastmcp import FastMCP
from fastmcp.exceptions import ToolError

mcp = FastMCP("silo-mcp")

Status = Literal["open", "resolved", "dismissed"]
Category = Literal["video", "audio", "subtitles", "metadata", "version", "other"]
TrackerState = Literal["none", "pending", "sent", "unsupported", "failed", "detached"]
TargetKind = Literal["movie", "series", "season", "episode"]


def _id(value: str) -> str:
    if not value or value in {".", ".."} or "/" in value or "\\" in value:
        raise ToolError("Invalid issue ID")
    return quote(value, safe="")


def _request(
    method: str,
    path: str,
    *,
    params: dict | None = None,
    body: dict | None = None,
    etag: str | None = None,
    include_etag: bool = False,
) -> dict:
    base = os.getenv("SILO_URL", "").rstrip("/")
    key = os.getenv("SILO_API_KEY", "")
    parsed = urlsplit(base)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ToolError("SILO_URL must be an HTTP(S) base URL without credentials, query, or fragment")
    if not key:
        raise ToolError("SILO_API_KEY is required")
    headers = {"Authorization": f"Bearer {key}", "Accept": "application/json"}
    for env, header in (("SILO_PROFILE_ID", "X-Profile-Id"), ("SILO_PROFILE_TOKEN", "X-Profile-Token")):
        if os.getenv(env):
            headers[header] = os.environ[env]
    if etag is not None:
        headers["If-Match"] = etag
    try:
        response = requests.request(
            method, f"{base}/api/v2/{path}", headers=headers,
            params={k: v for k, v in (params or {}).items() if v is not None},
            json=body, timeout=(3.05, 20), allow_redirects=False,
        )
    except requests.RequestException:
        suffix = " The write may have succeeded; check Silo before retrying." if method != "GET" else ""
        raise ToolError("Silo request failed or timed out." + suffix) from None
    if not 200 <= response.status_code < 300:
        retry = response.headers.get("Retry-After")
        suffix = f"; Retry-After: {retry}" if retry else ""
        if method != "GET" and response.status_code >= 500:
            suffix += ". The write may have succeeded; check Silo before retrying"
        raise ToolError(f"Silo returned HTTP {response.status_code}{suffix}")
    if response.status_code in (202, 204):
        return {"status": "accepted" if response.status_code == 202 else "no_content"}
    try:
        result = response.json()
    except ValueError:
        suffix = " The write may have succeeded; check Silo before retrying." if method != "GET" else ""
        raise ToolError("Silo returned invalid JSON." + suffix) from None
    if not isinstance(result, dict):
        suffix = " The write may have succeeded; check Silo before retrying." if method != "GET" else ""
        raise ToolError("Silo returned an unexpected response shape." + suffix)
    if include_etag:
        tag = response.headers.get("ETag")
        if not tag:
            suffix = " The write may have succeeded; check Silo before retrying." if method != "GET" else ""
            raise ToolError("Silo did not return the required ETag." + suffix)
        return {"issue": result, "etag": tag}
    return result


@mcp.tool()
def get_issue_status() -> dict:
    """Get reporter availability and external tracker disclosure information."""
    return _request("GET", "issues/status")


@mcp.tool()
def list_issue_reports(status: Status | None = None, content_id: str | None = None,
                       limit: int = 50, cursor: str | None = None) -> dict:
    """List the current profile's reports, with optional filters and cursor pagination."""
    return _request("GET", "issues", params=locals())


@mcp.tool()
def get_issue_report(report_id: str) -> dict:
    """Get one of the current profile's reports and its timeline."""
    return _request("GET", f"issues/{_id(report_id)}")


@mcp.tool()
def create_issue_report(submission_id: str, kind: TargetKind, content_id: str,
                        category: Category, description: str | None = None,
                        media_file_id: str | None = None, position_ms: int | None = None,
                        playback_session_id: str | None = None,
                        client_observations: dict | None = None) -> dict:
    """Create a report. Reuse submission_id only to retry the same report; other requires a description."""
    body = {"submission_id": submission_id, "target": {"kind": kind, "content_id": content_id},
            "category": category}
    body.update({k: v for k, v in {
        "description": description, "media_file_id": media_file_id, "position_ms": position_ms,
        "playback_session_id": playback_session_id, "client_observations": client_observations,
    }.items() if v is not None})
    return _request("POST", "issues", body=body)


@mcp.tool()
def comment_on_issue_report(report_id: str, body: str, tracker_disclosure_shown: bool = False) -> dict:
    """Comment on a report. Set disclosure true only if the viewer was told about tracker sharing."""
    return _request("POST", f"issues/{_id(report_id)}/comments",
                    body={"body": body, "tracker_disclosure_shown": tracker_disclosure_shown})


@mcp.tool()
def resolve_issue_report(report_id: str) -> dict:
    """Mark a report fixed for the current reporter."""
    return _request("POST", f"issues/{_id(report_id)}/resolve")


@mcp.tool()
def reopen_issue_report(report_id: str) -> dict:
    """Reopen a resolved or dismissed report."""
    return _request("POST", f"issues/{_id(report_id)}/reopen")


@mcp.tool()
def withdraw_issue_report(report_id: str) -> dict:
    """Withdraw the current profile's report."""
    return _request("DELETE", f"issues/{_id(report_id)}")


@mcp.tool()
def list_admin_issues(status: Status | None = None, category: Category | None = None,
                      content_id: str | None = None, user_id: str | None = None,
                      tracker_state: TrackerState | None = None, q: str | None = None,
                      limit: int = 50, cursor: str | None = None) -> dict:
    """List the administrator issue queue with filters and cursor pagination."""
    return _request("GET", "admin/issues", params=locals())


@mcp.tool()
def get_admin_issue_counts() -> dict:
    """Get administrator issue counts and reporting availability."""
    return _request("GET", "admin/issues/counts")


@mcp.tool()
def get_admin_issue(issue_id: str) -> dict:
    """Get an administrator issue and its ETag for a guarded update or deletion."""
    return _request("GET", f"admin/issues/{_id(issue_id)}", include_etag=True)


@mcp.tool()
def update_admin_issue(issue_id: str, etag: str, status: Status, note: str | None = None) -> dict:
    """Change issue status using the exact ETag from get_admin_issue; note is shown to reporters."""
    if not etag:
        raise ToolError("An ETag from get_admin_issue is required")
    body = {"status": status}
    if note is not None:
        body["note"] = note
    return _request("PATCH", f"admin/issues/{_id(issue_id)}", body=body, etag=etag, include_etag=True)


@mcp.tool()
def reply_to_admin_issue(issue_id: str, body: str, report_id: str | None = None) -> dict:
    """Reply to all reporters, or only the specified report."""
    payload = {"body": body}
    if report_id is not None:
        payload["report_id"] = report_id
    return _request("POST", f"admin/issues/{_id(issue_id)}/replies", body=payload)


@mcp.tool()
def forward_admin_issue(issue_id: str) -> dict:
    """Retry forwarding a failed or unsupported issue to its configured tracker."""
    return _request("POST", f"admin/issues/{_id(issue_id)}/forward")


@mcp.tool()
def delete_admin_issue(issue_id: str, etag: str) -> dict:
    """Delete an issue and its reports with the exact ETag; any tracker copy remains."""
    if not etag:
        raise ToolError("An ETag from get_admin_issue is required")
    return _request("DELETE", f"admin/issues/{_id(issue_id)}", etag=etag)
