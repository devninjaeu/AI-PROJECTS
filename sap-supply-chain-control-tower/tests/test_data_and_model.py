from datetime import UTC, date, datetime, timedelta

import pandas as pd
import pytest

from control_tower.demo_data import generate
from control_tower.local import build_database
from control_tower.risk import score, train

TODAY = datetime.now(UTC).date()


def day(offset):
    return (TODAY + timedelta(days=offset)).strftime("%Y%m%d")


def tables(items, receipts):
    """items: (order, ordered, due, quantity, price, price unit, deleted); receipts: (order, movement, day, qty)."""
    return {
        "raw_ekko": pd.DataFrame(
            [(i[0], "1010", "S1", day(i[1]), "EUR") for i in items],
            columns=["EBELN", "BUKRS", "LIFNR", "BEDAT", "WAERS"],
        ),
        "raw_ekpo": pd.DataFrame(
            [(i[0], "00010", "M1", "Part", "1010", *i[3:7]) for i in items],
            columns=["EBELN", "EBELP", "MATNR", "TXZ01", "WERKS", "MENGE", "NETPR", "PEINH", "LOEKZ"],
        ),
        "raw_eket": pd.DataFrame(
            [(i[0], "00010", "0001", day(i[2]), i[3]) for i in items],
            columns=["EBELN", "EBELP", "ETENR", "EINDT", "MENGE"],
        ),
        "raw_ekbe": pd.DataFrame(
            [(r[0], "00010", "1", r[1], day(r[2]), r[3]) for r in receipts],
            columns=["EBELN", "EBELP", "VGABE", "BWART", "BUDAT", "MENGE"],
        ),
        "raw_lfa1": pd.DataFrame([("S1", "Supplier", "DE")], columns=["LIFNR", "NAME1", "LAND1"]),
        "raw_mard": pd.DataFrame(
            [("M1", "1010", "0001", 5), ("M1", "1010", "0002", 7)], columns=["MATNR", "WERKS", "LGORT", "LABST"]
        ),
    }


@pytest.fixture(scope="module")
def lines():
    db = build_database(
        tables(
            [
                ("1", -100, -80, 10, 50.0, 100, ""),  # delivered on time, price per 100 units
                ("2", -100, -70, 10, 1.0, 1, ""),  # delivered late
                ("3", -60, -30, 10, 1.0, 1, ""),  # never delivered
                ("4", -60, -30, 10, 1.0, 1, ""),  # delivered in two parts
                ("5", -60, -30, 10, 1.0, 1, ""),  # receipt was reversed
                ("6", -10, 20, 10, 1.0, 1, ""),  # still open
                ("7", -60, -30, 10, 1.0, 1, "L"),  # deleted
                ("8", -75, -5, 10, 1.0, 1, ""),  # ordered before order 2 was due
            ],
            [
                ("1", "101", -85, 10),
                ("2", "101", -60, 10),
                ("4", "101", -40, 4),
                ("4", "101", -35, 6),
                ("5", "101", -40, 10),
                ("5", "102", -39, 10),
                ("8", "101", -6, 10),
            ],
        )
    )
    assert db.execute("SELECT stock FROM plant_stock").fetchall() == [(12.0,)]
    return db.execute("SELECT * FROM order_features").df().set_index("order_line")


def test_outcomes(lines):
    assert "7-00010" not in lines.index
    late = {k.split("-")[0]: v for k, v in lines["is_late"].items()}
    assert (late["1"], late["2"], late["3"], late["4"], late["5"], late["8"]) == (0, 1, 1, 0, 1, 0)
    assert pd.isna(late["6"])


def test_price_unit_is_applied(lines):
    assert lines.loc["1-00010", "order_value"] == pytest.approx(5.0)


def test_supplier_history_only_uses_what_was_known_then(lines):
    # When order 8 was placed (day -75) only order 1 (due day -80) had an outcome. Order 2 was due later.
    # The rate is smoothed: (late + 2) / (lines + 10).
    assert lines.loc["8-00010", ["supplier_past_lines", "supplier_late_rate"]].tolist() == pytest.approx([1, 2 / 11])
    assert lines.loc["3-00010", ["supplier_past_lines", "supplier_late_rate"]].tolist() == pytest.approx([2, 3 / 12])


def test_demo_data_is_repeatable():
    a, b = generate(today=date(2026, 1, 1)), generate(today=date(2026, 1, 1))
    assert all(a[name].equals(b[name]) for name in a)


def test_model_beats_the_simple_baseline(backend):
    m = backend.metrics
    assert m["auc"] > m["auc_supplier_rate_only"] + 0.03
    assert m["late_share_in_riskiest_tenth"] > 1.5 * m["late_share"]


def test_every_open_line_is_scored(backend):
    orders = backend._db.execute("SELECT * FROM order_features").df()
    scores = score(train(orders).model, orders)
    is_open = orders["delivered_date"].isna() & orders["is_late"].isna()
    assert set(scores["order_line"]) == set(orders.loc[is_open, "order_line"])
    assert scores["risk"].between(0, 1).all()


def test_too_little_history_is_a_clear_error(lines):
    with pytest.raises(ValueError, match="Not enough history"):
        train(lines.reset_index().head(1))
