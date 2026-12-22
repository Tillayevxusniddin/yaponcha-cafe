from datetime import timedelta
from unittest.mock import patch
from uuid import UUID

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone

from .iiko import IikoError
from .iiko_catalog import synchronize_catalog
from .iiko_external_menu import ExternalMenuIndex, synchronize_external_menu
from .models import Category, IikoProductMapping, Product
from .test_iiko_external_menu import MENU_ID, external_client, item
from .test_iiko_mapping import ITEM, ORG, OTHER_ITEM, local_product, remote_client, remote_product

TERMINAL = UUID(int=900)


@override_settings(SHOPPING_CART_ENABLED=True, SHOPPING_CART_TERMINAL_GROUP_ID=str(TERMINAL),
                   IIKO_EXTERNAL_MENU_ID=MENU_ID, IIKO_EXTERNAL_MENU_ORGANIZATION_ID=str(ORG),
                   IIKO_EXTERNAL_MENU_PRICE_CATEGORY_ID=None)
class CartCatalogTests(TestCase):
    url = "/api/cart/catalog/"

    @classmethod
    def setUpTestData(cls):
        catalog = remote_client(remote_product(), remote_product(OTHER_ITEM, code="27", defaultSalePrice=50000))
        cls.catalog = synchronize_catalog(catalog)
        cls.external, _ = synchronize_external_menu(external_client(
            item(price=50000), item(OTHER_ITEM, number=1, price=50000),
        ))
        cls.external.items.filter(product_uuid=OTHER_ITEM).update(base_price=50000)
        category = Category.objects.create(name_uz="Ichimlik", name_ru="Напитки", name_en="Drinks", name_ja="飲み物")
        cls.product = local_product(category, "Matcha", status=Product.Status.PUBLIC)
        cls.draft_product = local_product(category, "Hidden", status=Product.Status.DRAFT)
        cls.admin = get_user_model().objects.create_superuser("cart-test-approver")

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    @patch("menu.cart.terminal_stops")
    def test_stale_snapshot_pair_hides_offers_without_polling_iiko(self, stops):
        self.mapping()
        now = timezone.now()
        for stale in (self.external, self.catalog):
            with self.subTest(snapshot=type(stale).__name__):
                stale.synchronized_at = now - timedelta(hours=3)
                stale.save(update_fields=["synchronized_at"])
                self.assertEqual(self.client.get(self.url).json()["items"], [])
                stale.synchronized_at = now
                stale.save(update_fields=["synchronized_at"])
        stops.assert_not_called()

    def mapping(self, *, variant="hot", product_id=ITEM, approved=True, local=None):
        selection = ExternalMenuIndex(self.external).selection(product_id)
        return IikoProductMapping.objects.create(
            product=local or self.product, organization_id=ORG, product_uuid=product_id,
            variant_key=variant, is_approved=approved, approved_by=self.admin if approved else None,
            approved_at=self.external.synchronized_at if approved else None,
            approved_external_digest=selection.digest if approved else "",
        )

    @override_settings(SHOPPING_CART_ENABLED=False)
    @patch("menu.cart.IikoClient")
    def test_default_disabled_preserves_menu_and_avoids_iiko(self, client):
        before = self.client.get("/api/menu/").content
        self.mapping()
        response = self.client.get(self.url)
        self.assertEqual(response.json(), {"enabled": False, "items": []})
        self.assertEqual(self.client.get("/api/menu/").content, before)
        self.assertEqual(self.client.post(self.url, {}).status_code, 405)
        client.assert_not_called()

    @patch("menu.cart.IikoClient")
    def test_no_eligible_rows_for_drafts_and_unpublished_products(self, client):
        self.mapping(approved=False)
        self.mapping(local=self.draft_product)
        self.assertEqual(self.client.get(self.url).json(), {"enabled": True, "items": []})
        client.assert_not_called()

    @patch("menu.cart.IikoClient")
    def test_stop_list_excludes_affected_variant_and_caches_live_reads(self, constructor):
        self.mapping()
        self.mapping(variant="iced", product_id=OTHER_ITEM)
        client = constructor.return_value
        client.terminal_health.return_value = {"isAliveStatus": [
            {"organizationId": str(ORG), "terminalGroupId": str(TERMINAL), "isAlive": True},
        ]}
        client.stop_lists.return_value = {"terminalGroupStopLists": [{"organizationId": str(ORG), "items": [
            {"terminalGroupId": str(TERMINAL), "items": [{"productId": str(OTHER_ITEM), "balance": 0}]},
        ]}]}
        expected = {"enabled": True, "items": [
            {"product_id": self.product.id, "variant_key": "hot", "unit_price": 50000},
        ]}
        response = self.client.get(self.url)
        self.assertEqual(response.json(), expected)
        self.assertIn("no-store", response["Cache-Control"])
        self.assertEqual(self.client.get(self.url).json(), expected)
        client.stop_lists.assert_called_once_with(str(ORG), str(TERMINAL), return_size=True)
        client.create_table_order.assert_not_called()

    @patch("menu.cart.terminal_stops", return_value=set())
    def test_two_variants_have_separate_keys(self, stops):
        self.mapping()
        self.mapping(variant="iced", product_id=OTHER_ITEM)
        items = self.client.get(self.url).json()["items"]
        self.assertEqual({row["variant_key"] for row in items}, {"hot", "iced"})

    @patch("menu.cart.IikoClient")
    def test_stale_digest_mismatched_price_or_modifiers_block_cart(self, client):
        self.mapping()
        row = self.external.items.filter(product_uuid=ITEM)
        row.update(menu_price=51000)
        self.assertEqual(self.client.get(self.url).json()["items"], [])
        row.update(menu_price=50000, has_modifier_schema=True)
        self.assertEqual(self.client.get(self.url).json()["items"], [])
        row.update(has_modifier_schema=False)
        IikoProductMapping.objects.update(approved_external_digest="")
        self.assertEqual(self.client.get(self.url).json()["items"], [])
        client.assert_not_called()

    @patch("menu.cart.terminal_stops")
    def test_removed_or_hidden_offer_blocks_ordering_and_keeps_website_product(self, stops):
        self.mapping()
        offer = self.external.items.filter(product_uuid=ITEM)
        offer.update(is_hidden=True)
        self.assertEqual(self.client.get(self.url).json()["items"], [])
        offer.delete()
        self.assertEqual(self.client.get(self.url).json()["items"], [])
        self.product.refresh_from_db()
        self.assertEqual(self.product.status, Product.Status.PUBLIC)
        self.assertTrue(self.product.iiko_mappings.exists())
        stops.assert_not_called()

    @patch("menu.cart.IikoClient")
    def test_offline_invalid_stop_list_and_timeout_fail_closed(self, constructor):
        self.mapping()
        client = constructor.return_value
        state = {"organizationId": str(ORG), "terminalGroupId": str(TERMINAL), "isAlive": False}
        client.terminal_health.return_value = {"isAliveStatus": [state]}
        self.assertEqual(self.client.get(self.url).json()["items"], [])
        client.stop_lists.assert_not_called()
        cache.clear()
        state["isAlive"] = True
        client.stop_lists.return_value = {}
        self.assertEqual(self.client.get(self.url).json()["items"], [])
        cache.clear()
        client.stop_lists.side_effect = IikoError("timeout")
        self.assertEqual(self.client.get(self.url).json()["items"], [])
