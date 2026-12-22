from io import StringIO
from uuid import UUID

from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework import serializers, viewsets
from rest_framework.authentication import SessionAuthentication
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response

from .iiko import IikoError
from .iiko_candidates import catalog_candidates
from .iiko_catalog import active_catalog, catalog_transaction, synchronize_catalog
from .iiko_external_admin import (
    external_catalog_item, external_item_info, external_sizes, external_snapshot_info, mapping_status,
)
from .iiko_external_menu import ExternalMenuIndex, active_external_menu, external_scope, synchronize_external_menu
from .management_api import NAMES, permitted
from .iiko_pricing import ORDERABLE_TYPES, SNAPSHOT_AGE, CATALOG_AGE, snapshot_fresh
from .iiko_storefront import published_scope, scope_key
from .models import Category, IikoCatalogItem, IikoCatalogSnapshot, IikoCatalogSyncState, IikoProductMapping, Product

MAPPING = IikoProductMapping


def require(user, model, permission):
    if not permitted(user, model, permission):
        raise PermissionDenied()


def scoped_org(request):
    scope = request.query_params.get("organization")
    if scope is None:
        return None
    try:
        return UUID(scope)
    except ValueError:
        raise ValidationError({"organization": "Tashkilot UUID yaroqsiz."}) from None


def snapshot_info(snapshot):
    if snapshot is None:
        return None
    return {"id": snapshot.pk, "organization_id": snapshot.organization_id,
            "organization_name": snapshot.organization_name, "synchronized_at": snapshot.synchronized_at}


class CatalogItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = IikoCatalogItem
        fields = ("product_uuid", "article", "name", "alternate_name", "group_name",
                  "product_type", "base_price", "sizes", "requires_modifiers")


class MappingSerializer(serializers.ModelSerializer):
    variant_key = serializers.RegexField(r"\A[a-z0-9]+(?:[-_][a-z0-9]+)*\Z", max_length=40, default="default")

    class Meta:
        model = MAPPING
        fields = ("id", "product", "organization_id", "product_uuid", "size_uuid", "variant_key",
                  "is_approved", "approved_by", "approved_at", "review_reason", "catalog_review_reason", "updated_at")
        read_only_fields = ("is_approved", "approved_by", "approved_at", "review_reason", "catalog_review_reason", "updated_at")
        extra_kwargs = {"organization_id": {"read_only": True}}
        # Creation receives organization_id from the server. The database constraint handles races.
        validators = []


class DraftOfferSerializer(serializers.Serializer):
    product_uuid = serializers.UUIDField()
    size_uuid = serializers.UUIDField(required=False, allow_null=True)


class BulkDraftRowSerializer(serializers.Serializer):
    product = serializers.IntegerField(min_value=1)
    product_uuid = serializers.UUIDField()


class BulkDraftSerializer(serializers.Serializer):
    snapshot_id = serializers.IntegerField(min_value=1)
    external_snapshot_id = serializers.IntegerField(min_value=1)
    mappings = BulkDraftRowSerializer(many=True, allow_empty=False, max_length=100)


class DraftImportSerializer(serializers.Serializer):
    external_snapshot_id = serializers.IntegerField(min_value=1)
    category = serializers.PrimaryKeyRelatedField(queryset=Category.objects.all())
    offers = DraftOfferSerializer(many=True, allow_empty=False, max_length=100)


class ApprovalSerializer(serializers.Serializer):
    snapshot_id = serializers.IntegerField(min_value=1, allow_null=True)
    external_snapshot_id = serializers.IntegerField(min_value=1, allow_null=True, required=False)
    updated_at = serializers.DateTimeField()


def validate_selection(item, size_uuid):
    if item is None or item.product_type not in {"DISH", "GOODS"}:
        raise ValidationError({"product_uuid": "Faol katalogdan mahsulot tanlang."})
    size_ids = {size["id"] for size in item.sizes}
    if (size_uuid is not None or size_ids) and str(size_uuid) not in size_ids:
        raise ValidationError({"size_uuid": "Mahsulot uchun yaroqli o‘lcham tanlang."})


def price_mismatch(product, item):
    return item is not None and item.base_price is not None and item.base_price != product.price


def comparison_mismatch(product, item, selection):
    return selection.item.menu_price != product.price if selection.item else price_mismatch(product, item)


def comparison_data(snapshot, external):
    catalog = list(snapshot.items.all()) if snapshot else []
    items = {item.product_uuid: item for item in catalog}
    scope = snapshot or external.snapshot
    mappings = list(MAPPING.objects.filter(organization_id=scope.organization_id, product__iiko_uuid__isnull=True)
                    .order_by("product_id", "variant_key")) if scope else []
    by_product = {}
    for mapping in mappings:
        by_product.setdefault(mapping.product_id, []).append(mapping)
    entries = []
    for row in catalog_candidates(snapshot, catalog):
        product = row["product"]
        if product.iiko_uuid:
            continue
        mapped = by_product.get(product.pk, [])
        if mapped:
            comparisons = [(items.get(mapping.product_uuid), external.selection(mapping.product_uuid, mapping.size_uuid))
                           for mapping in mapped]
        else:
            comparisons = [(item, external.selection(item.product_uuid, size))
                           for item, _ in row["options"]
                           for size in ({record.size_uuid for record in external.products.get(item.product_uuid, ())}
                                        or {None})]
        entries.append({
            **row, "mappings": mapped,
            "price_mismatch": any(comparison_mismatch(product, item, selection) for item, selection in comparisons),
            "missing_external": any(selection.availability == "missing" for _, selection in comparisons),
        })
    return entries, items, mappings


def offered_item(product, item, selection):
    data = external_item_info(selection, product.price, base=item)
    data["can_confirm"] = (
        selection.availability in {"listed", "modifier_review", "zero_price"}
        and selection.item.product_type in {"DISH", "GOODS"}
    ) or (selection.availability == "not_synced" and item is not None and item.product_type in {"DISH", "GOODS"})
    data["price_mismatch"] = comparison_mismatch(product, item, selection)
    return data


def mapped_row(product, mapping, items, external):
    item = items.get(mapping.product_uuid)
    menu_rows = external.products.get(mapping.product_uuid)
    selection = external.selection(mapping.product_uuid, mapping.size_uuid)
    catalog = CatalogItemSerializer(item).data if item else external_catalog_item(menu_rows) if menu_rows else None
    return {
        **MappingSerializer(mapping).data, "catalog_item": catalog,
        "external_sizes": external_sizes(menu_rows) if menu_rows else [],
        "external_default": any(row.size_uuid is None and not row.is_hidden for row in menu_rows or ()),
        "mapping_status": mapping_status(mapping, selection),
        "external": offered_item(product, item, selection),
        "price_mismatch": comparison_mismatch(product, item, selection),
    }


def comparison_row(row, items, external):
    product = row["product"]
    return {
        "product": {
            "id": product.pk, "price": product.price, "status": product.status,
            "iiko_uuid": product.iiko_uuid, "iiko_name": product.iiko_name,
            **{field: getattr(product, field) for field in NAMES},
            "category": {field: getattr(product.category, field) for field in NAMES},
            "subcategory": {field: getattr(product.subcategory, field) for field in NAMES}
            if product.subcategory_id else None,
        },
        "classification": row["classification"], "variant_review": row["variant_review"], "note_uz": row["note_uz"],
        "price_mismatch": row["price_mismatch"], "missing_external": row["missing_external"],
        "mapping_status": "unmapped" if not row["mappings"] else None,
        "candidates": [
            {**CatalogItemSerializer(item).data, "confidence": confidence,
             "external": offered_item(product, item, external.selection(item.product_uuid)),
             "external_sizes": external_sizes(external.products.get(item.product_uuid, ())),
             "external_default": any(row.size_uuid is None and not row.is_hidden
                                     for row in external.products.get(item.product_uuid, ()))}
            for item, confidence in row["options"]
        ],
        "mappings": [mapped_row(product, mapping, items, external) for mapping in row["mappings"]],
    }


class IikoAdminView(viewsets.ViewSet):
    authentication_classes = (SessionAuthentication,)
    renderer_classes = (JSONRenderer,)

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        if request.method == "POST" and self.action in {"import_drafts", "bulk_drafts"} and (
            IikoCatalogSyncState.objects.filter(storefront_import_enabled=True).exists()
        ):
            raise PermissionDenied("iiko katalogi avtomatik import qilinadi.")
        model = IikoCatalogSnapshot if self.action in {
            "catalog", "synchronize", "external_catalog", "synchronize_external",
            "storefront", "sync_storefront", "publish_storefront",
        } else MAPPING
        require(request.user, model, "view")

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Cache-Control"] = "no-store"
        return response

    @action(detail=False)
    def storefront(self, request):
        try:
            scope = external_scope()
        except IikoError:
            scope = None
        imported = Product.objects.none()
        catalog = external = state = None
        active_scope = published_scope()
        if scope:
            key = scope_key(scope)
            catalog = active_catalog(scope["organization_id"])
            external = active_external_menu(scope["organization_id"])
            state = IikoCatalogSyncState.objects.filter(pk=key).first()
            imported = Product.objects.filter(iiko_scope=key)
        listed = imported.filter(iiko_available=True)
        external_products = external.items.order_by().values("product_uuid").distinct().count() if external else 0
        return Response({
            "imported_products": imported.count(),
            "categories": imported.order_by().values("category_id").distinct().count(),
            "variants": external.items.filter(product_uuid__in=imported.values("iiko_uuid"))
                .order_by().values("product_uuid", "size_uuid").distinct().count() if external else 0,
            "listed_products": listed.count(),
            "unavailable_products": imported.filter(iiko_available=False).count(),
            "prepared_public": listed.filter(status=Product.Status.PUBLIC).count(),
            "external_products": external_products,
            "public_source": "iiko" if active_scope else "legacy",
            "can_publish": bool(request.user.is_superuser and state and state.storefront_import_enabled
                                and not active_scope and external_products),
            "snapshot": snapshot_info(catalog),
            "external_snapshot": external_snapshot_info(external),
            "catalog_fresh": snapshot_fresh(catalog, CATALOG_AGE),
            "external_fresh": snapshot_fresh(external, SNAPSHOT_AGE),
            "sync_result": state.result if state else None,
            "last_attempt_at": state.last_attempt_at if state else None,
            "retry_at": state.retry_at if state else None,
        })

    @action(detail=False, methods=["post"], url_path="sync-storefront")
    def sync_storefront(self, request):
        require(request.user, IikoCatalogSnapshot, "add")
        output = StringIO()
        try:
            call_command("sync_iiko_snapshots", stdout=output)
        except CommandError:
            return Response(status=502)
        if not output.getvalue().startswith("iiko_sync result=success "):
            return Response(status=409)
        return self.storefront(request)

    @action(detail=False, methods=["post"], url_path="publish-storefront")
    def publish_storefront(self, request):
        if not request.user.is_superuser:
            raise PermissionDenied()
        values = serializers.Serializer(data=request.data)
        values.fields["expected_products"] = serializers.IntegerField(min_value=1)
        values.fields["confirm"] = serializers.ChoiceField(choices=["publish"])
        values.is_valid(raise_exception=True)
        try:
            call_command("iiko_storefront", "publish", expected_products=values.validated_data["expected_products"],
                         stdout=StringIO())
        except CommandError:
            return Response(status=409)
        return self.storefront(request)

    @action(detail=False)
    def catalog(self, request):
        snapshot = active_catalog(scoped_org(request))
        if snapshot is None:
            return Response({"snapshot": None, "items": [], "total": 0})
        q = request.query_params.get("q", "").strip()[:160]
        pager = serializers.IntegerField(min_value=1, max_value=10000)
        page = pager.run_validation(request.query_params.get("page", 1))
        items = snapshot.items.all()
        if q:
            term = Q(name__icontains=q) | Q(alternate_name__icontains=q) | Q(article__icontains=q) | Q(group_name__icontains=q)
            try:
                term |= Q(product_uuid=UUID(q))
            except ValueError:
                pass
            items = items.filter(term)
        start = (page - 1) * 30
        return Response({"snapshot": snapshot_info(snapshot), "total": items.count(),
                         "items": CatalogItemSerializer(items[start:start + 30], many=True).data})

    @action(detail=False, methods=["post"])
    def synchronize(self, request):
        require(request.user, IikoCatalogSnapshot, "add")
        org = scoped_org(request)
        current = active_catalog(org)
        try:
            snapshot = synchronize_catalog(organization_id=org or (current.organization_id if current else None))
        except IikoError:
            return Response({"detail": "Katalog yangilanmadi. Oxirgi faol nusxa saqlandi."}, status=502)
        return Response(snapshot_info(snapshot), status=201)

    @action(detail=False, url_path="external-catalog")
    def external_catalog(self, request):
        snapshot = active_external_menu(scoped_org(request))
        index = ExternalMenuIndex(snapshot)
        query = request.query_params.get("q", "").strip().casefold()[:160]
        pager = serializers.IntegerField(min_value=1, max_value=10000)
        page = pager.run_validation(request.query_params.get("page", 1))
        rows = [
            {**external_catalog_item(items), "external_sizes": external_sizes(items),
             "external": external_item_info(index.selection(product_uuid)),
             "external_default": any(row.size_uuid is None and not row.is_hidden for row in items)}
            for product_uuid, items in index.products.items()
            if not query or query == str(product_uuid) or any(
                query in value.casefold()
                for item in items for value in (item.name, item.article, item.sku, item.category_name)
            )
        ]
        start = (page - 1) * 30
        return Response({"snapshot": external_snapshot_info(snapshot), "total": len(rows), "items": rows[start:start + 30]})

    @action(detail=False, methods=["get", "post"], url_path="import-drafts")
    def import_drafts(self, request):
        require(request.user, Product, "add")
        require(request.user, MAPPING, "add")
        if request.method == "GET":
            catalog, external = self.comparison_scope(request)
            if not snapshot_fresh(catalog, CATALOG_AGE) or not snapshot_fresh(external.snapshot, SNAPSHOT_AGE):
                return Response({"items": []})
            existing, by_uuid = import_scope(catalog, external)
            rows = [
                {"product_uuid": uid, "size_uuid": offer.size_uuid, "name": offer.name,
                 "article": offer.article, "size_name": offer.size_name, "menu_price": offer.menu_price}
                for uid, offers in by_uuid.items() if uid not in existing for offer in offers
            ]
            return Response({"external_snapshot_id": external.snapshot.pk,
                             "items": sorted(rows, key=lambda row: row["name"].casefold())})

        serializer = DraftImportSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        values = serializer.validated_data
        catalog, external = self.comparison_scope(request)
        if not external.snapshot:
            raise ValidationError({"detail": "Avval faol External Menu yuklang."})
        with catalog_transaction(external.snapshot.organization_id):
            catalog, external = self.comparison_scope(request)
            if (not snapshot_fresh(catalog, CATALOG_AGE) or not snapshot_fresh(external.snapshot, SNAPSHOT_AGE)
                    or external.snapshot.pk != values["external_snapshot_id"]):
                return Response({"detail": "Tashqi menyu yangilangan yoki eskirgan."}, status=409)
            existing, by_uuid = import_scope(catalog, external)
            # Resolve the whole batch against the current snapshots before writing.
            requested = {}
            for row in values["offers"]:
                uid, size = row["product_uuid"], row.get("size_uuid")
                if uid in requested and requested[uid] != size:
                    raise ValidationError({"offers": "Bitta mahsulot uchun bitta boshlang‘ich variant tanlang."})
                requested[uid] = size
            created, skipped = [], []
            for uid, size in requested.items():
                if uid in existing:
                    skipped.append(uid)
                    continue
                offer = next((item for item in by_uuid.get(uid, ()) if item.size_uuid == size), None)
                if not offer:
                    raise ValidationError({"offers": "External Menu taklifi importga yaroqsiz."})
                product = Product.objects.create(category=values["category"], price=0, name_uz=offer.name[:160])
                MAPPING.objects.create(product=product, organization_id=external.snapshot.organization_id,
                                       product_uuid=uid, size_uuid=size)
                created.append(product.pk)
        return Response({"created": created, "skipped": skipped}, status=201 if created else 200)

    @action(detail=False, methods=["post"], url_path="synchronize-external")
    def synchronize_external(self, request):
        require(request.user, IikoCatalogSnapshot, "add")
        organization = scoped_org(request)
        try:
            snapshot, created = synchronize_external_menu(organization_id=organization)
        except IikoError:
            return Response({"detail": "External Menu yangilanmadi. Oxirgi faol nusxa saqlandi."}, status=502)
        return Response(external_snapshot_info(snapshot), status=201 if created else 200)

    def comparison_scope(self, request):
        organization = scoped_org(request)
        external = ExternalMenuIndex(active_external_menu(organization))
        snapshot = active_catalog(organization or (external.snapshot.organization_id if external.snapshot else None))
        return snapshot, external

    @action(detail=False)
    def candidates(self, request):
        snapshot, external = self.comparison_scope(request)
        rows, items, _ = comparison_data(snapshot, external)
        q = request.query_params.get("q", "").strip().casefold()[:160]
        if q:
            rows = [row for row in rows if matches_search(q, row, items, external)]
        return Response({"snapshot": snapshot_info(snapshot), "external_snapshot": external_snapshot_info(external.snapshot),
                         "results": [comparison_row(row, items, external) for row in rows]})

    @action(detail=False)
    def statistics(self, request):
        snapshot, external = self.comparison_scope(request)
        rows, items, mappings = comparison_data(snapshot, external)
        approved = sum(mapping_status(mapping, external.selection(mapping.product_uuid, mapping.size_uuid)) == "confirmed"
                       for mapping in mappings)
        return Response({
            "snapshot": snapshot_info(snapshot), "external_snapshot": external_snapshot_info(external.snapshot),
            "total_local": len(rows), "total_iiko": len(items), "total_external": len(external.products),
            "approved": approved, "pending": len(mappings) - approved,
            "catalog_fresh": snapshot_fresh(snapshot, CATALOG_AGE),
            "external_fresh": snapshot_fresh(external.snapshot, SNAPSHOT_AGE),
            "unmatched": sum(row["classification"] == "unmatched" and not row["mappings"] for row in rows),
            "price_mismatches": sum(row["price_mismatch"] for row in rows),
        })

    @action(detail=False, url_path="price-mismatches")
    def price_mismatches(self, request):
        snapshot, external = self.comparison_scope(request)
        rows, items, _ = comparison_data(snapshot, external)
        return Response([comparison_row(row, items, external) for row in rows if row["price_mismatch"]])

    @action(detail=False, methods=["post"], url_path="bulk-drafts")
    def bulk_drafts(self, request):
        require(request.user, MAPPING, "add")
        serializer = BulkDraftSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        values = serializer.validated_data
        catalog, external = self.comparison_scope(request)
        if not catalog or not external.snapshot:
            raise ValidationError({"detail": "Avval faol katalogni yuklang."})
        with catalog_transaction(catalog.organization_id):
            catalog, external = self.comparison_scope(request)
            if (not snapshot_fresh(catalog, CATALOG_AGE) or not snapshot_fresh(external.snapshot, SNAPSHOT_AGE)
                    or (catalog.pk, external.snapshot.pk) != (values["snapshot_id"], values["external_snapshot_id"])):
                return Response({"detail": "Katalog yangilangan yoki eskirgan."}, status=409)
            rows, _, _ = comparison_data(catalog, external)
            by_product = {row["product"].pk: row for row in rows}
            created, skipped = [], []
            for entry in values["mappings"]:
                local_id, uid = entry["product"], entry["product_uuid"]
                row = by_product.get(local_id)
                if not row or not is_simple_match(row, uid, external):
                    raise ValidationError({"mappings": "Bitta aniq va variantsiz iiko nomzodini tanlang."})
                if row["mappings"] or local_id in created:
                    skipped.append(local_id)
                    continue
                MAPPING.objects.create(product_id=local_id, organization_id=catalog.organization_id, product_uuid=uid)
                created.append(local_id)
        return Response({"created": created, "skipped": skipped}, status=201 if created else 200)

    @action(detail=False, methods=["post"], url_path="mappings")
    def create_mapping(self, request):
        require(request.user, MAPPING, "add")
        catalog, external = self.comparison_scope(request)
        snapshot = catalog or external.snapshot
        if snapshot is None:
            raise ValidationError({"detail": "Avval faol katalogni yuklang."})
        return self.save_mapping(request, snapshot.organization_id)

    @action(detail=False, methods=["patch"], url_path=r"mappings/(?P<mapping_id>\d+)")
    def edit_mapping(self, request, mapping_id):
        require(request.user, MAPPING, "change")
        mapping = self.get_mapping(mapping_id, scoped_org(request))
        return self.save_mapping(request, mapping.organization_id, mapping_id)

    @action(detail=False, methods=["post"], url_path=r"mappings/(?P<mapping_id>\d+)/(?P<decision>approve|revoke)")
    def decide(self, request, mapping_id, decision):
        require(request.user, MAPPING, "approve")
        organization = self.get_mapping(mapping_id, scoped_org(request)).organization_id
        version = ApprovalSerializer(data=request.data) if decision == "approve" else None
        if version is not None:
            version.is_valid(raise_exception=True)
        with catalog_transaction(organization):
            mapping = self.get_mapping(mapping_id, organization, lock=True)
            if mapping.product.iiko_uuid or mapping.product.status == Product.Status.ARCHIVED:
                raise PermissionDenied("Avtomatik yoki arxivlangan bog‘lanish o‘zgartirilmaydi.")
            if version is not None:
                snapshot = active_catalog(organization)
                external = ExternalMenuIndex(active_external_menu(organization))
                if ((snapshot.pk if snapshot else None) != version.validated_data["snapshot_id"]
                        or (external.snapshot.pk if external.snapshot else None) != version.validated_data.get("external_snapshot_id")
                        or mapping.updated_at != version.validated_data["updated_at"]):
                    return Response({"detail": "Katalog yoki bog‘lash yangilangan."}, status=409)
                if external.snapshot:
                    selection = external.selection(mapping.product_uuid, mapping.size_uuid)
                    if not selection.digest or selection.item.product_type not in {"DISH", "GOODS"}:
                        raise ValidationError({"product_uuid": "External Menu pozitsiyasini tekshiring."})
                    mapping.approved_external_digest = selection.digest
                else:
                    item = snapshot.items.filter(product_uuid=mapping.product_uuid).first() if snapshot else None
                    validate_selection(item, mapping.size_uuid)
                    mapping.approved_external_digest = ""
                mapping.is_approved = True
                mapping.approved_by = request.user
                mapping.approved_at = timezone.now()
                mapping.review_reason = ""
                mapping.catalog_review_reason = ""
            else:
                mapping.reset_approval(MAPPING.ReviewReason.REVOKED)
            mapping.save()
        return Response(MappingSerializer(mapping).data)

    def get_mapping(self, pk, organization, *, lock=False):
        queryset = MAPPING.objects.filter(pk=pk)
        if organization:
            queryset = queryset.filter(organization_id=organization)
        if lock:
            queryset = queryset.select_for_update()
        mapping = queryset.first()
        if mapping is None:
            raise NotFound()
        return mapping

    def save_mapping(self, request, organization, mapping_id=None):
        with catalog_transaction(organization):
            existing = self.get_mapping(mapping_id, organization, lock=True) if mapping_id else None
            serializer = MappingSerializer(existing, data=request.data, partial=existing is not None)
            serializer.is_valid(raise_exception=True)
            values = serializer.validated_data
            if existing and "product" in values and values["product"].pk != existing.product_id:
                raise ValidationError({"product": "Bog‘lashning lokal mahsulotini o‘zgartirib bo‘lmaydi."})
            chosen = values.get("product_uuid", existing.product_uuid if existing else None)
            size = values.get("size_uuid", existing.size_uuid if existing else None)
            snapshot = active_catalog(organization)
            item = snapshot.items.filter(product_uuid=chosen).first() if snapshot else None
            external = ExternalMenuIndex(active_external_menu(organization))
            offers = external.products.get(chosen)
            if offers and any(offer.product_type in {"DISH", "GOODS"} for offer in offers):
                if not any(offer.size_uuid == size for offer in offers):
                    raise ValidationError({"size_uuid": "External Menu uchun yaroqli o‘lcham tanlang."})
            else:
                validate_selection(item, size)
            product = values["product"] if existing is None else existing.product
            if product.iiko_uuid or product.status == Product.Status.ARCHIVED:
                raise PermissionDenied("Avtomatik yoki arxivlangan bog‘lanish o‘zgartirilmaydi.")
            variant = values.get("variant_key", existing.variant_key if existing else "default")
            duplicates = MAPPING.objects.filter(organization_id=organization, product=product, variant_key=variant)
            if duplicates.exclude(pk=existing.pk if existing else None).exists():
                return Response({"detail": "Bu variant uchun bog‘lash mavjud."}, status=409)
            try:
                with transaction.atomic():
                    serializer.save(organization_id=organization)
            except IntegrityError as error:
                diag = getattr(error.__cause__, "diag", None)
                if getattr(diag, "constraint_name", None) != "iiko_unique_local_variant":
                    raise
                return Response({"detail": "Bu variant uchun bog‘lash mavjud."}, status=409)
        return Response(serializer.data, status=200 if existing else 201)


def is_simple_match(row, uid, external):
    return (row["classification"] == "exact" and not row["variant_review"] and len(row["options"]) == 1
            and row["options"][0][0].product_uuid == uid and external.selection(uid).availability == "listed")


def import_scope(catalog, external):
    rows, items, mappings = comparison_data(catalog, external)
    existing = {mapping.product_uuid for mapping in mappings}
    existing.update(item.product_uuid for row in rows for item, _ in row["options"])
    by_uuid = {
        uid: [offer for offer in offers if not offer.is_hidden and offer.product_type in ORDERABLE_TYPES]
        for uid, offers in external.products.items() if uid in items and items[uid].product_type in ORDERABLE_TYPES
    }
    return existing, by_uuid


def matches_search(query, row, items, external):
    product = row["product"]
    names = [getattr(product, field) for field in NAMES]
    names.extend(getattr(product.category, field) for field in NAMES)
    if product.subcategory_id:
        names.extend(getattr(product.subcategory, field) for field in NAMES)
    if query == str(product.pk) or any(query in name.casefold() for name in names):
        return True
    compared = [item for item, _ in row["options"]]
    compared.extend(items.get(mapping.product_uuid) for mapping in row["mappings"])
    return any(
        query == str(item.product_uuid)
        or any(query in value.casefold() for value in (item.article, item.name, item.alternate_name))
        for item in compared if item
    ) or any(
        query == str(key)
        or any(query in value.casefold() for value in (offer.article, offer.sku, offer.name))
        for key in {item.product_uuid for item, _ in row["options"]} | {m.product_uuid for m in row["mappings"]}
        for offer in external.products.get(key, ())
    )
