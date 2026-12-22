"""Companies whose public career boards we read, as {board token: display name}.

The token is the last part of the company's careers URL:
  Greenhouse:  boards.greenhouse.io/<token>  (or job-boards.greenhouse.io/<token>)
  Lever:       jobs.lever.co/<token>

These are starter examples. Replace them with companies you actually want to apply to, and use
`python -m scripts.find_boards "Company name"` to discover which token works for a company.
"""

GREENHOUSE_BOARDS: dict[str, str] = {
    "groww": "Groww",
    "druva": "Druva",
    "stripe": "Stripe",
    "gitlab": "GitLab",
    "airbnb": "Airbnb",
    "anthropic": "Anthropic",
}

LEVER_BOARDS: dict[str, str] = {
    "meesho": "Meesho",
    "cred": "CRED",
    "spotify": "Spotify",
}