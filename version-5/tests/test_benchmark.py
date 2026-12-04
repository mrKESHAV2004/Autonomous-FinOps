from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from finops_core import benchmark


def history(days: int = 42) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "UsageDate": pd.date_range("2024-01-01", periods=days),
            "EffectiveCost": [100.0 + i % 7 for i in range(days)],
        }
    )


def test_simple_methods_share_rolling_origins() -> None:
    report = benchmark.benchmark_forecasts(history(), folds=3, include_lstm=False)
    assert len(report["folds"]) == 3
    assert report["folds"][0]["holdout_start"] == "2024-01-22"
    assert set(report["aggregate_mae"]) == set(benchmark.METHODS)
    assert report["aggregate_mae"]["seasonal_weekly"] == 0.0
    assert report["lstm_beats_best_simple"] is None


def test_lstm_uses_only_pre_holdout_rows(monkeypatch: pytest.MonkeyPatch) -> None:
    from finops_core.research import forecasting

    cutoffs: list[pd.Timestamp] = []

    def fake_forecast(self: object, df: pd.DataFrame) -> dict[str, object]:
        cutoffs.append(pd.to_datetime(df["UsageDate"]).max())
        return {"method": "advanced_lstm_optimized", "forecast": [0.0] * 7}

    monkeypatch.setattr(benchmark, "tensorflow_available", lambda: True)
    monkeypatch.setattr(forecasting.AdvancedForecaster, "forecast", fake_forecast)
    report = benchmark.benchmark_forecasts(history(), folds=2)
    assert cutoffs == [pd.Timestamp("2024-01-28"), pd.Timestamp("2024-02-04")]
    assert len(report["aggregate_mae"]) == 4


def test_benchmark_requires_history_and_tensorflow(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ValueError, match="at least"):
        benchmark.benchmark_forecasts(history(20), include_lstm=False)
    monkeypatch.setattr(benchmark, "tensorflow_available", lambda: False)
    with pytest.raises(RuntimeError, match="TensorFlow"):
        benchmark.benchmark_forecasts(history())
    with pytest.raises(ValueError, match="every calendar day"):
        benchmark.benchmark_forecasts(history().drop(index=10), include_lstm=False)


def test_benchmark_cli_simple_only(
    make_billing_csv: Callable[..., Path], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    data = make_billing_csv(days=42)
    assert benchmark.main([str(data), "--simple-only", "--folds", "2"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert len(report["folds"]) == 2
    assert all(np.isfinite(v) for v in report["aggregate_mae"].values())
