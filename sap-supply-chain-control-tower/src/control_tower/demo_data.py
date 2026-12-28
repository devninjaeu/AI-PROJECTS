"""Made-up data in the shape of SAP purchasing tables. Same seed, same data, relative to today."""

from datetime import UTC, date, datetime, timedelta

import numpy as np
import pandas as pd

# number, name, country, chance factor for delays, typical lead time
SUPPLIERS = [
    ("0001000010", "Nordwerk Hydraulics", "DE", -1.9, 24),
    ("0001000020", "Alpine Drives", "AT", -1.4, 30),
    ("0001000030", "Delta Components", "CN", 0.5, 55),
    ("0001000040", "Iberia Castings", "ES", -0.3, 35),
    ("0001000050", "Baltic Electronics", "EE", -1.1, 28),
    ("0001000060", "Lakeside Bearings", "US", 0.0, 45),
]
# number, description, price, price unit, suppliers
MATERIALS = [
    ("PUMP-100", "Hydraulic pump", 310.0, 1, (0, 3)),
    ("SEAL-200", "Seal kit", 450.0, 100, (0, 2)),
    ("MOTOR-300", "Servo motor", 820.0, 1, (1, 2)),
    ("CTRL-400", "Control board", 145.0, 1, (4, 2)),
    ("BEAR-500", "Roller bearing", 380.0, 10, (5, 1)),
    ("CAST-600", "Pump housing", 96.0, 1, (3, 5)),
    ("SENS-700", "Pressure sensor", 58.0, 1, (4, 2)),
]
PLANTS = ("1010", "1020", "1030")
HISTORY_DAYS = 720


def _sap(day: date) -> str:
    return day.strftime("%Y%m%d")


def generate(seed: int = 7, orders: int = 2600, today: date | None = None) -> dict[str, pd.DataFrame]:
    rng = np.random.default_rng(seed)
    today = today or datetime.now(UTC).date()
    ekko, ekpo, eket, ekbe = [], [], [], []
    ages = np.sort(rng.integers(0, HISTORY_DAYS, orders))[::-1]
    for index, age in enumerate(ages):
        number = str(4500000000 + index)
        material = MATERIALS[rng.integers(len(MATERIALS))]
        supplier = SUPPLIERS[material[4][int(rng.random() < 0.4)]]
        ordered = today - timedelta(days=int(age))
        # Some orders ask for faster delivery than the supplier usually manages.
        speed = rng.uniform(0.5, 1.4)
        due = ordered + timedelta(days=max(5, int(supplier[4] * speed)))
        size = float(rng.lognormal(0, 0.6))
        quantity = max(1, int(size * 40)) * material[3]
        ekko.append((number, "1010", supplier[0], _sap(ordered), "EUR"))
        cancelled = rng.random() < 0.02
        plant = PLANTS[rng.integers(len(PLANTS))]
        price = round(material[2] * rng.uniform(0.92, 1.08), 2)
        ekpo.append(
            (number, "00010", material[0], material[1], plant, quantity, price, material[3], "L" if cancelled else "")
        )
        eket.append((number, "00010", "0001", _sap(due), quantity))
        # The hidden truth the model has to find.
        logit = supplier[3] + 3.0 * (1.0 - speed) + 0.7 * np.log(size)
        late = rng.random() < 1 / (1 + np.exp(-logit))
        arrival = due + timedelta(days=int(rng.integers(1, 25)) if late else -int(rng.integers(0, 6)))
        arrival = max(arrival, ordered + timedelta(days=1))
        if arrival <= today and not cancelled:
            if rng.random() < 0.03:  # a receipt posted by mistake, then reversed
                ekbe.append((number, "00010", "1", "101", _sap(ordered + timedelta(days=1)), quantity))
                ekbe.append((number, "00010", "1", "102", _sap(ordered + timedelta(days=1)), quantity))
            ekbe.append((number, "00010", "1", "101", _sap(arrival), quantity))
            ekbe.append((number, "00010", "2", "", _sap(min(today, arrival + timedelta(days=5))), quantity))
    mard = [
        (m[0], plant, "0001", int(rng.integers(0, 120)) * m[3] if rng.random() < 0.6 else 0)
        for m in MATERIALS
        for plant in PLANTS
    ]
    return {
        "raw_ekko": pd.DataFrame(ekko, columns=["EBELN", "BUKRS", "LIFNR", "BEDAT", "WAERS"]),
        "raw_ekpo": pd.DataFrame(
            ekpo, columns=["EBELN", "EBELP", "MATNR", "TXZ01", "WERKS", "MENGE", "NETPR", "PEINH", "LOEKZ"]
        ),
        "raw_eket": pd.DataFrame(eket, columns=["EBELN", "EBELP", "ETENR", "EINDT", "MENGE"]),
        "raw_ekbe": pd.DataFrame(ekbe, columns=["EBELN", "EBELP", "VGABE", "BWART", "BUDAT", "MENGE"]),
        "raw_lfa1": pd.DataFrame([s[:3] for s in SUPPLIERS], columns=["LIFNR", "NAME1", "LAND1"]),
        "raw_mard": pd.DataFrame(mard, columns=["MATNR", "WERKS", "LGORT", "LABST"]),
        "contract_clauses": pd.DataFrame(_clauses(), columns=["clause_id", "supplier", "section", "text"]),
    }


def _clauses() -> list[tuple[str, str, str, str]]:
    rows = []
    for index, supplier in enumerate(SUPPLIERS):
        number, name = supplier[0], supplier[1]
        percent, notice = 1 + index % 3, 5 + index * 2
        rows += [
            (
                f"{number}-1",
                number,
                "Late delivery",
                f"If {name} delivers late, the buyer may claim {percent} percent of the order value per week of delay, "
                f"up to {percent * 5} percent.",
            ),
            (
                f"{number}-2",
                number,
                "Expedited shipping",
                f"The buyer may ask {name} to expedite with {notice} working days notice. "
                + (
                    "The supplier pays for air freight if the delay is its own fault."
                    if index % 2 == 0
                    else "The buyer and the supplier share the cost of air freight equally."
                ),
            ),
            (
                f"{number}-3",
                number,
                "Cancellation",
                f"The buyer may cancel an order without charge once delivery is {10 + index * 5} days late.",
            ),
            (f"{number}-4", number, "Payment terms", f"Invoices from {name} are due within {30 + index * 5} days."),
        ]
    return rows
