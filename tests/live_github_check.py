"""Live check against the real repository (no Discord needed): python tests\live_github_check.py"""
import asyncio, os, sys, tempfile
from pathlib import Path

os.environ.setdefault("EBAU_DATA_DIR", tempfile.mkdtemp())
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ebau_bot import config
from ebau_bot.db import Database
from ebau_bot.github.client import GitHubClient
from ebau_bot.github import embeds


async def main():
    db = Database(Path(os.environ["EBAU_DATA_DIR"]) / "live.db")
    gh = GitHubClient(db, token=None)
    repo = config.DEFAULT_REPO
    info = await gh.repo(repo)
    print("repo:", info["full_name"], info["visibility"], "default branch", info["default_branch"])
    rels = await gh.releases(repo)
    print("releases:", [r["tag_name"] for r in rels][:5])
    e = embeds.release_embed(rels[0], repo)
    print("latest release embed:", e.title, "| fields:", [f.name for f in e.fields])
    branches = await gh.branches(repo)
    print("branches:", [(b["name"], b["commit"]["sha"][:7]) for b in branches])
    commits = await gh.commits(repo, info["default_branch"], per_page=3)
    print("last commits:", [c["commit"]["message"].splitlines()[0][:60] for c in commits])
    issues = await gh.issues_since(repo, "2026-01-01T00:00:00Z")
    print("issues/PRs updated this year:", len(issues))
    print("rate limit left:", gh.rate_remaining, "/", gh.rate_limit)
    again = await gh.releases(repo)          # second call: ETag cache
    print("cached call ok:", len(again) == len(rels))
    await gh.close()

asyncio.run(main())
