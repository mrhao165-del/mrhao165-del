#!/usr/bin/env python3
"""Auto-update GitHub profile stats badges and SVG analytics cards.

Uses only the Python standard library so it runs fast with zero dependencies
both locally and inside GitHub Actions.
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

ROOT_DIR = Path(__file__).resolve().parent.parent
README_PATH = ROOT_DIR / "README.md"
ASSETS_DIR = ROOT_DIR / "assets"

USERNAME = os.environ.get("GITHUB_USERNAME", "mrhao165-del").strip()
GITHUB_TOKEN = os.environ.get("GITHUB_TOKEN", "").strip()
TIMEZONE = os.environ.get("STATS_TIMEZONE", "Asia/Ho_Chi_Minh").strip()
USER_AGENT = f"{USERNAME}-profile-updater/1.0"

REPOS_START = "<!-- STATS:REPOS:START -->"
REPOS_END = "<!-- STATS:REPOS:END -->"
YEARLY_START = "<!-- STATS:YEARLY:START -->"
YEARLY_END = "<!-- STATS:YEARLY:END -->"

ERROR_SIGNATURES = (
    "something went wrong",
    "rate limit",
    "could not fetch",
    "user not found",
    "maximum retries exceeded",
    "service unavailable",
    "bad gateway",
    "502:",
    "503:",
    "504:",
)


def current_local_year() -> int:
    try:
        tz = ZoneInfo(TIMEZONE)
    except ZoneInfoNotFoundError:
        tz = timezone(timedelta(hours=7))
    return datetime.now(tz).year


def build_cards(display_name: str, year: int) -> tuple[dict, ...]:
    return (
        {
            "name": f"GitHub Stats ({year})",
            "filename": "github-stats.svg",
            "base_url": "https://github-stats-extended.vercel.app/api",
            "params": {
                "username": USERNAME,
                "show_icons": "true",
                "commits_year": str(year),
                "custom_title": f"{display_name}'s {year} GitHub Stats",
                "theme": "tokyonight",
                "hide_border": "true",
                "bg_color": "1a1b27",
                "title_color": "7aa2f7",
                "icon_color": "bb9af7",
                "text_color": "c0caf5",
            },
            "required_markers": ("Total Stars", f"Total Commits ({year})"),
        },
        {
            "name": "Top Languages",
            "filename": "top-langs.svg",
            "base_url": "https://github-stats-extended.vercel.app/api/top-langs/",
            "params": {
                "username": USERNAME,
                "layout": "compact",
                "langs_count": "8",
                "theme": "tokyonight",
                "hide_border": "true",
                "bg_color": "1a1b27",
                "title_color": "7aa2f7",
                "text_color": "c0caf5",
            },
            "required_markers": ("Most Used Languages",),
        },
        {
            "name": "GitHub Streak",
            "filename": "streak-stats.svg",
            "base_url": "https://streak-stats.demolab.com",
            "params": {
                "user": USERNAME,
                "theme": "tokyonight",
                "hide_border": "true",
                "background": "1a1b27",
                "stroke": "24283b",
                "ring": "7aa2f7",
                "fire": "ff9e64",
                "currStreakLabel": "7aa2f7",
                "timezone": TIMEZONE,
            },
            "required_markers": ("Total Contributions", "Current Streak"),
        },
    )


def http_get(url: str, headers: dict[str, str] | None = None, timeout: int = 20) -> tuple[int, str, bytes]:
    req_headers = {"User-Agent": USER_AGENT}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, headers=req_headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        status = getattr(resp, "status", 200)
        content_type = resp.headers.get("Content-Type", "")
        body = resp.read()
        return status, content_type, body


def github_api_get_json(url: str) -> dict | list:
    headers = {"Accept": "application/vnd.github+json"}
    if GITHUB_TOKEN:
        headers["Authorization"] = f"Bearer {GITHUB_TOKEN}"

    last_err: Exception | None = None
    for attempt in range(1, 4):
        try:
            status, _, body = http_get(url, headers=headers, timeout=15)
            if status != 200:
                raise RuntimeError(f"Unexpected HTTP {status} from {url}")
            return json.loads(body.decode("utf-8"))
        except Exception as exc:
            last_err = exc
            if attempt < 3:
                time.sleep(2 * attempt)
    raise RuntimeError(f"Failed to fetch {url}: {last_err}")


def fetch_user_profile() -> tuple[str, int]:
    url = f"https://api.github.com/users/{urllib.parse.quote(USERNAME)}"
    data = github_api_get_json(url)
    if not isinstance(data, dict):
        raise ValueError("Unexpected user profile payload")
    count = data.get("public_repos")
    if not isinstance(count, int) or count < 0:
        raise ValueError(f"Invalid public_repos value: {count!r}")
    display_name = (data.get("name") or USERNAME).strip()
    return display_name, count


def fetch_yearly_metrics(year: int) -> dict[str, int]:
    repos_url = f"https://api.github.com/users/{urllib.parse.quote(USERNAME)}/repos?per_page=100"
    repos = github_api_get_json(repos_url)
    if not isinstance(repos, list):
        raise ValueError("Unexpected repos payload")

    repos_this_year = sum(
        1 for repo in repos if str(repo.get("created_at", "")).startswith(f"{year}-")
    )
    total_stars = sum(int(repo.get("stargazers_count") or 0) for repo in repos)

    pr_query = urllib.parse.quote(
        f"author:{USERNAME} type:pr created:{year}-01-01..{year}-12-31"
    )
    pr_data = github_api_get_json(f"https://api.github.com/search/issues?q={pr_query}")
    prs_this_year = int(pr_data.get("total_count", 0)) if isinstance(pr_data, dict) else 0

    contrib_url = (
        f"https://github.com/users/{urllib.parse.quote(USERNAME)}/contributions"
        f"?from={year}-01-01&to={year}-12-31"
    )
    last_err: Exception | None = None
    contributions_this_year: int | None = None
    for attempt in range(1, 4):
        try:
            status, _, body = http_get(contrib_url, timeout=15)
            if status != 200:
                raise RuntimeError(f"HTTP {status} from contributions calendar")
            html = body.decode("utf-8", errors="replace")
            match = re.search(
                rf"<h2[^>]*>\s*([\d,]+)\s+contributions?\s+in\s+{year}\b",
                html,
                flags=re.IGNORECASE,
            )
            if not match:
                raise ValueError(f"Could not locate {year} contribution count in calendar HTML")
            contributions_this_year = int(match.group(1).replace(",", ""))
            break
        except Exception as exc:
            last_err = exc
            if attempt < 3:
                time.sleep(2 * attempt)

    if contributions_this_year is None:
        raise RuntimeError(f"Failed to fetch {year} contributions: {last_err}")

    return {
        "year": year,
        "contributions": contributions_this_year,
        "repos": repos_this_year,
        "prs": prs_this_year,
        "stars": total_stars,
    }


def replace_marker_block(
    content: str,
    start_marker: str,
    end_marker: str,
    inner: str,
) -> str:
    pattern = re.compile(
        rf"({re.escape(start_marker)})(.*?)({re.escape(end_marker)})",
        flags=re.DOTALL,
    )
    if not pattern.search(content):
        raise RuntimeError(f"Missing {start_marker} ... {end_marker} markers in {README_PATH}")
    return pattern.sub(lambda m: f"{m.group(1)}{inner}{m.group(3)}", content, count=1)


def update_readme_badges(repo_count: int | None, yearly: dict[str, int] | None) -> bool:
    raw_bytes = README_PATH.read_bytes()
    newline = "\r\n" if b"\r\n" in raw_bytes else "\n"
    content = raw_bytes.decode("utf-8")
    updated = content

    if repo_count is not None:
        repos_inner = (
            f"{newline}"
            f'  <a href="https://github.com/{USERNAME}?tab=repositories">{newline}'
            f'    <img src="https://img.shields.io/badge/Repositories-{repo_count}-7aa2f7'
            f'?style=flat-square&logo=github&logoColor=white" alt="Repositories" />{newline}'
            f"  </a>{newline}"
            f"  "
        )
        updated = replace_marker_block(updated, REPOS_START, REPOS_END, repos_inner)

    if yearly is not None:
        y = yearly["year"]
        yearly_inner = (
            f"{newline}"
            f'  <img src="https://img.shields.io/badge/{y}_Contributions-{yearly["contributions"]}-9ece6a'
            f'?style=flat-square&logo=github&logoColor=white" alt="{y} Contributions" />{newline}'
            f'  <img src="https://img.shields.io/badge/{y}_Repos-{yearly["repos"]}-7aa2f7'
            f'?style=flat-square&logo=github&logoColor=white" alt="{y} Repos" />{newline}'
            f'  <img src="https://img.shields.io/badge/{y}_PRs-{yearly["prs"]}-bb9af7'
            f'?style=flat-square&logo=github&logoColor=white" alt="{y} PRs" />{newline}'
            f'  <img src="https://img.shields.io/badge/Total_Stars-{yearly["stars"]}-e0af68'
            f'?style=flat-square&logo=github&logoColor=white" alt="Total Stars" />{newline}'
            f"  "
        )
        updated = replace_marker_block(updated, YEARLY_START, YEARLY_END, yearly_inner)

    if updated == content:
        print(f"[unchanged] README badges already up to date (repos={repo_count})")
        return False

    README_PATH.write_bytes(updated.encode("utf-8"))
    print(f"[updated] README badges (repos={repo_count}, yearly={yearly})")
    return True


def validate_svg(text: str, required_markers: tuple[str, ...]) -> tuple[bool, str]:
    stripped = text.strip()
    if len(stripped) < 500:
        return False, f"SVG too short ({len(stripped)} chars)"
    if "<svg" not in stripped or "</svg>" not in stripped:
        return False, "Missing <svg>...</svg> envelope"
    lowered = stripped.lower()
    for err in ERROR_SIGNATURES:
        if err in lowered:
            return False, f"Matched error signature: {err!r}"
    for marker in required_markers:
        if marker not in stripped:
            return False, f"Missing expected content marker: {marker!r}"
    return True, "ok"


def postprocess_svg(
    filename: str,
    text: str,
    year: int,
    yearly: dict[str, int] | None,
) -> str:
    """Scope third-party SVG labels to the current calendar year."""
    if filename == "github-stats.svg":
        return text.replace("Contributed to (last year):", f"Contributed to ({year}):")

    if filename == "streak-stats.svg":
        if yearly is not None:
            text = re.sub(
                r"(<!-- Total Contributions big number -->.*?<text[^>]*>\s*)([\d,]+)(\s*</text>)",
                rf"\g<1>{yearly['contributions']}\g<3>",
                text,
                count=1,
                flags=re.DOTALL,
            )
        text = re.sub(
            r"(<!-- Total Contributions label -->.*?<text[^>]*>\s*)Total Contributions(\s*</text>)",
            rf"\g<1>{year} Contributions\g<2>",
            text,
            count=1,
            flags=re.DOTALL,
        )
        text = re.sub(
            r"(<!-- Total Contributions range -->.*?<text[^>]*>\s*)[^<\n]+(\s*</text>)",
            rf"\g<1>Jan 1, {year} - Present\g<2>",
            text,
            count=1,
            flags=re.DOTALL,
        )
    return text


def fetch_and_save_card(card: dict, year: int, yearly: dict[str, int] | None) -> bool:
    name = card["name"]
    target = ASSETS_DIR / card["filename"]
    required_markers = card["required_markers"]

    last_reason = "unknown error"
    for attempt in range(1, 4):
        params = dict(card["params"])
        # Unique cache-buster forces Vercel/edge CDN to fetch fresh live GitHub data.
        params["_cb"] = f"{int(time.time())}{attempt}"
        query = urllib.parse.urlencode(params)
        url = f"{card['base_url']}?{query}"

        try:
            status, content_type, body = http_get(url, timeout=25)
            if status != 200:
                last_reason = f"HTTP {status}"
            else:
                text = body.decode("utf-8", errors="replace").replace("\r\n", "\n")
                if "svg" not in content_type.lower() and not text.lstrip().startswith(("<svg", "<?xml")):
                    last_reason = f"Unexpected Content-Type: {content_type!r}"
                else:
                    ok, reason = validate_svg(text, required_markers)
                    if ok:
                        processed = postprocess_svg(card["filename"], text, year, yearly)
                        normalized_bytes = (processed.rstrip("\n") + "\n").encode("utf-8")
                        ASSETS_DIR.mkdir(parents=True, exist_ok=True)
                        if target.exists() and target.read_bytes() == normalized_bytes:
                            print(f"[unchanged] {name} ({target.relative_to(ROOT_DIR)})")
                            return False
                        target.write_bytes(normalized_bytes)
                        print(f"[updated] {name} -> {target.relative_to(ROOT_DIR)}")
                        return True
                    last_reason = reason
        except urllib.error.HTTPError as exc:
            last_reason = f"HTTP {exc.code}: {exc.reason}"
        except Exception as exc:
            last_reason = str(exc)

        if attempt < 3:
            time.sleep(2 * attempt)

    if target.exists():
        print(
            f"[warning] Failed to refresh {name} ({last_reason}); keeping existing {target.relative_to(ROOT_DIR)}",
            file=sys.stderr,
        )
        return False

    raise RuntimeError(f"Failed to fetch {name} and no cached fallback exists: {last_reason}")


def main() -> int:
    changed = False
    year = current_local_year()
    display_name = USERNAME
    repo_count: int | None = None
    yearly: dict[str, int] | None = None

    try:
        display_name, repo_count = fetch_user_profile()
    except Exception as exc:
        print(f"[warning] Could not fetch user profile: {exc}", file=sys.stderr)

    try:
        yearly = fetch_yearly_metrics(year)
    except Exception as exc:
        print(f"[warning] Could not fetch {year} metrics: {exc}", file=sys.stderr)

    if repo_count is not None or yearly is not None:
        try:
            if update_readme_badges(repo_count, yearly):
                changed = True
        except Exception as exc:
            print(f"[warning] Could not update README badges: {exc}", file=sys.stderr)

    failures = 0
    for card in build_cards(display_name, year):
        try:
            if fetch_and_save_card(card, year, yearly):
                changed = True
        except Exception as exc:
            print(f"[error] {exc}", file=sys.stderr)
            failures += 1

    if failures:
        return 1

    print(f"Done. Changes written: {changed}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
