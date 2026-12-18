from dataclasses import dataclass
from datetime import timedelta
from secrets import choice
from uuid import UUID

from django.conf import settings
from django.db import connection, transaction
from django.db.models import Q
from django.utils import timezone

from .iiko import IikoClient, IikoError
from .iiko_catalog import catalog_uuid
from .iiko_external_menu import external_scope, object_list
from .models import IikoTableReservation


class NoAvailableTables(IikoError):
    pass


@dataclass(frozen=True)
class Table:
    uuid: UUID
    number: int
    name: str


def table_availability(organization, terminal, *, client=None):
    tables, occupied, _ = table_occupancy(organization, terminal, client=client, track_orders=False)
    return tables, occupied


def table_occupancy(organization, terminal, *, client=None, track_orders=True):
    if organization != external_scope()["organization_id"] or terminal != catalog_uuid(settings.SHOPPING_CART_TERMINAL_GROUP_ID):
        raise IikoError("Stol tekshiruvi konfiguratsiyasi mos emas.")
    client = client if client is not None else IikoClient(lambda *_: None)
    groups = object_list(client.terminal_groups(str(organization)), "terminalGroups")
    if not any(
        catalog_uuid(group.get("organizationId")) == organization
        and any(catalog_uuid(item.get("id")) == terminal for item in object_list(group, "items"))
        for group in groups
    ):
        raise IikoError("Terminal guruhi tashkilotga tegishli ekanligi tasdiqlanmadi.")
    sections = object_list(client.restaurant_sections(str(terminal)), "restaurantSections")
    tables = {}
    for section in sections:
        if catalog_uuid(section.get("terminalGroupId")) != terminal:
            raise IikoError("Restoran bo‘limining terminal guruhi mos emas.")
        for item in object_list(section, "tables"):
            key = catalog_uuid(item.get("id"))
            deleted, number, name = item.get("isDeleted"), item.get("number"), item.get("name")
            if type(deleted) is not bool or type(number) is not int or not isinstance(name, str):
                raise IikoError("Stol ma’lumotlari to‘liq emas.")
            if not deleted:
                table = Table(key, number, name)
                if key in tables and tables[key] != table:
                    raise IikoError("Stol ma’lumotlari ziddiyatli.")
                tables[key] = table
    if not tables:
        return tables, set(), {}
    occupied = set()
    occupants = {}
    orders = object_list(client.table_orders(organization, tables), "orders")
    for entry in orders:
        if catalog_uuid(entry.get("organizationId")) != organization:
            raise IikoError("Buyurtma tashkiloti mos emas.")
        creation = entry.get("creationStatus")
        order = entry.get("order")
        if creation in {"Error", "Cancelled"} and order is None:
            continue
        if creation not in {"Success", "InProgress", "Error", "Cancelled"} or not isinstance(order, dict):
            raise IikoError("Buyurtma holati aniqlanmadi.")
        if order.get("status") in {"Closed", "Deleted"} and creation != "InProgress":
            continue
        if order.get("status") not in {"New", "Bill", "Closed", "Deleted"}:
            raise IikoError("Buyurtma statusi tanilmadi.")
        table_ids = order.get("tableIds")
        if not isinstance(table_ids, list) or not table_ids:
            raise IikoError("Buyurtmaning stollari aniqlanmadi.")
        affected = {catalog_uuid(value) for value in table_ids} & tables.keys()
        if not affected or catalog_uuid(order.get("terminalGroupId")) != terminal:
            raise IikoError("Buyurtma stoli yoki terminal guruhi mos emas.")
        occupied.update(affected)
        if track_orders and creation == "Success":
            occupants[catalog_uuid(entry.get("id"))] = affected
    return tables, occupied, occupants


def reserve_table(organization, terminal, attempt_uuid, *, client=None):
    """Internal Phase 3.3 helper. Checkout validation never calls this."""
    probe_started_at = timezone.now()
    tables, occupied = table_availability(organization, terminal, client=client)
    scope = IikoTableReservation.objects.filter(organization_id=organization, terminal_group_id=terminal)
    lock_key = f"iiko-tables:{organization}:{terminal}"
    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", [lock_key])
        now = timezone.now()
        if now - probe_started_at >= timedelta(minutes=2):
            raise IikoError("Stol bandligi tekshiruvi eskirgan.")
        previous = IikoTableReservation.objects.filter(attempt_uuid=attempt_uuid).first()
        if previous:
            if (previous.organization_id, previous.terminal_group_id) != (organization, terminal):
                raise IikoError("Rezervatsiya tashkiloti yoki terminali mos emas.")
            if (not previous.protected and previous.expires_at <= now) or previous.table_uuid in occupied or previous.table_uuid not in tables:
                raise IikoError("Avvalgi rezervatsiya holatini tekshirish kerak.")
            return previous.table_uuid
        active = set(scope.filter(Q(protected=True) | Q(expires_at__gt=now)).values_list("table_uuid", flat=True))
        available = sorted(tables.keys() - occupied - active)
        if not available:
            raise NoAvailableTables("Bo‘sh stol topilmadi.")
        selected = choice(available)
        scope.filter(table_uuid=selected, protected=False, expires_at__lte=now).delete()
        IikoTableReservation.objects.create(
            organization_id=organization, terminal_group_id=terminal, table_uuid=selected,
            attempt_uuid=attempt_uuid, expires_at=now + timedelta(minutes=2),
        )
        return selected
