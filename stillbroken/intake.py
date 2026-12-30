"""Read-only public GitHub import and report normalization.

Users can always paste a report instead. Never request a URL taken verbatim
from issue text and never load linked pages without a user's selection.
"""
from __future__ import annotations

import http.client
import json
import re
from typing import Any
from urllib.parse import urlsplit

MAX_TEXT = 32_000
MAX_ISSUE_BYTES = 256_000
REPOSITORIES = {
    "pallets/click": "click",
    "jsonpath-ng/jsonpath-ng": "jsonpath-ng",
    "dgilland/pydash": "pydash",
}
PUBLIC_PATH = re.compile(r"/([A-Za-z0-9-]{1,39}/[A-Za-z0-9_][A-Za-z0-9_.-]{0,99})/issues/([1-9]\d{0,9})/?",
                         re.ASCII)
ISSUE_LINK = re.compile(
    r"(?:(?<!\w)https://github\.com/([a-z0-9_.-]+/[a-z0-9_.-]+)/issues/|(?<![\w/#])#)"
    r"([1-9][0-9]{0,9})/?(?![\w/])", re.ASCII | re.I,
)


class ImportFailure(Exception):
    """A useful error message to present without exposing internals."""


def parse_issue_url(value: str) -> tuple[str, int]:
    if not isinstance(value, str) or len(value) > 1000:
        raise ValueError("Enter a public GitHub issue URL.")
    parts = urlsplit(value.strip())
    match = PUBLIC_PATH.fullmatch(parts.path)
    if parts.scheme != "https" or parts.netloc.lower() != "github.com" or not match:
        raise ValueError("Use a URL like https://github.com/pallets/click/issues/2897.")
    return match[1], int(match[2])


def issue_references(text: str, repo: str, number: int) -> list[dict]:
    found = {}
    for m in ISSUE_LINK.finditer(text):
        if m[1] and m[1].lower() != repo.lower():
            continue
        n = int(m[2])
        if n != number:
            found[n] = {"number": n, "url": f"https://github.com/{repo}/issues/{n}"}
        if len(found) == 4:
            break
    return list(found.values())


def fetch_issue(url: str) -> dict:
    repo, number = parse_issue_url(url)
    conn = http.client.HTTPSConnection("api.github.com", timeout=8)
    try:
        conn.request("GET", f"/repos/{repo}/issues/{number}", headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "StillBroken-public-issue-reader",
        })
        response = conn.getresponse()
        if response.status in (403, 429):
            raise ImportFailure("GitHub is limiting requests. Paste the report text instead.")
        if response.status == 404:
            raise ImportFailure("This public issue was not found. Check the URL or paste the report.")
        if response.status != 200:
            raise ImportFailure("GitHub could not supply this issue. Paste the report instead.")
        raw = response.read(MAX_ISSUE_BYTES + 1)
        if len(raw) > MAX_ISSUE_BYTES:
            raise ImportFailure("This report is large. Paste just the relevant details.")
        item = json.loads(raw)
        if not isinstance(item, dict) or type(item.get("number")) is not int or item["number"] != number:
            raise ImportFailure("Unexpected response from GitHub. Paste the report instead.")
        if "pull_request" in item:
            raise ImportFailure("That link points to a pull request. Use the original issue instead.")
        body = "" if item.get("body") is None else item["body"]
        title = text_field(item["title"], 512, "Title")
        if not title:
            raise ImportFailure("GitHub did not return a title. Paste the report instead.")
        if isinstance(body, str) and len(body) + len(title) > MAX_TEXT - 20:
            raise ImportFailure("This report is large. Paste a smaller reproduction.")
        body = text_field(body, MAX_TEXT, "Report")
        return {"title": title, "body": body, "number": number, "repository": repo,
                "url": f"https://github.com/{repo}/issues/{number}",
                "package": REPOSITORIES.get(repo.lower()),
                "links": issue_references(body, repo, number)}
    except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError) as err:
        raise ImportFailure("Unable to read GitHub. Check your connection or paste the report.") from err
    finally:
        conn.close()


def text_field(value: Any, limit: int, name: str) -> str:
    if (not isinstance(value, str) or len(value) > limit or "\0" in value
            or re.search(r"[\ud800-\udfff]", value)):
        raise ValueError(f"{name} must be text up to {limit:,} characters.")
    return value.strip()


def report_text(item: dict) -> str:
    """Create exactly the same context for each planner and the scope review."""
    if not isinstance(item, dict):
        raise ValueError("Supply a report.")
    title = text_field(item.get("title", ""), 512, "Title")
    body = text_field(item.get("body", ""), MAX_TEXT, "Report")
    text = "\n\n".join(part for part in (title, body) if part)
    if len(text) < 4:
        raise ValueError("Describe the problem, including expected and actual behavior.")
    context = item.get("linked", [])
    if not isinstance(context, list) or len(context) > 2:
        raise ValueError("Include at most two linked reports.")
    for linked in context:
        if not isinstance(linked, dict):
            raise ValueError("Invalid linked issue.")
        _, number = parse_issue_url(linked.get("url"))
        title = text_field(linked.get("title", ""), 512, "Linked title")
        body = text_field(linked.get("body", ""), MAX_TEXT, "Linked report")
        text += f"\n\nLinked report #{number}\n{title}\n\n{body}"
    if len(text) > MAX_TEXT:
        raise ValueError("Shorten the report and linked context to 32,000 characters.")
    return text
