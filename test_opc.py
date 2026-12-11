"""Offline CLI contract tests: python3 -B -m unittest -v test_opc."""

import io
import json
import runpy
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit


OPC = Path(__file__).with_name("opc")
ORIGIN = "https://connect.invalid"
VAULTS = "/v1/vaults"
ITEMS = f"{VAULTS}/test-vault/items"
ITEM = f"{ITEMS}/existing-id"
TITLE = "Example fleet"
SECRET = "synthetic-stdin-value"
REPLY_SECRET = "synthetic-response-value"
ERROR_SECRET = "synthetic-error-body-value"


class Response(io.BytesIO):
    def __init__(self, status, body):
        super().__init__(b"" if body is None else json.dumps(body).encode())
        self.status = self.code = status

    def getcode(self):
        return self.status


def item(item_id, title, fields):
    return {
        "id": item_id, "title": title, "category": "API_CREDENTIAL",
        "vault": {"id": "test-vault"}, "fields": fields,
    }


def created(payload):
    return dict(item("new-id", payload["title"], [
        {"id": "server-field", "type": "CONCEALED", "value": REPLY_SECRET},
    ]), category=payload["category"])


class OpcTest(unittest.TestCase):
    def cli(self, *args, stdin="", routes):
        """Execute the real entry point with only the specified HTTP routes."""
        self.calls = []
        unexpected = []

        def open_request(_opener, request, data=None, timeout=None):
            if isinstance(request, str):
                method, url = ("POST" if data is not None else "GET"), request
            else:
                method, url = request.get_method(), request.full_url
                data = request.data if data is None else data
            parts = urlsplit(url)
            payload = json.loads(data) if data is not None else None
            key = (method, parts.path)
            self.calls.append((method, parts.path, payload))
            if (parts.scheme, parts.netloc) != ("https", "connect.invalid") or key not in routes:
                unexpected.append((method, url))
                raise AssertionError(f"unexpected HTTP request: {method} {url}")
            route = routes[key]
            status, body = route.pop(0) if isinstance(route, list) else route
            if status is None:
                raise URLError(body)
            if status >= 400:
                response = Response(status, {"status": status, "message": body})
                raise HTTPError(url, status, "mock request failed", None, response)
            return Response(status, body(payload) if callable(body) else body)

        out, err = io.StringIO(), io.StringIO()
        with (
            patch.dict("os.environ", {"OP_CONNECT_URL": ORIGIN, "OP_CONNECT_VAULT": "Mock vault"}, clear=True),
            patch("urllib.request.OpenerDirector.open", open_request),
            patch("socket.socket", side_effect=AssertionError("real network disabled")),
            patch("time.sleep"),
            patch.object(sys, "argv", [str(OPC), *args]),
            patch.object(sys, "stdin", io.TextIOWrapper(io.BytesIO(stdin.encode()), encoding="utf-8")),
            redirect_stdout(out),
            redirect_stderr(err),
        ):
            code = 0
            try:
                runpy.run_path(str(OPC), run_name="__main__")
            except SystemExit as exc:
                code = exc.code or 0
        self.assertFalse(unexpected, unexpected)
        return code, out.getvalue(), err.getvalue()

    def lookup(self, *, exists=False):
        return {
            ("GET", VAULTS): (200, [{"id": "test-vault", "name": "Mock vault"}]),
            ("GET", ITEMS): (200, [{"id": "existing-id", "title": TITLE}] if exists else []),
        }

    def writes(self):
        return [(method, path, body) for method, path, body in self.calls if method != "GET"]

    def assert_redacted(self, result):
        for value in (SECRET, REPLY_SECRET, ERROR_SECRET):
            self.assertNotIn(value, result[1] + result[2])

    def test_read_prefers_case_insensitive_label_or_id_over_concealed_fallback(self):
        routes = self.lookup(exists=True)
        routes["GET", ITEM] = (200, item("existing-id", TITLE, [
            {"id": "fallback", "purpose": "PASSWORD", "type": "CONCEALED", "value": "fallback-value"},
            {"id": "custom-id", "label": "Credential", "type": "STRING", "value": "  preferred-value \n"},
        ]))
        for field, expected in [
            ((), "preferred-value"),
            (("cReDeNtIaL",), "preferred-value"),
            (("CUSTOM-ID",), "preferred-value"),
            (("unknown",), "fallback-value"),
        ]:
            with self.subTest(field=field):
                self.assertEqual(self.cli("read", TITLE, *field, routes=routes), (0, expected, ""))
                self.assertFalse(self.writes())

    def test_read_missing_item_exits_one(self):
        code, out, _ = self.cli("read", TITLE, routes=self.lookup())
        self.assertEqual((code, out), (1, ""))
        self.assertFalse(self.writes())

    def test_create_uses_server_generation_and_category_default_fields(self):
        for category, label in [("password", "password"), ("api_credential", "credential")]:
            with self.subTest(category=category):
                routes = self.lookup()
                routes["GET", ITEMS] = [(200, []), (200, []), (200, [{"id": "new-id", "title": TITLE}])]
                routes["POST", ITEMS] = (201, created)
                result = self.cli("create", TITLE, "--category", category, "--generate", "64", routes=routes)
                self.assertEqual(result[0], 0, result[2])
                self.assert_redacted(result)
                [(method, path, payload)] = self.writes()
                self.assertEqual((method, path), ("POST", ITEMS))
                self.assertEqual((payload["title"], payload["category"]), (TITLE, category.upper()))
                [field] = payload["fields"]
                self.assertEqual((field["label"], field["type"]), (label, "CONCEALED"))
                self.assertIs(field["generate"], True)
                self.assertEqual(field["recipe"]["length"], 64)
                self.assertFalse(field.get("value"))

    def test_create_refuses_duplicate_without_writing(self):
        result = self.cli(
            "create", TITLE, "--category", "password", "--value-stdin",
            stdin=SECRET, routes=self.lookup(exists=True),
        )
        self.assertEqual(result[:2], (2, ""))
        self.assert_redacted(result)
        self.assertFalse(self.writes())

    def test_upsert_patches_existing_field_or_adds_only_requested_field(self):
        for exists in (True, False):
            with self.subTest(field_exists=exists):
                fields = [{"id": "untouched", "label": "Other", "value": "leave-me", "type": "STRING"}]
                if exists:
                    fields.append({"id": "field-id", "label": "Target", "value": "old", "type": "CONCEALED"})
                routes = self.lookup(exists=True)
                routes["GET", ITEM] = (200, item("existing-id", TITLE, fields))
                routes["PATCH", ITEM] = (200, item("existing-id", TITLE, [
                    {"id": "field-id", "label": "Target", "type": "CONCEALED", "value": REPLY_SECRET},
                ]))
                result = self.cli("upsert", TITLE, "--field", "Target", "--value-stdin", stdin=SECRET, routes=routes)
                self.assertEqual(result[0], 0, result[2])
                self.assert_redacted(result)
                [(method, path, payload)] = self.writes()
                self.assertEqual((method, path), ("PATCH", ITEM))
                if exists:
                    self.assertEqual(payload, [{"op": "add", "path": "/fields/field-id/value", "value": SECRET}])
                else:
                    [op] = payload
                    self.assertEqual((op["op"], op["path"]), ("add", "/fields"))
                    self.assertEqual(op["value"]["label"], "Target")
                    self.assertEqual(op["value"]["type"], "CONCEALED")
                    self.assertEqual(op["value"]["value"], SECRET)

    def test_upsert_creates_missing_item_with_stdin_field(self):
        routes = self.lookup()
        routes["GET", ITEMS] = [(200, []), (200, [{"id": "new-id", "title": TITLE}])]
        routes["POST", ITEMS] = (201, created)
        result = self.cli("upsert", TITLE, "--field", "Target", "--value-stdin", stdin=SECRET, routes=routes)
        self.assertEqual(result[0], 0, result[2])
        self.assert_redacted(result)
        [(method, path, payload)] = self.writes()
        self.assertEqual((method, path, payload["title"]), ("POST", ITEMS, TITLE))
        [field] = payload["fields"]
        self.assertEqual((field["label"], field["type"], field["value"]), ("Target", "CONCEALED", SECRET))

    def test_check_deletes_only_the_item_created_by_its_post(self):
        routes = self.lookup(exists=True)
        routes["POST", ITEMS] = (201, created)
        routes["DELETE", f"{ITEMS}/new-id"] = [(404, "not yet synchronized"), (204, None)]
        result = self.cli("check", routes=routes)
        self.assertEqual((result[0], result[1].strip()), (0, "read-write"))
        self.assert_redacted(result)
        [post, delete, retry] = self.writes()
        self.assertEqual(post[:2], ("POST", ITEMS))
        self.assertRegex(post[2]["title"], r"^opc-write-check-.+-[0-9]+")
        self.assertEqual(delete[:2], ("DELETE", f"{ITEMS}/new-id"))
        self.assertEqual(delete, retry)

    def test_forbidden_post_reports_read_for_check_and_permission_error_for_create(self):
        routes = self.lookup()
        routes["POST", ITEMS] = (403, ERROR_SECRET + " " + SECRET)
        result = self.cli("check", routes=routes)
        self.assertEqual((result[0], result[1].strip()), (0, "read"))
        self.assert_redacted(result)
        self.assertEqual([(m, p) for m, p, _ in self.writes()], [("POST", ITEMS)])

        result = self.cli("create", TITLE, "--category", "password", "--value-stdin", stdin=SECRET, routes=routes)
        self.assertEqual(result[:2], (3, ""))
        self.assertTrue(result[2])
        self.assert_redacted(result)
        self.assertEqual([(m, p) for m, p, _ in self.writes()], [("POST", ITEMS)])

    def test_check_unreachable_redacts_transport_error(self):
        result = self.cli("check", routes={("GET", VAULTS): (None, ERROR_SECRET)})
        self.assertEqual((result[0], result[1].strip()), (4, "unreachable"))
        self.assert_redacted(result)
        self.assertFalse(self.writes())


if __name__ == "__main__":
    unittest.main()
