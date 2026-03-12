# Daily Startup Job Scraper

This scraper pulls recent U.S.-based startup roles from Greenhouse and Ashby boards, then filters them for roles that fit your profile:

- AI Product Manager
- Technical Product Manager
- Founding Product Manager
- Product Engineer
- Forward Deployed / Applied AI roles

## Files

- `job_scraper.py` — main script
- `requirements.txt` — Python dependencies
- `.github/workflows/daily.yml` — GitHub Actions workflow to run daily
- `companies.example.json` — example company list format

## Local setup

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
python job_scraper.py --days 14 --min-score 45
```

Outputs go into `output/`:

- `all_jobs.csv`
- `shortlist.csv`
- `shortlist.md`

## How to use it with GitHub

1. Create a new repo.
2. Upload these files.
3. Go to **Actions** and enable workflows.
4. Run **Daily Job Scraper** manually once with **Run workflow**.
5. The workflow in `.github/workflows/daily.yml` runs automatically every day at `13:15 UTC`.
6. Each day, download the artifact from the workflow run.

## GitHub Actions schedule

- GitHub Actions cron uses UTC, not Eastern Time.
- The current schedule is `13:15 UTC` every day.
- That is `8:15 AM` during Eastern Standard Time and `9:15 AM` during Eastern Daylight Time.
- If you want a different time, edit the `cron` line in `.github/workflows/daily.yml`.

## Customize it

Inside `job_scraper.py`, edit:

- `COMPANIES` to add companies
- `ROLE_KEYWORDS` to tune fit scoring
- `LOCATION_INCLUDE` / `LOCATION_EXCLUDE` to tighten geography

## Notes

- Candidate pool is left as `Unknown` in the automated scraper because Greenhouse and Ashby typically do not expose applicant counts publicly.
- LinkedIn applicant counts are not reliably accessible without browser automation and may violate site terms depending on implementation. If you want, you can add a separate manual enrichment step.
