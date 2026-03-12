#!/usr/bin/env python3
"""
Daily startup job scraper for Greenhouse and Ashby boards.

What it does:
- Pulls jobs from a curated list of company career boards
- Filters for US-based roles
- Filters to roles posted in the last N days
- Scores roles against a target profile (AI PM / Technical PM / Product Engineer)
- Writes both a full CSV and a shortlist CSV

Usage:
    python job_scraper.py
    python job_scraper.py --days 14 --min-score 55
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from dataclasses import dataclass, asdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable, Optional

import requests
from dateutil import parser as dt_parser

USER_AGENT = "daily-job-scraper/1.0 (+github actions)"
TIMEOUT = 30
TODAY = datetime.now(timezone.utc)

# Curated starter list. Add/remove freely.
# greenhouse: use company token from https://boards.greenhouse.io/<token>
# ashby: use company slug from https://jobs.ashbyhq.com/<slug>
COMPANIES = [
    {"name": "Postscript", "platform": "greenhouse", "token": "postscript"},
    {"name": "Hume AI", "platform": "greenhouse", "token": "humeai"},
    {"name": "Runway", "platform": "greenhouse", "token": "runwayml"},
    {"name": "World Labs", "platform": "greenhouse", "token": "worldlabs"},
    {"name": "Array", "platform": "greenhouse", "token": "array"},
    {"name": "Setpoint", "platform": "greenhouse", "token": "setpoint"},
    {"name": "Samsara", "platform": "greenhouse", "token": "samsara"},
    {"name": "interface.ai", "platform": "greenhouse", "token": "interfaceai"},
    {"name": "Abodo", "platform": "greenhouse", "token": "abodo"},
    {"name": "Runlayer", "platform": "ashby", "slug": "runlayer"},
    {"name": "Alex AI", "platform": "ashby", "slug": "alexai"},
    {"name": "Mercor", "platform": "ashby", "slug": "mercor"},
    {"name": "TwelveLabs", "platform": "ashby", "slug": "twelvelabs"},
    {"name": "Writer", "platform": "ashby", "slug": "writer"},
]

ROLE_KEYWORDS = {
    "high": [
        "product manager",
        "technical product manager",
        "ai product manager",
        "founding product manager",
        "group product manager",
        "staff product manager",
        "product lead",
        "product engineer",
        "forward deployed",
        "solutions engineer",
        "applied ai",
    ],
    "medium": [
        "platform",
        "integrations",
        "workflow",
        "automation",
        "llm",
        "ai",
        "ml",
        "genai",
        "infrastructure",
        "research engineer",
        "developer relations",
    ],
    "negative": [
        "sales",
        "account executive",
        "recruiter",
        "designer",
        "finance",
        "legal counsel",
        "hr",
        "people ops",
        "customer support",
    ],
}

LOCATION_INCLUDE = [
    "united states",
    "usa",
    "u.s.",
    "us remote",
    "remote, us",
    "remote - us",
    "new york",
    "boston",
    "san francisco",
    "chicago",
    "washington",
    "austin",
    "seattle",
    "los angeles",
    "cambridge",
]
LOCATION_EXCLUDE = [
    "canada",
    "europe",
    "emea",
    "india",
    "singapore",
    "london",
    "germany",
    "france",
    "australia",
    "remote - anywhere",
]


@dataclass
class Job:
    company: str
    title: str
    location: str
    url: str
    platform: str
    posted_at: str
    age_days: Optional[int]
    score: int
    fit_reason: str
    candidate_pool: str = "Unknown"


def clean_text(value: Any) -> str:
    if value is None:
        return ""
    return re.sub(r"\s+", " ", str(value)).strip()


def parse_date(value: Any) -> Optional[datetime]:
    if not value:
        return None
    try:
        if isinstance(value, (int, float)):
            # handle epoch milliseconds or seconds
            if value > 10_000_000_000:
                return datetime.fromtimestamp(value / 1000, tz=timezone.utc)
            return datetime.fromtimestamp(value, tz=timezone.utc)
        dt = dt_parser.parse(str(value))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        return None


def age_in_days(dt: Optional[datetime]) -> Optional[int]:
    if not dt:
        return None
    return max((TODAY - dt).days, 0)


def is_us_based(location: str) -> bool:
    text = clean_text(location).lower()
    if not text:
        return False
    if any(bad in text for bad in LOCATION_EXCLUDE):
        return False
    return any(good in text for good in LOCATION_INCLUDE)


def score_job(title: str, location: str, description: str = "") -> tuple[int, str]:
    haystack = f"{title} {location} {description}".lower()
    score = 0
    reasons: list[str] = []

    for kw in ROLE_KEYWORDS["high"]:
        if kw in haystack:
            score += 30
            reasons.append(f"matched '{kw}'")

    for kw in ROLE_KEYWORDS["medium"]:
        if kw in haystack:
            score += 8
            reasons.append(f"contains '{kw}'")

    for kw in ROLE_KEYWORDS["negative"]:
        if kw in haystack:
            score -= 25

    if is_us_based(location):
        score += 15
        reasons.append("US-based")

    title_lower = title.lower()
    if "senior" in title_lower or "staff" in title_lower or "principal" in title_lower:
        score += 5
    if "director" in title_lower or "vp" in title_lower:
        score -= 10
    if "founding" in title_lower:
        score += 10
        reasons.append("0→1/founding flavor")

    score = max(score, 0)
    return score, "; ".join(dict.fromkeys(reasons))[:240]


class GreenhouseClient:
    base_url = "https://boards-api.greenhouse.io/v1/boards/{token}/jobs?content=true"

    def fetch(self, company: dict[str, str]) -> list[Job]:
        url = self.base_url.format(token=company["token"])
        response = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=TIMEOUT)
        response.raise_for_status()
        payload = response.json()
        results: list[Job] = []

        for item in payload.get("jobs", []):
            title = clean_text(item.get("title"))
            location = clean_text((item.get("location") or {}).get("name"))
            posted_dt = parse_date(item.get("updated_at") or item.get("created_at"))
            age_days = age_in_days(posted_dt)
            description = clean_text(item.get("content", ""))
            score, reason = score_job(title, location, description)
            results.append(
                Job(
                    company=company["name"],
                    title=title,
                    location=location,
                    url=item.get("absolute_url") or item.get("url") or "",
                    platform="Greenhouse",
                    posted_at=posted_dt.isoformat() if posted_dt else "Unknown",
                    age_days=age_days,
                    score=score,
                    fit_reason=reason,
                )
            )
        return results


class AshbyClient:
    api_url = "https://jobs.ashbyhq.com/api/non-user-graphql?op=ApiJobBoardWithTeams"

    def fetch(self, company: dict[str, str]) -> list[Job]:
        query = {
            "operationName": "ApiJobBoardWithTeams",
            "variables": {"organizationHostedJobsPageName": company["slug"]},
            "query": """
            query ApiJobBoardWithTeams($organizationHostedJobsPageName: String!) {
              jobBoard: jobBoardWithTeams(hostedJobsPageName: $organizationHostedJobsPageName) {
                jobPostings {
                  id
                  title
                  locationName
                  employmentType
                  secondaryLocations { locationName }
                  publishedDate
                  isListed
                  applyUrl
                  descriptionHtml
                }
              }
            }
            """,
        }
        response = requests.post(
            self.api_url,
            headers={"User-Agent": USER_AGENT, "Content-Type": "application/json"},
            json=query,
            timeout=TIMEOUT,
        )
        response.raise_for_status()
        payload = response.json()
        postings = ((payload.get("data") or {}).get("jobBoard") or {}).get("jobPostings") or []
        results: list[Job] = []

        for item in postings:
            title = clean_text(item.get("title"))
            primary_location = clean_text(item.get("locationName"))
            secondary = ", ".join(
                clean_text(loc.get("locationName"))
                for loc in item.get("secondaryLocations") or []
                if clean_text(loc.get("locationName"))
            )
            location = primary_location if not secondary else f"{primary_location}; {secondary}"
            posted_dt = parse_date(item.get("publishedDate"))
            age_days = age_in_days(posted_dt)
            description = clean_text(item.get("descriptionHtml", ""))
            score, reason = score_job(title, location, description)
            results.append(
                Job(
                    company=company["name"],
                    title=title,
                    location=location,
                    url=item.get("applyUrl") or f"https://jobs.ashbyhq.com/{company['slug']}",
                    platform="Ashby",
                    posted_at=posted_dt.isoformat() if posted_dt else "Unknown",
                    age_days=age_days,
                    score=score,
                    fit_reason=reason,
                )
            )
        return results


def fetch_all(companies: list[dict[str, str]]) -> list[Job]:
    gh = GreenhouseClient()
    ash = AshbyClient()
    jobs: list[Job] = []

    for company in companies:
        try:
            if company["platform"] == "greenhouse":
                jobs.extend(gh.fetch(company))
            elif company["platform"] == "ashby":
                jobs.extend(ash.fetch(company))
            else:
                print(f"Skipping unsupported platform for {company['name']}", file=sys.stderr)
        except Exception as exc:
            print(f"[WARN] Failed fetching {company['name']}: {exc}", file=sys.stderr)
    return jobs


def filter_jobs(jobs: Iterable[Job], max_age_days: int, min_score: int) -> list[Job]:
    filtered: list[Job] = []
    for job in jobs:
        if not is_us_based(job.location):
            continue
        if job.age_days is not None and job.age_days > max_age_days:
            continue
        if job.score < min_score:
            continue
        filtered.append(job)
    return sorted(filtered, key=lambda x: (-x.score, x.age_days if x.age_days is not None else 9999, x.company))


def write_csv(path: Path, jobs: list[Job]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(asdict(jobs[0]).keys()) if jobs else [
            "company", "title", "location", "url", "platform", "posted_at", "age_days", "score", "fit_reason", "candidate_pool"
        ])
        writer.writeheader()
        for job in jobs:
            writer.writerow(asdict(job))


def write_markdown_summary(path: Path, jobs: list[Job]) -> None:
    lines = [
        "# Daily Startup Job Shortlist",
        "",
        f"Generated: {TODAY.strftime('%Y-%m-%d %H:%M:%S %Z')}",
        "",
        "| Company | Role | Location | Age (days) | Score | Link |",
        "|---|---|---|---:|---:|---|",
    ]
    for job in jobs:
        lines.append(
            f"| {job.company} | {job.title} | {job.location} | {job.age_days if job.age_days is not None else 'Unknown'} | {job.score} | [Apply]({job.url}) |"
        )
    path.write_text("\n".join(lines), encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Scrape startup jobs from Greenhouse and Ashby.")
    parser.add_argument("--days", type=int, default=14, help="Keep jobs posted within this many days.")
    parser.add_argument("--min-score", type=int, default=45, help="Minimum fit score.")
    parser.add_argument("--output-dir", default="output", help="Directory for CSV/MD output.")
    args = parser.parse_args()

    jobs = fetch_all(COMPANIES)
    if not jobs:
        print("No jobs fetched.", file=sys.stderr)
        return 1

    output_dir = Path(args.output_dir)
    all_jobs_path = output_dir / "all_jobs.csv"
    shortlist_path = output_dir / "shortlist.csv"
    shortlist_md_path = output_dir / "shortlist.md"

    filtered = filter_jobs(jobs, max_age_days=args.days, min_score=args.min_score)

    write_csv(all_jobs_path, jobs)
    write_csv(shortlist_path, filtered)
    write_markdown_summary(shortlist_md_path, filtered)

    print(f"Fetched {len(jobs)} jobs")
    print(f"Shortlisted {len(filtered)} jobs")
    print(f"Wrote: {all_jobs_path}")
    print(f"Wrote: {shortlist_path}")
    print(f"Wrote: {shortlist_md_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
