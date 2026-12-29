import time
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.utils import timezone

from .iiko import IikoError
from .iiko_catalog import synchronize_catalog
from .iiko_external_menu import ExternalMenuIndex, synchronize_external_menu
from .models import Category, IikoExternalMenuSnapshot, IikoProductMapping, IikoTableReservation, Product
from .test_cart import TERMINAL
from .test_iiko_external_menu import MENU_ID, external_client, item
from .test_iiko_mapping import ITEM, ORG, local_product, remote_client, remote_product


@override_settings(SHOPPING_CART_ENABLED=True, CHECKOUT_ENABLED=True, SHOPPING_CART_TERMINAL_GROUP_ID=str(TERMINAL),
                   IIKO_EXTERNAL_MENU_ID=MENU_ID, IIKO_EXTERNAL_MENU_ORGANIZATION_ID=str(ORG),
                   IIKO_EXTERNAL_MENU_PRICE_CATEGORY_ID=None)
class CheckoutTests(TestCase):
    url = "/api/checkout/validate/"

    @classmethod
    def setUpTestData(cls):
        cls.catalog = synchronize_catalog(remote_client(remote_product()))
        cls.menu, _ = synchronize_external_menu(external_client(item(price=50000)))
        category = Category.objects.create(name_uz="Ichimlik", name_ru="Напитки", name_en="Drinks", name_ja="飲み物")
        cls.product = local_product(category, "Matcha", status=Product.Status.PUBLIC)
        cls.admin = get_user_model().objects.create_superuser("checkout-test-approver")
        cls.mapping = IikoProductMapping.objects.create(
            product=cls.product, organization_id=ORG, product_uuid=ITEM,
            is_approved=True, approved_by=cls.admin, approved_at=timezone.now(),
            approved_external_digest=ExternalMenuIndex(cls.menu).selection(ITEM).digest,
        )

    def submit(self, *, line=None, **values):
        payload = {"items": [{"product_id": self.product.id, "variant_key": "default", "quantity": 2}
                             if line is None else line], **values}
        return self.client.post(self.url, payload, content_type="application/json")

    @override_settings(CHECKOUT_ENABLED=False)
    @patch("menu.checkout.IikoClient")
    def test_flag_and_safe_defaults(self, client):
        self.assertEqual(self.submit().status_code, 404)
        self.assertNotIn("checkout_enabled", self.client.get("/api/cart/catalog/").json())
        client.assert_not_called()

    @override_settings(ORDER_SUBMISSION_ENABLED=True)
    @patch("menu.checkout.fetch_stops", return_value=set())
    @patch("menu.checkout.IikoClient")
    def test_first_valid_quote_prepares_geo_session_without_a_reservation(self, client, _stops):
        result = self.submit().json()
        self.assertEqual(result["status"], "review")
        self.assertTrue(self.client.session["order_session"])
        self.assertFalse(IikoTableReservation.objects.exists())
        client.return_value.create_table_order.assert_not_called()

    @patch("menu.checkout.fetch_stops", return_value=set())
    @patch("menu.checkout.IikoClient")
    def test_server_totals_quote_and_revalidation_no_reservation(self, client, stops):
        before = self.client.get("/api/menu/").content
        response = self.submit(customer_name="Test", comment="Test only")
        self.assertEqual(response.status_code, 200)
        quote = response.json()
        self.assertEqual((quote["status"], quote["total"], quote["items"][0]["unit_price"]), ("review", "100000", "50000"))
        self.assertNotIn(str(ITEM), response.content.decode())
        self.assertEqual(self.submit(quote_token=quote["quote_token"]).json()["status"], "validated")
        self.assertEqual(stops.call_count, 2)
        self.assertFalse(IikoTableReservation.objects.exists())
        self.assertEqual(before, self.client.get("/api/menu/").content)
        client.return_value.create_table_order.assert_not_called()

    @patch("menu.checkout.fetch_stops", return_value=set())
    @patch("menu.checkout.IikoClient")
    def test_changed_price_waits_for_confirmation_and_expired_or_tampered_quote_never_validates(self, client, stops):
        token = self.submit().json()["quote_token"]
        original = self.client.get("/api/menu/").json()[0]["products"][0]
        synchronize_catalog(remote_client(remote_product(defaultSalePrice=55000)))
        external = external_client(item(price=55000))
        external.catalog_products.side_effect = remote_client(remote_product(defaultSalePrice=55000)).catalog_products.side_effect
        synchronize_external_menu(external)
        self.mapping.refresh_from_db()
        self.assertTrue(self.mapping.is_approved)
        self.assertEqual(self.mapping.approved_external_digest, ExternalMenuIndex(self.menu).selection(ITEM).digest)
        public = self.client.get("/api/menu/").json()[0]["products"][0]
        self.assertEqual(public, {**original, "price": 55000})
        self.product.refresh_from_db()
        self.assertEqual(self.product.price, 50000)
        with patch("menu.cart.terminal_stops", return_value=set()):
            cart = self.client.get("/api/cart/catalog/").json()
        self.assertEqual(cart["items"][0]["unit_price"], 55000)
        result = self.submit(quote_token=token).json()
        self.assertEqual((result["status"], result["total"]), ("review_again", "110000"))
        self.assertEqual(result["items"][0]["unit_price"], "55000")
        self.assertEqual(self.submit(quote_token=result["quote_token"]+"bad").json()["status"], "review_again")
        self.assertEqual(self.submit(quote_token=result["quote_token"]).json()["status"], "validated")
        with patch("django.core.signing.time.time", return_value=time.time() + 301):
            self.assertEqual(self.submit(quote_token=result["quote_token"]).json()["status"], "review_again")

    @patch("menu.checkout.IikoClient")
    def test_invalid_input_and_client_price_or_table_rejected(self, client):
        item = {"product_id": self.product.id, "variant_key": "default", "quantity": 1}
        for bad in [0, -1, 100, True, "1", 1.5]:
            with self.subTest(bad=bad):
                self.assertEqual(self.submit(line={**item, "quantity": bad}).status_code, 400)
        for field in ["price", "table_uuid", "iiko_product_uuid"]:
            with self.subTest(field=field):
                self.assertEqual(self.submit(**{field: "forged"}).status_code, 400)
                self.assertEqual(self.submit(line={**item, field: "forged"}).status_code, 400)
        client.assert_not_called()

    @patch("menu.checkout.IikoClient")
    def test_unapproved_mapping_catalog_age_modifiers_and_price_mismatch(self, client):
        self.menu.items.update(menu_price=51000)
        self.assertEqual(self.submit().json()["status"], "item_unavailable")
        self.assertIsNone(self.client.get("/api/menu/").json()[0]["products"][0]["price"])
        self.assertEqual(self.client.get("/api/cart/catalog/").json()["items"], [])
        self.menu.items.update(menu_price=50000, has_modifier_schema=True)
        self.assertEqual(self.submit().json()["status"], "item_unavailable")
        self.menu.items.update(has_modifier_schema=False)
        IikoProductMapping.objects.update(is_approved=False, approved_at=None, approved_by=None)
        self.assertEqual(self.submit().json()["status"], "item_unavailable")
        IikoExternalMenuSnapshot.objects.update(synchronized_at=timezone.now()-timedelta(minutes=16))
        self.assertEqual(self.submit().json()["status"], "catalog_unavailable")
        client.assert_not_called()

    @patch("menu.checkout.IikoClient")
    def test_fresh_stop_list_and_terminal_status(self, factory):
        client = factory.return_value
        health = {"organizationId": str(ORG), "terminalGroupId": str(TERMINAL), "isAlive": False}
        client.terminal_health.return_value = {"isAliveStatus": [health]}
        self.assertEqual(self.submit().json()["status"], "terminal_unavailable")
        client.stop_lists.assert_not_called()
        health["isAlive"] = True
        client.stop_lists.return_value = {"terminalGroupStopLists": [{"organizationId": str(ORG), "items": [
            {"terminalGroupId": str(TERMINAL), "items": [{"productId": str(ITEM), "balance": 0}]},
        ]}]}
        self.assertEqual(self.submit().json()["status"], "item_unavailable")
        client.stop_lists.side_effect = IikoError("timeout")
        self.assertEqual(self.submit().json()["status"], "terminal_unavailable")
        self.assertFalse(IikoTableReservation.objects.exists())
