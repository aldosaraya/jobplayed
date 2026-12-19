# RadarJobs

Free remote job aggregator. No accounts, no paywall. Static frontend on
Cloudflare Pages, Supabase (jobs table) for the live feed, a Python scraper on
GitHub Actions, optional Ko-Fi donations.

| Piece | Where |
|---|---|
| Pages | `index.html` `jobs.html` `salaries.html` `donate.html` `legal.html` `privacy.html` `feed.html` |
| Shared UI | `app.js` (home preview, zoom), `jobs.js` (feed, filters, pagination), `stats.js` (live counters), `site.css` |
| Feeds | `jobs.json`, `rss.xml`, `llms.txt`, `salaries.json` at the repo root |
| Data | Supabase project `juijmkcfbjthohjpgflr` — tables `jobs` + view `feed_stats` |
| Donations | Ko-Fi (`ko-fi.com/aldosaraya`), voluntary, no backend |

## How data flows

1. GitHub Actions runs `scraper/scrape.py --push` every 2 hours: scrapes ~935
   ATS boards (Greenhouse, Ashby, Lever, SmartRecruiters, Recruitee, Workable,
   Teamtailor, Personio, BambooHR, Rippling) plus public remote feeds, dedupes
   by URL, flags >30-day postings as `ghost`, drops >90 days.
2. It upserts to Supabase (`on_conflict=url`) and commits `jobs.json` + `rss.xml`.
3. The frontend reads Supabase directly (`jobs`, `feed_stats`); `jobs.json` is
   the fallback. `salaries.json` holds Spain salary medians (Levels.fyi, see
   `CREDITS.md`).
4. `scraper/sources.json` is the board directory (merged from
   `pugarte7/spanish-top-tech-companies`, CC BY-SA 4.0 — attribution in
   `CREDITS.md`).

## Local

```bash
py -m http.server 8099        # then open http://127.0.0.1:8099/index.html
py scraper/scrape.py          # regenerate the feed (add --push to write to Supabase)
```

## Deploy

Push to `main` — Cloudflare Pages rebuilds and publishes automatically.
`_headers` (CSP, HSTS), `_redirects` (clean URLs, `/api/v1/*` aliases,
`/support` + `/pricing` → `/donate`) ship with it.
