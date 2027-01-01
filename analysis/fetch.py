"""Download what the salary notebook needs, using the site's public read-only key.

Titles and company names are read in memory only. They are turned into a level
(junior, mid, senior, lead) and into plain numbers before anything is written.
Needs NEXT_PUBLIC_SUPABASE_URL and NEXT_PUBLIC_SUPABASE_ANON_KEY in the environment.
"""
from __future__ import annotations

import os
from pathlib import Path

import httpx
import pandas as pd

from salary import anonymise

OUT = Path(__file__).parent / "data"
PAGE = 1000  # Supabase returns at most 1000 rows per request

TABLES = {
    "jobs": ("adzuna_id,title,company,created,salary_min,salary_max,salary_predicted,search_role",
             "adzuna_id"),
    "job_skills": ("adzuna_id,skill_slug", "adzuna_id,skill_slug"),
    "skills": ("slug,display,family", "slug"),
}


def fetch(client: httpx.Client, table: str, columns: str, order: str) -> pd.DataFrame:
    rows: list[dict] = []
    while True:
        r = client.get(f"/rest/v1/{table}", params={
            "select": columns, "order": order, "limit": PAGE, "offset": len(rows)})
        r.raise_for_status()
        page = r.json()
        if not page:
            return pd.DataFrame(rows, columns=columns.split(","))
        rows += page


def main() -> None:
    key = os.environ["NEXT_PUBLIC_SUPABASE_ANON_KEY"]
    headers = {"apikey": key, "Authorization": f"Bearer {key}"}
    OUT.mkdir(exist_ok=True)
    with httpx.Client(base_url=os.environ["NEXT_PUBLIC_SUPABASE_URL"],
                      headers=headers, timeout=30) as client:
        frames = {t: fetch(client, t, c, o) for t, (c, o) in TABLES.items()}
    frames["jobs"] = anonymise(frames["jobs"])
    for table, frame in frames.items():
        frame.to_csv(OUT / f"{table}.csv", index=False)
        print(f"{table}: {len(frame)} rows")


if __name__ == "__main__":
    main()
