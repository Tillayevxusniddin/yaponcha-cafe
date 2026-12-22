from copy import deepcopy
from unittest.mock import Mock, patch
from uuid import UUID

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.db import IntegrityError, transaction
from django.test import TestCase
from rest_framework.test import APIClient

from .iiko import IikoError
from .iiko_candidates import curated_suggestions
from .iiko_catalog import CatalogError, active_catalog, synchronize_catalog
from .models import Category, IikoCatalogSnapshot, IikoProductMapping, Product, SubCategory

ORG = UUID("49c09021-8a12-4ab1-b80e-69f44783b2ab")
GROUP = UUID(int=100)
ITEM = UUID("fe1c4a5b-2c53-4275-a48e-c6449c64da26")
OTHER_ITEM = UUID(int=102)
SIZE = UUID(int=103)
OTHER_SIZE = UUID(int=104)
SCALE = UUID(int=105)
URL = "/api/admin/iiko/"


def remote_product(product_uuid=ITEM, **changes):
    return {
        "productId": str(product_uuid), "name": "Mango Matcha Latte", "type": "DISH",
        "parentGroupId": str(GROUP), "code": "150", "defaultSalePrice": 50000, "isDeleted": False,
        **changes,
    }


def remote_client(*products):
    client = Mock()
    client.organizations.return_value = {"organizations": [{"id": str(ORG), "name": "Yaponcha"}]}
    client.catalog_products.side_effect = lambda limit, offset, **_: {
        "items": list(products[offset:offset + limit]), "totalCount": len(products), "limit": limit, "offset": offset,
    }
    client.catalog_groups.return_value = {"groups": [
        {"groupId": str(GROUP), "name": "Matcha drinks", "isDeleted": False},
    ]}
    return client


def local_product(category, name, **fields):
    return Product.objects.create(category=category, name_uz=name, name_ru=name, name_en=name, name_ja=name,
                                  description_uz="UZ", description_ru="RU", description_en="EN", description_ja="JA",
                                  price=50000, cover="products/test.jpg", **fields)


class IikoMappingTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = get_user_model().objects.create_superuser("mapping-admin")
        cls.staff = get_user_model().objects.create_user("mapping-staff", is_staff=True)
        cls.staff.user_permissions.add(*Permission.objects.filter(codename__in=[
            "view_iikoproductmapping", "add_iikoproductmapping", "change_iikoproductmapping",
            "view_iikocatalogsnapshot",
        ]))
        cls.category = Category.objects.create(name_uz="Ichimlik", name_ru="Напитки", name_en="Drinks", name_ja="飲み物")
        cls.product = local_product(cls.category, "Mango Matcha Latte", status=Product.Status.PUBLIC)

    def create_mapping(self, **extra):
        response = self.client.post(URL + "mappings/", {
            "product": self.product.pk, "product_uuid": str(ITEM), **extra,
        }, content_type="application/json")
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()

    def decision(self, mapping, snapshot, decision="approve"):
        return self.client.post(URL + f"mappings/{mapping['id']}/{decision}/", {
            "snapshot_id": snapshot.pk, "updated_at": mapping["updated_at"],
        }, content_type="application/json")

    @patch("menu.iiko_catalog.PAGE_SIZE", 2)
    def test_sync_paginates_and_ignores_deleted_rows(self):
        client = remote_client(remote_product(), remote_product(OTHER_ITEM, isDeleted=True),
                               remote_product(UUID(int=120), code="155"))
        snapshot = synchronize_catalog(client, organization_id=ORG)
        self.assertTrue(snapshot.is_active)
        self.assertCountEqual(snapshot.items.values_list("product_uuid", flat=True), [ITEM, UUID(int=120)])
        self.assertEqual([call.kwargs["offset"] for call in client.catalog_products.call_args_list], [0, 2])
        self.assertEqual(client.catalog_products.call_args.kwargs["filters"], [
            {"field": "isDeleted", "op": "eq", "value": False},
        ])
        client.catalog_scales.assert_not_called()
        client.create_table_order.assert_not_called()

    def test_failed_and_incomplete_sync_preserve_last_snapshot(self):
        initial = synchronize_catalog(remote_client(remote_product()))
        failed = remote_client()
        failed.catalog_products.side_effect = IikoError("transport")
        incomplete = remote_client()
        incomplete.catalog_products.side_effect = [
            {"items": [remote_product()], "totalCount": 2, "offset": 0, "limit": 1000},
            {"items": [], "totalCount": 2, "offset": 1, "limit": 1000},
        ]
        wrong_group = remote_client(remote_product(parentGroupId=str(UUID(int=999))))
        duplicate_id = remote_client(remote_product(), remote_product())
        for failure in (failed, incomplete, wrong_group, duplicate_id, remote_client()):
            with self.subTest(client=failure):
                with self.assertRaises(IikoError):
                    synchronize_catalog(failure)
                self.assertEqual(IikoCatalogSnapshot.objects.count(), 1)
                self.assertEqual(active_catalog(ORG).pk, initial.pk)
                self.assertEqual(initial.items.get().base_price, 50000)

    def test_wrong_or_ambiguous_organization_blocks_sync_before_catalog_read(self):
        client = remote_client(remote_product())
        with self.assertRaises(CatalogError):
            synchronize_catalog(client, organization_id=UUID(int=900))
        client.organizations.return_value["organizations"].append({"id": str(UUID(int=900)), "name": "Other"})
        with self.assertRaises(CatalogError):
            synchronize_catalog(client)
        client.catalog_products.assert_not_called()

    def test_database_error_during_activation_rolls_back_new_snapshot(self):
        initial = synchronize_catalog(remote_client(remote_product()))
        with patch("menu.iiko_catalog.IikoProductMapping.objects.bulk_update", side_effect=IntegrityError):
            with self.assertRaises(IntegrityError):
                synchronize_catalog(remote_client(remote_product(defaultSalePrice=51000)))
        self.assertEqual(IikoCatalogSnapshot.objects.count(), 1)
        self.assertEqual(active_catalog(ORG).pk, initial.pk)
        self.assertEqual(initial.items.get().base_price, 50000)

    @patch("menu.iiko_admin.synchronize_catalog")
    def test_sync_admin_returns_only_snapshot_metadata(self, sync):
        snapshot = synchronize_catalog(remote_client(remote_product()))
        sync.return_value = snapshot
        self.client.force_login(self.admin)
        response = self.client.post(URL + f"synchronize/?organization={ORG}")
        self.assertEqual(response.status_code, 201)
        self.assertEqual(set(response.json()), {"id", "organization_id", "organization_name", "synchronized_at"})
        sync.assert_called_once_with(organization_id=ORG)

    def test_catalog_price_keeps_approval_and_removed_product_resets_it(self):
        snapshot = synchronize_catalog(remote_client(remote_product()))
        self.client.force_login(self.admin)
        mapping = self.create_mapping()
        self.assertEqual(self.decision(mapping, snapshot).status_code, 200)

        newer = synchronize_catalog(remote_client(remote_product(defaultSalePrice=51000)))
        self.assertEqual(active_catalog(ORG), newer)
        self.assertFalse(IikoCatalogSnapshot.objects.get(pk=snapshot.pk).is_active)
        stored = IikoProductMapping.objects.get(pk=mapping["id"])
        self.assertTrue(stored.is_approved)
        self.assertEqual(stored.review_reason, "")
        self.assertEqual(self.client.get(URL + "statistics/").json()["price_mismatches"], 1)

        synchronize_catalog(remote_client(remote_product(OTHER_ITEM, code="151"), remote_product(isDeleted=True)))
        stored.refresh_from_db()
        self.assertFalse(stored.is_approved)
        self.assertEqual(stored.review_reason, "missing")
        self.assertTrue(Product.objects.filter(pk=self.product.pk).exists())
        result = self.client.get(URL + "candidates/").json()["results"][0]["mappings"][0]
        self.assertIsNone(result["catalog_item"])

    def test_multiple_variants_and_catalog_lookup(self):
        synchronize_catalog(remote_client(remote_product(), remote_product(OTHER_ITEM, code="151")))
        self.client.force_login(self.admin)
        self.create_mapping(variant_key="hot")
        self.create_mapping(product_uuid=str(OTHER_ITEM), variant_key="iced")
        collision = self.client.post(URL + "mappings/", {
            "product": self.product.pk, "product_uuid": str(ITEM), "variant_key": "iced",
        }, content_type="application/json")
        self.assertEqual(collision.status_code, 409)
        self.assertEqual(IikoProductMapping.objects.count(), 2)
        with self.assertRaises(IntegrityError), transaction.atomic():
            IikoProductMapping.objects.create(organization_id=ORG, product=self.product, product_uuid=ITEM,
                                              variant_key="iced")
        records = self.client.get(URL + "catalog/", {"q": "151"}).json()["items"]
        self.assertEqual([item["product_uuid"] for item in records], [str(OTHER_ITEM)])

    def test_size_is_validated_and_edit_revokes_approval(self):
        client = remote_client(remote_product(productScaleId=str(SCALE)))
        client.catalog_scales.return_value = {
            "totalCount": 1, "offset": 0, "limit": 1000, "items": [{
                "id": str(SCALE), "isDeleted": False, "productSizes": [
                    {"id": str(SIZE), "name": "Small", "isDeleted": False},
                    {"id": str(OTHER_SIZE), "name": "Large", "isDeleted": False},
                ],
            }],
        }
        snapshot = synchronize_catalog(client)
        self.client.force_login(self.admin)
        response = self.client.post(URL + "mappings/", {"product": self.product.pk, "product_uuid": str(ITEM)},
                                    content_type="application/json")
        self.assertEqual(response.status_code, 400)
        mapping = self.create_mapping(size_uuid=str(SIZE))
        self.assertEqual(self.decision(mapping, snapshot).status_code, 200)
        edit = self.client.patch(URL + f"mappings/{mapping['id']}/", {"size_uuid": str(OTHER_SIZE)},
                                 content_type="application/json")
        self.assertEqual(edit.status_code, 200, edit.content)
        self.assertEqual(edit.json()["review_reason"], "mapping_changed")
        self.assertIsNone(edit.json()["approved_by"])
        self.assertIsNone(edit.json()["approved_at"])

    def test_model_invalidates_uuid_and_variant_approval_on_partial_save(self):
        snapshot = synchronize_catalog(remote_client(remote_product(), remote_product(OTHER_ITEM, code="151")))
        self.client.force_login(self.admin)
        for field, value in (("variant_key", "hot"), ("product_uuid", OTHER_ITEM)):
            with self.subTest(field=field):
                mapping = self.create_mapping()
                self.assertEqual(self.decision(mapping, snapshot).status_code, 200)
                stored = IikoProductMapping.objects.get(pk=mapping["id"])
                setattr(stored, field, value)
                stored.save(update_fields=[field])
                stored.refresh_from_db()
                self.assertFalse(stored.is_approved)
                self.assertEqual(stored.review_reason, "mapping_changed")
                stored.delete()

    def test_staff_approval_and_sync_are_separate_permissions(self):
        snapshot = synchronize_catalog(remote_client(remote_product()))
        self.assertEqual(self.client.get(URL + "catalog/").status_code, 403)
        self.client.force_login(self.staff)
        mapping = self.create_mapping(is_approved=True, approved_by=self.admin.pk)
        self.assertFalse(mapping["is_approved"])
        self.assertEqual(self.decision(mapping, snapshot).status_code, 403)
        self.assertEqual(self.client.post(URL + "synchronize/").status_code, 403)
        self.staff.user_permissions.add(Permission.objects.get(codename="approve_iikoproductmapping"))
        fresh_session = APIClient(enforce_csrf_checks=True)
        fresh_session.force_login(self.staff)
        url = URL + f"mappings/{mapping['id']}/approve/"
        payload = {"snapshot_id": snapshot.pk, "updated_at": mapping["updated_at"]}
        self.assertEqual(fresh_session.post(url, payload, format="json").status_code, 403)
        session = fresh_session.get("/api/admin/session/").json()
        self.assertTrue(session["permissions"]["iiko"]["approve"])
        approved = fresh_session.post(url, payload, format="json", HTTP_X_CSRFTOKEN=session["csrf"])
        self.assertEqual(approved.status_code, 200, approved.content)
        self.assertEqual(approved.json()["approved_by"], self.staff.pk)
        revoked = fresh_session.post(url.replace("approve", "revoke"), HTTP_X_CSRFTOKEN=session["csrf"])
        self.assertEqual(revoked.status_code, 200)
        self.assertEqual(revoked.json()["review_reason"], "revoked")

    def test_approval_requires_current_snapshot_and_mapping(self):
        initial = synchronize_catalog(remote_client(remote_product()))
        self.client.force_login(self.admin)
        mapping = self.create_mapping()
        latest = synchronize_catalog(remote_client(remote_product()))
        self.assertEqual(self.decision(mapping, initial).status_code, 409)
        edit = self.client.patch(URL + f"mappings/{mapping['id']}/", {"variant_key": "hot"},
                                 content_type="application/json")
        self.assertEqual(edit.status_code, 200)
        self.assertEqual(self.decision(mapping, latest).status_code, 409)

    def test_suggestions_check_target_identity_without_importing_local_ids(self):
        _, manifest = curated_suggestions()
        source = next(row for rows in manifest.values() for row in rows if row["names"][2] == "Mango Matcha Latte")
        wrong_same_id = local_product(self.category, "Different product", id=46)
        group = SubCategory.objects.create(category=self.category, name_uz="Matcha", name_ru="Matcha",
                                           name_en=source["subcategory"], name_ja="Matcha")
        moved = local_product(self.category, source["names"][2], id=200, subcategory=group)
        moved.name_uz, moved.name_ru = source["names"][:2]
        moved.save()
        synchronize_catalog(remote_client(remote_product(name="A translated article name")))
        self.client.force_login(self.admin)
        rows = {row["product"]["id"]: row for row in self.client.get(URL + "candidates/").json()["results"]}
        self.assertFalse(rows[wrong_same_id.pk]["candidates"])
        self.assertEqual(rows[moved.pk]["candidates"][0]["product_uuid"], str(ITEM))
        self.assertEqual(rows[moved.pk]["classification"], "exact")
        self.assertFalse(IikoProductMapping.objects.exists())

        conflict = deepcopy(remote_product(name="A translated article name", code="777"))
        synchronize_catalog(remote_client(conflict))
        rows = {row["product"]["id"]: row for row in self.client.get(URL + "candidates/").json()["results"]}
        self.assertFalse(rows[moved.pk]["candidates"])

    def test_price_mismatches_and_menu_compatibility(self):
        before = self.client.get("/api/menu/").json()
        synchronize_catalog(remote_client(remote_product(defaultSalePrice=48000)))
        self.client.force_login(self.admin)
        self.create_mapping()
        rows = self.client.get(URL + "price-mismatches/").json()
        self.assertEqual(rows[0]["product"]["price"], 50000)
        self.assertEqual(rows[0]["mappings"][0]["catalog_item"]["base_price"], "48000.0000")
        before[0]["products"][0]["price"] = None
        self.assertEqual(self.client.get("/api/menu/").json(), before)

    def test_candidate_article_search_ignores_partial_uuid_matches(self):
        fanta = local_product(self.category, "Fanta")
        fanta_uuid = UUID("ebd5a16e-5109-408d-86a5-b15028077e28")
        synchronize_catalog(remote_client(remote_product(), remote_product(fanta_uuid, name="Fanta", code="55")))
        self.client.force_login(self.admin)
        for query, expected in (("150", self.product.pk), (str(fanta_uuid), fanta.pk)):
            response = self.client.get(URL + "candidates/", {"q": query})
            self.assertEqual(response.status_code, 200)
            self.assertEqual([row["product"]["id"] for row in response.json()["results"]], [expected])
