from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import Mock, patch
from uuid import UUID, uuid4

from django.db import connections
from django.test import TransactionTestCase, override_settings

from .iiko import IikoError
from .iiko_tables import NoAvailableTables, reserve_table, table_availability
from .models import IikoTableReservation
from .test_cart import TERMINAL
from .test_iiko_external_menu import MENU_ID
from .test_iiko_mapping import ORG

TABLES = [UUID(int=901), UUID(int=902), UUID(int=903)]


def order(table, status="New"):
    return {"organizationId": str(ORG), "creationStatus": "Success", "order": {
        "tableIds": [str(table)], "terminalGroupId": str(TERMINAL), "status": status,
    }}


def remote(*orders):
    client = Mock()
    client.terminal_groups.return_value = {"terminalGroups": [{"organizationId": str(ORG), "items": [
        {"id": str(TERMINAL)},
    ]}]}
    client.restaurant_sections.return_value = {"restaurantSections": [
        {"terminalGroupId": str(TERMINAL), "tables": [
            {"id": str(table), "name": str(number), "number": number, "isDeleted": number == 3}
            for number, table in enumerate(TABLES, 1)
        ]},
    ]}
    client.table_orders.return_value = {"orders": list(orders)}
    return client


@override_settings(IIKO_EXTERNAL_MENU_ID=MENU_ID, IIKO_EXTERNAL_MENU_ORGANIZATION_ID=str(ORG),
                   SHOPPING_CART_TERMINAL_GROUP_ID=str(TERMINAL))
class TableTests(TransactionTestCase):
    def test_random_selection_excludes_deleted_and_preserves_attempt(self):
        client = remote()
        attempt = uuid4()
        with patch("menu.iiko_tables.choice", return_value=TABLES[1]) as pick:
            self.assertEqual(reserve_table(ORG, TERMINAL, attempt, client=client), TABLES[1])
            pick.assert_called_once_with(TABLES[:2])
            self.assertEqual(reserve_table(ORG, TERMINAL, attempt, client=client), TABLES[1])
        self.assertEqual(IikoTableReservation.objects.count(), 1)
        client.create_table_order.assert_not_called()

    def test_single_free_table_then_all_occupied_or_locally_reserved(self):
        client = remote(order(TABLES[0], "Bill"))
        self.assertEqual(reserve_table(ORG, TERMINAL, uuid4(), client=client), TABLES[1])
        with self.assertRaises(NoAvailableTables):
            reserve_table(ORG, TERMINAL, uuid4(), client=client)
        with self.assertRaises(NoAvailableTables):
            reserve_table(ORG, TERMINAL, uuid4(), client=remote(order(TABLES[0]), order(TABLES[1])))

    def test_closed_deleted_do_not_occupy_and_timeout_fails_closed(self):
        client = remote(order(TABLES[0], "Closed"), order(TABLES[1], "Deleted"))
        tables, occupied = table_availability(ORG, TERMINAL, client=client)
        self.assertEqual(set(tables), set(TABLES[:2]))
        self.assertFalse(occupied)
        client.table_orders.side_effect = IikoError("timeout")
        with self.assertRaises(IikoError):
            reserve_table(ORG, TERMINAL, uuid4(), client=client)
        self.assertFalse(IikoTableReservation.objects.exists())

    def test_unknown_order_status_blocks_assignment(self):
        with self.assertRaises(IikoError):
            reserve_table(ORG, TERMINAL, uuid4(), client=remote(order(TABLES[0], "Unknown")))
        self.assertFalse(IikoTableReservation.objects.exists())

    def test_parallel_reservations_get_different_tables(self):
        barrier = Barrier(2)

        def run():
            client = remote()
            def synchronize_reads(*args):
                barrier.wait(timeout=8)
                return {"orders": []}
            client.table_orders.side_effect = synchronize_reads
            try:
                return reserve_table(ORG, TERMINAL, uuid4(), client=client)
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(run) for _ in range(2)]
            self.assertEqual({future.result(timeout=20) for future in futures}, set(TABLES[:2]))
        self.assertEqual(IikoTableReservation.objects.count(), 2)
