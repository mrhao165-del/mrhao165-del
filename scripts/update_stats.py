#!/usr/bin/env python3
"""Auto-update the GitHub profile Repositories badge in README.md."""

from __future__ import annotations

import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
README_PATH = ROOT_DIR / "README.md"

USERNAME = os.environ.get("GITHUB_USERNAME", "mrhao165-del").strip()
GITHUB_TOKEN = os.environ.get("GITHUB_TOKEN", "").strip()
USER_AGENT = f"{USERNAME}-profile-updater/1.0"

REPOS_START = "<!-- STATS:REPOS:START -->"
REPOS_END = "<!-- STATS:REPOS:END -->"


def fetch_public_repo_count() -> int:
    url = f"https://api.github.com/users/{urllib.parse.quote(USERNAME)}"
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "application/vnd.github+json",
    }
    if GITHUB_TOKEN:
        headers["Authorization"] = f"Bearer {GITHUB_TOKEN}"

    last_err: Exception | None = None
    for attempt in range(1, 4):
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=15) as resp:
                status = getattr(resp, "status", 200)
                if status != 200:
                    raise RuntimeError(f"Unexpected HTTP {status} from GitHub API")
                data = json.loads(resp.read().decode("utf-8"))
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
    if not pattern.search(content):
        raise RuntimeError(f"Missing {REPOS_START} ... {REPOS_END} markers in {README_PATH}")

    inner = (
        f"{newline}"
        f'  <a href="https://github.com/{USERNAME}?tab=repositories">{newline}'
        f'    <img src="https://img.shields.io/badge/Repositories-{repo_count}-7aa2f7'
        f'?style=flat-square&logo=github&logoColor=white" alt="Repositories" />{newline}'
        f"  </a>{newline}"
        f"  "
    )
    updated = pattern.sub(lambda m: f"{m.group(1)}{inner}{m.group(3)}", content, count=1)

    if updated == content:
        print(f"[unchanged] README Repositories badge already at {repo_count}")
        return False

    README_PATH.write_bytes(updated.encode("utf-8"))
    print(f"[updated] README Repositories badge -> {repo_count}")
    return True


def main() -> int:
    try:
        repo_count = fetch_public_repo_count()
        changed = update_readme_repo_badge(repo_count)
    except Exception as exc:
        print(f"[error] {exc}", file=sys.stderr)
        return 1

    print(f"Done. Changes written: {changed}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
