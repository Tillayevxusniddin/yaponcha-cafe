import io
import json
from email.message import Message
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import HTTPSHandler, ProxyHandler, build_opener
from urllib.response import addinfourl

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase

from menu.iiko import TABLE_ORDER_CREATE, IikoClient, IikoError, IikoNoRedirect


ENV = {
    "IIKO_BASE_URL": "https://api-ru.iiko.services",
    "IIKO_APP_ID": "example-app",
    "IIKO_CLIENT_SECRET": "example-secret",
    "IIKO_API_KEY": "example-key",
}
ORG = "00000000-0000-0000-0000-000000000001"
TERMINAL = "00000000-0000-0000-0000-000000000002"


class Response(io.BytesIO):
    status = 200


@patch.dict("os.environ", ENV)
class IikoTableOrderTests(SimpleTestCase):
    @patch("menu.iiko.build_opener")
    def test_create_table_order_sends_boolean_flags_with_existing_transport(self, opener):
        result = {"orderInfo": {"creationStatus": "InProgress"}}
        requests = opener.return_value.open
        requests.side_effect = [
            Response(b'{"token": "example-token"}'),
            Response(json.dumps(result).encode()),
        ]
        payload = {
            "organizationId": ORG,
            "terminalGroupId": TERMINAL,
            "order": {"id": "00000000-0000-0000-0000-000000000003"},
            "createOrderSettings": {"transportToFrontTimeout": 10, "checkStopList": True},
        }

        client = IikoClient(lambda *_: None)
        self.assertEqual(client.create_table_order(payload), result)

        auth, create = [call.args[0] for call in requests.call_args_list]
        self.assertEqual(auth.selector, "/api/v2/access_token")
        self.assertEqual(create.selector, TABLE_ORDER_CREATE)
        self.assertEqual(create.get_method(), "POST")
        self.assertEqual(create.get_header("Authorization"), "Bearer example-token")
        self.assertEqual(create.get_header("Content-type"), "application/json")
        sent = json.loads(create.data)
        self.assertEqual(sent.pop("createOrderSettings"), {
            "transportToFrontTimeout": 10, "checkStopList": True, "servicePrint": True,
        })
        self.assertEqual(sent, {key: value for key, value in payload.items()
                                if key != "createOrderSettings"})
        self.assertEqual(payload["createOrderSettings"], {
            "transportToFrontTimeout": 10, "checkStopList": True,
        })
        self.assertIn(b'"checkStopList": true', create.data)
        self.assertIn(b'"servicePrint": true', create.data)

    @patch("menu.iiko.build_opener")
    def test_create_table_order_rejects_invalid_flags_before_network_access(self, opener):
        client = IikoClient(lambda *_: None)
        for flag in ("checkStopList", "servicePrint"):
            for value in (False, "true", 1, None):
                with self.subTest(flag=flag, value=value):
                    with self.assertRaisesRegex(ValueError, flag):
                        client.create_table_order({"createOrderSettings": {flag: value}})
        opener.return_value.open.assert_not_called()


class IikoDiagnosticsTests(SimpleTestCase):
    @patch.dict("os.environ", ENV)
    @patch("menu.iiko.build_opener")
    def test_diagnostics_use_documented_requests_without_printing_credentials(self, opener):
        requests = opener.return_value.open
        requests.side_effect = [
            Response(json.dumps(obj).encode())
            for obj in (
                {"token": "example.jwt.token"},
                {"organizations": [{"id": ORG, "name": "Cafe"}]},
                {
                    "terminalGroups": [{"organizationId": ORG, "items": [{"id": TERMINAL, "name": "Main"}]}],
                    "terminalGroupsInSleep": [],
                },
                {"isAliveStatus": [{"terminalGroupId": TERMINAL, "isAlive": False}]},
                {"externalMenus": [{"id": "123", "name": "Cafe menu"}]},
                {"terminalGroupStopLists": [{
                    "organizationId": ORG,
                    "items": [{"terminalGroupId": TERMINAL, "items": [{"productId": "stopped", "balance": 0}]}],
                }]},
                {"restaurantSections": [{
                    "id": "hall", "name": "Main", "terminalGroupId": TERMINAL, "tables": [
                        {"id": "table-1", "name": "Table 1", "number": 1},
                        {"id": "table-2", "name": "Deleted table", "number": 2, "isDeleted": True},
                    ],
                }]},
            )
        ]
        out = io.StringIO()
        call_command("iiko_diagnose", "--organization-name", "Cafe",
                     "--menus", "--stop-lists", "--tables", stdout=out)
        sent = [call.args[0] for call in requests.call_args_list]
        self.assertEqual([request.selector for request in sent], [
            "/api/v2/access_token", "/api/1/organizations", "/api/1/terminal_groups",
            "/api/1/terminal_groups/is_alive", "/api/2/menu", "/api/1/stop_lists",
            "/api/1/reserve/available_restaurant_sections",
        ])
        self.assertTrue(all(request.method == "POST" for request in sent))
        self.assertEqual(json.loads(sent[0].data), {
            "appId": "example-app", "clientSecret": "example-secret", "apiKey": "example-key",
        })
        self.assertIsNone(sent[0].get_header("Authorization"))
        self.assertTrue(all(request.get_header("Authorization") == "Bearer example.jwt.token" for request in sent[1:]))
        self.assertEqual(sent[1].full_url, "https://api-ru.iiko.services/api/1/organizations")
        self.assertEqual(sent[1].get_header("Content-type"), "application/json")
        self.assertEqual(sent[1].data, b"{}")
        self.assertEqual(json.loads(sent[2].data), {"organizationIds": [ORG], "includeDisabled": False})
        self.assertEqual(json.loads(sent[3].data), {"organizationIds": [ORG], "terminalGroupIds": [TERMINAL]})
        self.assertIsNone(sent[4].data)
        self.assertEqual(json.loads(sent[5].data), {"organizationIds": [ORG], "terminalGroupsIds": [TERMINAL]})
        self.assertEqual(json.loads(sent[6].data), {"terminalGroupIds": [TERMINAL]})
        result = out.getvalue()
        for request in sent:
            self.assertIn(f"POST {request.selector} — HTTP 200", result)
        self.assertIn('"isAlive": false', result)
        self.assertIn('"productId": "stopped"', result)
        self.assertIn('"Table 1"', result)
        self.assertNotIn("Deleted table", result)
        self.assertNotIn("example", result)

    @patch.dict("os.environ", ENV)
    @patch("menu.iiko.build_opener")
    def test_unauthorized_response_only_exposes_safe_fields(self, opener):
        error_body = json.dumps({
            "correlationId": ORG,
            "error": "UNAUTHORIZED",
            "errorDescription": f'Token is invalid: Bearer example.jwt.token {ENV["IIKO_CLIENT_SECRET"]}',
        }).encode()
        opener.return_value.open.side_effect = [
            Response(b'{"token":"example.jwt.token"}'),
            HTTPError(ENV["IIKO_BASE_URL"], 401, "Unauthorized", {}, io.BytesIO(error_body)),
        ]
        with self.assertRaisesMessage(IikoError, "/api/1/organizations HTTP 401") as error:
            IikoClient(lambda path, status: None).organizations()
        message = str(error.exception)
        self.assertIn('error=UNAUTHORIZED, errorDescription="Token is invalid:', message)
        self.assertIn(f"correlationId={ORG}", message)
        self.assertNotIn(ENV["IIKO_CLIENT_SECRET"], message)
        self.assertNotIn("example.jwt.token", message)

    @patch.dict("os.environ", ENV)
    @patch("menu.iiko.build_opener")
    def test_token_response_with_bearer_prefix_is_rejected(self, opener):
        opener.return_value.open.return_value = Response(b'{"token":"Bearer example.jwt.token"}')
        with self.assertRaisesMessage(IikoError, "yaroqli token yo‘q"):
            IikoClient(lambda path, status: None).organizations()
        self.assertEqual(opener.return_value.open.call_count, 1)

    @patch.dict("os.environ", ENV)
    def test_redirect_does_not_forward_authorization(self):
        class Transport(HTTPSHandler):
            def https_open(self, request):
                seen.append(request)
                headers = Message()
                headers["Location"] = "https://example.org/redirected"
                response = addinfourl(io.BytesIO(), headers, request.full_url, status)
                response.msg = "Redirect"
                return response

        for status in (302, 307, 308):
            with self.subTest(status=status):
                seen = []
                client = IikoClient(lambda path, status: None)
                client.token = "example.jwt.token"
                client.opener = build_opener(ProxyHandler({}), IikoNoRedirect(), Transport())
                with self.assertRaisesMessage(IikoError, f"HTTP {status} — redirect bloklandi"):
                    client.organizations()
                self.assertEqual(len(seen), 1)
                self.assertEqual(seen[0].get_header("Authorization"), "Bearer example.jwt.token")

    @patch("menu.iiko.build_opener")
    def test_rejects_incomplete_scope_before_contacting_iiko(self, opener):
        with self.assertRaisesMessage(CommandError, "--terminal-group uchun --organization ham kerak."):
            call_command("iiko_diagnose", "--terminal-group", TERMINAL)
        opener.assert_not_called()
