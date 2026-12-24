from datetime import timedelta
from io import StringIO
from unittest.mock import patch
from uuid import UUID

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import transaction
from django.db.models.deletion import ProtectedError
from django.test import TestCase, override_settings
from django.utils import timezone

from .iiko import IikoError
from .iiko_catalog import synchronize_catalog
from .iiko_external_menu import active_external_menu, synchronize_external_menu
from .models import Category, IikoProductMapping, Product, SubCategory
from .test_cart import TERMINAL
from .test_iiko_external_menu import MENU_ID, SIZE_ID, external_client, item
from .test_iiko_mapping import ITEM, ORG, OTHER_ITEM, local_product, remote_client, remote_product

CART = "/api/cart/catalog/"


@override_settings(
    IIKO_EXTERNAL_MENU_ID=MENU_ID, IIKO_EXTERNAL_MENU_ORGANIZATION_ID=str(ORG),
    IIKO_EXTERNAL_MENU_PRICE_CATEGORY_ID=None, SHOPPING_CART_TERMINAL_GROUP_ID=str(TERMINAL),
    SHOPPING_CART_ENABLED=False, CHECKOUT_ENABLED=False, ORDER_SUBMISSION_ENABLED=False,
)
class IikoStorefrontTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.legacy = local_product(Category.objects.create(name_uz="Legacy"), "Old menu", status=Product.Status.PUBLIC)
        cls.admin = get_user_model().objects.create_superuser("storefront-admin")

    def sync(self, *offers, base=50000, group_name=None, changed_group=None, products=None):
        client = external_client(*offers)
        nomenclature = products or [remote_product(defaultSalePrice=base),
                                    remote_product(OTHER_ITEM, code="21", defaultSalePrice=base)]
        client.catalog_products.side_effect = remote_client(*nomenclature).catalog_products.side_effect
        category = client.external_menu.return_value["itemsGroups"][0]
        if group_name:
            category["name"] = group_name
        if changed_group:
            category["id"] = str(changed_group)
        synchronize_catalog(client)
        return synchronize_external_menu(client)

    def run_storefront(self, action, count=1):
        call_command("iiko_storefront", action, expected_products=count, stdout=StringIO())

    def card(self, uid=ITEM):
        return Product.objects.get(iiko_uuid=uid)

    def curate(self, uid=ITEM):
        product = self.card(uid)
        fields = {f"{kind}_{language}": f"Editorial {kind} {language}"
                  for kind in ("name", "description") for language in ("uz", "ru", "en", "ja")}
        Product.objects.filter(pk=product.pk).update(status=Product.Status.PUBLIC, cover="products/curated.jpg", **fields)
        return product.pk

    def menu(self):
        return [row for category in self.client.get("/api/menu/").json() for row in category["products"]]

    def test_publish_eligible_uses_placeholder_and_keeps_nonstandard_items_private(self):
        ids = [UUID(int=900 + n) for n in range(5)]
        offers = [item(uid, number=n, price=50000) for n, uid in enumerate(ids)]
        offers[1]["name"] = "Lunch set"
        offers[2]["sizePrices"][0]["price"] = 0
        offers[3]["isHidden"] = True
        offers[4]["sizePrices"][0]["price"] = 51000
        self.sync(*offers, products=[remote_product(uid, code=str(n)) for n, uid in enumerate(ids)])
        self.run_storefront("prepare", 5)
        old_subcategory = SubCategory.objects.create(category=self.legacy.category, name_uz="Legacy section")
        active_id = self.curate(ids[0])
        Product.objects.filter(iiko_uuid__in=ids).update(
            cover="", **{f"{kind}_{language}": "Editorial text"
                         for kind in ("name", "description") for language in ("uz", "ru", "en", "ja")},
        )
        Product.objects.filter(pk=active_id).update(status=Product.Status.DRAFT)
        Product.objects.filter(iiko_uuid=ids[1]).update(status=Product.Status.PUBLIC)
        options = {"expected_products": 5, "publish_eligible": True, "stdout": StringIO()}
        call_command("iiko_storefront", "publish", dry_run=True, **options)
        self.assertEqual(self.menu()[0]["id"], self.legacy.pk)
        self.assertEqual(self.card(ids[0]).status, Product.Status.DRAFT)
        call_command("iiko_storefront", "publish", **options)
        public, = self.menu()
        self.assertEqual((public["id"], public["price"], public["cover"]),
                         (active_id, 50000, "/images/yaponcha_logo.svg"))
        self.assertFalse(self.card(ids[0]).cover)
        self.assertEqual(Product.objects.filter(iiko_uuid__in=ids[1:], status=Product.Status.DRAFT).count(), 4)
        self.legacy.refresh_from_db()
        self.assertEqual(self.legacy.status, Product.Status.ARCHIVED)
        self.assertTrue(SubCategory.objects.filter(pk=old_subcategory.pk).exists())
        self.client.force_login(self.admin)
        self.assertTrue(self.client.get("/api/admin/session/").json()["legacyArchived"])
        self.assertEqual(self.client.get("/api/admin/subcategories/").status_code, 403)
        self.assertEqual(self.client.get(f"/api/admin/products/{self.legacy.pk}/").status_code, 404)
        self.assertEqual(self.client.get(f"/api/admin/categories/{self.legacy.category_id}/").status_code, 404)

    def test_imports_all_118_including_unsafe_offers_and_reruns_without_duplicates(self):
        ids = [UUID(int=10000 + index) for index in range(118)]
        products = [remote_product(uid, code=str(index), name=f"iiko {index}") for index, uid in enumerate(ids)]
        offers = [item(uid, number=index, sku=f"sku-{index}", hidden=index == 5, price=0 if index == 8 else 50000)
                  for index, uid in enumerate(ids)]
        self.sync(*offers, products=products)
        with self.assertRaises(CommandError):
            self.run_storefront("prepare", 119)
        self.assertEqual(Product.objects.count(), 1)
        self.run_storefront("prepare", 118)
        self.run_storefront("prepare", 118)
        self.sync(*offers, products=products)
        self.assertEqual(Product.objects.filter(iiko_uuid__isnull=False, status=Product.Status.DRAFT).count(), 118)
        self.assertEqual(IikoProductMapping.objects.filter(is_approved=False).count(), 118)
        self.assertFalse(self.card(ids[5]).iiko_available)
        self.assertEqual(self.card(ids[8]).iiko_offers[0]["price"], "0")
        self.assertEqual([row["id"] for row in self.menu()], [self.legacy.pk])

    def test_cutover_syncs_name_price_and_group_without_touching_editorial_content(self):
        self.sync(item(price=50000))
        self.run_storefront("prepare")
        with self.assertRaises(CommandError):
            self.run_storefront("publish")
        pk = self.curate()
        self.assertEqual([row["id"] for row in self.menu()], [self.legacy.pk])
        self.run_storefront("publish")
        self.run_storefront("publish")
        self.legacy.refresh_from_db()
        self.assertEqual(self.legacy.status, "archived")
        self.assertTrue(self.legacy.cover)
        with self.assertRaises(ProtectedError), transaction.atomic():
            self.legacy.delete()
        card = self.menu()[0]
        self.assertEqual((card["id"], card["price"]), (pk, 50000))

        changed = {**item(price=55000), "name": "Source renamed"}
        self.sync(changed, base=55000, group_name="New category", changed_group=UUID(int=995))
        updated = self.card()
        self.assertEqual((updated.pk, updated.iiko_name, updated.category.name_uz), (pk, "Source renamed", "New category"))
        self.assertEqual(self.menu()[0], {**card, "price": 55000})
        self.assertFalse(updated.iiko_mappings.get().is_approved)
        with self.settings(SHOPPING_CART_ENABLED=True), patch("menu.cart.terminal_stops", return_value=set()):
            self.assertEqual(self.client.get(CART).json()["items"], [
                {"product_id": pk, "variant_key": "default", "unit_price": 55000},
            ])
        self.sync(item(OTHER_ITEM, number=1, price=50000))
        self.assertFalse(self.card().iiko_available)
        self.assertEqual(self.card().pk, pk)
        self.assertEqual([row["id"] for row in self.menu()], [self.card(OTHER_ITEM).pk])
        self.assertEqual(self.card(OTHER_ITEM).status, Product.Status.PUBLIC)
        self.sync(changed, base=55000)
        self.assertEqual(self.menu()[0]["id"], pk)
        self.assertEqual(IikoProductMapping.objects.filter(product_id=pk).count(), 1)

    @patch("menu.management.commands.sync_iiko_snapshots.IikoClient")
    def test_scheduled_sync_imports_new_dish_in_set_category_without_republishing_hidden_cards(self, factory):
        self.sync(item(price=50000), products=[remote_product()])
        self.run_storefront("prepare")
        old_id = self.curate()
        self.run_storefront("publish")
        Product.objects.filter(pk=old_id).update(status=Product.Status.DRAFT)
        ramen = {**item(OTHER_ITEM, number=1, price=50000), "name": "Naruto ramen"}
        client = external_client(item(price=50000), ramen)
        client.external_menu.return_value["itemsGroups"][0]["name"] = "Set menu (Ramen & onigiri)"
        client.catalog_products.side_effect = remote_client(
            remote_product(), remote_product(OTHER_ITEM, code="107"),
        ).catalog_products.side_effect
        factory.return_value = client
        with self.settings(SHOPPING_CART_ENABLED=True, CHECKOUT_ENABLED=True, ORDER_SUBMISSION_ENABLED=True):
            call_command("sync_iiko_snapshots", scheduled=True, stdout=StringIO())
            call_command("sync_iiko_snapshots", scheduled=True, stdout=StringIO())
            card, = self.menu()
            product = self.card(OTHER_ITEM)
            self.assertEqual((card["id"], card["name"]["uz"], card["price"], card["cover"]),
                             (product.pk, "Naruto ramen", 50000, "/images/yaponcha_logo.svg"))
            with patch("menu.checkout.fetch_stops", return_value=set()), patch("menu.checkout.IikoClient"):
                quote = self.client.post("/api/checkout/validate/", {"items": [
                    {"product_id": product.pk, "variant_key": "default", "quantity": 1},
                ]}, content_type="application/json")
            self.assertEqual(quote.status_code, 200, quote.content)
            self.assertEqual((quote.json()["status"], quote.json()["total"]), ("review", "50000"))
        client.catalog_products.assert_called_once()
        self.assertEqual(self.card().status, Product.Status.DRAFT)
        self.assertEqual(self.card().name_uz, "Editorial name uz")
        self.assertEqual(self.card().description_uz, "Editorial description uz")
        self.assertEqual(self.card().cover.name, "products/curated.jpg")
        self.assertEqual(product.iiko_mappings.count(), 1)

    def test_unsafe_new_offers_remain_drafts_and_existing_safe_drafts_require_selection(self):
        ramen = {**item(OTHER_ITEM, number=1, price=50000), "name": "Naruto ramen"}
        initial = [item(price=50000), ramen]
        self.sync(*initial, group_name="Set menu")
        self.run_storefront("prepare", 2)
        self.curate()
        self.run_storefront("publish", 2)
        ids = [UUID(int=2000 + n) for n in range(6)]
        offers = [
            {**item(ids[0], number=2, price=50000), "name": "Ramen set"},
            item(ids[1], number=3, price=0),
            item(ids[2], number=4, price=50000, hidden=True),
            item(ids[3], number=5, price=55000),
            item(ids[4], number=6, price=50000),
            item(ids[5], number=7, price=50000),
        ]
        products = [remote_product(), remote_product(OTHER_ITEM, code="107")]
        products.extend(remote_product(uid, code=str(n + 200), type="MODIFIER" if n == 4 else "DISH",
                                       modifierSchemaId=str(UUID(int=2500)) if n == 5 else None) for n, uid in enumerate(ids))
        self.sync(*initial, *offers, group_name="Set menu", products=products)
        self.assertEqual(Product.objects.filter(iiko_uuid__in=ids, status=Product.Status.DRAFT).count(), len(ids))
        ramen_id = self.card(OTHER_ITEM).pk
        output = StringIO()
        call_command("iiko_storefront", "publish-drafts", dry_run=True, stdout=output)
        self.assertIn(f"{ramen_id}: Naruto ramen", output.getvalue())
        self.assertEqual(self.card(OTHER_ITEM).status, Product.Status.DRAFT)
        with self.assertRaises(CommandError):
            call_command("iiko_storefront", "publish-drafts",
                         product_id=[ramen_id, self.card(ids[0]).pk], stdout=StringIO())
        self.assertEqual(self.card(OTHER_ITEM).status, Product.Status.DRAFT)
        call_command("iiko_storefront", "publish-drafts", product_id=[ramen_id], stdout=StringIO())
        self.assertEqual(self.card(OTHER_ITEM).status, Product.Status.PUBLIC)
        self.assertEqual(Product.objects.filter(iiko_uuid__in=ids, status=Product.Status.DRAFT).count(), len(ids))

    def test_size_identity_and_order_guard_for_special_hidden_zero_and_stale_offers(self):
        products = [remote_product()]
        sized = {**item(size=SIZE_ID, price=50000), "name": "Small"}
        self.sync(sized, products=products)
        self.run_storefront("prepare")
        mapping = self.card().iiko_mappings.get()
        self.assertEqual((mapping.product_uuid, mapping.size_uuid, mapping.variant_key), (ITEM, SIZE_ID, SIZE_ID.hex))
        self.sync(item(price=50000))
        self.curate()
        self.run_storefront("publish")
        with self.settings(SHOPPING_CART_ENABLED=True), patch("menu.cart.terminal_stops") as stops:
            stops.return_value = {(ITEM, None)}
            self.assertEqual(self.client.get(CART).json()["items"], [])
            stops.return_value = set()
            self.assertEqual(len(self.client.get(CART).json()["items"]), 1)
            for offer in (
                {**item(price=50000), "name": "Ramen set"},
                item(price=0),
                item(price=45000),
                item(price=50000, hidden=True),
            ):
                self.sync(offer)
                self.assertEqual(self.client.get(CART).json()["items"], [])
            self.sync(item(price=50000))
            snapshot = active_external_menu()
            snapshot.synchronized_at = timezone.now() - timedelta(minutes=20)
            snapshot.save(update_fields=("synchronized_at",))
            self.assertEqual(self.client.get(CART).json()["items"], [])

    def test_editor_can_curate_but_cannot_change_source_identity_or_archive_by_deletion(self):
        self.sync(item(price=50000))
        self.run_storefront("prepare")
        product = self.card()
        self.client.force_login(self.admin)
        url = f"/api/admin/products/{product.pk}/"
        response = self.client.patch(url, {"name_uz": "Mahalliy nom", "description_uz": "Tavsif"}, content_type="application/json")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["iiko_name"], "External 0")
        self.assertEqual(response.json()["iiko_offers"][0]["price"], "50000")
        self.assertEqual(self.client.patch(url, {"price": 1}, content_type="application/json").status_code, 400)
        self.assertEqual(self.client.patch(url, {"category": self.legacy.category_id}, content_type="application/json").status_code, 400)
        self.assertEqual(self.client.patch(url, {"status": "public"}, content_type="application/json").status_code, 400)
        self.assertEqual(self.client.delete(url).status_code, 409)

    def test_monitor_counts_source_variants_and_keeps_legacy_menu(self):
        self.sync(item(price=50000), item(OTHER_ITEM, number=1, hidden=True))
        self.run_storefront("prepare", 2)
        self.client.force_login(self.admin)
        report = self.client.get("/api/admin/iiko/storefront/").json()
        self.assertEqual(report["public_source"], "legacy")
        self.assertEqual((report["imported_products"], report["categories"], report["variants"]), (2, 1, 2))
        self.assertEqual((report["listed_products"], report["unavailable_products"], report["prepared_public"]), (1, 1, 0))
        self.assertEqual(self.client.get("/api/admin/iiko/statistics/").json()["pending"], 0)
        self.assertEqual([row["id"] for row in self.menu()], [self.legacy.pk])

    @patch("menu.management.commands.sync_iiko_snapshots.IikoClient")
    def test_manual_sync_reports_failure_and_preserves_active_snapshot(self, client):
        self.sync(item(price=50000))
        self.run_storefront("prepare")
        self.client.force_login(self.admin)
        before = active_external_menu().pk
        client.return_value.catalog_products.side_effect = IikoError("Synthetic failure")
        response = self.client.post("/api/admin/iiko/sync-storefront/")
        self.assertEqual(response.status_code, 502)
        self.assertEqual(active_external_menu().pk, before)
        self.assertEqual(self.client.get("/api/admin/iiko/storefront/").json()["sync_result"], "failed")
        replacement = external_client(item(price=55000))
        replacement.catalog_products.side_effect = remote_client(remote_product(defaultSalePrice=55000)).catalog_products.side_effect
        client.return_value = replacement
        response = self.client.post("/api/admin/iiko/sync-storefront/")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["sync_result"], "success")
        self.assertEqual(self.card().iiko_offers[0]["price"], "55000")
        self.assertEqual(Product.objects.count(), 2)

    def test_category_editor_preserves_translation_and_order_across_sync(self):
        self.sync(item(price=50000), group_name="Original from iiko")
        self.run_storefront("prepare")
        category = self.card().category
        self.client.force_login(self.admin)
        url = f"/api/admin/categories/{category.pk}/"
        response = self.client.patch(url, {
            "name_uz": "Vitrina kategoriyasi", "position": 6, "iiko_uuid": str(OTHER_ITEM),
            "iiko_name": "An attempted override",
        }, content_type="application/json")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["iiko_name"], "Original from iiko")
        self.sync(item(price=50000), group_name="Renamed in iiko")
        category_data = self.client.get(url).json()
        self.assertEqual(category_data["iiko_uuid"], str(category.iiko_uuid))
        self.assertEqual(category_data["iiko_name"], "Renamed in iiko")
        self.assertEqual((category_data["name_uz"], category_data["position"]), ("Vitrina kategoriyasi", 6))
        self.assertEqual(self.client.delete(url).status_code, 409)

    def test_admin_switch_is_explicit_and_order_resolver_accepts_auto_binding(self):
        self.sync(item(price=50000))
        self.run_storefront("prepare")
        product_id = self.curate()
        url = "/api/admin/iiko/publish-storefront/"
        confirmation = {"confirm": "publish", "expected_products": 1}
        staff = get_user_model().objects.create_user("storefront-viewer", is_staff=True)
        staff.user_permissions.add(Permission.objects.get(codename="view_iikocatalogsnapshot"))
        self.client.force_login(staff)
        self.assertEqual(self.client.get("/api/admin/iiko/storefront/").status_code, 200)
        self.assertEqual(self.client.post(url, confirmation).status_code, 403)
        self.assertEqual(self.client.post("/api/admin/iiko/sync-storefront/").status_code, 403)
        self.client.force_login(self.admin)
        self.assertEqual(self.client.post(url, {"expected_products": 1}).status_code, 400)
        self.assertEqual(self.client.post(url, {**confirmation, "expected_products": 2}).status_code, 409)
        with self.settings(SHOPPING_CART_ENABLED=True):
            self.assertEqual(self.client.post(url, confirmation).status_code, 409)
        self.assertEqual([row["id"] for row in self.menu()], [self.legacy.pk])
        response = self.client.post(url, confirmation)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["public_source"], "iiko")
        self.assertEqual([row["id"] for row in self.menu()], [product_id])
        self.assertFalse(self.card().iiko_mappings.get().is_approved)
        with (self.settings(SHOPPING_CART_ENABLED=True, CHECKOUT_ENABLED=True),
              patch("menu.checkout.fetch_stops", return_value=set()), patch("menu.checkout.IikoClient") as iiko):
            quote = self.client.post("/api/checkout/validate/", {"items": [
                {"product_id": product_id, "variant_key": "default", "quantity": 1},
            ]}, content_type="application/json")
            self.assertEqual((quote.json()["status"], quote.json()["total"]), ("review", "50000"))
            iiko.return_value.create_table_order.assert_not_called()
