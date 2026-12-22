import json
from uuid import UUID

from django.core.management.base import BaseCommand, CommandError

from menu.iiko import IikoClient, IikoError


def select_fields(items, *fields):
    return [{field: item[field] for field in fields if field in item} for item in items]


class Command(BaseCommand):
    help = "iiko Cloud tashkiloti, terminali, menyu ro‘yxati va stollarini o‘qish rejimida tekshiradi."
    requires_system_checks = []

    def add_arguments(self, parser):
        organization = parser.add_mutually_exclusive_group()
        organization.add_argument("--organization", type=UUID)
        organization.add_argument("--organization-name")
        parser.add_argument("--terminal-group", type=UUID)
        parser.add_argument("--include-disabled", action="store_true")
        parser.add_argument("--menus", action="store_true")
        parser.add_argument("--stop-lists", action="store_true")
        parser.add_argument("--tables", action="store_true")

    def handle(self, *args, **options):
        organization = options["organization"]
        organization_name = options["organization_name"]
        terminal = options["terminal_group"]
        if terminal and not (organization or organization_name):
            raise CommandError("--terminal-group uchun --organization ham kerak.")
        if (options["tables"] or options["stop_lists"]) and not (organization or organization_name):
            raise CommandError("--tables va --stop-lists uchun tashkilotni tanlang.")

        failures = []
        try:
            client = IikoClient(self.write_http_status)
            organizations = select_fields(client.organizations()["organizations"], "id", "name")
            self.write_result("Tashkilotlar", organizations)
            if organization_name:
                matches = [item["id"] for item in organizations
                           if item["name"].strip().casefold() == organization_name.strip().casefold()]
                if len(matches) != 1:
                    raise CommandError("Nom bo‘yicha bitta tashkilot topilmadi. --organization bilan ID kiriting.")
                organization = matches[0]
            if organization:
                organization = str(organization)
                terminal = self.select_terminal(
                    client, organization, terminal, organizations,
                    auto_select=options["tables"] or options["stop_lists"],
                    include_disabled=options["include_disabled"],
                )
            if terminal:
                self.read_step(failures, "Terminal aloqasi", lambda: select_fields(
                    client.terminal_health(organization, terminal)["isAliveStatus"], "terminalGroupId", "isAlive",
                ))
            elif options["tables"] or options["stop_lists"]:
                self.stderr.write("Terminal aloqasi tekshirilmadi: bitta terminal guruhi tanlanmadi.")
                failures.append("Terminal aloqasi")
            if options["menus"]:
                self.read_step(failures, "Tashqi menyular", lambda: select_fields(
                    client.external_menus().get("externalMenus") or [], "id", "name",
                ))
            if options["stop_lists"]:
                self.read_step(failures, "Stop-list", lambda: self.stop_list_entries(client, organization, terminal))
            if options["tables"] and terminal:
                self.read_step(failures, "Zallar va stollar", lambda: self.sections_and_tables(client, terminal))
            elif options["tables"]:
                self.stderr.write("Zallar va stollar tekshirilmadi: terminal guruhi ID’si kerak.")
                failures.append("Zallar va stollar")
        except IikoError as error:
            raise CommandError(str(error)) from None
        except (KeyError, TypeError):
            raise CommandError("iiko javobida kutilgan ma’lumotlar topilmadi.") from None
        if failures:
            raise CommandError("Muvaffaqiyatsiz tekshiruvlar: " + ", ".join(failures))

    def select_terminal(self, client, organization, terminal, organizations, *, auto_select, include_disabled):
        if organization not in {item.get("id") for item in organizations}:
            raise CommandError("Tanlangan tashkilot API kalitiga ko‘rinadigan ro‘yxatda yo‘q.")
        response = client.terminal_groups(organization, include_disabled=include_disabled)
        groups = {}
        for key in ("terminalGroups", "terminalGroupsInSleep"):
            groups[key] = [
                item for group in response[key]
                if group["organizationId"] == organization
                for item in select_fields(group["items"], "id", "name")
            ]
        self.write_result("Terminal guruhlari", groups)
        ids = {item["id"] for entries in groups.values() for item in entries}
        if terminal is None:
            return next(iter(ids)) if auto_select and len(ids) == 1 else None

        terminal_id = str(terminal)
        if terminal_id not in ids:
            raise CommandError("Tanlangan terminal guruhi shu tashkilot ro‘yxatida yo‘q.")
        return terminal_id

    def read_step(self, failures, label, fetch):
        try:
            self.write_result(label, fetch())
        except IikoError as error:
            failures.append(label)
            self.stderr.write(str(error))

    def stop_list_entries(self, client, organization, terminal):
        response = client.stop_lists(organization, terminal)
        return [
            {
                "terminalGroupId": terminal_list["terminalGroupId"],
                "items": select_fields(terminal_list["items"], "productId", "sizeId", "sku", "balance"),
            }
            for group in response["terminalGroupStopLists"] if group["organizationId"] == organization
            for terminal_list in group["items"] if terminal is None or terminal_list["terminalGroupId"] == terminal
        ]

    def sections_and_tables(self, client, terminal):
        sections = client.restaurant_sections(terminal)["restaurantSections"]
        return [
            {
                "id": section["id"],
                "name": section["name"],
                "tables": select_fields(
                    [table for table in section["tables"] if not table.get("isDeleted")],
                    "id", "name", "number",
                ),
            }
            for section in sections if section["terminalGroupId"] == terminal
        ]

    def write_result(self, label, data):
        self.stdout.write(f"{label}\n{json.dumps(data, ensure_ascii=False, indent=2)}")

    def write_http_status(self, path, status):
        self.stdout.write(f"POST {path} — HTTP {status}")
