"""Rolling-origin, held-out forecast benchmark; no model promotion side effects."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from finops_core.forecast_baseline import HORIZON_DAYS, METHODS, daily_series
from finops_core.preprocessing import DataPreprocessor
from finops_core.training import LOOKBACK_DAYS, tensorflow_available


def benchmark_forecasts(
    df: pd.DataFrame, folds: int = 3, include_lstm: bool = True
) -> dict[str, Any]:
    """Evaluate each method on the same non-overlapping recent weeks.

    Each origin uses only rows before its holdout. The LSTM is trained anew at
    every origin; its training and scaling cannot see the held-out week.
    """
    if folds < 1:
        raise ValueError("folds must be at least 1")
    if include_lstm and not tensorflow_available():
        raise RuntimeError("TensorFlow is required for the LSTM benchmark; install the [ml] extra")
    daily = daily_series(df)
    observed_days = pd.to_datetime(df["UsageDate"]).dt.normalize().nunique()
    if observed_days != len(daily):
        raise ValueError(
            "Benchmark requires a billing row on every calendar day; gaps need explicit handling"
        )
    minimum = LOOKBACK_DAYS + HORIZON_DAYS + folds * HORIZON_DAYS
    if len(daily) < minimum:
        raise ValueError(f"Need at least {minimum} daily observations for {folds} fold(s)")
    errors: dict[str, list[float]] = {name: [] for name in METHODS}
    if include_lstm:
        errors["lstm"] = []
    fold_results: list[dict[str, Any]] = []
    for fold in range(folds, 0, -1):
        holdout_start = len(daily) - fold * HORIZON_DAYS
        train = daily.iloc[:holdout_start]
        actual = daily.iloc[holdout_start : holdout_start + HORIZON_DAYS].to_numpy()
        scores: dict[str, float] = {}
        for name, method in METHODS.items():
            predicted = method(train.to_numpy(), HORIZON_DAYS)
            if predicted is None:
                raise ValueError(f"Not enough history for {name}")
            scores[name] = float(np.mean(np.abs(actual - predicted)))
            errors[name].extend(np.abs(actual - predicted).tolist())
        if include_lstm:
            from finops_core.research.forecasting import AdvancedForecaster

            cutoff = daily.index[holdout_start]
            history = df[pd.to_datetime(df["UsageDate"]) < cutoff]
            result = AdvancedForecaster(LOOKBACK_DAYS, HORIZON_DAYS).forecast(history)
            if result.get("method") != "advanced_lstm_optimized":
                raise ValueError("LSTM did not train at a benchmark origin")
            predicted_lstm = np.asarray(result["forecast"], dtype=float)
            if len(predicted_lstm) != HORIZON_DAYS or not np.isfinite(predicted_lstm).all():
                raise ValueError("LSTM returned an invalid forecast")
            scores["lstm"] = float(np.mean(np.abs(actual - predicted_lstm)))
            errors["lstm"].extend(np.abs(actual - predicted_lstm).tolist())
        fold_results.append(
            {
                "holdout_start": str(daily.index[holdout_start].date()),
                "mae": {name: round(score, 6) for name, score in scores.items()},
            }
        )
    aggregate = {name: round(float(np.mean(values)), 6) for name, values in errors.items()}
    best_simple = min(METHODS, key=lambda name: aggregate[name])
    return {
        "folds": fold_results,
        "aggregate_mae": aggregate,
        "best_simple_method": best_simple,
        "lstm_beats_best_simple": (
            aggregate["lstm"] < aggregate[best_simple] if include_lstm else None
        ),
        "production_model_unchanged": True,
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Benchmark forecasts on held-out billing weeks")
    parser.add_argument("data_path", type=Path)
    parser.add_argument("--folds", type=int, default=3)
    parser.add_argument("--simple-only", action="store_true", help="Run without TensorFlow/LSTM")
    parser.add_argument("--out", type=Path, help="Write JSON report to this path")
    args = parser.parse_args(argv)
    if not args.data_path.is_file():
        parser.error("data file not found")
    try:
        _, df = DataPreprocessor().load_and_preprocess(str(args.data_path))
        report = benchmark_forecasts(df, args.folds, include_lstm=not args.simple_only)
    except (ValueError, RuntimeError) as exc:
        parser.error(str(exc))
    payload = json.dumps(report, indent=2) + "\n"
    if args.out:
        args.out.write_text(payload)
    else:
        sys.stdout.write(payload)
    return 0
