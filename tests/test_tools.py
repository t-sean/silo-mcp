import os
import unittest
from unittest.mock import Mock, patch

import requests
from fastmcp import Client
from fastmcp.exceptions import ToolError

import tools


def response(status=200, data=None, headers=None):
    result = Mock()
    result.status_code = status
    result.headers = headers or {}
    result.json.return_value = data if data is not None else {"data": []}
    return result


class IssueToolsTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {
            "SILO_URL": "http://silo.local/base/",
            "SILO_API_KEY": "test-key",
            "SILO_PROFILE_ID": "42",
            "SILO_PROFILE_TOKEN": "test-profile-token",
        }, clear=True)
        self.env.start()
        self.addCleanup(self.env.stop)
        self.request = patch("tools.requests.request")
        self.mock_request = self.request.start()
        self.addCleanup(self.request.stop)
        self.mock_request.return_value = response()

    def test_report_list_and_auth(self):
        tools.list_issue_reports(status="open", content_id="abc", limit=20, cursor="next")
        args, kwargs = self.mock_request.call_args
        self.assertEqual(args, ("GET", "http://silo.local/base/api/v2/issues"))
        self.assertEqual(kwargs["headers"], {
            "Authorization": "Bearer test-key", "Accept": "application/json",
            "X-Profile-Id": "42", "X-Profile-Token": "test-profile-token",
        })
        self.assertEqual(kwargs["params"], {"status": "open", "content_id": "abc", "limit": 20, "cursor": "next"})
        self.assertFalse(kwargs["allow_redirects"])

    def test_create_and_comment_payloads(self):
        tools.create_issue_report("submission-1", "episode", "123", "audio",
                                  description="Out of sync", position_ms=0)
        self.assertEqual(self.mock_request.call_args.kwargs["json"], {
            "submission_id": "submission-1", "target": {"kind": "episode", "content_id": "123"},
            "category": "audio", "description": "Out of sync", "position_ms": 0,
        })
        tools.comment_on_issue_report("12", "A comment")
        self.assertEqual(self.mock_request.call_args.kwargs["json"],
                         {"body": "A comment", "tracker_disclosure_shown": False})

    def test_admin_etag_and_guarded_writes(self):
        self.mock_request.return_value = response(data={"id": "abc"}, headers={"ETag": '"revision-1"'})
        self.assertEqual(tools.get_admin_issue("abc"), {"issue": {"id": "abc"}, "etag": '"revision-1"'})
        tools.update_admin_issue("abc", '"revision-1"', "resolved", "Fixed")
        args, kwargs = self.mock_request.call_args
        self.assertEqual(args, ("PATCH", "http://silo.local/base/api/v2/admin/issues/abc"))
        self.assertEqual(kwargs["headers"]["If-Match"], '"revision-1"')
        self.assertEqual(kwargs["json"], {"status": "resolved", "note": "Fixed"})
        self.mock_request.return_value = response(status=204)
        self.assertEqual(tools.delete_admin_issue("abc", '"revision-1"'), {"status": "no_content"})
        self.assertEqual(self.mock_request.call_args.kwargs["headers"]["If-Match"], '"revision-1"')
        with self.assertRaises(ToolError):
            tools.delete_admin_issue("abc", "")

    def test_error_conditions_and_secrets(self):
        self.mock_request.return_value = response(status=429, headers={"Retry-After": "30"})
        with self.assertRaisesRegex(ToolError, "HTTP 429; Retry-After: 30"):
            tools.list_issue_reports()
        self.mock_request.return_value = response(status=412)
        with self.assertRaisesRegex(ToolError, "HTTP 412"):
            tools.update_admin_issue("1", '"old"', "open")
        self.mock_request.side_effect = requests.Timeout("test-key")
        with self.assertRaises(ToolError) as error:
            tools.resolve_issue_report("1")
        self.assertIn("may have succeeded", str(error.exception))
        self.assertNotIn("test-key", str(error.exception))

    def test_missing_etag_bad_json_and_invalid_id(self):
        with self.assertRaisesRegex(ToolError, "ETag"):
            tools.get_admin_issue("1")
        self.mock_request.return_value.json.side_effect = ValueError()
        with self.assertRaisesRegex(ToolError, "invalid JSON"):
            tools.get_issue_report("1")
        self.mock_request.reset_mock()
        for invalid in ("..", "a/b", "a\\b", ""):
            with self.assertRaises(ToolError):
                tools.get_issue_report(invalid)
        self.mock_request.assert_not_called()

    def test_admin_filters_and_no_content(self):
        tools.list_admin_issues(status="open", category="video", tracker_state="failed", q="title", cursor="next")
        self.assertEqual(self.mock_request.call_args.kwargs["params"], {
            "status": "open", "category": "video", "tracker_state": "failed",
            "q": "title", "limit": 50, "cursor": "next",
        })
        self.mock_request.return_value = response(status=202)
        self.assertEqual(tools.forward_admin_issue("a b"), {"status": "accepted"})
        self.assertTrue(self.mock_request.call_args.args[1].endswith("/a%20b/forward"))

    def test_remaining_operation_routes(self):
        cases = [
            (lambda: tools.get_issue_status(), "GET", "issues/status", None),
            (lambda: tools.get_issue_report("1"), "GET", "issues/1", None),
            (lambda: tools.resolve_issue_report("1"), "POST", "issues/1/resolve", None),
            (lambda: tools.reopen_issue_report("1"), "POST", "issues/1/reopen", None),
            (lambda: tools.withdraw_issue_report("1"), "DELETE", "issues/1", None),
            (lambda: tools.get_admin_issue_counts(), "GET", "admin/issues/counts", None),
            (lambda: tools.reply_to_admin_issue("1", "Fixed", "2"), "POST",
             "admin/issues/1/replies", {"body": "Fixed", "report_id": "2"}),
        ]
        for action, method, path, body in cases:
            with self.subTest(path=path, method=method):
                action()
                args, kwargs = self.mock_request.call_args
                self.assertEqual(args, (method, f"http://silo.local/base/api/v2/{path}"))
                self.assertEqual(kwargs["json"], body)

    def test_missing_etag_after_write_warns_of_uncertain_result(self):
        with self.assertRaisesRegex(ToolError, "write may have succeeded"):
            tools.update_admin_issue("1", '"old"', "open")


class MCPIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_mcp_registration_and_invocation(self):
        with patch.dict(os.environ, {"SILO_URL": "http://silo.local", "SILO_API_KEY": "key"}, clear=True):
            with patch("tools.requests.request", return_value=response(data={"state": "available"})):
                async with Client(tools.mcp) as client:
                    registered = {tool.name for tool in await client.list_tools()}
                    self.assertIn("get_issue_status", registered)
                    self.assertIn("update_admin_issue", registered)
                    result = await client.call_tool("get_issue_status", {})
                    self.assertEqual(result.data, {"state": "available"})
