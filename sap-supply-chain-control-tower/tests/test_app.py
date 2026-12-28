from datetime import date

import pytest
from fastapi.testclient import TestClient

from control_tower.api import create_app
from control_tower.recommend import Clause, rank_clauses, recommend

TODAY = date(2026, 6, 1)
ORDER = {
    "open_quantity": 50.0,
    "due_date": date(2026, 7, 1),
    "risk": 0.7,
    "supplier": "A",
    "supplier_name": "Acme",
    "description": "Pump",
    "unit_price": 10.0,
}
CURRENT = {"supplier": "A", "supplier_name": "Acme", "late_rate": 0.5, "average_days": 20, "average_price": 10.0}
BETTER = {"supplier": "B", "supplier_name": "Best", "late_rate": 0.1, "average_days": 20, "average_price": 11.0}
SLOW = {**BETTER, "average_days": 45}


@pytest.fixture(scope="module")
def client(backend):
    return TestClient(create_app(backend))


@pytest.mark.parametrize(
    ("change", "stock", "options", "expected"),
    [
        ({}, [{"plant": "2", "stock": 60.0}], [CURRENT, BETTER], "transfer_stock"),
        ({}, [{"plant": "2", "stock": 40.0}], [CURRENT, BETTER], "second_source"),
        ({}, [], [CURRENT, SLOW], "expedite"),
        ({}, [], [], "expedite"),
        ({"risk": 0.1}, [{"plant": "2", "stock": 60.0}], [CURRENT, BETTER], "monitor"),
        ({"risk": None}, [], [], "monitor"),
    ],
)
def test_rules(change, stock, options, expected):
    assert recommend({**ORDER, **change}, stock, options, [], TODAY).action == expected


def test_model_can_rephrase_but_not_decide_and_may_fail():
    def broken(_):
        raise TimeoutError

    plain = recommend(ORDER, [], [], [], TODAY, broken)
    assert plain.explanation_source == "template" and plain.explanation
    written = recommend(ORDER, [], [], [], TODAY, lambda evidence: "Please do something else.")
    assert (written.action, written.explanation_source) == ("expedite", "model")


def test_relevant_clauses_come_first():
    clauses = [
        Clause(section="Payment terms", text="Invoices are due in 30 days."),
        Clause(section="Late delivery", text="The buyer may claim a penalty for late delivery."),
        Clause(section="Expedited shipping", text="The supplier pays for air freight."),
    ]
    assert {c.section for c in rank_clauses(clauses)} == {"Late delivery", "Expedited shipping"}


def test_full_flow(client):
    overview = client.get("/api/overview").json()
    assert overview["summary"]["open_lines"] == len(overview["orders"]) > 20
    order = overview["orders"][0]
    path = f"/api/orders/{order['order_line']}"
    detail = client.get(path).json()
    assert detail["order"]["order_line"] == order["order_line"] and detail["recommendation"]["headline"]
    body = {"decision": "approve", "action": detail["recommendation"]["action"], "comment": "ok"}
    assert client.post(f"{path}/decisions", json=body).status_code == 201
    saved = client.get(path).json()["decisions"][0]
    assert (saved["decided_by"], saved["decision"]) == ("local-user", "approve")


def test_bad_requests(client):
    good = {"decision": "approve", "action": "expedite"}
    assert client.get("/api/orders/9999999999-00010").status_code == 404
    assert client.get("/api/orders/x' OR 1=1 --").status_code == 422
    assert client.post("/api/orders/9999999999-00010/decisions", json=good).status_code == 404
    assert client.post("/api/orders/9999999999-00010/decisions", json={**good, "decision": "maybe"}).status_code == 422


def test_suggested_questions_work(client):
    for question in client.get("/api/overview").json()["suggested_questions"]:
        assert client.post("/api/ask", json={"question": question}).json()["rows"]
    assert "only answers" in client.post("/api/ask", json={"question": "What is the weather?"}).json()["text"]


def test_page_and_security_headers(client):
    page = client.get("/")
    assert "Control Tower" in page.text
    assert page.headers["content-security-policy"] == "default-src 'self'"
