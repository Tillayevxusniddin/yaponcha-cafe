"""Offline tests for the one-order preflight and submission guards."""
import importlib
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from uuid import UUID

import iiko_operator_helpers
import iiko_test_order as script
from menu.iiko import IikoClient, IikoError


def setUpModule():
    network_guard = patch("urllib.request.OpenerDirector.open",
                          side_effect=AssertionError("Unmocked HTTP is forbidden in offline tests"))
    network_guard.start()
    unittest.addModuleCleanup(network_guard.stop)


def synthetic_id(number):
    return str(UUID(int=number))


def synthetic_payload(price):
    return {
        "organizationId": synthetic_id(1),
        "terminalGroupId": synthetic_id(2),
        "order": {
            "id": synthetic_id(3),
            "tableIds": [synthetic_id(4)],
            "orderTypeId": synthetic_id(5),
            "items": [{"type": "Product", "productId": synthetic_id(6), "amount": 1, "price": price}],
        },
        "createOrderSettings": {"checkStopList": True, "servicePrint": True},
    }


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        fixture_dir = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.multiple(script, DIAGNOSTICS=fixture_dir,
                                         PRODUCT_NAME="Synthetic Test Drink", ARTICLE="T-001", PRICE=12345))
        fixture = synthetic_payload(script.PRICE)
        script.save(fixture_dir / "test_order_payload.json", fixture)
        script.save(fixture_dir / "test_order_validated.json", fixture)
        script.save(fixture_dir / "products.json",
                    {"products": [{"productId": fixture["order"]["items"][0]["productId"]}]})
        self.payload = script.expected_payload()
        self.order = self.payload["order"]
        self.org = self.payload["organizationId"]
        self.terminal = self.payload["terminalGroupId"]
        self.item = self.order["items"][0]
        self.correlation = synthetic_id(7)
        self.menu = {"id": "synthetic-menu", "name": "Synthetic Menu"}
        self.menu_item = {"name": script.PRODUCT_NAME, "productId": self.item["productId"],
                          "sizePrices": [{"sizeId": None, "price": script.PRICE}]}
        self.responses = {
            "/api/1/organizations": {"organizations": [{"id": self.org, "name": "Yaponcha"}]},
            "/api/1/terminal_groups": {"terminalGroups": [{"organizationId": self.org, "items": [
                {"id": self.terminal, "name": "Yaponcha"},
            ]}]},
            "/api/1/terminal_groups/is_alive": {"isAliveStatus": [{"organizationId": self.org,
                "terminalGroupId": self.terminal, "isAlive": True}]},
            "/api/1/reserve/available_restaurant_sections": {"restaurantSections": [
                {"terminalGroupId": self.terminal, "tables": [
                    {"id": self.order["tableIds"][0], "number": 1, "isDeleted": False},
                ]},
            ]},
            "/api/1/deliveries/order_types": {"orderTypes": [{"organizationId": self.org, "items": [
                {"id": self.order["orderTypeId"], "orderServiceType": "Common", "isDeleted": False},
            ]}]},
            script.PRODUCTS: {"items": [{"productId": self.item["productId"], "name": script.PRODUCT_NAME,
                                        "code": script.ARTICLE, "type": "DISH", "canBuyFromCashdesk": True,
                                        "defaultSalePrice": script.PRICE}]},
            script.STOP_LIST: {"correlationId": self.correlation, "terminalGroupStopLists": []},
            script.PERMISSION_PROBE: {"correlationId": self.correlation},
            script.MENU_LIST: {"externalMenus": [self.menu], "priceCategories": []},
            script.MENU_DETAIL: {**self.menu, "itemsGroups": [{"items": [self.menu_item]}]},
            script.LOOKUP: {"correlationId": self.correlation, "orders": []},
        }
        self.errors = {}
        self.calls = []
        self.report = {"requests": [], "checks": {}, "blockers": []}
        self.client = Mock()
        self.client._post.side_effect = self.post
        self.client.create_table_order.side_effect = lambda payload: self.post(script.CREATE, payload)
        with patch.object(script, "connect", return_value=self.client):
            self.audit = script.Audit(self.report, lambda: None)

    def post(self, path, body):
        self.calls.append((path, body))
        status = self.errors.get(path, 200)
        self.audit.transport_records.append({"endpoint": path, "http_status": status})
        if status != 200:
            raise IikoError("mock HTTP error")
        response = self.responses[path]
        return response.pop(0) if isinstance(response, list) else response

    def test_stop_list_probe_failure_blocks_execute(self):
        self.errors[script.PERMISSION_PROBE] = 403

        def bind_report(report, flush):
            self.audit.report = self.report = report
            self.audit.flush = flush
            return self.audit

        with tempfile.TemporaryDirectory() as home:
            with (patch.object(script.sys, "argv", ["iiko_test_order", "--execute"]),
                  patch.object(script.sys.stdin, "isatty", return_value=True),
                  patch.object(script.Path, "home", return_value=Path(home)),
                  patch.object(script, "Audit", side_effect=bind_report),
                  patch.object(script, "save"), patch("builtins.print"),
                  patch("builtins.input") as prompt):
                self.assertEqual(script.main(), 2)
        self.assertFalse(self.report["checks"]["permissions"]["read_only_probe_accepted"])
        self.assertTrue(any("probe" in message for message in self.report["blockers"]))
        prompt.assert_not_called()
        self.assertNotIn(script.CREATE, [path for path, _ in self.calls])

    def test_invalid_stop_list_response_schema(self):
        invalid = [
            {}, {"terminalGroupStopLists": []}, {"correlationId": self.correlation},
            {"correlationId": self.correlation, "terminalGroupStopLists": [
                {"organizationId": self.org, "items": [{"terminalGroupId": self.terminal}]},
            ]},
            {"correlationId": self.correlation, "terminalGroupStopLists": [
                {"organizationId": self.org, "items": [{"terminalGroupId": self.terminal,
                 "items": [{"productId": self.item["productId"], "balance": True}]}]},
            ]},
        ]
        for data in invalid:
            with self.subTest(data=data), self.assertRaises(ValueError):
                script.stop_list_result(data, self.org, self.terminal, self.item["productId"])
        self.responses[script.STOP_LIST] = invalid[1]
        script.preflight(self.audit, self.payload)
        self.assertIsNone(self.report["checks"]["stop_list"])
        self.assertTrue(any(message.startswith("stop_list ") for message in self.report["blockers"]))

    def test_invalid_probe_response_schema_does_not_mean_available(self):
        for data in ({}, {"correlationId": self.correlation, "rejectedItems": False},
                     {"correlationId": self.correlation, "rejectedItems": [{"balance": 0}]}):
            with self.subTest(data=data), self.assertRaises(ValueError):
                script.probe_result(data)
        self.responses[script.PERMISSION_PROBE] = {}
        script.preflight(self.audit, self.payload)
        self.assertFalse(self.report["checks"]["permissions"]["read_only_probe_accepted"])
        self.assertTrue(any("probe" in message for message in self.report["blockers"]))

    def test_external_menu_missing_product(self):
        self.menu_item["productId"] = synthetic_id(8)
        self.assertEqual(script.preflight(self.audit, self.payload), {})
        self.assertIn((script.MENU_DETAIL, {"externalMenuId": self.menu["id"], "organizationId": self.org}),
                      self.calls)
        self.assertTrue(any("productId" in message for message in self.report["blockers"]))

    def test_external_menu_price_mismatch(self):
        self.menu_item["sizePrices"][0]["price"] = script.PRICE - 1
        self.assertEqual(script.preflight(self.audit, self.payload), {})
        self.assertTrue(any("amaldagi narx" in message for message in self.report["blockers"]))

    def test_external_menu_wrong_variant(self):
        self.menu_item["sizePrices"][0]["sizeId"] = self.correlation
        self.assertEqual(script.preflight(self.audit, self.payload), {})
        self.assertTrue(any("varianti" in message for message in self.report["blockers"]))

    def test_multiple_menus_require_selection(self):
        self.responses[script.MENU_LIST]["externalMenus"].append({"id": "other", "name": "Other"})
        self.assertEqual(script.preflight(self.audit, self.payload), {})
        self.assertNotIn(script.MENU_DETAIL, [path for path, _ in self.calls])

    def test_selected_menu_and_price_category_are_used(self):
        self.responses[script.MENU_LIST]["externalMenus"].append({"id": "other", "name": "Other"})
        self.responses[script.MENU_LIST]["priceCategories"] = [{"id": self.correlation, "name": "Synthetic Price"}]
        self.assertEqual(script.preflight(self.audit, self.payload, self.menu["id"], self.correlation),
                         {"menuId": self.menu["id"], "priceCategoryId": self.correlation})
        self.assertEqual(self.report["blockers"], [])
        self.assertIn((script.MENU_DETAIL, {"externalMenuId": self.menu["id"], "organizationId": self.org,
                                            "priceCategoryId": self.correlation}), self.calls)

    def test_create_timeout_is_not_retried(self):
        self.errors[script.CREATE] = 408
        with tempfile.TemporaryDirectory() as folder:
            result = script.create_once(self.audit, self.payload, Path(folder) / "order.json")
        self.assertEqual(result["state"], "Unknown")
        self.assertEqual([path for path, _ in self.calls], [script.LOOKUP, script.CREATE, script.LOOKUP])
        self.client.create_table_order.assert_called_once_with(self.payload)
        self.assertEqual(self.calls[1][1]["createOrderSettings"], {
            "checkStopList": True, "servicePrint": True,
        })

    def test_validation_accepts_legacy_payload_and_rejects_string_print_flag(self):
        legacy = deepcopy(self.payload)
        del legacy["createOrderSettings"]["servicePrint"]
        with patch.object(script, "load", return_value=legacy):
            self.assertEqual(script.expected_payload(), self.payload)
        legacy["createOrderSettings"]["servicePrint"] = "true"
        with patch.object(script, "load", return_value=legacy):
            with self.assertRaisesRegex(ValueError, "servicePrint"):
                script.expected_payload()

    def test_duplicate_submission_is_not_sent(self):
        self.errors[script.CREATE] = 408
        with tempfile.TemporaryDirectory() as folder:
            journal = Path(folder) / "order.json"
            script.create_once(self.audit, self.payload, journal)
            with self.assertRaises(FileExistsError):
                script.create_once(self.audit, self.payload, journal)
        self.assertEqual(sum(path == script.CREATE for path, _ in self.calls), 1)

    def test_command_success_but_order_lookup_unavailable(self):
        self.responses[script.STATUS] = {"state": "Success"}
        self.errors[script.LOOKUP] = 503
        with patch.object(script.time, "sleep"):
            result = script.follow(self.audit, self.payload, "InProgress", self.correlation)
        self.assertEqual(result["state"], "Unknown")
        self.assertEqual(result["command_status"], {"http_status": 200, "state": "Success"})
        self.assertEqual(result["order_lookup"], {"attempted": True, "http_status": 503, "result": None})

    def test_command_success_with_matching_lookup(self):
        self.responses[script.STATUS] = {"state": "Success"}
        order = {"tableIds": self.order["tableIds"], "terminalGroupId": self.terminal,
                 "orderType": {"id": self.order["orderTypeId"]}, "items": [
                     {"type": "Product", "product": {"id": self.item["productId"]},
                      "price": script.PRICE, "amount": 1},
                 ]}
        self.responses[script.LOOKUP]["orders"] = [
            {"id": self.order["id"], "organizationId": self.org, "creationStatus": "Success", "order": order},
        ]
        with patch.object(script.time, "sleep"):
            result = script.follow(self.audit, self.payload, "InProgress", self.correlation)
            self.assertEqual(result["state"], "Success")
            self.assertTrue(result["order_lookup"]["result"]["details_verified"])
            mismatch = deepcopy(order)
            mismatch["items"][0]["price"] = script.PRICE - 1
            self.responses[script.LOOKUP]["orders"][0]["order"] = mismatch
            self.assertEqual(script.follow(self.audit, self.payload, "InProgress", self.correlation)["state"],
                             "Unknown")

    def test_terminal_offline(self):
        self.responses["/api/1/terminal_groups/is_alive"]["isAliveStatus"][0]["isAlive"] = False
        script.preflight(self.audit, self.payload)
        self.assertIn("Terminal isAlive true qaytarmadi.", self.report["blockers"])
        self.assertNotIn(script.CREATE, [path for path, _ in self.calls])


class TransportTests(unittest.TestCase):
    def test_helper_import_has_no_environment_or_network_side_effects(self):
        with (patch("dotenv.load_dotenv") as load_env,
              patch("menu.iiko.IikoClient") as client):
            importlib.reload(iiko_operator_helpers)
        load_env.assert_not_called()
        client.assert_not_called()

    def test_create_timeout_or_http_error_calls_opener_once(self):
        for failure in (TimeoutError(), HTTPError("https://api-ru.iiko.services/", 401, "", {}, None),
                        HTTPError("https://api-ru.iiko.services/", 307, "", {}, None)):
            with self.subTest(error=type(failure).__name__, status=getattr(failure, "code", None)):
                with patch.dict("os.environ", {"IIKO_BASE_URL": "https://api-ru.iiko.services",
                                               "IIKO_APP_ID": "mock", "IIKO_CLIENT_SECRET": "mock",
                                               "IIKO_API_KEY": "mock"}, clear=True):
                    client = IikoClient(lambda *_: None)
                client.token = "mock"
                client.opener = Mock()
                client.opener.open.side_effect = failure
                with self.assertRaises(IikoError):
                    client.create_table_order(synthetic_payload(12345))
                client.opener.open.assert_called_once()
                self.assertEqual(client.opener.open.call_args.args[0].selector, script.CREATE)


if __name__ == "__main__":
    unittest.main()
