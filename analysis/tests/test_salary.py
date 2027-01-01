"""Tests on made-up ads, where the right answer is known in advance."""
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).parents[1]))
from salary import anonymise, level, median_range, pay_model, skill_matrix, yearly_ads


def raw(**changes):
    row = dict(adzuna_id=1, title="Data Engineer", company="Acme", created="2026-10-01",
               salary_min=100_000, salary_max=120_000, salary_predicted=False,
               search_role="data engineer")
    return {**row, **changes}


@pytest.mark.parametrize("title,want", [
    ("Senior Data Engineer", "senior"), ("Sr. Developer", "senior"),
    ("Senior Engineering Manager", "lead"), ("Principal Engineer", "lead"),
    ("Graduate Software Engineer", "junior"), ("Internal Tools Engineer", "mid"),
    ("Software Engineer", "mid"), ("", "mid"),
])
def test_level(title, want):
    assert level(title) == want


def test_anonymise_drops_names_and_groups_employers():
    out = anonymise(pd.DataFrame([
        raw(adzuna_id=1), raw(adzuna_id=2, company=" ACME "),
        raw(adzuna_id=3, company=None), raw(adzuna_id=4, company=None)]))
    assert not {"title", "company"} & set(out.columns)
    assert out["employer"].tolist() == [0, 0, 1, 2]  # unnamed employers are never merged


def test_yearly_ads_keeps_only_yearly_stated_unique_ads():
    jobs = anonymise(pd.DataFrame([
        raw(adzuna_id=1),
        raw(adzuna_id=2, created="2026-11-01"),                  # repost of 1
        raw(adzuna_id=3, salary_min=180, salary_max=240),        # not a yearly figure
        raw(adzuna_id=4, title="x", salary_predicted=True),      # a guess by Adzuna
        raw(adzuna_id=5, title="y", salary_max=None),            # half a range
        raw(adzuna_id=6, title="z", salary_min=40_000, salary_max=40_000)]))
    ads = yearly_ads(jobs)
    assert ads["adzuna_id"].tolist() == [1, 6]
    assert ads["mid"].tolist() == [110_000, 40_000]


def test_skill_matrix_lines_up_with_ads_and_drops_rare_skills():
    ads = pd.DataFrame({"adzuna_id": [9, 3, 5]})
    hits = pd.DataFrame({"adzuna_id": [3, 5, 5, 77], "skill_slug": ["aws", "aws", "sql", "aws"]})
    assert skill_matrix(ads, hits)["aws"].tolist() == [False, True, True]
    assert skill_matrix(ads, hits, min_ads=2).columns.tolist() == ["aws"]


def test_median_range_is_wider_when_one_employer_posts_many_ads():
    pay = np.r_[np.full(50, 200.0), np.linspace(90, 110, 50)]
    _, lo1, hi1 = median_range(pay, np.arange(100), draws=300)
    _, lo2, hi2 = median_range(pay, np.r_[np.zeros(50), np.arange(1, 51)], draws=300)
    assert hi2 - lo2 > hi1 - lo1 > 0


def test_pay_model_recovers_known_effects():
    rng = np.random.default_rng(1)
    n = 1500
    ads = pd.DataFrame({
        "level": rng.choice(["junior", "mid", "senior", "lead"], n),
        "search_role": rng.choice(["software engineer", "devops"], n),
        "employer": np.arange(n)})
    skills = pd.DataFrame({"aws": rng.random(n) < 0.3, "sql": rng.random(n) < 0.3})
    pay = np.log(100_000) + ads["level"].eq("senior") * np.log(1.2) + skills["aws"] * np.log(1.1)
    pay += ads["search_role"].eq("devops") * np.log(0.7)
    ads["mid"] = np.exp(pay + rng.normal(0, 0.05, n))
    out = pay_model(ads, skills, draws=200)
    assert out.loc["level: senior", "effect"] == pytest.approx(20, abs=1.5)
    assert out.loc["role: devops", "effect"] == pytest.approx(-30, abs=1.5)
    assert out.loc["skill: aws", "effect"] == pytest.approx(10, abs=1.5)
    assert out.loc["skill: sql", "low"] < 0 < out.loc["skill: sql", "high"]
    assert 0.5 < out.attrs["r2"] < 1


def test_pay_model_range_is_wider_when_ads_share_an_employer():
    rng = np.random.default_rng(1)
    employer = np.repeat(np.arange(60), 20)  # 60 employers, 20 ads each
    ads = pd.DataFrame({
        "level": np.array(["junior", "mid", "senior", "lead"])[employer % 4],
        "search_role": "software engineer",
        "mid": np.exp(np.log(100_000) + rng.normal(0, 0.2, 60)[employer])})
    width = {}
    for name, groups in (("shared", employer), ("separate", np.arange(len(ads)))):
        out = pay_model(ads.assign(employer=groups), pd.DataFrame(index=ads.index), draws=300)
        width[name] = out.loc["level: senior", "high"] - out.loc["level: senior", "low"]
    assert width["shared"] > 2 * width["separate"]
