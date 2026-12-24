from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from menu.iiko import IikoError
from menu.iiko_catalog import catalog_sync_lock, catalog_transaction
from menu.iiko_external_menu import active_external_menu, external_scope
from menu.iiko_pricing import SNAPSHOT_AGE, current_pricing, eligible_storefront_products, snapshot_fresh
from menu.iiko_storefront import scope_key, sync_storefront
from menu.models import LANGUAGES, IikoCatalogSyncState, Product


def complete_editorial(product):
    return all(getattr(product, f"{field}_{language}").strip()
               for field in ("name", "description") for language in LANGUAGES)


class Command(BaseCommand):
    help = "Prepare or switch the iiko storefront, or publish selected drafts."

    def add_arguments(self, parser):
        parser.add_argument("action", choices=("prepare", "publish", "publish-drafts"))
        parser.add_argument("--expected-products", type=int)
        parser.add_argument("--publish-eligible", action="store_true")
        parser.add_argument("--dry-run", action="store_true")
        parser.add_argument("--product-id", action="append", type=int, default=[])

    def handle(self, *args, action, expected_products, publish_eligible, dry_run, product_id, **options):
        if (action != "publish" and publish_eligible) or (action == "prepare" and dry_run):
            raise CommandError("These options are only available for publishing.")
        if action != "publish-drafts" and (product_id or expected_products is None):
            raise CommandError("Provide --expected-products. --product-id is only for publish-drafts.")
        if action == "publish-drafts" and not dry_run and not product_id:
            raise CommandError("Use --dry-run to list eligible drafts or select explicit --product-id values.")
        try:
            scope = external_scope()
        except IikoError as error:
            raise CommandError("Configure the External Menu first.") from error
        with catalog_sync_lock() as acquired:
            if not acquired:
                raise CommandError("A catalog sync is in progress.")
            with catalog_transaction(scope["organization_id"]):
                snapshot = active_external_menu(scope["organization_id"])
                if not snapshot_fresh(snapshot, SNAPSHOT_AGE):
                    raise CommandError("Refresh the External Menu first.")
                count = snapshot.items.order_by().values("product_uuid").distinct().count()
                if count < 1 or (expected_products is not None and count != expected_products):
                    raise CommandError(f"Expected {expected_products} iiko products, found {count}.")
                key = scope_key(scope)
                if action == "prepare":
                    state, _ = IikoCatalogSyncState.objects.get_or_create(
                        scope=key, defaults={"last_attempt_at": timezone.now(), "result": "storefront"},
                    )
                    state.storefront_import_enabled = True
                    state.save(update_fields=("storefront_import_enabled",))
                    sync_storefront(snapshot)
                    self.stdout.write(f"Prepared {count} products.")
                    return
                state = IikoCatalogSyncState.objects.filter(scope=key, storefront_import_enabled=True).first()
                if action == "publish-drafts":
                    if not state or not state.storefront_published_at:
                        raise CommandError("The iiko storefront must already be public.")
                    self.publish_drafts(key, set(product_id), dry_run)
                    return
                if state and state.storefront_published_at:
                    self.stdout.write("iiko storefront is already public.")
                    return
                if IikoCatalogSyncState.objects.filter(storefront_published_at__isnull=False).exists():
                    raise CommandError("An iiko storefront is already public.")
                if state is None or any(getattr(settings, flag) for flag in (
                    "SHOPPING_CART_ENABLED", "CHECKOUT_ENABLED", "ORDER_SUBMISSION_ENABLED",
                )):
                    raise CommandError("Prepare the storefront and turn all three ordering flags off.")
                catalog, external = current_pricing()
                if not catalog:
                    raise CommandError("Refresh the iiko nomenclature before switching.")
                products = list(Product.objects.select_for_update().filter(iiko_scope=key).order_by("pk"))
                if publish_eligible:
                    eligible, excluded = eligible_storefront_products(products, catalog, external)
                    public = [product for product in eligible if complete_editorial(product)]
                    if len(public) != len(eligible):
                        excluded["editorial_incomplete"] = len(eligible) - len(public)
                    for reason, total in sorted(excluded.items()):
                        self.stdout.write(f"Excluded {reason}: {total}")
                else:
                    public = [row for row in products if row.iiko_available and row.status == Product.Status.PUBLIC]
                if not public or not all(complete_editorial(product) for product in public):
                    raise CommandError("Select public products and complete their names and descriptions.")
                self.stdout.write(f"Eligible for public menu: {len(public)}; standard placeholders: {sum(not row.cover for row in public)}.")
                if dry_run:
                    return
                if publish_eligible:
                    ids = [row.pk for row in public]
                    Product.objects.filter(pk__in=ids).exclude(status=Product.Status.PUBLIC).update(status=Product.Status.PUBLIC)
                    Product.objects.filter(iiko_scope=key, status=Product.Status.PUBLIC).exclude(pk__in=ids).update(
                        status=Product.Status.DRAFT,
                    )
                archived = Product.objects.filter(iiko_scope="").exclude(status=Product.Status.ARCHIVED).update(
                    status=Product.Status.ARCHIVED,
                )
                state.storefront_published_at = timezone.now()
                state.save(update_fields=("storefront_published_at",))
                self.stdout.write(f"Published iiko storefront. Archived {archived} legacy products.")

    def publish_drafts(self, scope, selected_ids, dry_run):
        catalog, external = current_pricing()
        if not catalog:
            raise CommandError("Refresh the iiko nomenclature before publishing drafts.")
        drafts = Product.objects.select_for_update().filter(iiko_scope=scope, status=Product.Status.DRAFT)
        if selected_ids:
            drafts = drafts.filter(pk__in=selected_ids)
        eligible, excluded = eligible_storefront_products(list(drafts.order_by("pk")), catalog, external)
        ids = {product.pk for product in eligible}
        for product in eligible:
            self.stdout.write(f"{product.pk}: {product.iiko_name}")
        for reason, total in sorted(excluded.items()):
            self.stdout.write(f"Excluded {reason}: {total}")
        if dry_run:
            return
        if ids != selected_ids:
            raise CommandError(f"Not eligible as drafts: {', '.join(map(str, sorted(selected_ids - ids)))}.")
        drafts.filter(pk__in=ids).update(status=Product.Status.PUBLIC)
        self.stdout.write(f"Published {len(ids)} selected drafts.")
