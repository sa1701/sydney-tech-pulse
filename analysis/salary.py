"""Cleaning and statistics for the salary notebook. Plain pandas and numpy."""
from __future__ import annotations

import re

import numpy as np
import pandas as pd

# Below this a figure cannot be a full-time yearly salary in Sydney. It is an
# hourly, daily or monthly rate, or a placeholder.
YEARLY_FLOOR = 40_000

# First match wins, so "Senior Engineering Manager" counts as lead.
LEVELS = (
    ("lead", r"\b(lead|principal|staff|head|director|manager|chief|architect|vp)\b"),
    ("senior", r"\b(senior|snr|sr)\b"),
    ("junior", r"\b(junior|jnr|jr|graduate|grad|intern|internship|entry|trainee|cadet)\b"),
)


def level(title: str) -> str:
    for name, pattern in LEVELS:
        if re.search(pattern, title or "", re.I):
            return name
    return "mid"


def anonymise(jobs: pd.DataFrame) -> pd.DataFrame:
    """Swap title and company for a level, an employer number and an ad number."""
    out = jobs.copy()
    title = out["title"].fillna("").str.lower().str.strip()
    company = out["company"].fillna("").str.lower().str.strip()
    out["level"] = title.map(level)
    # An ad with no company name is its own employer, not one big shared one.
    out["employer"] = pd.factorize(company.where(company != "", "ad:" + out["adzuna_id"].astype(str)))[0]
    out["ad"] = pd.factorize(title + "|" + company + "|" + out["salary_min"].astype(str)
                             + "|" + out["salary_max"].astype(str))[0]
    return out.drop(columns=["title", "company"])


def yearly_ads(jobs: pd.DataFrame) -> pd.DataFrame:
    """One row per real ad with a believable yearly range, plus its midpoint."""
    both = jobs.dropna(subset=["salary_min", "salary_max"])
    both = both[~both["salary_predicted"].astype(bool)]
    ok = both[(both["salary_min"] >= YEARLY_FLOOR) & (both["salary_max"] >= both["salary_min"])]
    ok = ok.sort_values("created").drop_duplicates("ad").copy()
    ok["mid"] = (ok["salary_min"] + ok["salary_max"]) / 2
    return ok.reset_index(drop=True)


def skill_matrix(ads: pd.DataFrame, job_skills: pd.DataFrame, min_ads: int = 1) -> pd.DataFrame:
    """True/False table: one row per ad, one column per skill named in min_ads or more ads."""
    hits = job_skills[job_skills["adzuna_id"].isin(ads["adzuna_id"])]
    wide = pd.crosstab(hits["adzuna_id"], hits["skill_slug"]).astype(bool)
    wide = wide.reindex(ads["adzuna_id"], fill_value=False)
    return wide.loc[:, wide.sum() >= min_ads].reset_index(drop=True)


def _resample(groups: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    """Row numbers for one redraw of whole employers, with replacement."""
    members = [np.flatnonzero(groups == g) for g in np.unique(groups)]
    return np.concatenate([members[i] for i in rng.integers(len(members), size=len(members))])


def median_range(values, groups, draws: int = 2000, seed: int = 0) -> tuple[float, float, float]:
    """Median with a 95% range, redrawing whole employers rather than single ads."""
    values, groups = np.asarray(values, float), np.asarray(groups)
    rng = np.random.default_rng(seed)
    meds = [np.median(values[_resample(groups, rng)]) for _ in range(draws)]
    lo, hi = np.percentile(meds, [2.5, 97.5])
    return float(np.median(values)), float(lo), float(hi)


def ols(x: np.ndarray, y: np.ndarray) -> np.ndarray:
    return np.linalg.lstsq(x, y, rcond=None)[0]


def pay_model(ads: pd.DataFrame, skills: pd.DataFrame, draws: int = 2000, seed: int = 0) -> pd.DataFrame:
    """Percent difference in pay for each factor with the other factors held fixed.

    Linear regression on log(pay). The baseline is a mid-level software engineer ad.
    Ranges come from redrawing whole employers.
    """
    parts = [
        pd.Series(1.0, index=ads.index, name="baseline"),
        *(ads["level"].eq(v).astype(float).rename(f"level: {v}") for v in ("junior", "senior", "lead")),
        *(ads["search_role"].eq(v).astype(float).rename(f"role: {v}")
          for v in sorted(ads["search_role"].unique()) if v != "software engineer"),
        skills.astype(float).add_prefix("skill: "),
    ]
    x = pd.concat(parts, axis=1)
    y = np.log(ads["mid"].to_numpy())
    groups, rng, xs = ads["employer"].to_numpy(), np.random.default_rng(seed), x.to_numpy()
    runs = []
    for _ in range(draws):
        i = _resample(groups, rng)
        # Skip a redraw that lost a whole factor: its effect cannot be estimated.
        if (xs[i].sum(axis=0) > 0).all():
            runs.append(ols(xs[i], y[i]))
    lo, hi = np.percentile(runs, [2.5, 97.5], axis=0)
    out = pd.DataFrame({"effect": ols(xs, y), "low": lo, "high": hi}, index=x.columns)
    out = (np.exp(out) - 1) * 100
    out["ads"] = x.sum().astype(int)
    resid = y - xs @ ols(xs, y)
    out.attrs["r2"] = float(1 - resid.var() / y.var())  # share of the variation explained
    return out.drop(index="baseline")
