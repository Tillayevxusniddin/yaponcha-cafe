from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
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
from .order_security import GRANT_SALT, hash_pin, issue_grant, valid_pin
from .order_service import reconcile, submit_order
from . import test_orders

AUTHORIZE = "/api/orders/authorize/"
ADMIN = "/api/admin/order-security/"
PIN = ADMIN + "pin/"


def create_policy():
    now = timezone.now()
    return OrderSecurityPolicy.objects.create(
        location_enabled=True, latitude=10, longitude=20, pin_hash=hash_pin("0421"),
        pin_created_at=now, pin_expires_at=now + timedelta(hours=24),
    )


@override_settings(SHOPPING_CART_ENABLED=True, CHECKOUT_ENABLED=True, ORDER_SUBMISSION_ENABLED=True,
                   PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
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
            "measured_at": int(timezone.now().timestamp() * 1000), "pin": "0421",
        }

    def verify(self, **changes):
        return self.client.post(AUTHORIZE, {**self.body, **changes}, content_type="application/json")

    def test_valid_pair_grant_contains_no_coordinates_or_pin(self):
        response = self.verify()
        self.assertEqual(response.status_code, 200)
        token = response.json()["authorization_grant"]
        claim = signing.loads(token, salt=GRANT_SALT)
        self.assertEqual(set(claim), {"id", "session", "quote", "version", "pin", "expires"})
        self.assertEqual(claim["pin"], str(self.policy.pin_generation))
        self.assertNotIn("0421", response.content.decode())
        self.assertIn("no-store", response.headers["Cache-Control"])

    def test_pin_and_location_checks(self):
        for changes, expected in (
            ({"pin": "1111"}, "pin_invalid"),
            ({"latitude": 10.002}, "outside_cafe"),
            ({"latitude": 10.002, "pin": "1111"}, "outside_cafe"),
            ({"pin": ""}, "pin_required"),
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

    def test_invalid_json_coordinates(self):
        for changes in ({"latitude": 91}, {"longitude": -181}, {"accuracy": "NaN"}, {"longitude": True}):
            self.assertEqual(self.verify(**changes).json()["status"], "location_invalid")

    def test_session_rate_limit_keeps_other_session_usable(self):
        for _ in range(5):
            self.assertEqual(self.verify(pin="1111").status_code, 403)
        self.assertEqual(self.verify().status_code, 429)
        another = Client()
        session = another.session
        session["order_session"] = True
        session.save()
        self.assertEqual(another.post(AUTHORIZE, self.body, content_type="application/json").status_code, 200)

    def test_ip_limit_applies_across_new_sessions(self):
        for _ in range(12):
            another = Client()
            session = another.session
            session["order_session"] = True
            session.save()
            self.assertEqual(another.post(AUTHORIZE, {**self.body, "pin": "1111"}, content_type="application/json").status_code, 403)
        self.assertEqual(self.verify().status_code, 429)

    def test_expired_pin_missing_configuration_and_disabled_order(self):
        OrderSecurityPolicy.objects.update(pin_expires_at=timezone.now())
        self.assertEqual(self.verify().json()["status"], "pin_expired")
        OrderSecurityPolicy.objects.update(pin_expires_at=timezone.now() + timedelta(hours=1), latitude=None)
        self.assertEqual(self.verify().status_code, 503)
        with self.settings(CHECKOUT_ENABLED=False, SHOPPING_CART_ENABLED=False, ORDER_SUBMISSION_ENABLED=False):
            self.assertEqual(self.verify().status_code, 404)

    def test_admin_permissions_csrf_and_rotation_audit(self):
        staff = get_user_model().objects.create_user("reader", is_staff=True)
        staff.user_permissions.add(Permission.objects.get(codename="view_ordersecuritypolicy"))
        client = Client(enforce_csrf_checks=True)
        client.force_login(staff)
        response = client.get(ADMIN)
        self.assertEqual(response.status_code, 200)
        self.assertNotIn("pin_hash", response.json())
        csrf = client.get("/api/admin/session/").json()["csrf"]
        self.assertEqual(client.post(PIN, {"hours": 24}, content_type="application/json", HTTP_X_CSRFTOKEN=csrf).status_code, 403)
        staff.user_permissions.add(Permission.objects.get(codename="rotate_order_pin"))
        self.assertEqual(client.post(PIN, {"hours": 24}, content_type="application/json").status_code, 403)
        self.assertEqual(client.post(PIN, {"hours": 24, "pin": "0421"}, content_type="application/json", HTTP_X_CSRFTOKEN=csrf).status_code, 409)
        response = client.post(PIN, {"hours": 48}, content_type="application/json", HTTP_X_CSRFTOKEN=csrf)
        self.assertEqual(response.status_code, 200)
        self.assertRegex(response.json()["new_pin"], r"^[0-9]{4}$")
        self.policy.refresh_from_db()
        self.assertFalse(valid_pin("0421", self.policy))
        self.assertEqual(self.policy.pin_expires_at - self.policy.pin_created_at, timedelta(hours=48))
        self.assertEqual(OrderSecurityAudit.objects.get().actor, staff)
        self.assertNotIn("new_pin", client.get(ADMIN).json())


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
        for field in ("pin_generation", "version"):
            setattr(self.policy, field, uuid4())
            self.policy.save(update_fields=(field,))
            with self.assertRaises(CheckoutRejected):
                submit_order(self.data, client=self.iiko, session_key=self.session)
            self.data["authorization_grant"] = self.grant()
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
