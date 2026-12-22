from concurrent.futures import ThreadPoolExecutor
from io import StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connections
from django.test import TestCase, override_settings
from django.utils import timezone

from .iiko_catalog import CatalogError, active_catalog, catalog_sync_lock
from .iiko_external_menu import active_external_menu
from .models import Category, IikoProductMapping
from .test_iiko_external_menu import MENU_ID, external_client, item
from .test_iiko_mapping import ITEM, ORG, local_product, remote_product

COMMAND = "menu.management.commands.sync_iiko_snapshots"


@override_settings(IIKO_EXTERNAL_MENU_ID=MENU_ID, IIKO_EXTERNAL_MENU_ORGANIZATION_ID=str(ORG),
                   IIKO_EXTERNAL_MENU_PRICE_CATEGORY_ID=None)
class BackgroundSyncTests(TestCase):
    def test_atomic_snapshot_pair_and_preservation(self):
        remote = external_client(item())
        with patch(f"{COMMAND}.IikoClient", return_value=remote):
            call_command("sync_iiko_snapshots", stdout=StringIO())
            original = active_catalog()
            external = active_external_menu()
            call_command("sync_iiko_snapshots", stdout=StringIO())
            self.assertEqual(active_catalog().pk, original.pk)
            self.assertEqual(active_external_menu().pk, external.pk)
            with patch(f"{COMMAND}.activate_external_menu", side_effect=CatalogError("mock failure")):
                with self.assertRaises(CommandError):
                    call_command("sync_iiko_snapshots")
            self.assertEqual(active_catalog().pk, original.pk)
            self.assertEqual(active_external_menu().pk, external.pk)
            remote.external_menu.return_value = {}
            with self.assertRaises(CommandError):
                call_command("sync_iiko_snapshots")
            self.assertEqual(active_catalog().pk, original.pk)
            self.assertEqual(active_external_menu().pk, external.pk)
            remote.create_table_order.assert_not_called()

    def test_automatic_sync_flags_changes_without_revoking_approval_or_changing_price(self):
        remote = external_client(item())
        user = get_user_model().objects.create_user("catalog-reviewer")
        product = local_product(Category.objects.create(name_uz="Choy"), "Mango")
        approved_at = timezone.now()
        with patch(f"{COMMAND}.IikoClient", return_value=remote):
            call_command("sync_iiko_snapshots", stdout=StringIO())
            mapping = IikoProductMapping.objects.create(
                product=product, organization_id=ORG, product_uuid=ITEM, is_approved=True,
                approved_by=user, approved_at=approved_at, approved_external_digest="fixture",
            )
            remote.catalog_products.side_effect = None
            remote.catalog_products.return_value = {
                "items": [remote_product(defaultSalePrice=41000)], "totalCount": 1, "offset": 0, "limit": 1000,
            }
            call_command("sync_iiko_snapshots", stdout=StringIO())
        mapping.refresh_from_db()
        self.assertTrue(mapping.is_approved)
        self.assertEqual(mapping.approved_by, user)
        self.assertEqual(mapping.approved_at, approved_at)
        self.assertEqual(mapping.approved_external_digest, "fixture")
        self.assertEqual(mapping.catalog_review_reason, "price_changed")
        self.assertEqual(mapping.product.price, product.price)

    def test_scheduled_external_refresh_reuses_verified_nomenclature(self):
        remote = external_client(item())
        with patch(f"{COMMAND}.IikoClient", return_value=remote):
            call_command("sync_iiko_snapshots", scheduled=True, stdout=StringIO())
            catalog = active_catalog()
            old = active_external_menu()
            remote.catalog_products.reset_mock()
            call_command("sync_iiko_snapshots", scheduled=True, stdout=StringIO())
            remote.catalog_products.assert_not_called()
        self.assertEqual(active_catalog().synchronized_at, catalog.synchronized_at)
        self.assertEqual(active_external_menu().pk, old.pk)
        self.assertGreater(active_external_menu().synchronized_at, old.synchronized_at)

    def test_second_sync_skips_while_another_session_holds_lock(self):
        def run():
            output = StringIO()
            try:
                call_command("sync_iiko_snapshots", stdout=output)
                return output.getvalue()
            finally:
                connections.close_all()

        with catalog_sync_lock() as acquired, patch(f"{COMMAND}.IikoClient") as remote:
            self.assertTrue(acquired)
            with ThreadPoolExecutor(max_workers=1) as pool:
                self.assertIn("skipped_busy", pool.submit(run).result(timeout=5))
            remote.assert_not_called()

    def test_retry_after_defers_next_timer_without_api_call(self):
        from datetime import timedelta

        from .iiko import IikoRateLimited
        from .models import IikoCatalogSyncState

        remote = external_client(item())
        remote.external_menu.side_effect = IikoRateLimited("/api/menu/v3/by_id", 600)
        with patch(f"{COMMAND}.IikoClient", return_value=remote) as constructor:
            before = timezone.now()
            with self.assertRaises(CommandError):
                call_command("sync_iiko_snapshots")
            state = IikoCatalogSyncState.objects.get()
            self.assertEqual(state.result, "rate_limited")
            self.assertGreaterEqual(state.retry_at, before + timedelta(seconds=600))
            output = StringIO()
            call_command("sync_iiko_snapshots", stdout=output)
            self.assertIn("deferred", output.getvalue())
            constructor.assert_called_once()
            self.assertIsNone(active_catalog())
