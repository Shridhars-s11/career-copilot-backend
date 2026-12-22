"""Finds which Greenhouse or Lever board token works for a company. Run from the project root:

    python -m scripts.find_boards "Razorpay" "Sarvam AI"

For each name it tries a few likely tokens, politely and one at a time, and prints lines you can
paste into app/tools/company_boards.py. A company that uses another hiring system (Workday,
Keka, Zoho, its own page) simply won't be found.
"""

import re
import sys
import time

import httpx

GREENHOUSE = "https://boards-api.greenhouse.io/v1/boards/{token}/jobs"
LEVER = "https://api.lever.co/v0/postings/{token}?mode=json&limit=100"
PAUSE_SECONDS = 0.5


def variants(name: str) -> list[str]:
    base = re.sub(r"[^a-z0-9 _-]", "", name.lower()).strip()
    options = [base.replace(" ", ""), base.replace(" ", "-"), base.replace(" ", "_")]
    return list(dict.fromkeys(option for option in options if option))


def count_jobs(kind: str, token: str) -> int | None:
    """Returns the number of open jobs if this board exists, or None."""
    url = (GREENHOUSE if kind == "greenhouse" else LEVER).format(token=token)
    try:
        response = httpx.get(url, timeout=10)
    except httpx.HTTPError:
        return None
    time.sleep(PAUSE_SECONDS)
    if response.status_code != 200:
        return None
    data = response.json()
    jobs = data.get("jobs", []) if isinstance(data, dict) else data
    return len(jobs) if isinstance(jobs, list) else None


def main() -> None:
    names = sys.argv[1:]
    if not names:
        print('Usage: python -m scripts.find_boards "Company one" "Company two"')
        return
    for name in names:
        found = False
        for token in variants(name):
            for kind in ("greenhouse", "lever"):
                jobs = count_jobs(kind, token)
                if jobs is not None:
                    print(f'{kind:<10} {token}  ({jobs} open jobs)   ->   "{token}": "{name}",')
                    found = True
        if not found:
            print(f"not found  {name}  (tried: {', '.join(variants(name))})")


if __name__ == "__main__":
    main()