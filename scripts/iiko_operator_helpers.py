"""Connection and timing helpers for the interactive iiko operator CLI."""
import time
from datetime import datetime
from pathlib import Path
from urllib.error import HTTPError
from zoneinfo import ZoneInfo

BACKEND = Path(__file__).resolve().parents[1] / "backend"
ZONE = ZoneInfo("Asia/Tashkent")


def now():
    return datetime.now(ZONE).isoformat(timespec="seconds")


class TimedTransport:
    def __init__(self, transport, requests):
        self.transport = transport
        self.requests = requests

    def open(self, request, *, timeout):
        entry = {"endpoint": request.selector, "timestamp": now(), "http_status": None}
        start = time.monotonic()
        try:
            response = self.transport.open(request, timeout=timeout)
            entry["http_status"] = response.status
            return response
        except HTTPError as error:
            entry["http_status"] = error.code
            raise
        finally:
            entry["response_ms"] = round((time.monotonic() - start) * 1000, 1)
            self.requests.append(entry)


def connect(records):
    from dotenv import load_dotenv
    from menu.iiko import IikoClient

    load_dotenv(BACKEND / ".env")
    client = IikoClient(lambda *_: None)
    client.opener = TimedTransport(client.opener, records)
    return client
