from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core import signing
from django.db import connections
from django.test import Client, TestCase, TransactionTestCase, override_settings
from django.utils import timezone

from .checkout import QUOTE_SALT, CheckoutRejected
from .models import Order, OrderSecurityAudit, OrderSecurityPolicy
from .order_security import GRANT_SALT, issue_grant
from .order_service import reconcile, submit_order
from . import test_orders

AUTHORIZE = "/api/orders/authorize/"
ADMIN = "/api/admin/order-security/"


def create_policy():
    return OrderSecurityPolicy.objects.create(location_enabled=True, latitude=10, longitude=20)


@override_settings(SHOPPING_CART_ENABLED=True, CHECKOUT_ENABLED=True, ORDER_SUBMISSION_ENABLED=True)
class AuthorizationTests(TestCase):
    def setUp(self):
        self.policy = create_policy()
        session = self.client.session
        session["order_session"] = True
        session.save()
        self.body = {
            "items": [{"product_id": 1, "variant_key": "default", "quantity": 1}],
            "quote_token": signing.dumps("fixture", salt=QUOTE_SALT),
            "latitude": 10, "longitude": 20, "accuracy": 5,
            "measured_at": int(timezone.now().timestamp() * 1000),
        }

    def verify(self, **changes):
        return self.client.post(AUTHORIZE, {**self.body, **changes}, content_type="application/json")

    def test_geolocation_only_grant_contains_no_coordinates(self):
        response = self.verify()
        self.assertEqual(response.status_code, 200)
        token = response.json()["authorization_grant"]
        claim = signing.loads(token, salt=GRANT_SALT)
        self.assertEqual(set(claim), {"id", "session", "quote", "version", "expires"})
        self.assertIn("no-store", response.headers["Cache-Control"])

    def test_location_and_legacy_request_fields(self):
        for changes, expected in (
            ({"latitude": 10.002}, "outside_cafe"),
            ({"pin": "1111"}, "location_invalid"),
            ({"latitude": None}, "location_invalid"),
        ):
            with self.subTest(changes=changes):
                self.assertEqual(self.verify(**changes).json()["status"], expected)

    def test_freshness_accuracy_and_boundary(self):
        for changes, expected in (
            ({"accuracy": 51}, "location_inaccurate"),
            ({"accuracy": 0}, "location_invalid"),
            ({"latitude": 10.00087, "accuracy": 5}, "location_inaccurate"),
            ({"latitude": 10.00080, "accuracy": 5}, None),
            ({"measured_at": self.body["measured_at"] - 61000}, "location_stale"),
        ):
            self.assertEqual(self.verify(**changes).json().get("status"), expected)

    def test_twenty_meter_radius_preserves_the_accuracy_margin(self):
        OrderSecurityPolicy.objects.update(radius_m=20, max_accuracy_m=10)
        for changes, expected in (
            ({"latitude": 10.00010, "accuracy": 5}, None),
            ({"latitude": 10.00016, "accuracy": 5}, "location_inaccurate"),
            ({"latitude": 10.00019, "accuracy": 5}, "outside_cafe"),
            ({"accuracy": 11}, "location_inaccurate"),
        ):
            with self.subTest(changes=changes):
                self.assertEqual(self.verify(**changes).json().get("status"), expected)

    def test_invalid_json_coordinates(self):
        for changes in ({"latitude": 91}, {"longitude": -181}, {"accuracy": "NaN"}, {"longitude": True}):
            self.assertEqual(self.verify(**changes).json()["status"], "location_invalid")

    @patch("menu.order_limits.time", return_value=12345)
    def test_session_rate_limit_keeps_other_session_usable(self, _clock):
        for _ in range(5):
            self.assertEqual(self.verify(latitude=10.002).status_code, 403)
        self.assertEqual(self.verify().status_code, 429)
        another = Client()
        session = another.session
        session["order_session"] = True
        session.save()
        self.assertEqual(another.post(AUTHORIZE, self.body, content_type="application/json").status_code, 200)

    @patch("menu.order_limits.time", return_value=12345)
    def test_ip_limit_applies_across_new_sessions(self, _clock):
        for _ in range(12):
            another = Client()
            session = another.session
            session["order_session"] = True
            session.save()
            self.assertEqual(another.post(AUTHORIZE, {**self.body, "latitude": 10.002}, content_type="application/json").status_code, 403)
        self.assertEqual(self.verify().status_code, 429)

    def test_legacy_pin_state_is_ignored_and_location_fails_closed(self):
        OrderSecurityPolicy.objects.update(pin_expires_at=timezone.now())
        self.assertEqual(self.verify().status_code, 200)
        OrderSecurityPolicy.objects.update(location_enabled=False)
        self.assertEqual(self.verify().status_code, 503)
        OrderSecurityPolicy.objects.update(location_enabled=True, latitude=None)
        self.assertEqual(self.verify().status_code, 503)
        with self.settings(CHECKOUT_ENABLED=False, SHOPPING_CART_ENABLED=False, ORDER_SUBMISSION_ENABLED=False):
            self.assertEqual(self.verify().status_code, 404)

    def test_admin_policy_permissions_csrf_and_audit(self):
        staff = get_user_model().objects.create_user("reader", is_staff=True)
        staff.user_permissions.add(Permission.objects.get(codename="view_ordersecuritypolicy"))
        client = Client(enforce_csrf_checks=True)
        client.force_login(staff)
        response = client.get(ADMIN)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(any(key.startswith("pin") for key in response.json()))
        csrf = client.get("/api/admin/session/").json()["csrf"]
        data = {"latitude": 10, "longitude": 20, "radius_m": 80, "max_accuracy_m": 50, "location_enabled": True}
        self.assertEqual(client.put(ADMIN, data, content_type="application/json", HTTP_X_CSRFTOKEN=csrf).status_code, 403)
        staff.user_permissions.add(Permission.objects.get(codename="change_ordersecuritypolicy"))
        self.assertEqual(client.put(ADMIN, data, content_type="application/json").status_code, 403)
        response = client.put(ADMIN, data, content_type="application/json", HTTP_X_CSRFTOKEN=csrf)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["radius_m"], 80)
        self.assertEqual(OrderSecurityAudit.objects.get().actor, staff)
        self.assertEqual(client.post(ADMIN + "pin/").status_code, 404)

    @patch("menu.order_limits.time", return_value=12345)
    @patch("menu.checkout.validate_checkout")
    def test_checkout_rate_limit_runs_before_iiko_validation(self, validate, _clock):
        for _ in range(40):
            self.assertEqual(self.client.post("/api/checkout/validate/", {}, content_type="application/json").status_code, 400)
        response = self.client.post("/api/checkout/validate/", {"items": self.body["items"]},
                                    content_type="application/json")
        self.assertEqual(response.status_code, 429)
        validate.assert_not_called()


@test_orders.order_flow_settings
class OrderGrantTests(test_orders.OrderFlowFixture, TransactionTestCase):
    def setUp(self):
        super().setUp()
        self.policy = create_policy()
        session = self.client.session
        session["order_session"] = True
        session.save()
        self.session = session.session_key
        self.data["authorization_grant"] = self.grant()

    def grant(self, *, expires=None):
        if expires is None:
            expires = int(timezone.now().timestamp()) + 55
        return issue_grant(self.data, self.session, self.policy, expires)

    def test_missing_or_forged_grant_blocks_direct_post(self):
        for token in (None, "forged"):
            data = {**self.data, "idempotency_key": str(uuid4())}
            if token is None:
                del data["authorization_grant"]
            else:
                data["authorization_grant"] = token
            response = self.client.post("/api/orders/", data, content_type="application/json")
            self.assertEqual(response.status_code, 403)
        self.iiko.create_table_order.assert_not_called()

    def test_expiry_wrong_session_cart_and_policy_changes(self):
        for data, session in (
            ({**self.data, "authorization_grant": self.grant(expires=0)}, self.session),
            (self.data, "different"),
            ({**self.data, "items": [{**self.data["items"][0], "quantity": 3}]}, self.session),
        ):
            with self.assertRaises(CheckoutRejected) as failure:
                submit_order(data, client=self.iiko, session_key=session)
            self.assertEqual(failure.exception.code, "authorization_required")
        previous = signing.loads(self.data["authorization_grant"], salt=GRANT_SALT)
        old_token = signing.dumps(previous, salt="menu.order.access.v1")
        with self.assertRaises(CheckoutRejected):
            submit_order({**self.data, "authorization_grant": old_token},
                         client=self.iiko, session_key=self.session)
        self.policy.version = uuid4()
        self.policy.save(update_fields=("version",))
        with self.assertRaises(CheckoutRejected):
            submit_order(self.data, client=self.iiko, session_key=self.session)
        self.iiko.create_table_order.assert_not_called()

    def test_replay_blocked_and_idempotent_existing_retrieval(self):
        first = submit_order(self.data, client=self.iiko, session_key=self.session)
        self.assertIsNotNone(first.access_grant_id)
        with self.assertRaises(CheckoutRejected) as failure:
            submit_order({**self.data, "idempotency_key": uuid4()}, client=self.iiko, session_key=self.session)
        self.assertEqual(failure.exception.code, "authorization_required")
        repeat = {key: value for key, value in self.data.items() if key != "authorization_grant"}
        self.assertEqual(submit_order(repeat, client=self.iiko, session_key=self.session).pk, first.pk)
        self.iiko.create_table_order.assert_called_once()

    def test_explicit_new_order_after_confirmation_preserves_duplicate_guard(self):
        first = submit_order(self.data, client=self.iiko, session_key=self.session)
        self.iiko.command_status.return_value = {"state": "Success"}
        self.iiko.order_by_id.return_value = self.lookup_response(first)
        self.assertEqual(reconcile(first.pk, client=self.iiko).status, "confirmed")

        def new_attempt(after=None):
            data = {**self.data, "idempotency_key": uuid4()}
            if after:
                data["after_order_key"] = after
            data["authorization_grant"] = issue_grant(data, self.session, self.policy,
                                                       int(timezone.now().timestamp()) + 55)
            return data

        with self.assertRaises(CheckoutRejected) as accidental:
            submit_order(new_attempt(), client=self.iiko, session_key=self.session)
        self.assertEqual(accidental.exception.code, "duplicate_cart")

        tampered = {**new_attempt(), "after_order_key": first.idempotency_key}
        with self.assertRaises(CheckoutRejected) as invalid:
            submit_order(tampered, client=self.iiko, session_key=self.session)
        self.assertEqual(invalid.exception.code, "authorization_required")

        explicit = new_attempt(first.idempotency_key)
        second = submit_order(explicit, client=self.iiko, session_key=self.session)
        self.assertNotEqual(second.pk, first.pk)
        self.assertEqual(submit_order(explicit, client=self.iiko, session_key=self.session).pk, second.pk)
        with self.assertRaises(CheckoutRejected) as in_flight:
            submit_order(new_attempt(first.idempotency_key), client=self.iiko, session_key=self.session)
        self.assertEqual(in_flight.exception.code, "duplicate_cart")

        self.iiko.order_by_id.return_value = self.lookup_response(second)
        self.assertEqual(reconcile(second.pk, client=self.iiko).status, "confirmed")
        with self.assertRaises(CheckoutRejected) as stale:
            submit_order(new_attempt(first.idempotency_key), client=self.iiko, session_key=self.session)
        self.assertEqual(stale.exception.code, "duplicate_cart")
        self.assertEqual(self.iiko.create_table_order.call_count, 2)

    def test_parallel_nonce_consumption(self):
        barrier = Barrier(2)

        def send():
            try:
                barrier.wait(timeout=5)
                return submit_order({**self.data, "idempotency_key": uuid4()}, client=self.iiko, session_key=self.session).status
            except CheckoutRejected as failure:
                return failure.code
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            workers = [pool.submit(send) for _ in range(2)]
            self.assertCountEqual([worker.result(timeout=15) for worker in workers], ["processing", "authorization_required"])
        self.assertEqual(Order.objects.count(), 1)
        self.iiko.create_table_order.assert_called_once()
