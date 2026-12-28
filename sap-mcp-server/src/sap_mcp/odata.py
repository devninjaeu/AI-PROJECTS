"""Small async client for the SAP OData V2 services this project uses."""

import re
from datetime import UTC, date, datetime
from typing import Any

import httpx

from .config import Settings

PO_SERVICE = "/sap/opu/odata/sap/API_PURCHASEORDER_PROCESS_SRV"
BP_SERVICE = "/sap/opu/odata/sap/API_BUSINESS_PARTNER"
STOCK_SERVICE = "/sap/opu/odata/sap/API_MATERIAL_STOCK_SRV"

_V2_DATE = re.compile(r"^/Date\((-?\d+)(?:[+-]\d+)?\)/$")


class SapError(Exception):
    """An SAP failure, with a message that is safe to show to the model."""


class ConcurrentChangeError(SapError):
    pass


def literal(value: str) -> str:
    """Quote a value for $filter or a key. Doubling quotes stops OData injection."""
    return "'" + value.replace("'", "''") + "'"


def parse_date(value: str | None) -> date | None:
    if not value:
        return None
    match = _V2_DATE.match(value)
    if not match:
        raise SapError(f"SAP returned an unexpected date format: {value!r}")
    return datetime.fromtimestamp(int(match[1]) / 1000, UTC).date()


def format_date(value: date) -> str:
    millis = int(datetime(value.year, value.month, value.day, tzinfo=UTC).timestamp() * 1000)
    return f"/Date({millis})/"


def schedule_line_path(order: str, item: str, line: str) -> str:
    return (
        f"{PO_SERVICE}/A_PurchaseOrderScheduleLine(PurchasingDocument={literal(order)},"
        f"PurchasingDocumentItem={literal(item)},ScheduleLine={literal(line)})"
    )


class SapClient:
    def __init__(self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None):
        self._http = httpx.AsyncClient(
            base_url=settings.base_url,
            auth=(settings.username, settings.password.get_secret_value()),
            headers={"Accept": "application/json", "sap-client": settings.client},
            timeout=settings.timeout_seconds,
            transport=transport,
        )

    async def close(self) -> None:
        await self._http.aclose()

    async def _send(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        try:
            response = await self._http.request(method, path, **kwargs)
        except httpx.TimeoutException as exc:
            raise SapError("SAP did not answer in time.") from exc
        except httpx.TransportError as exc:
            raise SapError("Could not reach SAP.") from exc
        if response.status_code == 412:
            raise ConcurrentChangeError("The document changed in SAP since it was read.")
        if response.status_code in (401, 403):
            raise SapError("SAP refused access. Check the technical user's authorisations.")
        if response.status_code == 404:
            raise SapError("Not found in SAP.")
        if response.is_error:
            raise SapError(f"SAP returned an error (HTTP {response.status_code}): {_message(response)}")
        return response

    async def query(
        self,
        path: str,
        *,
        filter: str | None = None,
        top: int = 50,
        expand: str | None = None,
        orderby: str | None = None,
    ) -> list[dict[str, Any]]:
        params = {"$format": "json", "$top": str(top)}
        if filter:
            params["$filter"] = filter
        if expand:
            params["$expand"] = expand
        if orderby:
            params["$orderby"] = orderby
        response = await self._send("GET", path, params=params)
        return response.json()["d"]["results"]

    async def get(self, path: str, *, expand: str | None = None) -> dict[str, Any]:
        params = {"$format": "json"}
        if expand:
            params["$expand"] = expand
        return (await self._send("GET", path, params=params)).json()["d"]

    async def patch(self, path: str, body: dict[str, Any], *, etag: str) -> None:
        # SAP Gateway wants a CSRF token from the same session (the client keeps the cookies),
        # and If-Match so that a change based on stale data is refused instead of overwriting.
        service_root = "/".join(path.split("/")[:6]) + "/"
        token = (await self._send("GET", service_root, headers={"X-CSRF-Token": "Fetch"})).headers.get("x-csrf-token")
        if not token:
            raise SapError("SAP did not issue a CSRF token.")
        await self._send("PATCH", path, json=body, headers={"X-CSRF-Token": token, "If-Match": etag})


def _message(response: httpx.Response) -> str:
    try:
        return str(response.json()["error"]["message"]["value"])[:300]
    except (ValueError, KeyError, TypeError):
        return "no details"
