from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from menu.cart import require_live_terminal
from menu.iiko_pricing import CATALOG_AGE, SNAPSHOT_AGE
from menu.iiko import IikoClient, IikoError
from menu.iiko_catalog import active_catalog, catalog_uuid
from menu.iiko_external_menu import active_external_menu, external_scope
from menu.models import IikoCatalogSyncState, IikoTableReservation, Order
from menu.order_security import current_policy, location_configured, pin_status
from menu.order_service import submission_enabled
from .sync_iiko_snapshots import sync_scope


class Command(BaseCommand):
    help = "Report catalog freshness, order backlog and access policy; terminal check is optional."

    def add_arguments(self, parser):
        parser.add_argument("--check-terminal", action="store_true", help="Check terminal availability via read-only iiko API.")

    def handle(self, *args, **options):
        try:
            menu = active_external_menu()
            state = IikoCatalogSyncState.objects.filter(scope=sync_scope(external_scope())).first()
        except IikoError:
            raise CommandError("iiko_readiness invalid_menu_scope") from None
        catalog = active_catalog(menu.organization_id) if menu else None
        last_sync = menu.synchronized_at if menu else None
        catalog_stale = not catalog or timezone.now() - catalog.synchronized_at > CATALOG_AGE
        unknown = Order.objects.filter(status=Order.Status.UNKNOWN).count()
        stale = not last_sync or timezone.now() - last_sync > SNAPSHOT_AGE
        self.stdout.write(f"iiko_readiness ordering={submission_enabled()} catalog={bool(catalog)} catalog_stale={catalog_stale} "
                          f"last_external_sync={last_sync} stale={stale} unknown={unknown} "
                          f"sync_result={state.result if state else None} "
                          f"last_paired_sync={state.last_success_at if state else None} "
                          f"sync_retry_at={state.retry_at if state else None}")
        now = timezone.now()
        policy = current_policy()
        pin = pin_status(policy, now)
        configured = location_configured(policy)
        protected = IikoTableReservation.objects.filter(protected=True, expires_at__lte=now - timedelta(minutes=5)).count()
        self.stdout.write(f"iiko_security pin={pin} pin_expires_at={policy.pin_expires_at if policy else None} "
                          f"geolocation_configured={configured} overdue_protected={protected}")
        terminal_ok = None
        if options["check_terminal"]:
            try:
                require_live_terminal(external_scope()["organization_id"], catalog_uuid(settings.SHOPPING_CART_TERMINAL_GROUP_ID),
                                      IikoClient(lambda *_: None, timeout=3))
                terminal_ok = True
            except (IikoError, ValueError):
                terminal_ok = False
            self.stdout.write(f"iiko_terminal alive={terminal_ok}")
        if catalog_stale or stale or not configured or pin != "active" or terminal_ok is False:
            raise CommandError("iiko readiness tekshiruvi muvaffaqiyatsiz.")
