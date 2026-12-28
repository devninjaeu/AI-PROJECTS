"""A stand-in for SAP Gateway with made-up data, so the project runs without an SAP system.

It copies the behaviours that matter to a client: OData V2 envelopes and dates, basic auth, CSRF tokens and
ETags. It supports only the filters this project sends.
"""

import re
import secrets
from datetime import UTC, date, datetime, timedelta
from typing import Any

import uvicorn
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials

from .odata import BP_SERVICE, PO_SERVICE, STOCK_SERVICE, format_date

_CONDITION = re.compile(r"(\w+) (eq|ge) (?:datetime)?'((?:[^']|'')*)'")


def _data(today: date) -> dict[str, Any]:
    orders, items, lines = [], [], []

    def add(number: str, company: str, supplier: str, age: int, rows: list[tuple]) -> None:
        orders.append(
            {
                "PurchaseOrder": number,
                "CompanyCode": company,
                "Supplier": supplier,
                "PurchaseOrderDate": format_date(today - timedelta(days=age)),
                "DocumentCurrency": "EUR",
            }
        )
        for index, (material, text, plant, qty, price, due) in enumerate(rows, 1):
            item = str(index * 10)
            items.append(
                {
                    "PurchaseOrder": number,
                    "PurchaseOrderItem": item,
                    "Material": material,
                    "PurchaseOrderItemText": text,
                    "Plant": plant,
                    "OrderQuantity": str(qty),
                    "PurchaseOrderQuantityUnit": "EA",
                    "NetPriceAmount": price,
                }
            )
            lines.append(
                {
                    "PurchasingDocument": number,
                    "PurchasingDocumentItem": item,
                    "ScheduleLine": "1",
                    "ScheduleLineDeliveryDate": format_date(today + timedelta(days=due)),
                    "ScheduleLineOrderQuantity": str(qty),
                    "_version": 1,
                }
            )

    add(
        "4500000101",
        "1010",
        "1000010",
        20,
        [("PUMP-100", "Hydraulic pump", "1010", 40, "310.00", 12), ("SEAL-200", "Seal kit", "1010", 400, "4.50", 12)],
    )
    add("4500000102", "1010", "1000020", 9, [("MOTOR-300", "Servo motor", "1020", 15, "820.00", 25)])
    add("4500000103", "1010", "1000010", 3, [("PUMP-100", "Hydraulic pump", "1020", 10, "310.00", 30)])
    add("4500000900", "2020", "1000030", 5, [("CHIP-900", "Restricted component", "2020", 5, "9900.00", 8)])
    stock = [
        ("PUMP-100", "1010", "0001", 6),
        ("PUMP-100", "1020", "0001", 55),
        ("SEAL-200", "1010", "0002", 120),
        ("CHIP-900", "2020", "0001", 3),
    ]
    return {
        "orders": orders,
        "items": items,
        "lines": lines,
        "suppliers": [
            {"Supplier": "1000010", "SupplierName": "Nordwerk Hydraulics (demo)", "PurchasingIsBlocked": False},
            {"Supplier": "1000020", "SupplierName": "Alpine Drives (demo)", "PurchasingIsBlocked": False},
            {"Supplier": "1000030", "SupplierName": "Delta Components (demo)", "PurchasingIsBlocked": True},
        ],
        "stock": [
            {
                "Material": m,
                "Plant": p,
                "StorageLocation": s,
                "InventoryStockType": "01",
                "MatlWrhsStkQtyInMatlBaseUnit": str(q),
                "MaterialBaseUnit": "EA",
            }
            for m, p, s, q in stock
        ],
    }


def _comparable(value: str) -> str:
    match = re.match(r"/Date\((\d+)\)/", value)
    return datetime.fromtimestamp(int(match[1]) / 1000, UTC).strftime("%Y-%m-%dT%H:%M:%S") if match else value


def _filter(rows: list[dict], expression: str | None) -> list[dict]:
    """AND of groups; conditions on the same field with `eq` are alternatives."""
    if not expression:
        return rows
    leftover = re.sub(r"[()\s]|\band\b|\bor\b", "", _CONDITION.sub("", expression))
    if leftover:
        raise HTTPException(400, "Filter not supported by the mock")
    equal: dict[str, set[str]] = {}
    at_least: dict[str, str] = {}
    for field, op, value in _CONDITION.findall(expression):
        if op == "eq":
            equal.setdefault(field, set()).add(value.replace("''", "'"))
        else:
            at_least[field] = value
    return [
        r
        for r in rows
        if all(r[f] in v for f, v in equal.items()) and all(_comparable(r[f]) >= v for f, v in at_least.items())
    ]


def create_app(username: str = "demo", password: str = "demo") -> FastAPI:  # noqa: S107
    data = _data(datetime.now(UTC).date())
    basic = HTTPBasic()

    def login(credentials: HTTPBasicCredentials = Depends(basic)) -> None:  # noqa: B008
        ok = secrets.compare_digest(credentials.username.encode(), username.encode())
        if not (secrets.compare_digest(credentials.password.encode(), password.encode()) and ok):
            raise HTTPException(401)

    app = FastAPI(title="Mock SAP Gateway", dependencies=[Depends(login)])
    app.state.data = data
    token = secrets.token_urlsafe(16)

    def results(rows: list[dict]) -> dict[str, Any]:
        return {"d": {"results": rows}}

    def one(rows: list[dict], **keys: str) -> dict[str, Any]:
        for row in rows:
            if all(row[k] == v for k, v in keys.items()):
                return row
        raise HTTPException(404)

    def etag(line: dict[str, Any]) -> str:
        return f'W/"{line["_version"]}"'

    def public(line: dict[str, Any]) -> dict[str, Any]:
        return {"__metadata": {"etag": etag(line)}, **{k: v for k, v in line.items() if k != "_version"}}

    @app.exception_handler(HTTPException)
    async def error(_: Request, exc: HTTPException) -> JSONResponse:
        body = {"error": {"code": str(exc.status_code), "message": {"lang": "en", "value": str(exc.detail)}}}
        return JSONResponse(body, exc.status_code, headers=exc.headers)

    @app.get(PO_SERVICE + "/")
    def service_root(request: Request, response: Response) -> dict[str, Any]:
        if request.headers.get("x-csrf-token", "").lower() == "fetch":
            response.headers["x-csrf-token"] = token
            response.set_cookie("SAP_SESSIONID", "mock")
        return {"d": {"EntitySets": ["A_PurchaseOrder", "A_PurchaseOrderItem", "A_PurchaseOrderScheduleLine"]}}

    @app.get(PO_SERVICE + "/A_PurchaseOrder")
    def orders(request: Request) -> dict[str, Any]:
        rows = _filter(data["orders"], request.query_params.get("$filter"))
        rows = sorted(rows, key=lambda r: _comparable(r["PurchaseOrderDate"]), reverse=True)
        return results(rows[: int(request.query_params.get("$top", 100))])

    @app.get(PO_SERVICE + "/A_PurchaseOrder('{number}')")
    def order(number: str) -> dict[str, Any]:
        header = one(data["orders"], PurchaseOrder=number)
        items = [
            {
                **i,
                "to_ScheduleLine": {
                    "results": [
                        public(s)
                        for s in data["lines"]
                        if (s["PurchasingDocument"], s["PurchasingDocumentItem"]) == (number, i["PurchaseOrderItem"])
                    ]
                },
            }
            for i in data["items"]
            if i["PurchaseOrder"] == number
        ]
        return {"d": {**header, "to_PurchaseOrderItem": {"results": items}}}

    line_path = (
        PO_SERVICE + "/A_PurchaseOrderScheduleLine(PurchasingDocument='{po}',"
        "PurchasingDocumentItem='{item}',ScheduleLine='{line}')"
    )

    @app.get(line_path)
    def schedule_line(po: str, item: str, line: str) -> dict[str, Any]:
        found = one(data["lines"], PurchasingDocument=po, PurchasingDocumentItem=item, ScheduleLine=line)
        return {"d": public(found)}

    @app.patch(line_path, status_code=204)
    async def change_line(po: str, item: str, line: str, request: Request) -> Response:
        if request.headers.get("x-csrf-token") != token or "SAP_SESSIONID" not in request.cookies:
            raise HTTPException(403, "CSRF token validation failed")
        found = one(data["lines"], PurchasingDocument=po, PurchasingDocumentItem=item, ScheduleLine=line)
        if request.headers.get("if-match") != etag(found):
            raise HTTPException(412, "Precondition failed")
        found["ScheduleLineDeliveryDate"] = (await request.json())["ScheduleLineDeliveryDate"]
        found["_version"] += 1
        return Response(status_code=204)

    @app.get(BP_SERVICE + "/A_Supplier('{number}')")
    def supplier(number: str) -> dict[str, Any]:
        return {"d": one(data["suppliers"], Supplier=number)}

    @app.get(STOCK_SERVICE + "/A_MatlStkInAcctMod")
    def stock(request: Request) -> dict[str, Any]:
        return results(_filter(data["stock"], request.query_params.get("$filter")))

    return app


def main() -> None:
    uvicorn.run(create_app(), host="127.0.0.1", port=8100)
