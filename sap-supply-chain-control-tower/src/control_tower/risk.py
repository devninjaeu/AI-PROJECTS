"""The late-delivery model: training, honest evaluation, scoring and per-order reasons."""

import json
from dataclasses import dataclass

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import brier_score_loss, roc_auc_score
from sklearn.pipeline import Pipeline, make_pipeline
from sklearn.preprocessing import StandardScaler

# Readable reasons for a higher risk, per model input.
REASONS = {
    "supplier_late_rate": "Supplier is often late",
    "lead_time_ratio": "Less time than this supplier usually gets",
    "log_relative_quantity": "Larger order than usual",
}
FEATURES = list(REASONS)


@dataclass(frozen=True)
class Trained:
    model: Pipeline
    metrics: dict[str, float]


def model_inputs(orders: pd.DataFrame) -> pd.DataFrame:
    # The usual lead time comes from earlier orders only, for the same reason as in order_features.sql.
    ordered = orders.sort_values(["order_date", "order_line"])
    usual = ordered.groupby("supplier")["lead_time_days"].transform(lambda s: s.shift().expanding().mean())
    ratio = (ordered["lead_time_days"] / usual).fillna(1.0)
    return pd.DataFrame(
        {
            "supplier_late_rate": ordered["supplier_late_rate"].astype(float),
            "lead_time_ratio": ratio.astype(float),
            "log_relative_quantity": np.log(ordered["relative_quantity"].astype(float)),
        }
    ).loc[orders.index]


def train(orders: pd.DataFrame) -> Trained:
    """Fit on older orders, measure on newer ones, then refit on everything with a known outcome."""
    orders = orders.reset_index(drop=True)
    inputs = model_inputs(orders)
    order_date, due_date = pd.to_datetime(orders["order_date"]), pd.to_datetime(orders["due_date"])
    known = orders["is_late"].notna()
    cutoff = order_date[known].quantile(0.75)
    # Older orders whose outcome was not known at the cutoff stay out: using them would leak the future.
    fit, test = known & (due_date < cutoff), known & (order_date >= cutoff)
    target = orders["is_late"].astype(float)
    if min(target[fit].nunique(), target[test].nunique()) < 2:
        raise ValueError("Not enough history: the training and test periods both need late and on-time orders.")

    def fitted(rows: pd.Series) -> Pipeline:
        return make_pipeline(StandardScaler(), LogisticRegression()).fit(inputs[rows], target[rows])

    predicted = fitted(fit).predict_proba(inputs[test])[:, 1]
    actual = target[test].to_numpy()
    top = np.argsort(-predicted)[: max(1, len(predicted) // 10)]
    metrics = {
        "train_orders": float(fit.sum()),
        "test_orders": float(test.sum()),
        "late_share": float(actual.mean()),
        "auc": float(roc_auc_score(actual, predicted)),
        "auc_supplier_rate_only": float(roc_auc_score(actual, inputs.loc[test, "supplier_late_rate"])),
        "brier": float(brier_score_loss(actual, predicted)),
        "late_share_in_riskiest_tenth": float(actual[top].mean()),
    }
    return Trained(fitted(known), metrics)


def score(model: Pipeline, orders: pd.DataFrame) -> pd.DataFrame:
    """Risk and main reasons for each order line that is still open and not yet due."""
    orders = orders.reset_index(drop=True)
    inputs = model_inputs(orders)
    open_lines = orders["is_late"].isna() & orders["delivered_date"].isna()
    inputs = inputs[open_lines]
    if inputs.empty:
        return pd.DataFrame(
            {"order_line": pd.Series(dtype=str), "risk": pd.Series(dtype=float), "reasons": pd.Series(dtype=str)}
        )
    # A logistic model is a sum, so each input's share of the score is exact, not an approximation.
    contributions = model[0].transform(inputs) * model[1].coef_[0]
    reasons = []
    for row in contributions:
        ranked = sorted(zip(row, FEATURES, strict=True), reverse=True)
        reasons.append(json.dumps([REASONS[name] for value, name in ranked if value > 0.25][:2]))
    return pd.DataFrame(
        {
            "order_line": orders.loc[inputs.index, "order_line"].to_numpy(),
            "risk": model.predict_proba(inputs)[:, 1],
            "reasons": reasons,
        }
    )
