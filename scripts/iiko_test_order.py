"""Yaponcha uchun bitta nazorat buyurtmasi. Standart rejim dry-run."""
import argparse
import json
import math
import os
import re
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path
from uuid import UUID

ROOT = Path(__file__).resolve().parents[1]
DIAGNOSTICS = ROOT / "diagnostics"
sys.path.insert(0, str(ROOT / "backend"))
from iiko_operator_helpers import connect, now  # noqa: E402
from menu.iiko import IikoError, TABLE_ORDER_CREATE, table_order_payload  # noqa: E402

CREATE = TABLE_ORDER_CREATE
STATUS = "/api/1/commands/status"
LOOKUP = "/api/1/order/by_id"
AUTH = "/api/v2/access_token"
PRODUCTS = "/api/nomenclature/v2/product/list"
STOP_LIST = "/api/1/stop_lists"
PERMISSION_PROBE = "/api/1/stop_lists/check"
MENU_LIST = "/api/2/menu"
MENU_DETAIL = "/api/menu/v3/by_id"
ORDER_STATES = {"Success", "Error", "InProgress"}
PRODUCT_NAME = "Mango Matcha Latte"
ARTICLE = "150"
PRICE = 50000
TABLE_NUMBER = 1


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def save(path, data):
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as stream:
        staging = Path(stream.name)
        try:
            json.dump(data, stream, ensure_ascii=False, indent=2, allow_nan=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
            staging.replace(path)
        finally:
            staging.unlink(missing_ok=True)


def uuid_string(value):
    try:
        return str(UUID(value))
    except (ValueError, TypeError, AttributeError):
        return None


def rows(data, key):
    value = data.get(key)
    if not isinstance(value, list) or any(not isinstance(row, dict) for row in value):
        raise ValueError(f"Javobda {key} ro‘yxati yaroqsiz.")
    return value


def one(items, predicate):
    matches = [item for item in items if predicate(item)]
    if len(matches) != 1:
        raise ValueError("Kutilgan identifikator bir qiymatli topilmadi.")
    return matches[0]


def project(item, *keys):
    return {key: item.get(key) for key in keys}


def number(value):
    return type(value) is int or (type(value) is float and math.isfinite(value))


def schema_fields(data, required, optional=()):
    keys = set(data)
    if not set(required) <= keys or keys - set(required) - set(optional):
        raise ValueError("iiko OpenAPI javob maydonlari mos kelmadi.")


def validate_stop_items(items):
    for item in items:
        schema_fields(item, ("productId", "balance"), ("sizeId", "sku", "dateAdd"))
        if (uuid_string(item["productId"]) is None or not number(item["balance"])
                or (item.get("sizeId") is not None and uuid_string(item["sizeId"]) is None)
                or (item.get("sku") is not None and not isinstance(item["sku"], str))):
            raise ValueError("Stop-list pozitsiyasi yaroqsiz.")
        stamp = item.get("dateAdd")
        if stamp is not None:
            if not isinstance(stamp, str) or not re.fullmatch(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d{3}", stamp):
                raise ValueError("Stop-list dateAdd formati yaroqsiz.")
            datetime.strptime(stamp, "%Y-%m-%d %H:%M:%S.%f")


def stop_list_result(data, organization, terminal, product_id):
    schema_fields(data, ("correlationId", "terminalGroupStopLists"))
    if uuid_string(data["correlationId"]) is None:
        raise ValueError("Stop-list correlationId yaroqsiz.")
    groups = rows(data, "terminalGroupStopLists")
    if len(groups) > 1:
        raise ValueError("Stop-list boshqa tashkilot ma’lumotlarini qaytardi.")
    scope = "empty_filtered_response"
    items = []
    for group in groups:
        schema_fields(group, ("organizationId", "items"))
        if uuid_string(group["organizationId"]) != organization:
            raise ValueError("Stop-list tashkiloti mos kelmadi.")
        terminals = rows(group, "items")
        if len(terminals) > 1:
            raise ValueError("Stop-list bir nechta terminal guruhini qaytardi.")
        scope = "empty_organization"
        for target in terminals:
            schema_fields(target, ("items",), ("terminalGroupId",))
            if uuid_string(target.get("terminalGroupId")) != terminal:
                raise ValueError("Stop-list terminal guruhi mos kelmadi.")
            items = rows(target, "items")
            validate_stop_items(items)
            scope = "terminal_group"
    matches = [project(row, "productId", "sizeId", "balance")
               for row in items if uuid_string(row["productId"]) == product_id]
    return {"item_count": len(items), "target_entries": matches, "response_scope": scope}


def probe_result(data):
    schema_fields(data, ("correlationId",), ("rejectedItems",))
    if uuid_string(data["correlationId"]) is None:
        raise ValueError("Stop-list probe correlationId yaroqsiz.")
    rejected = [] if data.get("rejectedItems") is None else rows(data, "rejectedItems")
    validate_stop_items(rejected)
    return {"rejected_count": len(rejected)}


def menu_list_result(data):
    result = {}
    for key in ("externalMenus", "priceCategories"):
        entries = rows(data, key)
        ids = [item.get("id") for item in entries]
        if (any(not isinstance(value, str) or not value.strip() for value in ids)
                or len(set(ids)) != len(ids) or any(not isinstance(item.get("name"), str) for item in entries)):
            raise ValueError("External Menu identifikatorlari yaroqsiz.")
        result[key] = [project(item, "id", "name") for item in entries]
    return result


def menu_detail_result(data, menu_id, item):
    if data.get("id") != menu_id or not isinstance(data.get("name"), str):
        raise ValueError("External Menu javobidagi identifikator mos kelmadi.")
    placements = []
    for group in rows(data, "itemsGroups"):
        if group.get("isHidden", False) is not False or group.get("items") is None:
            continue
        for entry in rows(group, "items"):
            if (uuid_string(entry.get("productId")) != item["productId"]
                    or entry.get("isHidden", False) is not False):
                continue
            sizes = rows(entry, "sizePrices")
            visible = [size for size in sizes if size.get("isHidden", False) is False]
            price = visible[0].get("price") if len(visible) == 1 else None
            placements.append({
                "variant_matches": len(visible) == 1 and visible[0].get("sizeId") is None,
                "price_uzs": price if number(price) else None,
                "requires_manual_review": (group.get("scheduleId") is not None
                                           or bool(entry.get("modifierGroups"))),
            })
    return {"menu_id": menu_id, "product_id": item["productId"], "placements": placements}


def verify_external_menu(check, blockers, organization, item, menu_id, price_category_id):
    # The regional OpenAPI defines no request body for /api/2/menu.
    listing = check("external_menu", MENU_LIST, None, menu_list_result)
    if listing is None:
        return {}
    menus = listing["externalMenus"]
    if not menus:
        blockers.append("External Menu ro‘yxati bo‘sh.")
        return {}
    if menu_id is None and len(menus) != 1:
        blockers.append("Bir nechta External Menu bor. Tasdiqlangan ID’ni --menu-id bilan kiriting.")
        return {}
    selected = menu_id if menu_id is not None else menus[0]["id"]
    if selected not in {menu["id"] for menu in menus}:
        blockers.append("Tanlangan External Menu ushbu integratsiyaga ko‘rinmayapti.")
        return {}
    request = {"externalMenuId": selected, "organizationId": organization}
    order_context = {"menuId": selected}
    if price_category_id is not None:
        if price_category_id not in {uuid_string(category["id"]) for category in listing["priceCategories"]}:
            blockers.append("Tanlangan narx kategoriyasi ushbu integratsiyaga ko‘rinmayapti.")
            return {}
        request["priceCategoryId"] = price_category_id
        order_context["priceCategoryId"] = price_category_id
    detail = check("external_menu_detail", MENU_DETAIL, request,
                   lambda data: menu_detail_result(data, selected, item))
    if detail is None:
        return {}
    placements = detail["placements"]
    if not placements:
        blockers.append("External Menu’da Mango Matcha Latte productId bo‘yicha topilmadi.")
    elif any(not row["variant_matches"] or row["requires_manual_review"] for row in placements):
        blockers.append("External Menu varianti, modifieri yoki jadvali nazorat payloadiga mosligi tasdiqlanmadi.")
    elif any(row["price_uzs"] != item["price"] for row in placements):
        blockers.append("External Menu’dagi amaldagi narx nazorat narxiga mos kelmadi.")
    else:
        return order_context
    return {}


class Audit:
    """Allowlist logs. Transport headers, credentials and unstructured errors stay out."""

    def __init__(self, report, flush):
        self.report = report
        self.flush = flush
        self.transport_records = []
        self.client = connect(self.transport_records)
        self.halted = False

    def call(self, path, payload, summarize, *, transmit=False):
        if self.halted:
            return None
        if path == CREATE and not transmit:
            raise ValueError("Create uchun interaktiv tasdiq talab qilinadi.")
        before = len(self.transport_records)
        entry = {"endpoint": path, "request": payload, "result": None}
        try:
            if path == CREATE:
                response = self.client.create_table_order(payload)
            else:
                response = self.client._post(path, payload)
            entry["result"] = summarize(response)
            correlation = uuid_string(response.get("correlationId"))
            if correlation:
                entry["correlation_id"] = correlation
        except IikoError:
            entry["error"] = "iiko so‘rovi muvaffaqiyatsiz."
        except (KeyError, TypeError, ValueError, AttributeError):
            entry["error"] = "Javob tekshiruvidan o‘tmadi."
        finally:
            for record in self.transport_records[before:]:
                if record["endpoint"] == AUTH:
                    self.report["requests"].append({**record, "result": {
                        "token_received": bool(self.client.token),
                    }})
                    if not self.client.token:
                        self.halted = True
                else:
                    entry.update(record)
            self.report["requests"].append(entry)
            self.flush()
            if entry.get("http_status") in (401, 429):
                self.halted = True
        return entry


def expected_payload(path=None):
    payload = load(DIAGNOSTICS / "test_order_payload.json" if path is None else path)
    order = payload["order"]
    item, = order["items"]
    table_id, = order["tableIds"]
    identifiers = [payload["organizationId"], payload["terminalGroupId"],
                   order["id"], order["orderTypeId"], table_id, item["productId"]]
    if not all(uuid_string(value) == value for value in identifiers):
        raise ValueError("Payload UUID tekshiruvidan o‘tmadi.")
    if (set(payload) != {"organizationId", "terminalGroupId", "order", "createOrderSettings"}
            or set(order) != {"id", "tableIds", "orderTypeId", "items"}
            or item != {"type": "Product", "productId": item["productId"], "amount": 1, "price": PRICE}
            or type(item["amount"]) is not int or type(item["price"]) is not int
            or not isinstance(payload["createOrderSettings"], dict)
            or set(payload["createOrderSettings"]) not in (
                {"checkStopList"}, {"checkStopList", "servicePrint"}
            )):
        raise ValueError("Payload nazorat buyurtmasi shakliga mos kelmadi.")
    return table_order_payload(payload)


def preflight(audit, payload, menu_id=None, price_category_id=None):
    org, terminal = payload["organizationId"], payload["terminalGroupId"]
    order = payload["order"]
    item = order["items"][0]
    product_id = item["productId"]
    checks = audit.report["checks"]
    blockers = audit.report["blockers"]

    def check(name, path, request, summarize):
        entry = audit.call(path, request, summarize)
        result = entry["result"] if entry and entry.get("http_status") == 200 else None
        checks[name] = result
        if result is None:
            blockers.append(f"{name} tekshiruvdan o‘tmadi.")
        return result

    def organization(data):
        items = rows(data, "organizations")
        found = one(items, lambda row: row.get("id") == org and row.get("name") == "Yaponcha")
        return {**project(found, "id", "name"), "accessible_count": len(items)}

    def terminal_group(data):
        found = one(rows(data, "terminalGroups"), lambda row: row.get("organizationId") == org)
        group = one(rows(found, "items"), lambda row: row.get("id") == terminal and row.get("name") == "Yaponcha")
        return project(group, "id", "name", "posVersion")

    def terminal_health(data):
        row = one(rows(data, "isAliveStatus"), lambda row: row.get("organizationId") == org
                  and row.get("terminalGroupId") == terminal)
        return {"isAlive": row.get("isAlive") is True}

    def sections(data):
        areas = [r for r in rows(data, "restaurantSections") if r.get("terminalGroupId") == terminal]
        tables = [t for r in areas for t in rows(r, "tables") if t.get("isDeleted") is False]
        table = one(tables, lambda t: t.get("id") == order["tableIds"][0] and t.get("number") == TABLE_NUMBER)
        return {"section_count": len(areas), "active_table_count": len(tables),
                "target_table": project(table, "id", "number")}

    def order_type(data):
        found = one(rows(data, "orderTypes"), lambda row: row.get("organizationId") == org)
        types = rows(found, "items")
        item = one(types, lambda row: row.get("id") == order["orderTypeId"]
                   and row.get("orderServiceType") == "Common" and row.get("isDeleted") is False)
        return {**project(item, "id", "orderServiceType"), "type_count": len(types)}

    def product(data):
        items = rows(data, "items")
        target = one(items, lambda row: row.get("productId") == product_id)
        article_matches = sum(str(row.get("code")).strip() == ARTICLE for row in items)
        previous_ids = {p["productId"] for p in rows(load(DIAGNOSTICS / "products.json"), "products")}
        current_ids = {p["productId"] for p in items}
        return {**project(target, "productId", "name", "code", "type", "defaultSalePrice",
                          "canBuyFromCashdesk", "defaultIncludedInMenu"),
                "article_matches": article_matches, "catalog_count": data.get("totalCount", len(items)),
                "added_product_ids": sorted(current_ids - previous_ids),
                "removed_product_ids": sorted(previous_ids - current_ids),
                "catalog_cashdesk_false_count": sum(p.get("canBuyFromCashdesk") is False for p in items),
                "complete": data.get("totalCount", len(items)) == len(items),
                "requires_variant_review": bool(target.get("productScaleId") or target.get("modifierSchemaId")
                                                or target.get("modifiers"))}

    organization_info = check("organization", "/api/1/organizations", {}, organization)
    if not organization_info:
        return {}
    check("terminal_group", "/api/1/terminal_groups",
          {"organizationIds": [org], "includeDisabled": False}, terminal_group)
    health = check("terminal_health", "/api/1/terminal_groups/is_alive",
                   {"organizationIds": [org], "terminalGroupIds": [terminal]}, terminal_health)
    check("sections_and_table", "/api/1/reserve/available_restaurant_sections",
          {"terminalGroupIds": [terminal]}, sections)
    check("order_type", "/api/1/deliveries/order_types", {"organizationIds": [org]}, order_type)
    if organization_info["accessible_count"] == 1:
        current = check("product", PRODUCTS, {"limit": 1000, "offset": 0, "filters": [
            {"field": "isDeleted", "op": "eq", "value": False},
        ]}, product)
    else:
        current = None
        blockers.append("Nomenklatura bir tashkilotga tegishli ekanini tasdiqlash kerak.")

    stops = check("stop_list", STOP_LIST, {"organizationIds": [org], "terminalGroupsIds": [terminal],
                  "returnSize": True}, lambda data: stop_list_result(data, org, terminal, product_id))
    order_context = verify_external_menu(check, blockers, org, item, menu_id, price_category_id)
    if current and (current.get("name", "").strip().casefold() == PRODUCT_NAME.casefold()
                    and str(current.get("code")).strip() == ARTICLE and current.get("type") == "DISH"):
        probe = audit.call(PERMISSION_PROBE, {
            "organizationId": org, "terminalGroupId": terminal, "items": [item],
        }, probe_result)
    else:
        probe = None
    probe_ok = bool(probe and probe.get("http_status") == 200 and probe["result"] is not None)
    checks["permissions"] = {
        "probe_http_status": probe and probe.get("http_status"),
        "read_only_probe_accepted": probe_ok,
        "create_permission_confirmed": False,
        "note": "Stop-list probe Enterprise va Orders: creating guruhiga bog‘liq. Create huquqi administrator bilan tekshiriladi.",
    }
    checks["manual_confirmation_required"] = [
        "G1-Kassa’da artikel 150 sotuvda va amaldagi narx 50 000 so‘m.",
        "External Menu’da aynan shu mahsulot va narx Yaponcha uchun nashr qilingan.",
        "1-stol bo‘sh va integratsiyaga buyurtma yaratish huquqi berilgan.",
        "Kassa va oshxona xodimlari sinov haqida xabardor.",
    ]

    if health and not health["isAlive"]:
        blockers.append("Terminal isAlive true qaytarmadi.")
    if current:
        if (str(current.get("code")).strip() != ARTICLE or current.get("type") != "DISH"
                or current.get("name", "").strip().casefold() != PRODUCT_NAME.casefold()
                or not current["complete"] or current["article_matches"] != 1
                or current["requires_variant_review"] or current["defaultSalePrice"] != PRICE):
            blockers.append("Mahsulot identifikatori, varianti yoki bazaviy narxi tekshiruvdan o‘tmadi.")
        if current["canBuyFromCashdesk"] is not True:
            blockers.append("canBuyFromCashdesk true emas. Kassadagi sotuv holatini aniqlashtirish kerak.")
    if stops and stops["target_entries"]:
        blockers.append("Mahsulot uchun stop-list cheklovi mavjud.")
    if not probe_ok:
        blockers.append("Stop-list probe muvaffaqiyatli tasdiqlanmadi.")
    elif probe["result"]["rejected_count"]:
        blockers.append("Stop-list probe mahsulotni rad etdi.")
    if audit.halted:
        blockers.append("Avtorizatsiya yoki API limiti sabab preflight to‘xtatildi.")
    return order_context


def order_response(data, payload, from_create):
    if uuid_string(data.get("correlationId")) is None:
        raise ValueError("Buyurtma javobidagi correlationId yaroqsiz.")
    wanted = payload["order"]["id"]
    org = payload["organizationId"]
    orders = [data["orderInfo"]] if from_create else rows(data, "orders")
    matches = [row for row in orders if row.get("id") == wanted and row.get("organizationId") == org]
    if len(matches) != 1:
        return {"state": "Unknown", "total_orders": len(orders), "matched": False}
    order = matches[0]
    state = order.get("creationStatus")
    result = {"state": state if state in ORDER_STATES else "Unknown",
              "matched": True, "total_orders": len(orders)}
    if not from_create and state == "Success":
        expected = payload["order"]
        line = expected["items"][0]
        details = order.get("order")
        verified = False
        if isinstance(details, dict):
            lines = rows(details, "items")
            returned = lines[0] if len(lines) == 1 else {}
            product, order_type = returned.get("product"), details.get("orderType")
            verified = (details.get("tableIds") == expected["tableIds"]
                        and details.get("terminalGroupId") == payload["terminalGroupId"]
                        and isinstance(order_type, dict) and order_type.get("id") == expected["orderTypeId"]
                        and isinstance(product, dict) and product.get("id") == line["productId"]
                        and returned.get("type") == line["type"]
                        and number(returned.get("amount")) and returned["amount"] == line["amount"]
                        and number(returned.get("price")) and returned["price"] == line["price"])
        result["details_verified"] = verified
    return result


def lookup(audit, payload):
    entry = audit.call(LOOKUP, {
        "organizationIds": [payload["organizationId"]], "orderIds": [payload["order"]["id"]],
    }, lambda data: order_response(data, payload, False))
    return {
        "attempted": entry is not None,
        "http_status": entry.get("http_status") if entry else None,
        "result": entry["result"] if entry and entry.get("http_status") == 200 else None,
    }


def follow(audit, payload, state, correlation):
    command = None
    if state not in {"Success", "Error"} and correlation:
        for _ in range(12):
            time.sleep(5)
            entry = audit.call(STATUS, {"organizationId": payload["organizationId"], "correlationId": correlation},
                               lambda data: {"state": data["state"] if data["state"] in ORDER_STATES else "Unknown"})
            result = entry["result"] if entry and entry.get("http_status") == 200 else None
            command = {"http_status": entry.get("http_status") if entry else None,
                       "state": result["state"] if result else "Unknown"}
            if not result:
                break
            state = command["state"]
            if state != "InProgress":
                break
    order_lookup = lookup(audit, payload) if state != "Error" else None
    found = order_lookup["result"] if order_lookup else None
    if found and found["matched"]:
        state = "Unknown" if found["state"] == "Success" and not found["details_verified"] else found["state"]
    elif state == "Success":
        # A successful command is not a verified order until lookup confirms the object.
        state = "Unknown"
    return {"state": state, "command_status": command, "order_lookup": order_lookup}


def create_once(audit, payload, journal):
    current = lookup(audit, payload)["result"]
    if current is None or current["total_orders"] != 0:
        raise ValueError("UUID bo‘yicha bo‘sh javob tasdiqlanmadi. Yuborish bloklandi.")
    journal.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    # Exclusive creation prevents duplicate submission from concurrent runs.
    fd = os.open(journal, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    state_record = {"order_id": payload["order"]["id"], "attempt_reserved_at": now(),
                    "state": "Unknown", "correlation_id": None}
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        json.dump(state_record, stream)
        stream.flush()
        os.fsync(stream.fileno())
    entry = audit.call(CREATE, payload, lambda data: order_response(data, payload, True), transmit=True)
    initial = (entry["result"] or {}).get("state", "Unknown") if entry and entry.get("http_status") == 200 else "Unknown"
    correlation = entry.get("correlation_id") if entry and entry.get("http_status") == 200 else None
    if initial == "Unknown" and entry and entry.get("http_status") in {400, 401, 402, 403, 422, 429}:
        initial = "Error"
    state_record.update(create_status=initial, correlation_id=correlation)
    save(journal, state_record)
    state_record.update(follow(audit, payload, initial, correlation))
    save(journal, state_record)
    return state_record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--execute", action="store_true", help="Interaktiv tasdiq bilan yuborish.")
    mode.add_argument("--status", action="store_true", help="Saqlangan UUID bo‘yicha faqat o‘qish.")
    parser.add_argument("--menu-id", help="Administrator tasdiqlagan External Menu ID.")
    parser.add_argument("--price-category-id", type=UUID, help="Tasdiqlangan narx kategoriyasi UUID’i.")
    args = parser.parse_args()
    payload = expected_payload()
    order_id = payload["order"]["id"]
    journal = Path.home() / ".local/state/yaponcha-iiko" / f"{order_id}.json"
    candidate = DIAGNOSTICS / "test_order_validated.json"
    report = {"started_at": now(), "mode": "status" if args.status else "execute" if args.execute else "dry-run",
              "order_id": order_id, "requests": [], "checks": {}, "blockers": []}
    report_path = (journal.parent / f"{order_id}-{time.time_ns()}.audit.json"
                   if args.execute or args.status else DIAGNOSTICS / "phase3_preflight.json")

    def flush():
        if args.execute or args.status:
            report_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        save(report_path, report)

    try:
        if args.execute and journal.exists():
            raise ValueError("Bu UUID uchun yuborish urinishiga joy band qilingan. --status ishlating.")
        if args.execute and (not sys.stdin.isatty() or expected_payload(candidate) != payload):
            raise ValueError("Interaktiv terminal va tekshirilgan payload talab qilinadi.")
        audit = Audit(report, flush)
        if args.status:
            report["order_lookup"] = lookup(audit, payload)
            found = report["order_lookup"]["result"]
            report["state"] = found["state"] if found else "Unknown"
            if found and found["state"] == "Success" and not found["details_verified"]:
                report["state"] = "Unknown"
            return 0 if report["state"] != "Unknown" else 2

        order_context = preflight(audit, payload, args.menu_id,
                                  str(args.price_category_id) if args.price_category_id else None)
        payload["order"].update(order_context)
        print(json.dumps({"scenario": {"product": PRODUCT_NAME, "article": ARTICLE, "table": TABLE_NUMBER,
                                       "unit_price_uzs": PRICE},
                          "payload": payload, "checks": report["checks"], "blockers": report["blockers"]},
                         ensure_ascii=False, indent=2))
        if not args.execute:
            report["state"] = "DryRun"
            return 0
        if report["blockers"]:
            raise ValueError("Preflight bloklandi. Hisobotdagi sabablarni tekshiring.")
        start = time.monotonic()
        expected = f"TASDIQLAYMAN {order_id}"
        answer = input("Administrator mahsulot, 50 000 so‘m narx, External Menu, bo‘sh stol, huquq va "
                       f"oshxona bilan sinovni tasdiqlasa, ushbu iborani kiriting: {expected}\n> ")
        if answer.strip() != expected or time.monotonic() - start > 120:
            raise ValueError("Interaktiv tasdiq rad etildi yoki vaqti tugadi.")
        outcome = create_once(audit, payload, journal)
        report.update(project(outcome, "state", "create_status", "command_status", "order_lookup"))
        return 0 if report["state"] == "Success" else 2
    except (IikoError, ValueError, OSError, KeyError, TypeError, EOFError, KeyboardInterrupt) as error:
        report["state"] = "Unknown" if args.execute and journal.exists() else "Blocked"
        report["local_error"] = str(error) if type(error) is ValueError else type(error).__name__
        return 2
    finally:
        report["finished_at"] = now()
        flush()
        print(f"Holat {report.get('state', 'Unknown')}. Hisobot {report_path}")


if __name__ == "__main__":
    sys.exit(main())
