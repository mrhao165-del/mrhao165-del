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
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
README_PATH = ROOT_DIR / "README.md"
ASSETS_DIR = ROOT_DIR / "assets"

USERNAME = os.environ.get("GITHUB_USERNAME", "mrhao165-del").strip()
GITHUB_TOKEN = os.environ.get("GITHUB_TOKEN", "").strip()
TIMEZONE = os.environ.get("STATS_TIMEZONE", "Asia/Ho_Chi_Minh").strip()
USER_AGENT = f"{USERNAME}-profile-updater/1.0"

REPOS_START = "<!-- STATS:REPOS:START -->"
REPOS_END = "<!-- STATS:REPOS:END -->"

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

CARDS = (
    {
        "name": "GitHub Stats",
        "filename": "github-stats.svg",
        "base_url": "https://github-stats-extended.vercel.app/api",
        "params": {
            "username": USERNAME,
            "show_icons": "true",
            "theme": "tokyonight",
            "hide_border": "true",
            "bg_color": "1a1b27",
            "title_color": "7aa2f7",
            "icon_color": "bb9af7",
            "text_color": "c0caf5",
        },
        "required_markers": ("Total Stars", "Total Commits"),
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


def fetch_public_repo_count() -> int:
    url = f"https://api.github.com/users/{urllib.parse.quote(USERNAME)}"
    headers = {"Accept": "application/vnd.github+json"}
    if GITHUB_TOKEN:
        headers["Authorization"] = f"Bearer {GITHUB_TOKEN}"

    last_err: Exception | None = None
    for attempt in range(1, 4):
        try:
            status, _, body = http_get(url, headers=headers, timeout=15)
            if status != 200:
                raise RuntimeError(f"Unexpected HTTP {status} from GitHub API")
            data = json.loads(body.decode("utf-8"))
            count = data.get("public_repos")
            if not isinstance(count, int) or count < 0:
                raise ValueError(f"Invalid public_repos value: {count!r}")
            return count
        except Exception as exc:
            last_err = exc
            if attempt < 3:
                time.sleep(2 * attempt)
    raise RuntimeError(f"Failed to fetch public_repos for {USERNAME}: {last_err}")


def update_readme_repo_badge(repo_count: int) -> bool:
    raw_bytes = README_PATH.read_bytes()
    newline = "\r\n" if b"\r\n" in raw_bytes else "\n"
    content = raw_bytes.decode("utf-8")

    pattern = re.compile(
        rf"({re.escape(REPOS_START)})(.*?)({re.escape(REPOS_END)})",
        flags=re.DOTALL,
    )
    match = pattern.search(content)
    if not match:
        raise RuntimeError(
            f"Missing {REPOS_START} ... {REPOS_END} markers in {README_PATH}"
        )

    replacement_inner = (
        f"{newline}"
        f'  <a href="https://github.com/{USERNAME}?tab=repositories">{newline}'
        f'    <img src="https://img.shields.io/badge/Repositories-{repo_count}-7aa2f7'
        f'?style=flat-square&logo=github&logoColor=white" alt="Repositories" />{newline}'
        f"  </a>{newline}"
        f"  "
    )
    updated = pattern.sub(
        lambda m: f"{m.group(1)}{replacement_inner}{m.group(3)}",
        content,
        count=1,
    )

    if updated == content:
        print(f"[unchanged] README Repositories badge already at {repo_count}")
        return False

    README_PATH.write_bytes(updated.encode("utf-8"))
    print(f"[updated] README Repositories badge -> {repo_count}")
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


def fetch_and_save_card(card: dict) -> bool:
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
                        normalized_bytes = (text.rstrip("\n") + "\n").encode("utf-8")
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

    try:
        repo_count = fetch_public_repo_count()
        if update_readme_repo_badge(repo_count):
            changed = True
    except Exception as exc:
        print(f"[warning] Could not update repository count: {exc}", file=sys.stderr)
        if not README_PATH.exists():
            return 1

    failures = 0
    for card in CARDS:
        try:
            if fetch_and_save_card(card):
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
