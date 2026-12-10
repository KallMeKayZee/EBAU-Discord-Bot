"""Watches the EBAU GitHub repository and posts what happens to Discord.

How it stays reliable:
- Polling of GitHub's REST API is the source of truth, so nothing is missed while the bot is offline:
  after a restart it compares the stored branch heads, release IDs and the last issue sync time with
  GitHub and catches up. An optional webhook (webhook.py) only makes things faster.
- Every posted event has a key (release ID, commit SHA, "pr:12:merged", ...) stored in the database
  after a successful post; a key that was posted is never posted again. Releases are additionally
  checked against the channel's recent messages, so even a lost database cannot repost one.
- Release announcements come only from GitHub Release objects that are published (not drafts),
  never from commits or tags.
- Commits are collected per branch and posted as one summary once the branch has been quiet for a
  while, so a burst of pushes is one message.
- The first time a repository is watched, everything that already exists is recorded as seen
  (a baseline), so connecting the bot does not flood the channel with history.
"""
from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Any

import discord

from .. import config
from ..db import Database, now_iso
from . import embeds
from .client import GitHubClient, GitHubError

if TYPE_CHECKING:
    from ..bot import EbauBot

log = logging.getLogger("ebau.github")

NOTIFY_TYPES = ("releases", "commits", "pulls", "issues", "milestones")
DEFAULT_NOTIFY = {t: True for t in NOTIFY_TYPES}


@dataclass
class PendingBranch:
    base: str
    head: str
    commits: dict[str, dict] = field(default_factory=dict)  # sha -> commit, insertion order = oldest first
    first_seen: float = field(default_factory=time.time)
    last_new: float = field(default_factory=time.time)
    compare_url: str | None = None


def parse_iso(s: str | None) -> datetime | None:
    return datetime.fromisoformat(s.replace("Z", "+00:00")) if s else None


class GitHubService:
    def __init__(self, bot: "EbauBot", db: Database):
        self.bot = bot
        self.db = db
        self.client = GitHubClient(db)
        self.pending: dict[str, PendingBranch] = {}
        self._lock = asyncio.Lock()
        self._task: asyncio.Task | None = None
        self._wake = asyncio.Event()
        self._fail_streak = 0
        self._last_milestones = 0.0
        self.webhook_active = False
        self.last_error: str | None = None

    # ---------------- settings ----------------
    @property
    def repo(self) -> str:
        return self.db.get("gh.repo", config.DEFAULT_REPO)

    def notify(self, kind: str) -> bool:
        return bool({**DEFAULT_NOTIFY, **self.db.get("gh.notify", {})}.get(kind, True))

    def set_notify(self, kind: str, on: bool) -> None:
        n = {**DEFAULT_NOTIFY, **self.db.get("gh.notify", {})}
        n[kind] = on
        self.db.set("gh.notify", n)

    @property
    def poll_seconds(self) -> int:
        custom = self.db.get("gh.poll_seconds")
        if custom:
            return max(30, int(custom))
        if self.webhook_active:
            return 600            # webhooks deliver in real time; polling is only the safety net
        return 60 if self.client.authenticated else 240   # 240 s keeps well under 60 requests an hour

    @property
    def commit_quiet(self) -> int:
        return int(self.db.get("gh.commit_quiet", 90))

    # ---------------- loop ----------------
    def start(self) -> None:
        if not self._task or self._task.done():
            self._task = asyncio.create_task(self._loop(), name="github-sync")

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
        await self.client.close()

    def poke(self) -> None:
        """Sync now (used by the webhook and /github sync)."""
        self._wake.set()

    async def _loop(self) -> None:
        await self.bot.wait_until_ready()
        await asyncio.sleep(5)
        while not self.bot.is_closed():
            try:
                await self.sync()
                self._fail_streak = 0
                self.last_error = None
            except Exception as ex:  # keep running whatever happens; back off and try again
                self._fail_streak += 1
                self.last_error = f"{type(ex).__name__}: {ex}"
                log.exception("GitHub sync failed (%d in a row)", self._fail_streak)
                self.db.log_gh("sync", None, False, self.last_error)
                if self._fail_streak in (1, 5, 20):
                    await self.bot.report(f"GitHub sync failed ({self._fail_streak} in a row): `{self.last_error[:300]}`. "
                                          "Retrying automatically.")
            delay = self.poll_seconds
            if self._fail_streak:
                delay = min(self.poll_seconds * (2 ** min(self._fail_streak, 4)), 1800)
            # flush pending commit batches sooner than the next poll
            if self.pending:
                delay = min(delay, self.commit_quiet + 5)
            self._wake.clear()
            try:
                await asyncio.wait_for(self._wake.wait(), timeout=delay)
            except asyncio.TimeoutError:
                pass

    # ---------------- sync ----------------
    async def sync(self, *, force_flush: bool = False) -> dict[str, int]:
        async with self._lock:
            stats = {"posted": 0}
            repo = self.repo
            if self.db.get("gh.baseline") != repo:
                await self.take_baseline(repo)
            stats["posted"] += await self.check_releases(repo)
            await self.check_branches(repo)
            stats["posted"] += await self.flush_commits(repo, force=force_flush)
            stats["posted"] += await self.check_issues(repo)
            if time.time() - self._last_milestones > 1800:
                stats["posted"] += await self.check_milestones(repo)
                self._last_milestones = time.time()
            self.db.set("gh.last_sync", now_iso())
            self.db.log_gh("sync", None, True, f"posted {stats['posted']}")
            return stats

    async def take_baseline(self, repo: str) -> None:
        """Record what already exists so only new activity is announced."""
        await self.client.repo(repo)  # fails loudly if the repository does not exist
        releases = await self.client.releases(repo)
        for r in releases:
            if not r.get("draft"):
                self.db.mark(f"release:{repo}:{r['id']}")
        heads = {b["name"]: b["commit"]["sha"] for b in await self.client.branches(repo)}
        self.db.set("gh.branch_heads", heads)
        self.pending.clear()
        try:
            for ms in await self.client.milestones(repo):
                self.db.mark(f"milestone:{repo}:{ms['id']}:created")
                if ms.get("closed_at"):
                    self.db.mark(f"milestone:{repo}:{ms['id']}:closed:{ms['closed_at']}")
        except GitHubError:
            pass
        now = now_iso()
        self.db.set("gh.issues_since", now)
        self.db.set("gh.baseline_at", now)
        self.db.set("gh.baseline", repo)
        log.info("Baseline taken for %s: %d releases, %d branches", repo, len(releases), len(heads))
        self.db.log_gh("baseline", repo, True, f"{len(releases)} releases, {len(heads)} branches already existed")

    def _after_baseline(self, iso: str | None) -> bool:
        base = parse_iso(self.db.get("gh.baseline_at"))
        t = parse_iso(iso)
        return bool(t and base and t >= base - timedelta(minutes=2))

    # releases ------------------------------------------------
    async def check_releases(self, repo: str) -> int:
        posted = 0
        releases = await self.client.releases(repo)
        for rel in sorted(releases, key=lambda r: r.get("published_at") or r.get("created_at") or ""):
            posted += await self.handle_release(rel, repo)
        return posted

    async def handle_release(self, rel: dict, repo: str | None = None) -> int:
        repo = repo or self.repo
        if rel.get("draft") or not rel.get("published_at"):
            return 0          # only real, published releases are announced
        key = f"release:{repo}:{rel['id']}"
        if self.db.seen(key):
            return 0
        if not self.notify("releases"):
            self.db.mark(key)
            return 0
        await self.announce_release(rel, repo)
        self.db.mark(key)
        return 1

    async def announce_release(self, rel: dict, repo: str, *, test: bool = False,
                               channel: discord.abc.Messageable | None = None) -> None:
        embed = embeds.release_embed(rel, repo, test=test)
        view = embeds.release_buttons(rel)
        updates = channel or self.updates_channel()
        if updates is None:
            raise RuntimeError("No GitHub updates channel is set (/github settings channel:#github-updates)")
        if not test and await self._already_posted(updates, rel.get("html_url")):
            log.info("Release %s already in #%s, not posting it again", rel.get("tag_name"), getattr(updates, "name", "?"))
        else:
            await updates.send(embed=embed, view=view)
        if test:
            self._last_event("release (test)", rel.get("tag_name"))
            return
        # announcement channel with a ping for people who opted in
        ann = self.bot.get_channel(self.db.get("gh.announce_channel") or 0)
        if isinstance(ann, discord.TextChannel) and ann.id != updates.id and not await self._already_posted(ann, rel.get("html_url")):
            role_id = self.db.get("gh.ping_role")
            ping = f"<@&{role_id}> " if role_id and self.db.get("gh.ping_on_release", True) else ""
            msg = await ann.send(content=f"{ping}**Even BETTER Among Us {rel.get('tag_name')}** is out!",
                                 embed=embed, view=view, allowed_mentions=discord.AllowedMentions(roles=True))
            if ann.is_news():
                try:
                    await msg.publish()
                except discord.HTTPException:
                    pass
        await self.bot.update_download_panel(rel)
        self.db.log_gh("release", f"release:{repo}:{rel['id']}", True, rel.get("tag_name") or "")
        self._last_event("release", rel.get("tag_name"))

    async def _already_posted(self, channel: discord.abc.Messageable, url: str | None) -> bool:
        if not url:
            return False
        try:
            async for m in channel.history(limit=30):
                if m.author.id == self.bot.user.id and any(e.url == url and "TEST" not in (e.author.name or "")
                                                          for e in m.embeds):
                    return True
        except discord.HTTPException:
            pass
        return False

    # commits ------------------------------------------------
    async def check_branches(self, repo: str) -> None:
        heads: dict[str, str] = self.db.get("gh.branch_heads", {})
        for b in await self.client.branches(repo):
            name, sha = b["name"], b["commit"]["sha"]
            old = heads.get(name)
            pend = self.pending.get(name)
            if old is None:
                heads[name] = sha                     # new branch: start tracking from here
                self.db.set("gh.branch_heads", heads)
                continue
            if old == sha or (pend and pend.head == sha):
                continue
            commits: list[dict]
            compare_url = None
            try:
                cmp = await self.client.compare(repo, old, sha)
                commits = cmp.get("commits") or []
                compare_url = cmp.get("html_url")
            except GitHubError as ex:
                if ex.status not in (404, 422):       # old head no longer exists (force push)
                    raise
                commits = list(reversed(await self.client.commits(repo, sha, per_page=10)))
            pend = self.pending.setdefault(name, PendingBranch(base=old, head=sha))
            pend.head = sha
            pend.compare_url = compare_url or pend.compare_url
            new = 0
            for c in commits:
                if not self.db.seen(f"commit:{repo}:{c['sha']}") and c["sha"] not in pend.commits:
                    pend.commits[c["sha"]] = c
                    new += 1
            if new:
                pend.last_new = time.time()
                # commits older than the quiet window were not pushed just now: no need to wait
                newest = max((parse_iso(c["commit"]["committer"]["date"]) for c in commits), default=None)
                if newest and datetime.now(timezone.utc) - newest > timedelta(seconds=self.commit_quiet * 2):
                    pend.last_new = time.time() - self.commit_quiet

    async def flush_commits(self, repo: str, *, force: bool = False) -> int:
        posted = 0
        heads: dict[str, str] = self.db.get("gh.branch_heads", {})
        for name, pend in list(self.pending.items()):
            quiet = time.time() - pend.last_new >= self.commit_quiet
            too_long = time.time() - pend.first_seen >= 600 or len(pend.commits) >= 25
            if not (force or quiet or too_long):
                continue
            commits = list(pend.commits.values())
            if commits and self.notify("commits"):
                ch = self.updates_channel()
                if ch is None:
                    raise RuntimeError("No GitHub updates channel is set")
                await ch.send(embed=embeds.commits_embed(repo, name, commits, pend.compare_url))
                posted += 1
                self.db.log_gh("commits", f"{name}:{pend.head[:7]}", True, f"{len(commits)} commits")
                self._last_event("commits", f"{len(commits)} on {name}")
            for c in commits:
                self.db.mark(f"commit:{repo}:{c['sha']}")
            heads[name] = pend.head
            self.db.set("gh.branch_heads", heads)
            del self.pending[name]
        return posted

    # pull requests and issues -------------------------------
    async def check_issues(self, repo: str) -> int:
        since = self.db.get("gh.issues_since") or now_iso()
        items = await self.client.issues_since(repo, since)
        posted = 0
        newest = parse_iso(since)
        for it in sorted(items, key=lambda i: i.get("updated_at") or ""):
            t = parse_iso(it.get("updated_at"))
            if t and (newest is None or t > newest):
                newest = t
            if "pull_request" in it:
                posted += await self._pr_from_issue(repo, it)
            else:
                posted += await self._issue(repo, it)
        if newest:
            # a minute of overlap: anything seen twice is skipped by its key
            self.db.set("gh.issues_since", (newest - timedelta(seconds=60)).isoformat(timespec="seconds"))
        return posted

    async def _pr_from_issue(self, repo: str, it: dict) -> int:
        n = it["number"]
        posted = 0
        if self._after_baseline(it.get("created_at")):
            posted += await self.handle_pr(repo, n, "opened", it)
        if it.get("state") == "closed" and self._after_baseline(it.get("closed_at")):
            merged = (it.get("pull_request") or {}).get("merged_at")
            posted += await self.handle_pr(repo, n, "merged" if merged else "closed", it)
        return posted

    async def handle_pr(self, repo: str, number: int, action: str, data: dict | None = None) -> int:
        key = f"pr:{repo}:{number}:{action}" + (f":{(data or {}).get('closed_at')}" if action == "closed" else "")
        if self.db.seen(key):
            return 0
        if not self.notify("pulls"):
            self.db.mark(key)
            return 0
        pr = data if data and "head" in data else await self.client.pull(repo, number)
        ch = self.updates_channel()
        if ch is None:
            raise RuntimeError("No GitHub updates channel is set")
        await ch.send(embed=embeds.pr_embed(repo, pr, action))
        self.db.mark(key)
        self.db.log_gh("pull", key, True, pr.get("title", ""))
        self._last_event(f"pull request {action}", f"#{number}")
        return 1

    async def _issue(self, repo: str, it: dict) -> int:
        posted = 0
        if self._after_baseline(it.get("created_at")):
            posted += await self.handle_issue(repo, it, "opened")
        if it.get("state") == "closed" and self._after_baseline(it.get("closed_at")):
            posted += await self.handle_issue(repo, it, "closed")
        return posted

    async def handle_issue(self, repo: str, issue: dict, action: str) -> int:
        key = f"issue:{repo}:{issue['number']}:{action}" + (f":{issue.get('closed_at')}" if action == "closed" else "")
        if self.db.seen(key):
            return 0
        if action == "closed":
            await self.bot.github_issue_closed(issue)   # update the linked Discord bug report, if any
        if not self.notify("issues"):
            self.db.mark(key)
            return 0
        ch = self.updates_channel()
        if ch is None:
            raise RuntimeError("No GitHub updates channel is set")
        await ch.send(embed=embeds.issue_embed(repo, issue, action))
        self.db.mark(key)
        self.db.log_gh("issue", key, True, issue.get("title", ""))
        self._last_event(f"issue {action}", f"#{issue['number']}")
        return 1

    # milestones ---------------------------------------------
    async def check_milestones(self, repo: str) -> int:
        posted = 0
        try:
            items = await self.client.milestones(repo)
        except GitHubError as ex:
            if ex.status in (404, 410):
                return 0
            raise
        for ms in items:
            if self._after_baseline(ms.get("created_at")):
                posted += await self.handle_milestone(repo, ms, "created")
            if ms.get("state") == "closed" and self._after_baseline(ms.get("closed_at")):
                posted += await self.handle_milestone(repo, ms, "closed")
        return posted

    async def handle_milestone(self, repo: str, ms: dict, action: str) -> int:
        key = f"milestone:{repo}:{ms['id']}:{action}" + (f":{ms.get('closed_at')}" if action == "closed" else "")
        if self.db.seen(key):
            return 0
        if not self.notify("milestones"):
            self.db.mark(key)
            return 0
        ch = self.updates_channel()
        if ch is None:
            raise RuntimeError("No GitHub updates channel is set")
        await ch.send(embed=embeds.milestone_embed(repo, ms, action))
        self.db.mark(key)
        self.db.log_gh("milestone", key, True, ms.get("title", ""))
        self._last_event(f"milestone {action}", ms.get("title"))
        return 1

    # webhook --------------------------------------------------
    async def handle_webhook(self, event: str, payload: dict[str, Any]) -> None:
        """Same handlers as polling; the keys make sure nothing is posted twice."""
        repo_name = (payload.get("repository") or {}).get("full_name", "")
        if repo_name.lower() != self.repo.lower():
            log.info("Webhook for %s ignored (watching %s)", repo_name, self.repo)
            return
        if self.db.get("gh.baseline") != self.repo:
            self.poke()
            return
        action = payload.get("action")
        async with self._lock:
            if event == "release" and action in ("published", "released", "prereleased"):
                await self.handle_release(payload["release"], self.repo)
            elif event == "pull_request" and action in ("opened", "closed", "reopened"):
                pr = payload["pull_request"]
                act = "opened" if action in ("opened", "reopened") else ("merged" if pr.get("merged") else "closed")
                if act == "opened" and action == "reopened":
                    return
                await self.handle_pr(self.repo, pr["number"], act, pr)
            elif event == "issues" and action in ("opened", "closed"):
                await self.handle_issue(self.repo, payload["issue"], action)
            elif event == "milestone" and action in ("created", "closed"):
                await self.handle_milestone(self.repo, payload["milestone"], action)
        if event == "push":
            self.poke()   # commits are fetched and batched by the regular branch check

    # helpers --------------------------------------------------
    def updates_channel(self) -> discord.TextChannel | None:
        ch = self.bot.get_channel(self.db.get("gh.updates_channel") or 0)
        return ch if isinstance(ch, discord.TextChannel) else None

    def _last_event(self, kind: str, what: str | None) -> None:
        self.db.set("gh.last_event", {"kind": kind, "what": what, "at": now_iso()})

    async def test(self, channel: discord.TextChannel) -> list[str]:
        """Checks the connection and sends one sample of each notification type, marked as a test."""
        repo = self.repo
        report = []
        info = await self.client.repo(repo)
        report.append(f"✅ Repository found: [{info['full_name']}]({info['html_url']}) ({info['visibility']})")
        rate = f"{self.client.rate_remaining}/{self.client.rate_limit}" if self.client.rate_limit else "unknown"
        report.append(f"✅ GitHub API reachable · rate limit left {rate} · "
                      f"{'token' if self.client.authenticated else 'no token (public access)'}")
        releases = await self.client.releases(repo)
        published = [r for r in releases if not r.get("draft")]
        if published:
            await self.announce_release(published[0], repo, test=True, channel=channel)
            report.append(f"✅ Release embed sent using the latest release {published[0].get('tag_name')}")
        else:
            report.append("ℹ️ The repository has no releases yet; no release sample")
        branches = await self.client.branches(repo)
        default = info.get("default_branch") or (branches[0]["name"] if branches else "main")
        commits = list(reversed(await self.client.commits(repo, default, per_page=3)))
        if commits:
            await channel.send(embed=embeds.commits_embed(repo, default, commits[-1:], None, test=True))
            if len(commits) > 1:
                await channel.send(embed=embeds.commits_embed(repo, default, commits, None, test=True))
            report.append("✅ Commit embeds sent (single and batched)")
        sample_pr = {"number": 0, "title": "Example pull request", "html_url": info["html_url"] + "/pulls",
                     "body": "This is what a pull request notification looks like.", "user": info["owner"],
                     "created_at": now_iso(), "head": {"ref": "feature"}, "base": {"ref": default}}
        await channel.send(embed=embeds.pr_embed(repo, sample_pr, "opened", test=True))
        sample_issue = {"number": 0, "title": "Example issue", "html_url": info["html_url"] + "/issues",
                        "body": "This is what an issue notification looks like.", "user": info["owner"],
                        "created_at": now_iso(), "labels": [{"name": "bug"}]}
        await channel.send(embed=embeds.issue_embed(repo, sample_issue, "opened", test=True))
        report.append("✅ Pull request and issue samples sent")
        return report
