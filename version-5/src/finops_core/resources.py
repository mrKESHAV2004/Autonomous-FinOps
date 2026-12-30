"""Resource-level waste detection.

Rows are grouped into resources (``ResourceId``, or service + region + account
when there is no id). Only **usage charges** feed the signals below: rows whose
``ChargeCategory`` is ``Usage`` and whose ``ChargeFrequency`` is not
``One-Time`` or ``Recurring`` (either column may be absent; blanks count as
usage). Tax, purchases, credits, adjustments and fixed fees still count towards
a resource's total cost, but are never priced per unit or called idle.

Prices are compared per **meter**: a resource's usage rows are split by SKU
(``SkuId`` + ``ConsumedUnit``; without a SKU, service category + unit), and each
meter is compared only with other resources on the same meter. So a large VM is
not compared with a small one, and a database's vCore-hours and GB stored are
never added together into one meaningless price.

* **idle** — billed for usage, with usage recorded as zero on every usage row
  (waste = the usage cost);
* **overpriced** — on at least one meter, cost per unit at least
  ``OVERPRICE_RATIO``× the median of the resources on that meter (at least
  ``MIN_PEERS`` of them) *and* a robust outlier among them (modified z-score of
  log price >= ``OUTLIER_Z``), so naturally wide price ranges are not flagged
  wholesale (waste = cost above the peer median on the overpriced meters);
* **ml_outlier** — at least one of its rows was flagged High confidence by the
  row-level Isolation Forest ensemble (supporting evidence; waste = cost above
  the peer median on any meter with peers, if any).

Confidence: High = idle, or overpriced *and* ml_outlier; Medium = overpriced;
Low = ml_outlier only. A resource with no estimated waste is not reported.
"""

from __future__ import annotations

from collections.abc import Hashable, Mapping
from typing import Any

import numpy as np
import pandas as pd

from finops_core.models import (
    SIGNAL_IDLE,
    SIGNAL_ML_OUTLIER,
    SIGNAL_OLD_SNAPSHOT,
    SIGNAL_OVERPRICED,
    Finding,
)
from finops_core.rules import detect_rule_signals

OVERPRICE_RATIO = 3.0
OUTLIER_Z = 3.5  # Iglewicz & Hoaglin's recommended modified z-score cut-off
MAD_SCALE = 0.6745  # makes MAD-based z comparable to a normal z-score
MIN_PEERS = 3
MIN_REPORTED_WASTE = 0.01
DAYS_PER_MONTH = 30
MIN_TREND_DAYS = 14
TREND_WINDOW_DAYS = 7
FALLBACK_KEY_COLUMNS = ("ServiceName", "RegionId", "SubAccountId")
ROW_KEY_PREFIX = "row:"
UNKNOWN_SERVICE = "Unknown"
SKU_COLUMN = "SkuId"
# Human-readable meter name, best first: FOCUS 1.2+, Azure's extension, the id.
METER_LABEL_COLUMNS = ("SkuMeter", "x_SkuMeterName", SKU_COLUMN)
SKU_METER_PREFIX = "sku:"
SERVICE_METER_PREFIX = "svc:"
USAGE_CHARGE_CATEGORY = "usage"
FIXED_CHARGE_FREQUENCIES = frozenset({"one-time", "recurring"})


def resource_keys(df: pd.DataFrame) -> pd.Series:
    """Stable key per row.

    The ResourceId; else ``svc:<service>|<region>|<account>``; else, when the
    file has no resource or account columns at all, each line item is its own
    resource (``row:<n>``) so it can still be compared with its service peers.
    """
    fallback_cols = [c for c in FALLBACK_KEY_COLUMNS if c in df.columns]
    if fallback_cols:
        joined = df[fallback_cols].astype("string").fillna("-").agg("|".join, axis=1)
        fallback = "svc:" + joined
    else:
        fallback = pd.Series([f"{ROW_KEY_PREFIX}{i}" for i in range(len(df))], index=df.index)
    fallback = fallback.astype("string")

    if "ResourceId" not in df.columns:
        return fallback
    ids = _blank_to_na(df["ResourceId"])
    return ids.fillna(fallback)


def usage_charges(df: pd.DataFrame) -> pd.Series:
    """True for rows that are usage-based charges (see the module docstring)."""
    mask = pd.Series(True, index=df.index)
    if "ChargeCategory" in df.columns:
        category = _blank_to_na(df["ChargeCategory"]).str.lower()
        mask &= category.isna() | (category == USAGE_CHARGE_CATEGORY)
    if "ChargeFrequency" in df.columns:
        frequency = _blank_to_na(df["ChargeFrequency"]).str.lower()
        mask &= ~frequency.isin(FIXED_CHARGE_FREQUENCIES).fillna(False)
    return mask.astype(bool)


def _row_frame(df: pd.DataFrame) -> pd.DataFrame:
    """Per-row working columns shared by the resource and meter summaries.

    ``usage`` and ``usage_missing`` are set only on usage charges; other rows
    carry cost but no usage.
    """
    usage_missing = (
        df["UsageMissing"] if "UsageMissing" in df.columns else pd.Series(False, index=df.index)
    ).astype(bool)
    is_usage = usage_charges(df)
    cost = df["EffectiveCost"].astype(float)
    service = _text_column(df, "ServiceCategory").fillna(UNKNOWN_SERVICE)
    unit = _text_column(df, "ConsumedUnit")
    sku = _text_column(df, SKU_COLUMN)
    unit_key = unit.fillna("")
    meter_key = (SKU_METER_PREFIX + sku + "|" + unit_key).fillna(
        SERVICE_METER_PREFIX + service + "|" + unit_key
    )
    return pd.DataFrame(
        {
            "resource_key": resource_keys(df),
            "cost": cost,
            "usage_cost": cost.where(is_usage, 0.0),
            "usage": df["ConsumedQuantity"].where(is_usage & ~usage_missing, 0.0).astype(float),
            "usage_missing": usage_missing & is_usage,
            "is_usage": is_usage,
            "day": df["UsageDate"] if "UsageDate" in df.columns else 0,
            "service": service,
            "resource_id": _text_column(df, "ResourceId"),
            "resource_name": _text_column(df, "ResourceName"),
            "region": _text_column(df, "RegionId"),
            "account": _text_column(df, "SubAccountId"),
            "unit": unit,
            "meter_key": meter_key.astype("string"),
            "meter_label": _meter_labels(df, sku),
            "by_sku": sku.notna(),
        }
    )


def _meter_labels(df: pd.DataFrame, sku: pd.Series) -> pd.Series:
    labels = pd.Series(pd.NA, index=df.index, dtype="string")
    for name in METER_LABEL_COLUMNS:
        if name in df.columns:
            labels = labels.fillna(_blank_to_na(df[name]))
    return labels.fillna(sku)


def summarise_resources(df: pd.DataFrame) -> pd.DataFrame:
    """One row per resource with cost, usage and descriptive columns.

    ``total_cost`` is every charge; ``usage_cost``, ``total_usage`` and
    ``any_usage_missing`` cover usage charges only. ``cost_per_unit`` is a
    whole-resource figure for display; pricing uses :func:`summarise_meters`.
    """
    work = _row_frame(df)
    first = "first"  # first non-null value in each group
    summary = work.groupby("resource_key", sort=True).agg(
        total_cost=("cost", "sum"),
        usage_cost=("usage_cost", "sum"),
        total_usage=("usage", "sum"),
        any_usage_missing=("usage_missing", "any"),
        days_active=("day", "nunique"),
        service=("service", first),
        resource_id=("resource_id", first),
        resource_name=("resource_name", first),
        region=("region", first),
        account=("account", first),
        unit=("unit", first),
    )
    summary["cost_per_unit"] = np.where(
        summary["total_usage"] > 0, summary["usage_cost"] / summary["total_usage"], np.nan
    )
    trends = _resource_trends(work[work["is_usage"]])
    summary = summary.join(trends, how="left")
    return summary.reset_index()


def summarise_meters(df: pd.DataFrame) -> pd.DataFrame:
    """One row per resource and meter, over usage charges only.

    ``cost_per_unit`` is NaN when the meter has no usage or any of its usage
    is missing, so a partly unknown quantity never makes a price look high.
    """
    work = _row_frame(df)
    work = work[work["is_usage"]]
    first = "first"
    meters = work.groupby(["resource_key", "meter_key"], sort=True).agg(
        cost=("cost", "sum"),
        usage=("usage", "sum"),
        usage_missing=("usage_missing", "any"),
        service=("service", first),
        unit=("unit", first),
        meter_label=("meter_label", first),
        by_sku=("by_sku", first),
    )
    priced = (meters["usage"] > 0) & ~meters["usage_missing"]
    meters["cost_per_unit"] = np.where(priced, meters["cost"] / meters["usage"], np.nan)
    return meters.reset_index()


def _resource_trends(work: pd.DataFrame) -> pd.DataFrame:
    """Compare complete recent and preceding weeks of observed billing days.

    Missing days are not assumed to have zero cost or usage. Metrics remain
    unavailable when dates or observed usage are insufficient.
    """
    columns = ("cost_trend_pct", "usage_trend_pct", "days_since_last_usage")
    result = pd.DataFrame(index=work["resource_key"].drop_duplicates().sort_values())
    for column in columns:
        result[column] = np.nan
    dated = work.copy()
    dated["day"] = pd.to_datetime(dated["day"], errors="coerce").dt.normalize()
    dated = dated.dropna(subset=["day"])
    if dated.empty:
        return result
    daily = dated.groupby(["resource_key", "day"], sort=True).agg(
        cost=("cost", "sum"),
        usage=("usage", "sum"),
        usage_missing=("usage_missing", "any"),
    )
    for key, days in daily.groupby(level="resource_key", sort=False):
        history = days.droplevel("resource_key").sort_index()
        if len(history) < MIN_TREND_DAYS:
            continue
        end = history.index.max()
        recent_start = end - pd.Timedelta(days=TREND_WINDOW_DAYS - 1)
        prior_start = recent_start - pd.Timedelta(days=TREND_WINDOW_DAYS)
        recent = history.loc[recent_start:end]
        prior = history.loc[prior_start : recent_start - pd.Timedelta(days=1)]
        if (
            len(recent) != TREND_WINDOW_DAYS
            or len(prior) != TREND_WINDOW_DAYS
            or recent.index.min() != recent_start
            or prior.index.min() != prior_start
        ):
            continue
        prior_cost = float(prior["cost"].sum())
        if prior_cost > 0:
            result.loc[key, "cost_trend_pct"] = (float(recent["cost"].sum()) / prior_cost - 1) * 100
        if bool(history["usage_missing"].any()):
            continue
        prior_usage = float(prior["usage"].sum())
        if prior_usage > 0:
            result.loc[key, "usage_trend_pct"] = (
                float(recent["usage"].sum()) / prior_usage - 1
            ) * 100
        used = history.index[history["usage"] > 0]
        if len(used):
            result.loc[key, "days_since_last_usage"] = (end - used.max()).days
    return result


def add_peer_medians(meters: pd.DataFrame) -> pd.DataFrame:
    """Add peer statistics for cost-per-unit among resources on the same meter.

    ``peer_median`` / ``peer_count`` (priced resources on the meter, this one
    included) and ``peer_z``: the modified z-score (Iglewicz & Hoaglin) of log
    cost-per-unit, using the median absolute deviation. ``inf`` when all peers
    share one price and this one is higher.
    """
    groups = meters["meter_key"]
    priced = meters["cost_per_unit"]
    log_price = np.log(priced)
    log_median = log_price.groupby(groups).transform("median")
    mad = (log_price - log_median).abs().groupby(groups).transform("median")
    deviation = log_price - log_median
    peer_z = np.where(
        mad > 0,
        MAD_SCALE * deviation / mad.where(mad > 0, 1.0),
        np.where(deviation > 0, np.inf, 0.0),
    )
    return meters.assign(
        peer_median=priced.groupby(groups).transform("median"),
        peer_count=priced.groupby(groups).transform("count"),
        peer_z=peer_z,
    )


def _meter_evidence(meters: pd.DataFrame) -> pd.DataFrame:
    """Per resource: whether any meter has peers or is overpriced, the cost
    above the peer median, and the most wasteful overpriced meter for the reason.
    """
    m = add_peer_medians(meters)
    has_peers = (m["peer_count"] >= MIN_PEERS) & m["cost_per_unit"].notna()
    usable_median = has_peers & (m["peer_median"] > 0)
    m["ratio"] = np.where(usable_median, m["cost_per_unit"] / m["peer_median"], 0.0)
    m["has_peers"] = has_peers
    m["overpriced"] = has_peers & (m["ratio"] >= OVERPRICE_RATIO) & (m["peer_z"] >= OUTLIER_Z)
    above = (m["cost"] - m["usage"] * m["peer_median"]).clip(lower=0.0)
    m["excess"] = np.where(has_peers, above, 0.0)
    m["overpriced_excess"] = np.where(m["overpriced"], m["excess"], 0.0)

    evidence = m.groupby("resource_key").agg(
        has_peers=("has_peers", "any"),
        overpriced=("overpriced", "any"),
        overpriced_meters=("overpriced", "sum"),
        peer_excess=("excess", "sum"),
        overpriced_excess=("overpriced_excess", "sum"),
    )
    top = (
        m[m["overpriced"]]
        .sort_values(["resource_key", "excess", "meter_key"], ascending=[True, False, True])
        .groupby("resource_key")
        .first()
    )
    top_columns = {
        "cost_per_unit": "top_price",
        "unit": "top_unit",
        "ratio": "top_ratio",
        "peer_count": "top_peer_count",
        "meter_label": "top_label",
        "by_sku": "top_by_sku",
        "service": "top_service",
    }
    return evidence.join(top[list(top_columns)].rename(columns=top_columns), how="left")


def find_waste(
    df: pd.DataFrame,
    period_days: int,
    ml_scores: Mapping[str, float] | None = None,
) -> tuple[Finding, ...]:
    """Return findings sorted by estimated waste (largest first).

    ``ml_scores`` maps resource_key -> highest row anomaly probability for
    resources the row-level ensemble flagged with High confidence.
    """
    scores = dict(ml_scores or {})
    evidence = _meter_evidence(summarise_meters(df))
    summary = summarise_resources(df).join(evidence, on="resource_key", how="left")
    # Resources with no usage charges have no meters, hence no evidence.
    summary = summary.assign(
        has_peers=summary["has_peers"].astype("boolean").fillna(False).astype(bool),
        overpriced=summary["overpriced"].astype("boolean").fillna(False).astype(bool),
        overpriced_meters=summary["overpriced_meters"].fillna(0).astype(int),
        peer_excess=summary["peer_excess"].fillna(0.0),
        overpriced_excess=summary["overpriced_excess"].fillna(0.0),
    )
    months = max(period_days, 1) / DAYS_PER_MONTH
    findings = [
        finding
        for row in summary.to_dict("records")
        if (finding := _evaluate(row, scores.get(row["resource_key"]), months)) is not None
    ]
    return tuple(sorted(findings, key=lambda f: (-f.estimated_waste, f.resource_key)))


def _evaluate(row: Mapping[Hashable, Any], ml_score: float | None, months: float) -> Finding | None:
    cost, usage = float(row["total_cost"]), float(row["total_usage"])
    usage_cost = float(row["usage_cost"])
    idle = usage == 0 and not row["any_usage_missing"] and usage_cost > 0
    has_peers = bool(row["has_peers"])
    overpriced = bool(row["overpriced"])

    signals: list[str] = []
    reasons: list[str] = []
    if idle:
        signals.append(SIGNAL_IDLE)
        reasons.append(
            f"Billed ${usage_cost:,.2f} over {row['days_active']} day(s) with zero usage"
        )

    # Rules judge usage charges only: tax or a purchase is not a zombie resource.
    rule_results = detect_rule_signals({**row, "total_cost": usage_cost})
    has_rules = len(rule_results) > 0
    snapshot_only = (
        has_rules and all(s[0] == SIGNAL_OLD_SNAPSHOT for s in rule_results) and not idle
    )
    for r_sig, r_rsn in rule_results:
        signals.append(r_sig)
        reasons.append(r_rsn)

    if overpriced:
        signals.append(SIGNAL_OVERPRICED)
        reasons.append(_overpriced_reason(row))
    if ml_score is not None:
        signals.append(SIGNAL_ML_OUTLIER)
        reasons.append(f"Unusual cost/usage pattern (anomaly score {ml_score:.2f})")
    if not signals:
        return None

    if pd.notna(row["cost_trend_pct"]):
        reasons.append(
            f"Recent 7-day cost changed {row['cost_trend_pct']:+.1f}% versus the prior 7 days"
        )
    if pd.notna(row["usage_trend_pct"]):
        reasons.append(
            f"Recent 7-day usage changed {row['usage_trend_pct']:+.1f}% versus the prior 7 days"
        )
    if pd.notna(row["days_since_last_usage"]):
        reasons.append(
            f"Last recorded usage was {int(row['days_since_last_usage'])} day(s) before the latest billed day"
        )

    if idle or (has_rules and not snapshot_only):
        waste = usage_cost
    elif snapshot_only:
        waste = round(usage_cost * 0.75, 6)
    elif overpriced:
        waste = float(row["overpriced_excess"])
    elif has_peers:
        waste = float(row["peer_excess"])
    else:
        waste = 0.0
    if waste < MIN_REPORTED_WASTE:
        return None

    return Finding(
        resource_key=str(row["resource_key"]),
        resource_id=_or_none(row["resource_id"]),
        resource_name=_or_none(row["resource_name"]),
        service=str(row["service"]),
        region=_or_none(row["region"]),
        account=_or_none(row["account"]),
        unit=_or_none(row["unit"]),
        total_cost=round(cost, 6),
        total_usage=round(usage, 6),
        days_active=int(row["days_active"]),
        estimated_waste=round(waste, 6),
        estimated_monthly_waste=round(waste / months, 6),
        confidence=_confidence(
            idle, overpriced, ml_score is not None, has_rules, snapshot_only=snapshot_only
        ),
        signals=tuple(signals),
        reasons=tuple(reasons),
    )


def _overpriced_reason(row: Mapping[Hashable, Any]) -> str:
    """Describe the most wasteful overpriced meter, naming its peer group."""
    unit = row["top_unit"] if pd.notna(row["top_unit"]) else "unit"
    peers = int(row["top_peer_count"])
    if bool(row["top_by_sku"]):
        group = f"{peers} resources on the same SKU ({row['top_label']})"
    else:
        group = f"{peers} similar {row['top_service']} resources"
    reason = (
        f"Pays ${row['top_price']:,.4f} per {unit}, {row['top_ratio']:.1f}× the median of {group}"
    )
    others = int(row["overpriced_meters"]) - 1
    if others > 0:
        reason += f" (and {others} more overpriced meter{'s' if others != 1 else ''})"
    return reason


def _confidence(
    idle: bool,
    overpriced: bool,
    ml_flagged: bool,
    has_rules: bool = False,
    snapshot_only: bool = False,
) -> str:
    if (has_rules and not snapshot_only) or idle or (overpriced and ml_flagged):
        return "High"
    if overpriced or (has_rules and snapshot_only):
        return "Medium"
    return "Low"


def _text_column(df: pd.DataFrame, name: str) -> pd.Series:
    if name not in df.columns:
        return pd.Series(pd.NA, index=df.index, dtype="string")
    return _blank_to_na(df[name])


def _blank_to_na(series: pd.Series) -> pd.Series:
    text = series.astype("string").str.strip()
    return text.mask(text == "")


def _or_none(value: Any) -> str | None:
    return None if value is None or pd.isna(value) else str(value)
