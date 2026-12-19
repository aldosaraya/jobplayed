# Credits & attribution

RadarJobs builds on public data and open work:

- **Board directory** (`scraper/sources.json`): derived from
  [pugarte7/spanish-top-tech-companies](https://github.com/pugarte7/spanish-top-tech-companies)
  (`data/boards.json`, `data/remote-boards.json`), licensed **CC BY-SA 4.0**.
  RadarJobs merged its own board lists into it and redistributes the merged list
  under the same CC BY-SA 4.0 terms. Source repo code is MIT.
- **Salary data, worldwide** (`salaries-world.json`, `/salaries` "Worldwide" tab):
  [SalaryByRole](https://salarybyrole.com) public API — role × country medians
  and typical ranges (junior/mid/senior bands shown on demand via the same API),
  licensed **CC BY 4.0** (attribution + link back to salarybyrole.com).
  Figures are USD/year, aggregated from public sources (LinkedIn, Glassdoor,
  BLS and others), refreshed at least monthly.
- **Salary data, Spain** (`salaries.json`, `/salaries` "Spain" tab): Levels.fyi
  submissions, aggregated by
  [pugarte7/spanish-top-tech-companies](https://github.com/pugarte7/spanish-top-tech-companies)
  (`data/data.json`, CC BY-SA 4.0). Original source:
  [Levels.fyi](https://www.levels.fyi). Figures are medians of self-reported
  salaries in Spain, rounded to €1,000, not offers or advice.
- **Job postings**: public ATS job-board APIs (Greenhouse, Ashby, Lever,
  SmartRecruiters, Recruitee, Workable, Teamtailor, Personio, BambooHR,
  Rippling), public remote job feeds and RSS feeds. Every posting links to the
  employer's own listing. RadarJobs is not affiliated with any employer or ATS
  vendor.
