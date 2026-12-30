from __future__ import annotations

import math

import pandas as pd
import pytest

from finops_core.resources import (
    OUTLIER_Z,
    add_peer_medians,
    find_waste,
    resource_keys,
    summarise_meters,
    summarise_resources,
)


def rows(*items: dict[str, object]) -> pd.DataFrame:
    defaults = {
        "UsageDate": pd.Timestamp("2024-01-01"),
        "ServiceCategory": "Compute",
        "ConsumedUnit": "Hours",
        "RegionId": "us-east-1",
        "SubAccountId": "111",
        "ServiceName": "EC2",
        "UsageMissing": False,
    }
    return pd.DataFrame([{**defaults, **item} for item in items])


def peers(n: int = 6, price: float = 1.0) -> list[dict[str, object]]:
    """n normally-priced resources with slightly varied prices."""
    return [
        {"ResourceId": f"ok-{i}", "EffectiveCost": price * (10 + i * 0.1), "ConsumedQuantity": 10}
        for i in range(n)
    ]


def test_resource_key_prefers_resource_id() -> None:
    df = rows({"ResourceId": "i-1", "EffectiveCost": 1, "ConsumedQuantity": 1})
    assert resource_keys(df).tolist() == ["i-1"]


def test_resource_key_falls_back_to_service_region_account() -> None:
    df = rows({"ResourceId": "  ", "EffectiveCost": 1, "ConsumedQuantity": 1})
    assert resource_keys(df).tolist() == ["svc:EC2|us-east-1|111"]


def test_resource_key_is_per_row_without_any_identifiers() -> None:
    df = pd.DataFrame({"EffectiveCost": [1.0, 2.0], "ConsumedQuantity": [1.0, 1.0]})
    assert resource_keys(df).tolist() == ["row:0", "row:1"]


def test_summary_aggregates_rows_per_resource() -> None:
    df = rows(
        {"ResourceId": "i-1", "EffectiveCost": 2.0, "ConsumedQuantity": 1.0},
        {"ResourceId": "i-1", "EffectiveCost": 3.0, "ConsumedQuantity": 4.0,
         "UsageDate": pd.Timestamp("2024-01-02")},
    )  # fmt: skip
    summary = summarise_resources(df).set_index("resource_key")

    assert summary.loc["i-1", "total_cost"] == 5.0
    assert summary.loc["i-1", "total_usage"] == 5.0
    assert summary.loc["i-1", "days_active"] == 2
    assert summary.loc["i-1", "cost_per_unit"] == 1.0


def test_resource_trends_and_days_since_last_usage() -> None:
    history = [
        {
            "ResourceId": "idle-lately",
            "UsageDate": pd.Timestamp("2024-01-01") + pd.Timedelta(days=i),
            "EffectiveCost": 10.0 if i < 7 else 20.0,
            "ConsumedQuantity": 2.0 if i < 7 else 0.0,
        }
        for i in range(14)
    ]
    summary = summarise_resources(rows(*history)).set_index("resource_key")
    assert summary.loc["idle-lately", "cost_trend_pct"] == pytest.approx(100.0)
    assert summary.loc["idle-lately", "usage_trend_pct"] == pytest.approx(-100.0)
    assert summary.loc["idle-lately", "days_since_last_usage"] == 7
    comparable = [
        {"ResourceId": f"peer-{i}", "EffectiveCost": 14.0, "ConsumedQuantity": 14.0}
        for i in range(3)
    ]
    (finding,) = find_waste(
        rows(*history, *comparable), period_days=14, ml_scores={"idle-lately": 0.9}
    )
    assert any("Recent 7-day cost changed +100.0%" in reason for reason in finding.reasons)
    assert any("Last recorded usage was 7 day(s)" in reason for reason in finding.reasons)


def test_trends_require_complete_observed_history() -> None:
    history = [
        {
            "ResourceId": "gap",
            "UsageDate": pd.Timestamp("2024-01-01") + pd.Timedelta(days=i),
            "EffectiveCost": 10.0,
            "ConsumedQuantity": 0.0,
            "UsageMissing": i == 3,
        }
        for i in range(15)
        if i != 8
    ]
    summary = summarise_resources(rows(*history)).set_index("resource_key")
    assert math.isnan(summary.loc["gap", "cost_trend_pct"])
    assert math.isnan(summary.loc["gap", "usage_trend_pct"])
    assert math.isnan(summary.loc["gap", "days_since_last_usage"])


def test_idle_resource_is_high_confidence_full_waste() -> None:
    df = rows(*peers(), {"ResourceId": "idle", "EffectiveCost": 40.0, "ConsumedQuantity": 0.0})

    (finding,) = find_waste(df, period_days=10)

    assert finding.resource_key == "idle"
    assert finding.signals == ("idle",)
    assert finding.confidence == "High"
    assert finding.estimated_waste == 40.0
    assert finding.estimated_monthly_waste == pytest.approx(120.0)
    assert "zero usage" in finding.reasons[0]


def test_missing_usage_is_not_treated_as_idle() -> None:
    df = rows(
        *peers(),
        {"ResourceId": "unknown", "EffectiveCost": 40.0, "ConsumedQuantity": 0.0,
         "UsageMissing": True},
    )  # fmt: skip
    assert find_waste(df, period_days=10) == ()


def test_overpriced_resource_waste_is_cost_above_peer_median() -> None:
    expensive = {"ResourceId": "pricey", "EffectiveCost": 200.0, "ConsumedQuantity": 10}
    df = rows(*peers(), expensive)

    (finding,) = find_waste(df, period_days=30)

    median_price = summarise_resources(df)["cost_per_unit"].median()
    assert finding.signals == ("overpriced",)
    assert finding.confidence == "Medium"
    assert finding.estimated_waste == pytest.approx(200.0 - 10 * median_price, rel=1e-6)
    assert "similar Compute resources" in finding.reasons[0]


def test_overpriced_and_ml_flag_is_high_confidence() -> None:
    df = rows(*peers(), {"ResourceId": "pricey", "EffectiveCost": 200.0, "ConsumedQuantity": 10})
    (finding,) = find_waste(df, period_days=30, ml_scores={"pricey": 0.97})
    assert finding.signals == ("overpriced", "ml_outlier")
    assert finding.confidence == "High"


def test_ml_flag_alone_is_low_confidence() -> None:
    df = rows(*peers(), {"ResourceId": "odd", "EffectiveCost": 15.0, "ConsumedQuantity": 10})
    (finding,) = find_waste(df, period_days=30, ml_scores={"odd": 0.9})
    assert finding.signals == ("ml_outlier",)
    assert finding.confidence == "Low"


def test_no_peers_means_no_overpriced_signal() -> None:
    df = rows(
        {"ResourceId": "a", "EffectiveCost": 1.0, "ConsumedQuantity": 1},
        {"ResourceId": "b", "EffectiveCost": 100.0, "ConsumedQuantity": 1},
    )
    assert find_waste(df, period_days=10) == ()


def test_wide_natural_price_range_is_not_flagged_wholesale() -> None:
    # Prices spread over two orders of magnitude: 3x the median is normal here.
    spread = [
        {"ResourceId": f"r{i}", "EffectiveCost": float(p), "ConsumedQuantity": 1}
        for i, p in enumerate([1, 2, 4, 8, 16, 32, 64, 128])
    ]
    assert find_waste(rows(*spread), period_days=10) == ()


def test_peer_z_is_infinite_when_all_peers_share_one_price() -> None:
    same_price = [
        {"ResourceId": f"p{i}", "EffectiveCost": 10.0, "ConsumedQuantity": 10} for i in range(4)
    ]
    df = rows(*same_price, {"ResourceId": "x", "EffectiveCost": 50.0, "ConsumedQuantity": 10})

    z = add_peer_medians(summarise_meters(df)).set_index("resource_key")["peer_z"]

    assert math.isinf(z["x"]) and z["x"] > OUTLIER_Z
    assert z["p0"] == 0.0
    (finding,) = find_waste(df, period_days=10)
    assert finding.resource_key == "x" and finding.signals == ("overpriced",)


def test_findings_sorted_by_waste() -> None:
    df = rows(
        *peers(),
        {"ResourceId": "small", "EffectiveCost": 5.0, "ConsumedQuantity": 0.0},
        {"ResourceId": "big", "EffectiveCost": 50.0, "ConsumedQuantity": 0.0},
    )
    assert [f.resource_key for f in find_waste(df, period_days=10)] == ["big", "small"]


# --- SKU-level peers and per-meter pricing ---------------------------------


def sku_rows(resource: str, sku: str, cost: float, qty: float = 10, **extra: object) -> dict:
    return {"ResourceId": resource, "SkuId": sku, "EffectiveCost": cost,
            "ConsumedQuantity": qty, **extra}  # fmt: skip


def test_different_skus_with_the_same_unit_are_not_peers() -> None:
    # Six small VMs at $1/hour and three large ones at $10/hour: both normal.
    small = [sku_rows(f"small-{i}", "vm-small", 10 + i * 0.1) for i in range(6)]
    large = [sku_rows(f"large-{i}", "vm-large", 100 + i) for i in range(3)]
    assert find_waste(rows(*small, *large), period_days=10) == ()


def test_overpriced_is_measured_against_the_same_sku() -> None:
    same_sku = [sku_rows(f"ok-{i}", "vm-small", 10 + i * 0.1) for i in range(6)]
    pricey = sku_rows("pricey", "vm-small", 200.0, SkuMeter="Small VM hours")
    (finding,) = find_waste(rows(*same_sku, pricey), period_days=10)

    assert finding.resource_key == "pricey"
    assert finding.signals == ("overpriced",)
    assert "same SKU (Small VM hours)" in finding.reasons[0]


def test_each_meter_is_priced_against_its_own_peers() -> None:
    # A large normally-priced meter used to hide a small overpriced one.
    vm_peers = [sku_rows(f"vm-{i}", "vm", 1000 + i, qty=1000) for i in range(3)]
    ip_peers = [sku_rows(f"ip-{i}", "ip", 1.0 + i * 0.01, qty=1) for i in range(6)]
    combo = [sku_rows("combo", "vm", 1000.0, qty=1000), sku_rows("combo", "ip", 50.0, qty=1)]
    (finding,) = find_waste(rows(*vm_peers, *ip_peers, *combo), period_days=10)

    ip_median = 1.03  # median of the six peers ($1.00-$1.05) plus combo's own $50
    assert finding.resource_key == "combo"
    assert finding.signals == ("overpriced",)
    assert finding.estimated_waste == pytest.approx(50.0 - ip_median, rel=1e-6)


def test_meter_with_missing_usage_is_not_priced() -> None:
    same_sku = [sku_rows(f"ok-{i}", "vm", 10 + i * 0.1) for i in range(6)]
    unknown = sku_rows("unknown", "vm", 200.0, UsageMissing=True)
    meters = summarise_meters(rows(*same_sku, unknown)).set_index("resource_key")
    assert math.isnan(meters.loc["unknown", "cost_per_unit"])
    assert find_waste(rows(*same_sku, unknown), period_days=10) == ()


# --- Only usage-based charges feed pricing, idle and rules ------------------


def test_tax_and_purchase_rows_are_not_idle_resources() -> None:
    df = rows(
        *peers(),
        {"ResourceId": "tax-line", "EffectiveCost": 5.0, "ConsumedQuantity": 0.0,
         "ChargeCategory": "Tax"},
        {"ResourceId": "i-reserved-instance", "EffectiveCost": 300.0, "ConsumedQuantity": 0.0,
         "ChargeCategory": "Purchase", "ChargeFrequency": "One-Time"},
    )  # fmt: skip
    assert find_waste(df, period_days=10) == ()


def test_recurring_fees_are_not_priced_per_unit() -> None:
    usage = [{**p, "ChargeCategory": "Usage", "ChargeFrequency": "Usage-based"} for p in peers()]
    fee = {"ResourceId": "ok-0", "EffectiveCost": 500.0, "ConsumedQuantity": 1,
           "ChargeCategory": "Usage", "ChargeFrequency": "Recurring"}  # fmt: skip
    assert find_waste(rows(*usage, fee), period_days=10) == ()


def test_idle_waste_excludes_non_usage_charges() -> None:
    df = rows(
        *peers(),
        {"ResourceId": "idle", "EffectiveCost": 40.0, "ConsumedQuantity": 0.0,
         "ChargeCategory": "usage"},
        {"ResourceId": "idle", "EffectiveCost": 4.0, "ConsumedQuantity": 0.0,
         "ChargeCategory": "Tax"},
    )  # fmt: skip
    (finding,) = find_waste(df, period_days=10)

    assert finding.signals == ("idle",)
    assert finding.total_cost == 44.0
    assert finding.estimated_waste == 40.0
