"""Choose an action for a risky order. Rules decide and are testable; a language model may only rephrase."""

from collections.abc import Callable, Sequence
from datetime import date
from typing import Any

from pydantic import BaseModel
from sklearn.feature_extraction.text import TfidfVectorizer

CLAUSE_QUESTION = "late delivery penalty, expedite shipping and who pays for air freight"


class Clause(BaseModel):
    section: str
    text: str


class Recommendation(BaseModel):
    action: str  # "transfer_stock", "second_source", "expedite" or "monitor"
    headline: str
    facts: list[str]
    contract: list[Clause]
    explanation: str
    explanation_source: str  # "template" or "model"


def rank_clauses(clauses: Sequence[Clause], question: str = CLAUSE_QUESTION, top: int = 2) -> list[Clause]:
    """Simple text ranking. One supplier has a handful of clauses, so this needs no search index."""
    if not clauses:
        return []
    texts = [f"{c.section} {c.text}" for c in clauses]
    matrix = TfidfVectorizer(stop_words="english").fit_transform([*texts, question])
    scores = (matrix[:-1] @ matrix[-1].T).toarray().ravel()
    return [clauses[i] for i in sorted(range(len(clauses)), key=lambda i: -scores[i])[:top]]


def recommend(
    order: dict[str, Any],
    stock: Sequence[dict[str, Any]],
    options: Sequence[dict[str, Any]],
    clauses: Sequence[Clause],
    today: date,
    write: Callable[[str], str] | None = None,
) -> Recommendation:
    needed = float(order["open_quantity"])
    days_left = (order["due_date"] - today).days
    risk = float(order["risk"] or 0)
    current = next((o for o in options if o["supplier"] == order["supplier"]), None)
    facts = [
        f"{order['supplier_name']} still owes {needed:,.0f} units of {order['description']}.",
        f"Due in {days_left} days, with a {risk:.0%} risk of being late."
        if days_left >= 0
        else f"It is {-days_left} days overdue.",
    ]
    enough = next((s for s in stock if s["stock"] >= needed), None)
    # Only suppliers that are clearly more reliable and can deliver in time.
    current_rate = float(current["late_rate"]) if current else 1.0
    better = [
        o
        for o in options
        if o["supplier"] != order["supplier"]
        and float(o["late_rate"]) <= current_rate - 0.10
        and float(o["average_days"]) <= days_left
    ]
    if risk < 0.3:
        action, headline = "monitor", "No action needed now"
    elif enough:
        action = "transfer_stock"
        headline = f"Cover the gap with stock from plant {enough['plant']}"
        facts.append(f"Plant {enough['plant']} holds {enough['stock']:,.0f} units. Check its own demand first.")
    elif better:
        best = min(better, key=lambda o: float(o["late_rate"]))
        action, headline = "second_source", f"Order a safety quantity from {best['supplier_name']}"
        change = float(best["average_price"]) / float(order["unit_price"]) - 1
        facts.append(
            f"{best['supplier_name']} is late {float(best['late_rate']):.0%} of the time, against {current_rate:.0%}, "
            f"and usually takes {float(best['average_days']):.0f} days. "
            f"Its price is {change:+.0%} compared to this order."
        )
    else:
        action, headline = "expedite", f"Ask {order['supplier_name']} to expedite"
        facts.append("No other plant has enough stock, and no better supplier can deliver in time.")

    contract = [] if action == "monitor" else rank_clauses(clauses)
    explanation, source = " ".join(facts), "template"
    if write:
        evidence = "\n".join([f"Decision: {headline}", *facts, *(f"Contract, {c.section}: {c.text}" for c in contract)])
        try:
            written = write(evidence).strip()
        except Exception:  # noqa: S110, BLE001 - the explanation is a nicety; the recommendation stands without it
            written = ""
        if written:
            explanation, source = written, "model"
    return Recommendation(
        action=action,
        headline=headline,
        facts=facts,
        contract=contract,
        explanation=explanation,
        explanation_source=source,
    )
