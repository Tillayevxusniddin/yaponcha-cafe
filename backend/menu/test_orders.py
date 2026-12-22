from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from unittest.mock import Mock, patch
from uuid import UUID, uuid4

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core import signing
from django.db import connections
from django.test import Client, TransactionTestCase, override_settings
from django.utils import timezone

from .checkout import QUOTE_SALT, CheckoutRejected, validate_checkout
from .iiko import IikoError
from .iiko_catalog import synchronize_catalog
from .iiko_external_menu import ExternalMenuIndex, synchronize_external_menu
from .models import Category, IikoProductMapping, IikoTableReservation, Order, Product
from .order_service import reconcile, submit_order
from .test_cart import TERMINAL
from .test_iiko_external_menu import MENU_ID, external_client, item
from .test_iiko_mapping import ITEM, ORG, local_product, remote_client, remote_product
from .test_iiko_tables import TABLES, order as table_order, remote

S = Order.Status


class OrderFlowFixture:
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        # Any unmocked HTTP transport invocation fails even with local credentials present.
        self.transport = patch("menu.iiko.IikoClient._post", side_effect=AssertionError("Live iiko HTTP forbidden"))
        self.transport.start()
        self.addCleanup(self.transport.stop)
        self.admin = get_user_model().objects.create_superuser("test-order-admin")
        synchronize_catalog(remote_client(remote_product()))
        self.snapshot, _ = synchronize_external_menu(external_client(item(price=50000)))
        category = Category.objects.create(name_uz="UZ", name_ru="RU", name_en="EN", name_ja="JA")
        self.product = local_product(category, "Tea", status=Product.Status.PUBLIC)
        self.mapping = IikoProductMapping.objects.create(
            product=self.product, organization_id=ORG, product_uuid=ITEM,
            is_approved=True, approved_by=self.admin, approved_at=timezone.now(),
            approved_external_digest=ExternalMenuIndex(self.snapshot).selection(ITEM).digest,
        )
        self.iiko = remote()
        self.iiko.terminal_health.return_value = {"isAliveStatus": [
            {"organizationId": str(ORG), "terminalGroupId": str(TERMINAL), "isAlive": True},
        ]}
        self.iiko.stop_lists.return_value = {"terminalGroupStopLists": []}
        self.iiko.command_status.return_value = {"state": "InProgress"}
        self.iiko.order_by_id.return_value = {"orders": []}
        self.iiko.create_table_order.side_effect = self.create_response
        self.data = {"items": [{"product_id": self.product.id, "variant_key": "default", "quantity": 2}],
                     "idempotency_key": uuid4(), "comment": "Test comment"}
        self.data["quote_token"] = signing.dumps(validate_checkout(self.data, client=self.iiko)[-1], salt=QUOTE_SALT)

    def create_response(self, payload):
        return {"correlationId": str(uuid4()), "orderInfo": {
            "id": payload["order"]["id"], "organizationId": str(ORG), "creationStatus": "InProgress",
        }}

    def lookup_response(self, order, status="Success"):
        return {"orders": [{"id": str(order.order_uuid), "organizationId": str(ORG), "creationStatus": status,
                            "order": {"tableIds": [str(order.table_uuid)], "terminalGroupId": str(TERMINAL), "status": "New"}}]}

order_flow_settings = override_settings(SHOPPING_CART_ENABLED=True, CHECKOUT_ENABLED=True, ORDER_SUBMISSION_ENABLED=True,
                   SHOPPING_CART_TERMINAL_GROUP_ID=str(TERMINAL), IIKO_TABLE_ORDER_TYPE_ID=str(UUID(int=9000)),
                   IIKO_EXTERNAL_MENU_ID=MENU_ID, IIKO_EXTERNAL_MENU_ORGANIZATION_ID=str(ORG),
                   IIKO_EXTERNAL_MENU_PRICE_CATEGORY_ID=None)


@order_flow_settings
class OrderFlowTests(OrderFlowFixture, TransactionTestCase):
    def setUp(self):
        super().setUp()
        grant = patch("menu.order_service.grant_id", side_effect=lambda data, *_args, **_kwargs: data["idempotency_key"])
        grant.start()
        self.addCleanup(grant.stop)

    def test_processing_then_confirmed_and_duplicate(self):
        order = submit_order(self.data, client=self.iiko)
        self.assertEqual(order.status, S.PROCESSING)
        payload = self.iiko.create_table_order.call_args.args[0]
        self.assertEqual(payload["order"]["id"], str(order.order_uuid))
        self.assertEqual(payload["createOrderSettings"], {"checkStopList": True, "servicePrint": True})
        self.assertNotIn("comment", payload["order"])
        self.assertIn(order.public_number, payload["order"]["items"][0]["comment"])
        from .order_service import order_payload
        order.comment = "a" * 400
        self.assertEqual(len(order_payload(order)["order"]["items"][0]["comment"]), 255)
        self.assertNotIn("price", payload["order"]["items"][0])
        self.assertEqual(submit_order(self.data, client=self.iiko).pk, order.pk)
        self.iiko.create_table_order.assert_called_once()
        with self.assertRaises(CheckoutRejected) as conflict:
            submit_order({**self.data, "comment": "Changed"}, client=self.iiko)
        self.assertEqual(conflict.exception.status, 409)
        self.iiko.command_status.return_value = {"state": "Success"}
        self.iiko.order_by_id.return_value = self.lookup_response(order)
        self.assertEqual(reconcile(order.pk, client=self.iiko).status, S.CONFIRMED)
        self.assertTrue(IikoTableReservation.objects.get(attempt_uuid=order.order_uuid).protected)

    def test_status_error_and_status_capability(self):
        order = submit_order(self.data, client=self.iiko)
        self.iiko.command_status.return_value = {"state": "Error"}
        self.iiko.order_by_id.return_value = self.lookup_response(order, "Error")
        self.assertEqual(reconcile(order.pk, client=self.iiko).status, S.FAILED)
        self.assertFalse(IikoTableReservation.objects.exists())
        self.assertEqual(self.client.get("/api/orders/status/").status_code, 404)
        self.assertEqual(self.client.get("/api/orders/status/", HTTP_X_ORDER_TOKEN=str(uuid4())).status_code, 404)
        response = self.client.get("/api/orders/status/", HTTP_X_ORDER_TOKEN=str(self.data["idempotency_key"]))
        self.assertEqual(response.json()["number"], order.public_number)
        self.assertNotIn(str(order.order_uuid), response.content.decode())
        self.assertEqual(self.client.get("/api/admin/orders/").status_code, 403)
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get("/api/admin/orders/?status=failed").json()[0]["number"], order.public_number)

    def test_timeout_holds_reservation_beyond_ttl_and_reconciliation_never_resends(self):
        self.iiko.create_table_order.side_effect = IikoError("simulated network timeout")
        order = submit_order(self.data, client=self.iiko)
        self.assertEqual(order.status, S.UNKNOWN)
        IikoTableReservation.objects.update(expires_at=timezone.now()-timedelta(minutes=10))
        self.assertTrue(IikoTableReservation.objects.get().protected)
        self.assertEqual(submit_order(self.data, client=self.iiko).status, S.UNKNOWN)
        independent = submit_order({**self.data, "idempotency_key": uuid4()}, client=self.iiko)
        self.assertNotEqual(independent.table_uuid, order.table_uuid)
        self.iiko.order_by_id.return_value = self.lookup_response(order)
        self.assertEqual(reconcile(order.pk, client=self.iiko).status, S.CONFIRMED)
        self.assertEqual(self.iiko.create_table_order.call_count, 2)  # Two distinct authorized mock attempts.

    def test_process_crash_leaves_submitting_and_then_recovers_without_resend(self):
        self.iiko.create_table_order.side_effect = SystemExit()
        with self.assertRaises(SystemExit):
            submit_order(self.data, client=self.iiko)
        order = Order.objects.get()
        self.assertEqual(order.status, S.SUBMITTING)
        self.assertTrue(IikoTableReservation.objects.get().protected)
        Order.objects.update(submitted_at=timezone.now()-timedelta(minutes=3))
        self.assertEqual(reconcile(order.pk, client=self.iiko).status, S.UNKNOWN)
        self.iiko.create_table_order.assert_called_once()

    def test_readiness_blocks_invalid_expired_stale_and_offline(self):
        with self.assertRaises(CheckoutRejected) as expired:
            with patch("menu.checkout.QUOTE_AGE", -1):
                submit_order(self.data, client=self.iiko)
        self.assertEqual(expired.exception.code, "review_again")
        IikoProductMapping.objects.update(approved_external_digest="stale")
        with self.assertRaises(CheckoutRejected) as stale:
            submit_order(self.data, client=self.iiko)
        self.assertEqual(stale.exception.code, "item_unavailable")
        self.mapping.save()
        IikoProductMapping.objects.update(is_approved=False, approved_by=None, approved_at=None)
        with self.assertRaises(CheckoutRejected):
            submit_order(self.data, client=self.iiko)
        self.mapping.save()
        self.iiko.terminal_health.return_value["isAliveStatus"][0]["isAlive"] = False
        with self.assertRaises(CheckoutRejected) as offline:
            submit_order(self.data, client=self.iiko)
        self.assertEqual(offline.exception.code, "terminal_unavailable")
        self.iiko.terminal_health.return_value["isAliveStatus"][0]["isAlive"] = True
        self.iiko.stop_lists.return_value = {"terminalGroupStopLists": [{"organizationId": str(ORG), "items": [
            {"terminalGroupId": str(TERMINAL), "items": [{"productId": str(ITEM), "balance": 0}]},
        ]}]}
        with self.assertRaises(CheckoutRejected):
            submit_order(self.data, client=self.iiko)
        self.iiko.create_table_order.assert_not_called()

    def test_old_quote_cannot_submit_after_agreed_iiko_price_change(self):
        self.snapshot.items.update(menu_price=55000, base_price=55000)
        synchronize_catalog(remote_client(remote_product(defaultSalePrice=55000)))
        with self.assertRaises(CheckoutRejected) as rejected:
            submit_order(self.data, client=self.iiko)
        self.assertEqual(rejected.exception.code, "review_again")
        self.assertFalse(Order.objects.exists())
        self.iiko.create_table_order.assert_not_called()

    def test_price_change_and_all_tables_occupied(self):
        self.snapshot.items.update(menu_price=51000)
        with self.assertRaises(CheckoutRejected):
            submit_order(self.data, client=self.iiko)
        self.snapshot.items.update(menu_price=50000)
        self.iiko.table_orders.return_value = {"orders": [table_order(TABLES[0]), table_order(TABLES[1], "Bill")]}
        order = submit_order(self.data, client=self.iiko)
        self.assertEqual((order.status, order.error_code), (S.FAILED, "no_available_tables"))
        self.iiko.create_table_order.assert_not_called()

    def test_concurrent_same_key_submits_once(self):
        barrier = Barrier(2)
        calls = Mock(side_effect=self.create_response)
        info = self.iiko.terminal_health.return_value
        def run():
            mock = remote()
            def first_health(*args):
                if mock.terminal_health.call_count == 1:
                    barrier.wait(timeout=8)
                return info
            mock.terminal_health.side_effect = first_health
            mock.stop_lists.return_value = {"terminalGroupStopLists": []}
            mock.create_table_order = calls
            try:
                return submit_order(self.data, client=mock).pk
            finally:
                connections.close_all()
        with ThreadPoolExecutor(max_workers=2) as pool:
            first, second = (pool.submit(run) for _ in range(2))
            self.assertEqual(first.result(timeout=20), second.result(timeout=20))
        calls.assert_called_once()
        self.assertEqual(Order.objects.count(), 1)

    def test_http_flag_size_price_and_rate_limit(self):
        with self.settings(ORDER_SUBMISSION_ENABLED=False):
            self.assertEqual(self.client.post("/api/orders/", {}, content_type="application/json").status_code, 404)
        forged = {**self.data, "price": 1}
        self.assertEqual(self.client.post("/api/orders/", forged, content_type="application/json").status_code, 400)
        self.assertEqual(self.client.post("/api/orders/", " " * 17000, content_type="application/json").status_code, 413)
        statuses = [self.client.post("/api/orders/", forged, content_type="application/json").status_code for _ in range(10)]
        self.assertIn(429, statuses)
        self.assertFalse(Order.objects.exists())

    def test_staff_reconciliation_needs_separate_permission_and_csrf(self):
        from django.contrib.auth.models import Permission
        submit_order(self.data, client=self.iiko)
        order = Order.objects.get()
        staff = get_user_model().objects.create_user("orders-viewer", is_staff=True)
        staff.user_permissions.add(Permission.objects.get(content_type__app_label="menu", codename="view_order"))
        self.client.force_login(staff)
        self.assertEqual(self.client.get("/api/admin/orders/").status_code, 200)
        url = f"/api/admin/orders/{order.pk}/reconcile/"
        self.assertEqual(self.client.post(url, {}, content_type="application/json").status_code, 403)
        enforced = Client(enforce_csrf_checks=True)
        enforced.force_login(self.admin)
        self.assertEqual(enforced.post(url, {}, content_type="application/json").status_code, 403)
        token = enforced.get("/api/admin/session/").json()["csrf"]
        self.iiko.command_status.return_value = {"state": "Success"}
        self.iiko.order_by_id.return_value = self.lookup_response(order)
        with patch("menu.order_service.IikoClient", return_value=self.iiko):
            self.assertEqual(enforced.post(url, {}, content_type="application/json", HTTP_X_CSRFTOKEN=token).json()["status"], "confirmed")
        self.iiko.create_table_order.assert_called_once()

    @override_settings(ORDER_TRUSTED_PROXY_IPS={"127.0.0.1"})
    def test_client_address_trusts_only_explicit_proxy_peer(self):
        from django.test import RequestFactory
        from .order_api import client_address
        factory = RequestFactory()
        spoofed = factory.get("/", REMOTE_ADDR="198.51.100.1", HTTP_X_REAL_IP="192.0.2.2")
        trusted = factory.get("/", REMOTE_ADDR="127.0.0.1", HTTP_X_REAL_IP="192.0.2.2")
        self.assertEqual(client_address(spoofed), "198.51.100.1")
        self.assertEqual(client_address(trusted), "192.0.2.2")

    def test_same_session_same_cart_with_new_key_and_comment_does_not_resubmit(self):
        first = submit_order(self.data, client=self.iiko, session_key="fixture-session")
        with self.assertRaises(CheckoutRejected) as duplicate:
            submit_order({**self.data, "idempotency_key": uuid4(), "comment": "Different"},
                         client=self.iiko, session_key="fixture-session")
        self.assertEqual(duplicate.exception.code, "duplicate_cart")
        self.assertEqual(Order.objects.get().pk, first.pk)
        self.iiko.create_table_order.assert_called_once()

    def test_missing_lookup_does_not_release_and_expired_lease_recovers(self):
        order = submit_order(self.data, client=self.iiko)
        now = timezone.now()
        Order.objects.filter(pk=order.pk).update(submitted_at=now - timedelta(minutes=3),
                                                reconcile_lease_until=now + timedelta(seconds=10))
        self.assertEqual(reconcile(order.pk, client=self.iiko).status, S.PROCESSING)
        self.iiko.command_status.assert_not_called()
        Order.objects.filter(pk=order.pk).update(reconcile_lease_until=now - timedelta(seconds=1))
        self.iiko.command_status.return_value = {"state": "Error"}
        result = reconcile(order.pk, client=self.iiko)
        self.assertEqual(result.status, S.UNKNOWN)
        self.assertTrue(IikoTableReservation.objects.get().protected)
        self.assertEqual(reconcile(order.pk, client=self.iiko).status, S.UNKNOWN)
        self.iiko.order_by_id.assert_called_once()
        self.iiko.create_table_order.assert_called_once()

    def test_confirmed_reservation_waits_for_exact_order_in_occupancy(self):
        from .management.commands.reconcile_iiko_orders import clean_reservations

        order = submit_order(self.data, client=self.iiko)
        self.iiko.command_status.return_value = {"state": "Success"}
        self.iiko.order_by_id.return_value = self.lookup_response(order)
        self.assertEqual(reconcile(order.pk, client=self.iiko).status, S.CONFIRMED)
        expired = timezone.now() - timedelta(minutes=5)
        IikoTableReservation.objects.update(expires_at=expired)
        entry = {**table_order(order.table_uuid), "id": str(uuid4())}
        self.iiko.table_orders.return_value = {"orders": [entry]}
        self.assertEqual(clean_reservations(timezone.now(), client=self.iiko), (0, 0, 0))
        self.assertTrue(IikoTableReservation.objects.get().protected)
        IikoTableReservation.objects.update(expires_at=expired)
        entry["id"] = str(order.order_uuid)
        self.assertEqual(clean_reservations(timezone.now(), client=self.iiko), (0, 1, 0))
        self.assertFalse(IikoTableReservation.objects.get().protected)
        self.assertEqual(clean_reservations(timezone.now(), client=self.iiko), (0, 0, 0))
        IikoTableReservation.objects.update(expires_at=expired)
        self.assertEqual(clean_reservations(timezone.now(), client=self.iiko), (1, 0, 0))

    def test_reconciliation_excludes_parallel_status_reads(self):
        from threading import Event

        order = submit_order(self.data, client=self.iiko)
        entered, resume = Event(), Event()

        def status(organization, correlation_id):
            entered.set()
            self.assertTrue(resume.wait(timeout=5))
            return {"state": "InProgress"}

        def worker():
            try:
                return reconcile(order.pk, client=self.iiko)
            finally:
                connections.close_all()

        self.iiko.command_status.side_effect = status
        with ThreadPoolExecutor(max_workers=1) as pool:
            running = pool.submit(worker)
            try:
                self.assertTrue(entered.wait(timeout=5))
                # Expiring the persisted lease alone cannot bypass the live session lock.
                Order.objects.filter(pk=order.pk).update(reconcile_lease_until=timezone.now())
                self.assertEqual(reconcile(order.pk, client=self.iiko).status, S.PROCESSING)
                self.iiko.command_status.assert_called_once()
            finally:
                resume.set()
            running.result(timeout=5)

    def test_concurrent_new_keys_for_one_session_and_cart_send_once(self):
        ready = Barrier(2)

        def worker():
            try:
                ready.wait(timeout=5)
                try:
                    result = submit_order({**self.data, "idempotency_key": uuid4()},
                                          client=self.iiko, session_key="shared-session")
                    return result.status
                except CheckoutRejected as exc:
                    return exc.code
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            first, second = (pool.submit(worker) for _ in range(2))
            self.assertCountEqual([first.result(timeout=10), second.result(timeout=10)],
                                  [S.PROCESSING, "duplicate_cart"])
        self.iiko.create_table_order.assert_called_once()
        self.assertEqual(Order.objects.count(), 1)

    def confirmed_cleanup_fixture(self):
        order = submit_order(self.data, client=self.iiko)
        self.iiko.command_status.return_value = {"state": "Success"}
        self.iiko.order_by_id.return_value = self.lookup_response(order)
        order = reconcile(order.pk, client=self.iiko)
        self.assertEqual(order.status, S.CONFIRMED)
        IikoTableReservation.objects.filter(attempt_uuid=order.order_uuid).update(
            expires_at=timezone.now() - timedelta(minutes=5),
        )
        self.iiko.table_orders.return_value = {"orders": []}
        return order

    def test_deleted_before_first_occupancy_and_closed_release_only_their_reservation(self):
        from .order_service import review_confirmed_reservation

        for pos_status in ("Deleted", "Closed"):
            with self.subTest(pos_status=pos_status):
                self.data["idempotency_key"] = uuid4()
                order = self.confirmed_cleanup_fixture()
                history = (order.confirmed_at, order.idempotency_key, order.correlation_id, order.items.count())
                other_id = uuid4()
                other_table = next(table for table in TABLES if table != order.table_uuid and
                                   not IikoTableReservation.objects.filter(table_uuid=table).exists())
                IikoTableReservation.objects.create(
                    organization_id=ORG, terminal_group_id=TERMINAL, table_uuid=other_table,
                    attempt_uuid=other_id, protected=True, expires_at=timezone.now() - timedelta(minutes=5),
                )
                lookup = self.lookup_response(order)
                lookup["orders"][0]["order"]["status"] = pos_status
                self.iiko.order_by_id.return_value = lookup
                self.assertTrue(review_confirmed_reservation(order.pk, timezone.now(), client=self.iiko))
                reservation = IikoTableReservation.objects.get(attempt_uuid=order.order_uuid)
                self.assertFalse(reservation.protected)
                self.assertGreater(reservation.expires_at, timezone.now())
                self.assertTrue(IikoTableReservation.objects.get(attempt_uuid=other_id).protected)
                self.iiko.order_by_id.reset_mock()
                self.assertFalse(review_confirmed_reservation(order.pk, timezone.now(), client=self.iiko))
                self.iiko.order_by_id.assert_not_called()
                order.refresh_from_db()
                self.assertEqual((order.status, order.pos_status), (S.CONFIRMED, pos_status))
                self.assertIsNotNone(order.pos_status_checked_at)
                self.assertEqual((order.confirmed_at, order.idempotency_key, order.correlation_id,
                                  order.items.count()), history)
                IikoTableReservation.objects.filter(attempt_uuid=other_id).delete()

    def test_missing_ambiguous_and_mismatched_confirmed_pos_evidence_keeps_protection(self):
        from .order_service import review_confirmed_reservation

        order = self.confirmed_cleanup_fixture()
        for field in ("id", "organizationId", "tableIds", "terminalGroupId", "empty", "schema", "timeout"):
            with self.subTest(field=field):
                IikoTableReservation.objects.filter(attempt_uuid=order.order_uuid).update(
                    expires_at=timezone.now() - timedelta(minutes=5),
                )
                result = self.lookup_response(order)
                row = result["orders"][0]
                row["order"]["status"] = "Deleted"
                if field in {"id","organizationId"}:
                    row[field] = str(uuid4())
                elif field in {"tableIds","terminalGroupId"}:
                    row["order"][field] = [str(uuid4())] if field == "tableIds" else str(uuid4())
                elif field == "empty":
                    result = {"orders": []}
                elif field == "schema":
                    result = {}
                self.iiko.order_by_id.return_value = result
                self.iiko.order_by_id.side_effect = IikoError("timeout") if field == "timeout" else None
                with self.assertRaises(IikoError):
                    review_confirmed_reservation(order.pk, timezone.now(), client=self.iiko)
                reservation = IikoTableReservation.objects.get(attempt_uuid=order.order_uuid)
                self.assertTrue(reservation.protected)
                order.refresh_from_db()
                self.assertEqual(order.pos_status, "")

    def test_other_pos_order_keeps_closed_orders_table_unavailable(self):
        from .order_service import review_confirmed_reservation

        order = self.confirmed_cleanup_fixture()
        lookup = self.lookup_response(order)
        lookup["orders"][0]["order"]["status"] = "Closed"
        self.iiko.order_by_id.return_value = lookup
        self.iiko.table_orders.return_value = {"orders": [{**table_order(order.table_uuid), "id": str(uuid4())}]}
        self.assertFalse(review_confirmed_reservation(order.pk, timezone.now(), client=self.iiko))
        self.assertTrue(IikoTableReservation.objects.get(attempt_uuid=order.order_uuid).protected)
        order.refresh_from_db()
        self.assertEqual(order.pos_status, "Closed")
        self.assertEqual(order.status, S.CONFIRMED)

    def test_unknown_and_failed_occupancy_do_not_release(self):
        from .order_service import review_confirmed_reservation

        order = self.confirmed_cleanup_fixture()
        lookup = self.lookup_response(order)
        lookup["orders"][0]["order"]["status"] = "Deleted"
        self.iiko.order_by_id.return_value = lookup
        self.iiko.table_orders.return_value = {"unexpected": []}
        with self.assertRaises(IikoError):
            review_confirmed_reservation(order.pk, timezone.now(), client=self.iiko)
        self.assertTrue(IikoTableReservation.objects.get(attempt_uuid=order.order_uuid).protected)
        self.iiko.order_by_id.reset_mock()
        for status in (S.UNKNOWN, S.SUBMITTING, S.PROCESSING):
            with self.subTest(status=status):
                Order.objects.filter(pk=order.pk).update(status=status)
                self.assertFalse(review_confirmed_reservation(order.pk, timezone.now(), client=self.iiko))
                self.assertTrue(IikoTableReservation.objects.get(attempt_uuid=order.order_uuid).protected)
        self.iiko.order_by_id.assert_not_called()

    def test_parallel_confirmed_cleanup_records_one_pos_observation(self):
        from threading import Event
        from .order_service import review_confirmed_reservation

        order = self.confirmed_cleanup_fixture()
        entered, resume = Event(), Event()
        response = self.lookup_response(order)
        response["orders"][0]["order"]["status"] = "Deleted"
        def lookup(*args):
            entered.set()
            self.assertTrue(resume.wait(timeout=5))
            return response
        self.iiko.order_by_id.reset_mock()
        self.iiko.order_by_id.side_effect = lookup
        def worker():
            try:
                return review_confirmed_reservation(order.pk, timezone.now(), client=self.iiko)
            finally:
                connections.close_all()
        with ThreadPoolExecutor(max_workers=1) as pool:
            first = pool.submit(worker)
            try:
                self.assertTrue(entered.wait(timeout=5))
                self.assertFalse(review_confirmed_reservation(order.pk, timezone.now(), client=self.iiko))
                self.iiko.order_by_id.assert_called_once()
            finally:
                resume.set()
            self.assertTrue(first.result(timeout=5))

    def test_admin_pos_refresh_keeps_creation_history_and_reservation(self):
        order = self.confirmed_cleanup_fixture()
        state = self.lookup_response(order)
        state["orders"][0]["order"]["status"] = "Deleted"
        self.iiko.order_by_id.return_value = state
        self.client.force_login(self.admin)
        with patch("menu.order_service.IikoClient", return_value=self.iiko):
            response = self.client.post(f"/api/admin/orders/{order.pk}/reconcile/", {}, content_type="application/json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "confirmed")
        self.assertEqual(response.json()["pos_status"], "Deleted")
        self.assertIsNotNone(response.json()["pos_status_checked_at"])
        self.assertTrue(response.json()["reservation_blocks_table"])
        reservation = IikoTableReservation.objects.filter(attempt_uuid=order.order_uuid)
        self.assertTrue(reservation.get().protected)
        reservation.update(protected=False, expires_at=timezone.now() + timedelta(minutes=2))
        admin_list = "/api/admin/orders/?q=" + order.public_number
        self.assertTrue(self.client.get(admin_list).json()[0]["reservation_blocks_table"])
        reservation.update(expires_at=timezone.now() - timedelta(seconds=1))
        self.assertFalse(self.client.get(admin_list).json()[0]["reservation_blocks_table"])
        public = self.client.get("/api/orders/status/", HTTP_X_ORDER_TOKEN=str(order.idempotency_key))
        self.assertNotIn("pos_status", public.json())
        self.assertNotIn("reservation_blocks_table", public.json())

    def test_targeted_cleanup_command_reviews_only_the_requested_order(self):
        from io import StringIO
        from django.core.management import call_command

        other_order = self.confirmed_cleanup_fixture()
        self.data["idempotency_key"] = uuid4()
        order = self.confirmed_cleanup_fixture()
        state = self.lookup_response(order)
        state["orders"][0]["order"]["status"] = "Deleted"
        self.iiko.order_by_id.return_value = state
        self.iiko.order_by_id.reset_mock()

        with patch("menu.order_service.IikoClient", return_value=self.iiko):
            output = StringIO()
            call_command("reconcile_iiko_orders", "--confirmed-order", str(order.order_uuid), stdout=output)

        self.assertIn("reservation_released_to_grace=True", output.getvalue())
        self.iiko.order_by_id.assert_called_once_with(order.organization_id, order.order_uuid)
        self.assertFalse(IikoTableReservation.objects.get(attempt_uuid=order.order_uuid).protected)
        self.assertTrue(IikoTableReservation.objects.get(attempt_uuid=other_order.order_uuid).protected)
