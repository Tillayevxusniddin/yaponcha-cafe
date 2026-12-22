from datetime import timedelta
from io import StringIO
from unittest.mock import patch
from uuid import UUID

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import transaction
from django.db.models.deletion import ProtectedError
from django.test import TestCase, override_settings
from django.utils import timezone

from .iiko_catalog import synchronize_catalog
from .iiko_external_menu import active_external_menu, synchronize_external_menu
from .models import Category, IikoProductMapping, Product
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
        self.assertEqual(self.menu(), [])
        self.assertEqual(self.card(OTHER_ITEM).status, "draft")
        self.sync(changed, base=55000)
        self.assertEqual(self.menu()[0]["id"], pk)
        self.assertEqual(IikoProductMapping.objects.filter(product_id=pk).count(), 1)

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
