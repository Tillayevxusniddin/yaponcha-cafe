from datetime import timedelta

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from menu.iiko import IikoClient, IikoError, IikoRateLimited
from menu.iiko_catalog import activate_catalog, active_catalog, catalog_sync_lock, fetch_pages, load_catalog
from menu.iiko_external_menu import activate_external_menu, external_scope, load_external_menu
from menu.iiko_storefront import scope_key as sync_scope
from menu.models import IikoCatalogSyncState, Product


class Command(BaseCommand):
    help = "Fetch and atomically activate both iiko catalogs without changing approvals."

    def add_arguments(self, parser):
        parser.add_argument("--scheduled", action="store_true", help="Refresh External Menu between full nomenclature refreshes.")

    def handle(self, *args, **options):
        with catalog_sync_lock() as acquired:
            if not acquired:
                self.stdout.write("iiko_sync result=skipped_busy")
                return
            started = timezone.now()
            try:
                scope = external_scope()
            except IikoError:
                raise CommandError("iiko_sync result=invalid_scope") from None
            state, _ = IikoCatalogSyncState.objects.get_or_create(
                scope=sync_scope(scope), defaults={"last_attempt_at": started, "result": "started"},
            )
            if state.retry_at and state.retry_at > started:
                self.stdout.write(f"iiko_sync result=deferred retry_at={state.retry_at.isoformat()}")
                return
            snapshot = active_catalog(scope["organization_id"])
            last_full = state.last_full_attempt_at or (snapshot.synchronized_at if snapshot else None)
            full = not options["scheduled"] or not last_full or started - last_full >= timedelta(minutes=65)
            if not full and not snapshot:
                self.stdout.write("iiko_sync result=waiting_for_catalog")
                return
            state.last_attempt_at, state.result = started, "started"
            if full:
                state.last_full_attempt_at = started
            state.save(update_fields=("last_attempt_at", "last_full_attempt_at", "result"))
            try:
                client = IikoClient(lambda *_: None, timeout=10)
                if full:
                    products = fetch_pages(client.catalog_products, "items", "productId")
                    catalog = load_catalog(client, scope["organization_id"], products=products)
                    external = load_external_menu(client, scope, nomenclature=products, organization_verified=True)
                else:
                    products = {row.product_uuid: row for row in snapshot.items.all()}
                    external = load_external_menu(client, scope, nomenclature=products)
                    if state.storefront_published_at:
                        offered = {offer.product_uuid for offer in external[1]}
                        known = Product.objects.filter(iiko_scope=state.scope, iiko_uuid__in=offered)
                        if offered.difference(known.values_list("iiko_uuid", flat=True)):
                            # Verify new listings before importing them, even between full refreshes.
                            full = True
                            state.last_full_attempt_at = started
                            state.save(update_fields=("last_full_attempt_at",))
                            products = fetch_pages(client.catalog_products, "items", "productId")
                            catalog = load_catalog(client, scope["organization_id"], products=products)
                            external = load_external_menu(client, scope, nomenclature=products, organization_verified=True)
                with transaction.atomic():
                    if full:
                        snapshot = activate_catalog(started, *catalog, preserve_approvals=True)
                    menu, _ = activate_external_menu(started, scope, *external, require_latest=True)
                    if full:
                        state.last_success_at = menu.synchronized_at
                    state.result, state.retry_at, state.rate_limit_count = "success", None, 0
                    state.save(update_fields=("last_success_at", "result", "retry_at", "rate_limit_count"))
            except IikoRateLimited as exc:
                state.rate_limit_count = min(6, state.rate_limit_count + 1)
                seconds = max(300 * 2 ** (state.rate_limit_count - 1), exc.retry_after or 0)
                state.retry_at = timezone.now() + timedelta(seconds=seconds)
                state.result = "rate_limited"
                state.save(update_fields=("result", "retry_at", "rate_limit_count"))
                raise CommandError(f"iiko_sync result=rate_limited retry_at={state.retry_at.isoformat()}") from None
            except Exception as exc:
                state.result = "failed"
                state.save(update_fields=("result",))
                raise CommandError(f"iiko_sync result=failed category={type(exc).__name__}") from None
        self.stdout.write(f"iiko_sync result=success mode={'paired' if full else 'external'} at={menu.synchronized_at.isoformat()} "
                          f"catalog={snapshot.pk} external_menu={menu.pk}")
