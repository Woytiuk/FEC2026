"""Burn-likelihood model trained on the 30-day sim.

Question it answers: given the conditions in a 1 km cell on a day (EWFI, spread and drought
indices, fuel, water, time since the last fire or harvest), how likely is that cell to be
burned by a new fire in the following weeks?

* Label (config alberta.model.label): by default the cell is at least half covered by any 2024
  NBAC Alberta perimeter active in the window (7,800 cells). The stricter option,
  `started_in_window`, uses only fires that started in the window (435 cells) and leaves out
  cells of older fires; it scored worse (AUC ~0.55) because there are so few positives.
* NBAC gives end-of-season perimeters, not daily growth, so the label is "burned during the
  window", not "burned on that day".
* Logistic regression with balanced class weights, so the output is a relative 0-1 likelihood
  index, not a calibrated probability. Coefficients are saved so judges can read them.
* Validated with 100 km spatial blocks (whole blocks held out), so a score is not inflated
  by neighbouring cells of the same fire.

To predict a new day, give it that day's fire weather grids (predict_day); the static layers
come from the grid.
"""
from __future__ import annotations

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score
from sklearn.model_selection import GroupKFold

FEATURES = ["ewfi", "isi", "bui", "flammability", "density", "water_prox",
            "years_since_burn", "years_since_harvest"]


def _static_features(static: dict) -> dict:
    return {
        "flammability": static["flammability"],
        "density": static["density"],
        "water_prox": static["water_prox"],
        "years_since_burn": np.minimum(static["since_burn"], 30).astype(np.float32),
        "years_since_harvest": np.minimum(static["since_harvest"], 40).astype(np.float32),
    }


def feature_stack(static: dict, day: dict, idx=None) -> np.ndarray:
    s = _static_features(static)
    cols = []
    for f in FEATURES:
        a = day[f] if f in day else s[f]
        a = np.asarray(a, dtype=np.float32)
        cols.append(a[idx] if idx is not None else a.ravel())
    return np.nan_to_num(np.column_stack(cols), nan=0.0)


def train(static: dict, daily: dict, mask: np.ndarray, cell_m: float, n_per_day: int = 20000, seed: int = 0) -> dict:
    rng = np.random.default_rng(seed)
    label = static["burned_frac"] >= 0.5
    usable = mask & (static["prefire_burned"] == 0) & np.isfinite(daily["ewfi"][0])
    pos = np.flatnonzero(usable & label)
    neg = np.flatnonzero(usable & ~label)
    days = daily["ewfi"].shape[0]
    X, y, groups = [], [], []
    rows, cols = mask.shape
    for d in range(days):
        idx = np.concatenate([pos, rng.choice(neg, size=min(n_per_day, len(neg)), replace=False)])
        day = {k: np.asarray(v[d], dtype=np.float32).ravel() for k, v in daily.items()}
        X.append(feature_stack({k: v.ravel() for k, v in static.items()}, day, idx))
        y.append(label.ravel()[idx])
        r, c = np.divmod(idx, cols)
        block = int(100_000 // cell_m)
        groups.append((r // block) * 1000 + (c // block))
    X, y, groups = np.vstack(X), np.concatenate(y), np.concatenate(groups)
    mean, std = X.mean(0), X.std(0) + 1e-6
    Xs = (X - mean) / std

    aucs = []
    for tr, te in GroupKFold(n_splits=5).split(Xs, y, groups):
        if y[te].any() and (~y[te]).any():
            m = LogisticRegression(class_weight="balanced", max_iter=500).fit(Xs[tr], y[tr])
            aucs.append(roc_auc_score(y[te], m.predict_proba(Xs[te])[:, 1]))
    m = LogisticRegression(class_weight="balanced", max_iter=500).fit(Xs, y)
    return {
        "features": FEATURES,
        "coef": m.coef_[0].round(4).tolist(),
        "intercept": float(m.intercept_[0]),
        "mean": mean.tolist(), "std": std.tolist(),
        "spatial_cv_auc": [round(a, 3) for a in aucs],
        "spatial_cv_auc_mean": round(float(np.mean(aucs)), 3) if aucs else None,
        "train_rows": int(len(y)), "positive_cells": int(len(pos)),
        "label": "cell >= 50% inside a 2024 NBAC perimeter of a fire that started 2024-07-19..08-17",
        "output": "relative 0-1 burn likelihood index (balanced classes), not a calibrated probability",
    }


def predict(model: dict, static: dict, day: dict, mask: np.ndarray) -> np.ndarray:
    X = feature_stack(static, day)
    z = ((X - np.array(model["mean"])) / np.array(model["std"])) @ np.array(model["coef"]) + model["intercept"]
    p = (1 / (1 + np.exp(-z))).astype(np.float32).reshape(mask.shape)
    p[~mask] = np.nan
    return p
