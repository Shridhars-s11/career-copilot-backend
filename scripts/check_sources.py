"""Tries every job source once and shows what came back. Run from the project root:

    python -m scripts.check_sources "AI engineer" "Bengaluru"

Greenhouse, Lever and Himalayas need no key. Adzuna and JSearch are skipped here because they
use up monthly quota. Nothing is saved to the database.
"""

import sys

from app.tools.free_sources import fetch_greenhouse_jobs, fetch_himalayas_jobs, fetch_lever_jobs

SOURCES = {
    "greenhouse": fetch_greenhouse_jobs,
    "lever": fetch_lever_jobs,
    "himalayas": fetch_himalayas_jobs,
}


def main() -> None:
    query = sys.argv[1] if len(sys.argv) > 1 else "engineer"
    location = sys.argv[2] if len(sys.argv) > 2 else ""
    print(f"Query: {query!r}  Location: {location!r}\n")
    for name, fetch in SOURCES.items():
        try:
            jobs = fetch(query, location)
        except Exception as error:
            print(f"{name}: FAILED ({type(error).__name__}: {error})\n")
            continue
        print(f"{name}: {len(jobs)} jobs")
        for job in jobs[:3]:
            print(f"  - {job['title']} | {job['company']} | {job['location']} | {len(job['description'])} chars")
            print(f"    {job['url']}")
        if jobs:
            print(f"  description starts: {jobs[0]['description'][:150]!r}")
        print()


if __name__ == "__main__":
    main()