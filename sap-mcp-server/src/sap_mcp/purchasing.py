"""Purchasing use cases: the data scope (company codes, plants) is enforced here, not in the prompt."""

from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel

from .config import Settings
from .odata import (
    BP_SERVICE,
    PO_SERVICE,
    STOCK_SERVICE,
    SapClient,
    SapError,
    format_date,
    literal,
    parse_date,
    schedule_line_path,
)
from .state import State


class OrderSummary(BaseModel):
    purchase_order: str
    company_code: str
    supplier: str
    order_date: date | None
    currency: str


class ScheduleLine(BaseModel):
    schedule_line: str
    delivery_date: date | None
    quantity: Decimal


class OrderItem(BaseModel):
    item: str
    material: str
    description: str
    plant: str
    quantity: Decimal
    unit: str
    net_price: Decimal
    schedule_lines: list[ScheduleLine]


class OrderDetail(OrderSummary):
    items: list[OrderItem]


class Supplier(BaseModel):
    supplier: str
    name: str
    purchasing_blocked: bool


class Stock(BaseModel):
    material: str
    plant: str
    storage_location: str
    quantity: Decimal
    unit: str


class Proposal(BaseModel):
    proposal_id: str
    status: str
    purchase_order: str
    item: str
    schedule_line: str
    current_delivery_date: date
    new_delivery_date: date
    reason: str
    result: str | None = None


def to_proposal(row: dict[str, Any]) -> Proposal:
    return Proposal(
        proposal_id=row["id"],
        status=row["status"],
        purchase_order=row["purchase_order"],
        item=row["item"],
        schedule_line=row["schedule_line"],
        current_delivery_date=row["current_date_value"],
        new_delivery_date=row["new_date_value"],
        reason=row["reason"],
        result=row["result"],
    )


def _summary(raw: dict[str, Any]) -> dict[str, Any]:
    return {
        "purchase_order": raw["PurchaseOrder"],
        "company_code": raw["CompanyCode"],
        "supplier": raw["Supplier"],
        "order_date": parse_date(raw.get("PurchaseOrderDate")),
        "currency": raw["DocumentCurrency"],
    }


class Purchasing:
    def __init__(self, sap: SapClient, state: State, settings: Settings):
        self.sap, self.state, self.settings = sap, state, settings

    async def search_orders(self, supplier: str | None, ordered_after: date | None, limit: int) -> list[OrderSummary]:
        codes = sorted(self.settings.allowed_company_codes)
        if not codes:
            return []
        filters = ["(" + " or ".join(f"CompanyCode eq {literal(c)}" for c in codes) + ")"]
        if supplier:
            filters.append(f"Supplier eq {literal(supplier)}")
        if ordered_after:
            filters.append(f"PurchaseOrderDate ge datetime'{ordered_after.isoformat()}T00:00:00'")
        rows = await self.sap.query(
            f"{PO_SERVICE}/A_PurchaseOrder", filter=" and ".join(filters), top=limit, orderby="PurchaseOrderDate desc"
        )
        return [OrderSummary(**_summary(row)) for row in rows]

    async def order(self, number: str) -> OrderDetail:
        raw = await self.sap.get(
            f"{PO_SERVICE}/A_PurchaseOrder({literal(number)})",
            expand="to_PurchaseOrderItem,to_PurchaseOrderItem/to_ScheduleLine",
        )
        if raw["CompanyCode"] not in self.settings.allowed_company_codes:
            # Same wording as a missing order: do not reveal that it exists.
            raise SapError("Not found in SAP.")
        items = [
            OrderItem(
                item=i["PurchaseOrderItem"],
                material=i["Material"],
                description=i["PurchaseOrderItemText"],
                plant=i["Plant"],
                quantity=i["OrderQuantity"],
                unit=i["PurchaseOrderQuantityUnit"],
                net_price=i["NetPriceAmount"],
                schedule_lines=[
                    ScheduleLine(
                        schedule_line=s["ScheduleLine"],
                        delivery_date=parse_date(s["ScheduleLineDeliveryDate"]),
                        quantity=s["ScheduleLineOrderQuantity"],
                    )
                    for s in i["to_ScheduleLine"]["results"]
                ],
            )
            for i in raw["to_PurchaseOrderItem"]["results"]
        ]
        return OrderDetail(**_summary(raw), items=items)

    async def supplier(self, number: str) -> Supplier:
        raw = await self.sap.get(f"{BP_SERVICE}/A_Supplier({literal(number)})")
        return Supplier(
            supplier=raw["Supplier"], name=raw["SupplierName"], purchasing_blocked=raw["PurchasingIsBlocked"]
        )

    async def stock(self, material: str, plant: str | None) -> list[Stock]:
        plants = self.settings.allowed_plants
        if plant:
            plants = plants & {plant}
        if not plants:
            return []
        # Stock type 01 is unrestricted-use stock.
        filters = [f"Material eq {literal(material)}", "InventoryStockType eq '01'"]
        filters.append("(" + " or ".join(f"Plant eq {literal(p)}" for p in sorted(plants)) + ")")
        rows = await self.sap.query(f"{STOCK_SERVICE}/A_MatlStkInAcctMod", filter=" and ".join(filters), top=200)
        return [
            Stock(
                material=r["Material"],
                plant=r["Plant"],
                storage_location=r["StorageLocation"],
                quantity=r["MatlWrhsStkQtyInMatlBaseUnit"],
                unit=r["MaterialBaseUnit"],
            )
            for r in rows
        ]

    async def propose_delivery_date(self, order: str, item: str, line: str, new: date, reason: str) -> Proposal:
        if new < datetime.now(UTC).date():
            raise SapError("The new delivery date is in the past.")
        await self.order(order)  # enforces the company-code scope
        raw = await self.sap.get(schedule_line_path(order, item, line))
        current = parse_date(raw["ScheduleLineDeliveryDate"])
        if current is None:
            raise SapError("The schedule line has no delivery date to change.")
        if current == new:
            raise SapError("The schedule line already has that delivery date.")
        row = self.state.add_proposal(
            order=order,
            item=item,
            line=line,
            current=current,
            new=new,
            etag=raw["__metadata"]["etag"],
            reason=reason,
            ttl_hours=self.settings.proposal_ttl_hours,
        )
        return to_proposal(row)

    async def approve(self, proposal_id: str, actor: str) -> Proposal:
        """Execute a proposal. Only the approval CLI calls this; no MCP tool does."""
        if not self.state.decide(proposal_id, "executing", actor):
            raise SapError("That proposal is not pending. It may be decided already, or expired.")
        row = self.state.proposal(proposal_id)
        arguments = {"proposal_id": proposal_id}
        try:
            # Scope may have been narrowed since the proposal was made.
            await self.order(row["purchase_order"])
            await self.sap.patch(
                schedule_line_path(row["purchase_order"], row["item"], row["schedule_line"]),
                {"ScheduleLineDeliveryDate": format_date(date.fromisoformat(row["new_date_value"]))},
                etag=row["etag"],
            )
        except Exception as exc:
            # A timeout can mean SAP did apply the change, so never retry: a person checks.
            self.state.finish(proposal_id, "failed", str(exc))
            self.state.audit(actor, "approve", arguments, "error", str(exc))
            raise
        self.state.finish(proposal_id, "executed", "Delivery date changed in SAP.")
        self.state.audit(actor, "approve", arguments, "ok")
        return to_proposal(self.state.proposal(proposal_id))

    def reject(self, proposal_id: str, actor: str) -> Proposal:
        if not self.state.decide(proposal_id, "rejected", actor):
            raise SapError("That proposal is not pending. It may be decided already, or expired.")
        self.state.audit(actor, "reject", {"proposal_id": proposal_id}, "ok")
        return to_proposal(self.state.proposal(proposal_id))
