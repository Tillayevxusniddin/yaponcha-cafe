from uuid import UUID

from django.core.management.base import BaseCommand, CommandError
from django.db.models import F, Q
from django.utils import timezone

from menu.iiko import IikoClient, IikoError, IikoRateLimited
from menu.models import IikoTableReservation, Order, OrderRateBucket
from menu.order_service import STALE_ATTEMPT, reconcile, review_confirmed_reservation


def clean_reservations(now, *, client=None):
    open_states = (Order.Status.PENDING, Order.Status.SUBMITTING, Order.Status.PROCESSING, Order.Status.UNKNOWN)
    expired, _ = IikoTableReservation.objects.filter(
        protected=False, expires_at__lte=now,
    ).exclude(attempt_uuid__in=Order.objects.filter(status__in=open_states).values("order_uuid")).delete()
    reservations = IikoTableReservation.objects.filter(protected=True, expires_at__lte=now)
    ids = list(Order.objects.filter(status=Order.Status.CONFIRMED,
                                    order_uuid__in=reservations.values("attempt_uuid"))
               .order_by("created_at").values_list("pk", flat=True)[:25])
    released = errors = 0
    for order_id in ids:
        try:
            client = client if client is not None else IikoClient(lambda *_: None, timeout=3)
            released += review_confirmed_reservation(order_id, now, client=client)
        except IikoRateLimited:
            errors += 1
            break
        except IikoError:
            errors += 1
    return expired, released, errors


class Command(BaseCommand):
    help = "Read iiko status for unresolved website orders and clean safe reservations."

    def add_arguments(self, parser):
        parser.add_argument("--confirmed-order", type=UUID, help="Check this confirmed website order UUID and update its reservation when safe.")

    def handle(self, *args, **options):
        now = timezone.now()
        if options["confirmed_order"]:
            order_id = Order.objects.filter(status=Order.Status.CONFIRMED,
                                            order_uuid=options["confirmed_order"]).values_list("pk", flat=True).first()
            if order_id is None:
                raise CommandError("Tasdiqlangan buyurtma topilmadi.")
            try:
                released = review_confirmed_reservation(order_id, now)
            except IikoError:
                raise CommandError("POS dalili tasdiqlanmadi. Rezervatsiya himoyalangan.") from None
            self.stdout.write(f"reservation_released_to_grace={released}")
            return
        OrderRateBucket.objects.filter(expires_at__lte=now).delete()
        stale = now - STALE_ATTEMPT
        orders = Order.objects.filter(
            Q(status=Order.Status.PENDING, created_at__lte=stale)
            | Q(status=Order.Status.SUBMITTING, submitted_at__lte=stale)
            | (Q(status__in=(Order.Status.PROCESSING, Order.Status.UNKNOWN))
               & (Q(next_check_at__isnull=True) | Q(next_check_at__lte=now))
               & (Q(reconcile_lease_until__isnull=True) | Q(reconcile_lease_until__lte=now)))
        )
        ids = list(orders.order_by(F("next_check_at").asc(nulls_first=True), "created_at")
                   .values_list("pk", flat=True)[:25])
        checked = unknown = 0
        rate_limited = False
        for order_id in ids:
            order = reconcile(order_id)
            checked += 1
            unknown += order.status == Order.Status.UNKNOWN
            if getattr(order, "reconcile_rate_limited", False):
                rate_limited = True
                break
        expired, released, errors = clean_reservations(now)
        self.stdout.write(f"iiko_reconcile checked={checked} unknown={unknown} rate_limited={rate_limited} expired={expired} "
                          f"occupancy_verified={released} occupancy_errors={errors}")
