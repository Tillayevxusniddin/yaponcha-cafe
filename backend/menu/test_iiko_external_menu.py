from importlib import import_module
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import UUID

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.apps import apps
from django.db import IntegrityError, connection
from django.test import TestCase, override_settings

from .iiko import IikoClient, IikoError
from .iiko_catalog import CatalogError, active_catalog, synchronize_catalog
from .iiko_external_menu import ExternalMenuIndex, active_external_menu, synchronize_external_menu
from .models import Category, IikoExternalMenuSnapshot, IikoProductMapping, Product
from .test_iiko_mapping import ITEM, ORG, OTHER_ITEM, URL, local_product, remote_client, remote_product

MENU_ID = "test-menu-ordered-by-config"
SIZE_ID = UUID(int=400)
MANGO_SIZE_ROW_ID = UUID(int=401)
CATEGORY_ID = UUID(int=402)
PRICE_CATEGORY = UUID(int=403)


def item(product_uuid=ITEM, *, number=0, price=42000, sku="00062", size=None, hidden=False):
    return {
        "productId": str(product_uuid), "name": "External " + str(number),
        "menuItemId": str(UUID(int=500 + number)), "isHidden": hidden,
        "sizePrices": [{
            "menuItemSizeId": str(MANGO_SIZE_ROW_ID if number == 0 else UUID(int=600 + number)), "sku": sku,
            "sizeId": str(size) if size else None, "sizeName": "Large" if size else "", "price": price,
        }],
    }


def external_client(*items):
    client = remote_client(remote_product(), remote_product(OTHER_ITEM, code="27", defaultSalePrice=45000))
    client.external_menus.return_value = {"externalMenus": [{"id": MENU_ID}], "priceCategories": []}
    products = {entry["productId"]: {"id": entry["productId"], "sku": "menu-default"} for entry in items}
    client.external_menu.return_value = {
        "id": MENU_ID, "name": "External test menu", "products": list(products.values()),
        "itemsGroups": [{"id": str(CATEGORY_ID), "name": "Drinks", "items": list(items)}],
    }
    return client


@override_settings(
    IIKO_EXTERNAL_MENU_ID=MENU_ID, IIKO_EXTERNAL_MENU_ORGANIZATION_ID=str(ORG),
    IIKO_EXTERNAL_MENU_PRICE_CATEGORY_ID=None,
)
class ExternalMenuTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = get_user_model().objects.create_superuser("external-admin")
        cls.staff = get_user_model().objects.create_user("external-staff", is_staff=True)
        category = Category.objects.create(name_uz="Ichimlik", name_ru="Напитки", name_en="Drinks", name_ja="飲み物")
        cls.product = local_product(category, "Mango Matcha Latte", status=Product.Status.PUBLIC)

    def mapping(self, product_uuid=ITEM, **fields):
        result = self.client.post(URL + "mappings/", {
            "product": self.product.pk, "product_uuid": str(product_uuid), **fields,
        }, content_type="application/json")
        self.assertEqual(result.status_code, 201, result.content)
        return result.json()

    def approve(self, mapping, external, nomenclature=None):
        return self.client.post(URL + f"mappings/{mapping['id']}/approve/", {
            "snapshot_id": nomenclature.pk if nomenclature else None,
            "external_snapshot_id": external.pk, "updated_at": mapping["updated_at"],
        }, content_type="application/json")

    @patch.dict("os.environ", {"IIKO_BASE_URL": "https://api-ru.iiko.services", "IIKO_APP_ID": "local-test",
                              "IIKO_CLIENT_SECRET": "local-test", "IIKO_API_KEY": "local-test"})
    def test_client_uses_ru_paths_and_nullable_price_scope(self):
        client = IikoClient(lambda *_: None)
        client._post = Mock(return_value={})
        client.external_menus()
        client._post.assert_called_once_with("/api/2/menu")
        client.external_menu(MENU_ID, ORG)
        client._post.assert_called_with("/api/menu/v3/by_id", {"externalMenuId": MENU_ID, "organizationId": str(ORG)})
        client.external_menu(MENU_ID, ORG, PRICE_CATEGORY)
        client._post.assert_called_with("/api/menu/v3/by_id", {
            "externalMenuId": MENU_ID, "organizationId": str(ORG), "priceCategoryId": str(PRICE_CATEGORY),
        })

    def test_snapshot_data_idempotency_and_nomenclature_preservation(self):
        nomenclature = synchronize_catalog(remote_client(remote_product()))
        original = self.client.get("/api/menu/").content
        remote = external_client(item())
        snapshot, created = synchronize_external_menu(remote)
        self.assertTrue(created)
        self.assertEqual(snapshot.menu_id, MENU_ID)
        self.assertEqual(snapshot.organization_id, ORG)
        remote.external_menu.assert_called_once_with(MENU_ID, ORG, None)
        saved = snapshot.items.get()
        self.assertEqual((saved.product_uuid, saved.article, saved.sku), (ITEM, "150", "00062"))
        self.assertEqual((saved.category_id, saved.category_name), (CATEGORY_ID, "Drinks"))
        self.assertEqual((saved.base_price, saved.menu_price), (50000, 42000))
        self.assertEqual(saved.menu_item_size_id, MANGO_SIZE_ROW_ID)
        self.assertIsNone(saved.size_uuid)
        again, created = synchronize_external_menu(remote)
        self.assertEqual(again.pk, snapshot.pk)
        self.assertFalse(created)
        self.assertGreaterEqual(again.synchronized_at, snapshot.synchronized_at)
        self.assertEqual(IikoExternalMenuSnapshot.objects.count(), 1)
        self.assertEqual(snapshot.items.count(), 1)
        self.assertEqual(active_catalog(ORG).pk, nomenclature.pk)
        self.assertEqual(self.client.get("/api/menu/").content, original)
        remote.create_table_order.assert_not_called()
        remote.stop_lists.assert_not_called()

    @override_settings(IIKO_EXTERNAL_MENU_PRICE_CATEGORY_ID=str(PRICE_CATEGORY))
    def test_explicit_price_category_is_validated_and_isolated(self):
        remote = external_client(item())
        with self.assertRaises(CatalogError):
            synchronize_external_menu(remote)
        remote.external_menu.assert_not_called()
        remote.external_menus.return_value["priceCategories"] = [{"id": str(PRICE_CATEGORY)}]
        scoped, _ = synchronize_external_menu(remote)
        remote.external_menu.assert_called_once_with(MENU_ID, ORG, PRICE_CATEGORY)
        self.assertEqual(scoped.price_category_id, PRICE_CATEGORY)
        with self.settings(IIKO_EXTERNAL_MENU_PRICE_CATEGORY_ID=None):
            self.assertIsNone(active_external_menu())
            normal, _ = synchronize_external_menu(remote)
        self.assertNotEqual(normal.pk, scoped.pk)
        self.assertTrue(IikoExternalMenuSnapshot.objects.get(pk=scoped.pk).is_active)

    def test_error_incomplete_response_and_write_failure_preserve_snapshot(self):
        original, _ = synchronize_external_menu(external_client(item()))
        failed = external_client(item())
        failed.external_menu.side_effect = IikoError("request failed")
        incomplete = external_client(item())
        incomplete.external_menu.return_value["itemsGroups"][0]["items"] = []
        for client in (failed, incomplete):
            with self.assertRaises(IikoError):
                synchronize_external_menu(client)
            self.assertEqual(active_external_menu().pk, original.pk)
        with patch("menu.iiko_external_menu.IikoExternalMenuItem.objects.bulk_create", side_effect=IntegrityError):
            with self.assertRaises(IntegrityError):
                synchronize_external_menu(external_client(item(price=45000)))
        self.assertEqual(IikoExternalMenuSnapshot.objects.count(), 1)
        self.assertEqual(active_external_menu().items.get().menu_price, 42000)

    def test_mapping_uuid_variants_external_price_change_and_missing_detection(self):
        nomenclature = synchronize_catalog(remote_client(remote_product(), remote_product(OTHER_ITEM, code="27")))
        self.client.force_login(self.admin)
        hot, iced = self.mapping(variant_key="hot"), self.mapping(OTHER_ITEM, variant_key="iced")
        old_mapping = IikoProductMapping.objects.values().get(pk=hot["id"])
        snapshot, _ = synchronize_external_menu(external_client(item(), item(OTHER_ITEM, number=1, price=50000)))
        self.assertEqual(IikoProductMapping.objects.values().get(pk=hot["id"]), old_mapping)
        approved = self.approve(hot, snapshot, nomenclature)
        self.assertEqual(approved.status_code, 200, approved.content)
        stored = IikoProductMapping.objects.values().get(pk=hot["id"])
        result = self.client.get(URL + "candidates/", {"q": "00062"}).json()["results"][0]
        self.assertEqual(result["product"]["price"], 50000)
        by_variant = {row["variant_key"]: row for row in result["mappings"]}
        self.assertEqual(by_variant["hot"]["product_uuid"], str(ITEM))
        self.assertEqual(by_variant["iced"]["product_uuid"], str(OTHER_ITEM))
        self.assertEqual(by_variant["hot"]["mapping_status"], "confirmed")
        self.assertEqual(by_variant["iced"]["mapping_status"], "pending")
        self.assertEqual(by_variant["hot"]["external"]["price_difference"], "-8000")
        self.assertEqual(self.client.get(URL + "price-mismatches/").json()[0]["product"]["id"], self.product.pk)
        with self.settings(IIKO_EXTERNAL_MENU_ID=""):
            current = self.client.get(URL + "candidates/").json()["results"][0]["mappings"]
            self.assertEqual(next(row for row in current if row["id"] == hot["id"])["mapping_status"], "needs_review")

        changed, _ = synchronize_external_menu(external_client(item(price=44000), item(OTHER_ITEM, number=1, price=50000)))
        self.assertNotEqual(changed.pk, snapshot.pk)
        self.assertEqual(self.approve(approved.json(), snapshot, nomenclature).status_code, 409)
        fresh = self.client.get(URL + "candidates/").json()["results"][0]
        self.assertEqual(next(m for m in fresh["mappings"] if m["id"] == hot["id"])["mapping_status"], "confirmed")
        synchronize_external_menu(external_client(item(OTHER_ITEM, number=1, price=50000)))
        fresh = self.client.get(URL + "candidates/").json()["results"][0]
        self.assertTrue(fresh["missing_external"])
        self.assertEqual(next(m for m in fresh["mappings"] if m["id"] == hot["id"])["mapping_status"], "missing")
        self.assertEqual(IikoProductMapping.objects.values().get(pk=hot["id"]), stored)
        self.assertTrue(IikoProductMapping.objects.filter(pk=iced["id"]).exists())
        self.product.refresh_from_db()
        self.assertEqual(self.product.price, 50000)

    def test_import_only_creates_one_draft_and_keeps_existing_site_product(self):
        synchronize_catalog(remote_client(remote_product(), remote_product(OTHER_ITEM, name="New Japanese Tea")))
        snapshot, _ = synchronize_external_menu(external_client(item(), item(OTHER_ITEM, number=1, sku="0102")))
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(URL + "import-drafts/").status_code, 403)
        self.client.force_login(self.admin)
        endpoint = URL + "import-drafts/"
        candidates = self.client.get(endpoint).json()["items"]
        self.assertEqual({row["product_uuid"] for row in candidates}, {str(OTHER_ITEM)})
        payload = {"external_snapshot_id": snapshot.pk, "category": self.product.category_id,
                   "offers": [{"product_uuid": str(ITEM)}, {"product_uuid": str(OTHER_ITEM)}]}
        first = self.client.post(endpoint, payload, content_type="application/json")
        self.assertEqual(first.status_code, 201, first.content)
        again = self.client.post(endpoint, payload, content_type="application/json")
        self.assertEqual(again.status_code, 200, again.content)
        self.assertEqual(again.json()["created"], [])
        self.assertEqual(Product.objects.count(), 2)
        draft = IikoProductMapping.objects.get()
        self.assertEqual(draft.product_uuid, OTHER_ITEM)
        self.assertFalse(draft.is_approved)
        self.assertEqual(draft.product.status, Product.Status.DRAFT)
        self.assertEqual(draft.product.price, 0)

    def test_changed_modifier_requires_review_after_identity_approval(self):
        nomenclature = synchronize_catalog(remote_client(remote_product()))
        snapshot, _ = synchronize_external_menu(external_client(item(price=50000)))
        self.client.force_login(self.admin)
        mapping = self.mapping()
        self.assertEqual(self.approve(mapping, snapshot, nomenclature).status_code, 200)
        snapshot.items.update(has_modifier_schema=True)
        row = self.client.get(URL + "candidates/").json()["results"][0]["mappings"][0]
        self.assertEqual(row["mapping_status"], "needs_review")
        self.assertEqual(row["external"]["availability"], "modifier_review")

    def test_legacy_price_digest_migrates_against_historical_offer(self):
        nomenclature = synchronize_catalog(remote_client(remote_product()))
        old, _ = synchronize_external_menu(external_client(item(price=50000)))
        self.client.force_login(self.admin)
        mapping = self.mapping()
        self.assertEqual(self.approve(mapping, old, nomenclature).status_code, 200)
        migration = import_module("menu.migrations.0014_iiko_identity_approval")
        IikoProductMapping.objects.filter(pk=mapping["id"]).update(
            approved_external_digest=migration.digest([MENU_ID, "None", "50000", False, migration.digest([])]),
            catalog_review_reason="price_changed",
        )
        current, _ = synchronize_external_menu(external_client(item(price=55000)))
        migration.separate_price_from_identity(apps, SimpleNamespace(connection=connection))
        stored = IikoProductMapping.objects.get(pk=mapping["id"])
        self.assertTrue(stored.is_approved)
        self.assertEqual(stored.approved_external_digest, ExternalMenuIndex(current).selection(ITEM).digest)
        self.assertEqual(stored.catalog_review_reason, "")

    def test_zero_price_and_valid_real_size_without_nomenclature_snapshot(self):
        snapshot, _ = synchronize_external_menu(external_client(item(size=SIZE_ID, price=0)))
        self.client.force_login(self.admin)
        wrong = self.client.post(URL + "mappings/", {
            "product": self.product.pk, "product_uuid": str(ITEM), "size_uuid": str(MANGO_SIZE_ROW_ID),
        }, content_type="application/json")
        self.assertEqual(wrong.status_code, 400)
        mapping = self.mapping(size_uuid=str(SIZE_ID), variant_key="large")
        row = self.client.get(URL + "candidates/").json()["results"][0]["mappings"][0]
        self.assertEqual(row["external"]["availability"], "zero_price")
        self.assertEqual(row["mapping_status"], "pending")
        self.assertIsNone(row["external"]["effective_price"])
        self.assertTrue(row["external"]["can_confirm"])
        self.assertEqual(self.approve(mapping, snapshot).status_code, 200)
        self.assertTrue(IikoProductMapping.objects.get(pk=mapping["id"]).is_approved)

    def test_modifier_constraints_and_conflicting_menu_offers(self):
        first = item()
        mod_id = str(UUID(int=701))
        first["modifierGroups"] = [{
            "name": "Additions", "restrictions": {"minQuantity": 1},
            "items": [{"id": mod_id, "restrictions": {"maxQuantity": 2}}],
        }]
        remote = external_client(first)
        remote.external_menu.return_value["modifiers"] = [{"id": mod_id, "name": "Milk",
                                                          "restrictions": {"defaultQuantity": 1}}]
        snapshot, _ = synchronize_external_menu(remote)
        saved = snapshot.items.get()
        self.assertEqual(saved.modifier_groups[0]["items"][0]["restrictions"], {
            "maxQuantity": "2", "defaultQuantity": "1",
        })
        self.client.force_login(self.admin)
        mapping = self.mapping()
        row = self.client.get(URL + "candidates/").json()["results"][0]["mappings"][0]
        self.assertEqual(row["external"]["availability"], "modifier_review")
        conflict, _ = synchronize_external_menu(external_client(item(), item(ITEM, number=1, price=44000)))
        row = self.client.get(URL + "candidates/").json()["results"][0]["mappings"][0]
        self.assertEqual(row["external"]["availability"], "ambiguous")
        self.assertEqual(self.approve(mapping, conflict).status_code, 400)

    def test_old_approval_is_retained_until_external_review(self):
        nomenclature = synchronize_catalog(remote_client(remote_product()))
        self.client.force_login(self.admin)
        mapping = self.mapping()
        response = self.client.post(URL + f"mappings/{mapping['id']}/approve/", {
            "snapshot_id": nomenclature.pk, "updated_at": mapping["updated_at"],
        }, content_type="application/json")
        self.assertEqual(response.status_code, 200)
        synchronize_external_menu(external_client(item()))
        row = self.client.get(URL + "candidates/").json()["results"][0]["mappings"][0]
        self.assertTrue(row["is_approved"])
        self.assertEqual(row["mapping_status"], "needs_review")

    @patch("menu.iiko_admin.synchronize_external_menu")
    def test_admin_sync_and_catalog_permissions(self, sync):
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(URL + "external-catalog/").status_code, 403)
        self.staff.user_permissions.add(Permission.objects.get(codename="view_iikocatalogsnapshot"))
        self.assertEqual(self.client.get(URL + "external-catalog/").status_code, 200)
        self.assertEqual(self.client.post(URL + "synchronize-external/").status_code, 403)
        sync.assert_not_called()
        snap, _ = synchronize_external_menu(external_client(item()))
        sync.return_value = (snap, False)
        self.client.force_login(self.admin)
        response = self.client.post(URL + "synchronize-external/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(set(response.json()), {"id", "organization_id", "menu_id", "name", "price_category_id",
                                                "synchronized_at"})
        results = self.client.get(URL + "external-catalog/", {"q": "00062"}).json()
        self.assertEqual(results["items"][0]["product_uuid"], str(ITEM))
        self.assertEqual(results["items"][0]["article"], "150")
