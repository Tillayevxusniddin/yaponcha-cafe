import json
import os
import re
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from math import ceil
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.parse import quote, quote_plus
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import UUID


TABLE_ORDER_CREATE = "/api/1/order/create"
SAFE_ERROR_CODES = {
    "UNAUTHORIZED", "INVALID_TOKEN", "TOKEN_EXPIRED", "ORGANIZATION_DENIED",
    "MODULE_ID_NOT_FOUND", "INVALID_BODY_JSON_FORMAT",
}
class IikoError(Exception):
    pass


class IikoRateLimited(IikoError):
    def __init__(self, path, retry_after=None):
        super().__init__(f"{path} HTTP 429")
        self.retry_after = retry_after


def retry_after_seconds(value):
    if not value:
        return None
    try:
        if value.isascii() and value.isdecimal() and len(value) <= 9:
            return max(1, int(value))
        return max(1, ceil((parsedate_to_datetime(value) - datetime.now(timezone.utc)).total_seconds()))
    except (OverflowError, ValueError, TypeError):
        return None


class IikoNoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, file, code, message, headers, new_url):
        return None


def table_order_payload(payload):
    settings = payload.get("createOrderSettings", {})
    if not isinstance(settings, dict):
        raise ValueError("createOrderSettings JSON obyekt bo‘lishi kerak.")

    for flag in ("checkStopList", "servicePrint"):
        if settings.get(flag, True) is not True:
            raise ValueError(f"{flag} uchun JSON true talab qilinadi.")

    return {
        **payload,
        "createOrderSettings": {**settings, "checkStopList": True, "servicePrint": True},
    }


def safe_error_fields(error, secrets):
    try:
        with error:
            details = json.loads(error.read(8192))
    except (OSError, HTTPException, ValueError):
        details = {}
    if not isinstance(details, dict):
        details = {}

    code = details.get("error")
    description = details.get("errorDescription")
    safe_code = code if isinstance(code, str) and code in SAFE_ERROR_CODES else None
    if isinstance(description, str):
        variants = {
            variant for secret in secrets if secret
            for variant in (secret, quote(secret, safe=""), quote_plus(secret))
        }
        for secret in sorted(variants, key=len, reverse=True):
            description = re.sub(re.escape(secret), "[yashirilgan]", description, flags=re.I)
        description = re.sub(r"(?i)\bbearer\s+[\w.-]+", "Bearer [yashirilgan]", description)
        description = re.sub(r"\beyJ[\w-]*\.[\w-]+\.[\w-]+", "[yashirilgan]", description)
        description = json.dumps(description, ensure_ascii=False)
    else:
        description = "[mavjud emas]"
    try:
        correlation_id = str(UUID(details["correlationId"]))
    except (ValueError, TypeError, KeyError, AttributeError):
        correlation_id = None
    return (
        f"error={safe_code or ('[yashirilgan]' if code else '[mavjud emas]')}, "
        f"errorDescription={description}, "
        f"correlationId={correlation_id or '[mavjud emas]'}"
    )


class IikoClient:
    def __init__(self, report_status, *, timeout=20):
        names = ("IIKO_BASE_URL", "IIKO_APP_ID", "IIKO_CLIENT_SECRET", "IIKO_API_KEY")
        values = {name: os.environ.get(name, "").strip() for name in names}
        missing = [name for name in names if not values[name]]
        if missing:
            raise IikoError("Mahalliy muhitda quyidagi qiymatlar yo‘q: " + ", ".join(missing))

        self.base_url = values["IIKO_BASE_URL"].rstrip("/")
        if not re.fullmatch(r"https://api(?:-[a-z0-9]+)?\.iiko\.services", self.base_url):
            raise IikoError("IIKO_BASE_URL uchun iiko Cloud API’ning HTTPS manzilini kiriting.")
        self.credentials = {
            "appId": values["IIKO_APP_ID"],
            "clientSecret": values["IIKO_CLIENT_SECRET"],
            "apiKey": values["IIKO_API_KEY"],
        }
        self.opener = build_opener(IikoNoRedirect())
        self.token = None
        self.report_status = report_status
        self.timeout = timeout

    def _post(self, path, payload=None, *, authenticate=True):
        headers = {"Accept": "application/json"}
        if payload is not None:
            headers["Content-Type"] = "application/json"
        if authenticate:
            if self.token is None:
                auth = self._post("/api/v2/access_token", self.credentials, authenticate=False)
                token = auth.get("token")
                if not isinstance(token, str) or not re.fullmatch(r"[\w.-]+", token, re.ASCII):
                    raise IikoError("iiko autentifikatsiya javobida yaroqli token yo‘q.")
                self.token = token
            headers["Authorization"] = f"Bearer {self.token}"

        body = json.dumps(payload).encode("utf-8") if payload is not None else None
        request = Request(self.base_url + path, data=body, headers=headers, method="POST")
        try:
            with self.opener.open(request, timeout=self.timeout) as response:
                self.report_status(path, response.status)
                result = json.load(response)
        except HTTPError as error:
            if error.code == 429:
                retry_after = retry_after_seconds(error.headers.get("Retry-After") if error.headers else None)
                error.close()
                raise IikoRateLimited(path, retry_after) from None
            redirect = " — redirect bloklandi" if 300 <= error.code < 400 else ""
            details = safe_error_fields(error, (*self.credentials.values(), self.token))
            raise IikoError(f"{path} HTTP {error.code}{redirect} ({details})") from None
        except (OSError, HTTPException):
            raise IikoError(f"{path} orqali iiko Cloud bilan ulanish muvaffaqiyatsiz.") from None
        except ValueError:
            raise IikoError(f"{path} uchun iiko yaroqli JSON qaytarmadi.") from None
        if not isinstance(result, dict):
            raise IikoError(f"{path} uchun iiko javob formati kutilganidan farq qiladi.")
        return result

    def create_table_order(self, payload):
        return self._post(TABLE_ORDER_CREATE, table_order_payload(payload))

    def catalog_products(self, **page):
        return self._post("/api/nomenclature/v2/product/list", page)

    def catalog_groups(self, **page):
        return self._post("/api/nomenclature/v2/group/list", page)

    def catalog_scales(self, **page):
        return self._post("/api/nomenclature/v1/product-scale/list", page)

    def organizations(self):
        return self._post("/api/1/organizations", {})

    def terminal_groups(self, organization_id, *, include_disabled=False):
        return self._post("/api/1/terminal_groups", {
            "organizationIds": [organization_id],
            "includeDisabled": include_disabled,
        })

    def terminal_health(self, organization_id, terminal_group_id):
        return self._post("/api/1/terminal_groups/is_alive", {
            "organizationIds": [organization_id],
            "terminalGroupIds": [terminal_group_id],
        })

    def external_menus(self):
        return self._post("/api/2/menu")

    def external_menu(self, menu_id, organization_id, price_category_id=None):
        payload = {"externalMenuId": str(menu_id), "organizationId": str(organization_id)}
        if price_category_id is not None:
            payload["priceCategoryId"] = str(price_category_id)
        return self._post("/api/menu/v3/by_id", payload)

    def stop_lists(self, organization_id, terminal_group_id, *, return_size=False):
        data = {"organizationIds": [organization_id]}
        if terminal_group_id:
            data["terminalGroupsIds"] = [terminal_group_id]
        if return_size:
            data["returnSize"] = True
        return self._post("/api/1/stop_lists", data)

    def restaurant_sections(self, terminal_group_id):
        return self._post("/api/1/reserve/available_restaurant_sections", {
            "terminalGroupIds": [terminal_group_id],
        })

    def table_orders(self, organization_id, table_ids):
        return self._post("/api/1/order/by_table", {
            "organizationIds": [str(organization_id)],
            "tableIds": [str(table_id) for table_id in table_ids],
            "statuses": ["New", "Bill"],
        })

    def command_status(self, organization_id, correlation_id):
        return self._post("/api/1/commands/status", {
            "organizationId": str(organization_id), "correlationId": str(correlation_id),
        })

    def order_by_id(self, organization_id, order_uuid):
        return self._post("/api/1/order/by_id", {
            "organizationIds": [str(organization_id)], "orderIds": [str(order_uuid)],
        })
