#!/usr/bin/env python3
"""Build salaries-world.json from the free SalaryByRole API (CC BY 4.0).

  GET https://salarybyrole.com/api/salary?country=united-states  -> role list
  GET https://salarybyrole.com/api/salary?role=<slug>            -> all countries

Run standalone:  python scraper/salaries_world.py
Also called best-effort at the end of scrape.py.
"""
import json
import os
import sys
import time
import urllib.request

UA = {"User-Agent": "Mozilla/5.0 (compatible; RadarJobs/1.0; +https://radarjobs.pages.dev)"}
API = "https://salarybyrole.com/api/salary"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "salaries-world.json")


def _get(url):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=25) as r:
        return json.load(r)


def refresh_salaries_world():
    try:
        seed = _get(API + "?country=united-states")
        roles = seed.get("roles") or []
        generated = seed.get("generated_at") or ""
        out_roles = []
        for r in roles:
            slug = r.get("slug")
            if not slug:
                continue
            try:
                d = _get(API + "?role=" + slug)
            except Exception as e:  # noqa: BLE001
                print(f"    ! salarybyrole/{slug} -> {e}", file=sys.stderr)
                continue
            countries = [
                {
                    "slug": c.get("slug"), "name": c.get("name"),
                    "median": c.get("median"), "min": c.get("min"), "max": c.get("max"),
                    "ppp_median": c.get("ppp_median"), "currency": c.get("currency", "USD"),
                }
                for c in (d.get("countries") or [])
            ]
            countries.sort(key=lambda c: c.get("median") or 0, reverse=True)
            out_roles.append({
                "slug": slug, "title": r.get("title") or slug,
                "category": r.get("category") or "", "countries": countries,
            })
            time.sleep(0.15)

        payload = {
            "_source": "SalaryByRole — https://salarybyrole.com/api/salary",
            "_license": "CC BY 4.0 — attribute and link back to salarybyrole.com",
            "generated_at": generated,
            "roles": out_roles,
        }
        with open(OUT, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, separators=(",", ":"))
        print(f"  salaries-world.json: {len(out_roles)} roles")
        return len(out_roles)
    except Exception as e:  # noqa: BLE001
        print(f"    ! salaries-world refresh failed: {e}", file=sys.stderr)
        return 0


if __name__ == "__main__":
    refresh_salaries_world()
