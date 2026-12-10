"""Offline tests: fake GitHub + fake Discord channel. Run: python -m pytest tests -q"""
import asyncio, copy, hashlib, hmac, json, os, sys, tempfile, time
from pathlib import Path

os.environ["EBAU_DATA_DIR"] = tempfile.mkdtemp()
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import discord
from ebau_bot.db import Database
from ebau_bot.github import embeds
from ebau_bot.github.service import GitHubService
from ebau_bot.github.webhook import valid_signature
from ebau_bot import layout
from ebau_bot.cogs.setup_cog import fill_embed

REPO = "KallMeKayZee/Even-BETTER-Among-Us"
BODY = Path(__file__).with_name("release_body.md").read_text(encoding="utf-8")


def embed_size(e: discord.Embed) -> int:
    n = len(e.title or "") + len(e.description or "") + len(e.footer.text or "") + len(e.author.name or "")
    for f in e.fields:
        assert len(f.value) <= 1024, (f.name, len(f.value))
        assert len(f.name) <= 256
        n += len(f.name) + len(f.value)
    assert len(e.description or "") <= 4096
    assert len(e.fields) <= 25
    return n


def commit(sha, msg, date="2026-12-10T19:00:00Z"):
    return {"sha": sha, "html_url": f"https://github.com/{REPO}/commit/{sha}",
            "commit": {"message": msg, "author": {"name": "Seanneverleft"}, "committer": {"date": date}},
            "author": {"login": "KallMeKayZee"}}


class FakeGH:
    authenticated = False
    rate_remaining = 50
    rate_limit = 60
    def __init__(self):
        self.releases_ = [{"id": 1, "tag_name": "v1.17.0", "name": "Even BETTER Among Us 1.17.0", "draft": False,
                           "prerelease": False, "published_at": "2026-12-10T08:26:30Z", "body": BODY,
                           "html_url": f"https://github.com/{REPO}/releases/tag/v1.17.0", "assets": []}]
        self.heads = {"main": "a" * 40}
        self.commits_ = {}
        self.issues = []
        self.calls = 0
    async def repo(self, r): return {"full_name": r, "html_url": "https://github.com/" + r, "visibility": "public",
                                     "default_branch": "main", "owner": {"login": "KallMeKayZee", "html_url": "x"}}
    async def releases(self, r): self.calls += 1; return copy.deepcopy(self.releases_)
    async def branches(self, r): self.calls += 1; return [{"name": n, "commit": {"sha": s}} for n, s in self.heads.items()]
    async def compare(self, r, base, head):
        self.calls += 1
        return {"commits": self.commits_.get((base, head), []), "html_url": f"https://github.com/{r}/compare/{base[:7]}...{head[:7]}"}
    async def commits(self, r, sha, per_page=10): return []
    async def issues_since(self, r, since): self.calls += 1; return copy.deepcopy(self.issues)
    async def pull(self, r, n): return {"number": n, "title": "PR", "html_url": "u", "user": {}, "head": {"ref": "f"}, "base": {"ref": "main"},
                                        "created_at": "2026-12-10T20:00:00Z"}
    async def milestones(self, r): return []
    async def close(self): pass


class FakeMsg:
    def __init__(self, embeds, author): self.embeds = embeds; self.author = author


class FakeChannel(discord.TextChannel):
    def __init__(self): self.sent = []; self.id = 42; self.name = "github-updates"
    async def send(self, content=None, embed=None, view=None, **kw):
        self.sent.append((content, embed)); return None
    def history(self, limit=30):
        me = Bot.user
        async def gen():
            for c, e in reversed(self.sent[-limit:]):
                yield FakeMsg([e] if e else [], me)
        return gen()


class User: id = 999


class Bot:
    user = User()
    def __init__(self, ch): self.ch = ch; self.reported = []; self.download = []
    def get_channel(self, i): return self.ch if i == 42 else None
    async def update_download_panel(self, rel): self.download.append(rel["tag_name"])
    async def github_issue_closed(self, issue): pass
    async def report(self, t): self.reported.append(t)
    async def wait_until_ready(self): pass
    def is_closed(self): return False


def make(db=None, gh=None):
    ch = FakeChannel()
    db = db or Database(Path(tempfile.mkdtemp()) / "t.db")
    db.set("gh.updates_channel", 42)
    svc = GitHubService(Bot(ch), db)
    svc.client = gh or FakeGH()
    return svc, ch, db


def run(c): return asyncio.run(c)


def test_baseline_posts_nothing():
    svc, ch, db = make()
    stats = run(svc.sync())
    assert stats["posted"] == 0 and ch.sent == []
    assert db.get("gh.baseline") == REPO


def test_new_release_posted_once_with_distinct_embed():
    svc, ch, db = make()
    run(svc.sync())
    svc.client.releases_.insert(0, {**svc.client.releases_[0], "id": 2, "tag_name": "v1.17.1", "name": "Even BETTER Among Us 1.17.1",
                                    "published_at": "2026-12-10T19:37:07Z",
                                    "html_url": f"https://github.com/{REPO}/releases/tag/v1.17.1",
                                    "assets": [{"name": "Even-BETTER-Among-Us-v1.17.1.zip", "size": 34918796,
                                                "browser_download_url": "https://example/zip"}]})
    run(svc.sync()); run(svc.sync())
    rel_posts = [e for _, e in ch.sent if e and e.color and e.color.value == embeds.RELEASE_COLOR]
    assert len(rel_posts) == 1
    e = rel_posts[0]
    assert "v1.17.1" in [f.value.strip("`") for f in e.fields if f.name == "Version"][0]
    names = [f.name for f in e.fields]
    assert "🐞 Bug fixes" in names and "📥 Downloads" in names and "🔗 Full changelog" in names
    assert embed_size(e) <= 6000
    assert svc.bot.download == ["v1.17.1"]


def test_draft_release_never_announced():
    svc, ch, db = make()
    run(svc.sync())
    svc.client.releases_.insert(0, {**svc.client.releases_[0], "id": 3, "draft": True, "published_at": None})
    run(svc.sync())
    assert ch.sent == []


def test_lost_database_does_not_repost_release():
    svc, ch, db = make()
    run(svc.sync())
    rel = {**svc.client.releases_[0], "id": 5, "tag_name": "v9", "html_url": "https://x/v9", "published_at": "2026-12-10T20:00:00Z"}
    run(svc.handle_release(rel))
    db.unmark(f"release:{REPO}:5")          # simulate a lost database entry
    run(svc.handle_release(rel))
    assert len([1 for _, e in ch.sent if e and e.url == "https://x/v9"]) == 1


def test_commits_batched_and_not_repeated():
    svc, ch, db = make()
    db.set("gh.commit_quiet", 1)
    run(svc.sync())
    old = svc.client.heads["main"]
    svc.client.heads["main"] = "b" * 40
    svc.client.commits_[(old, "b" * 40)] = [commit("c1" * 20, "First change"), commit("c2" * 20, "Second change\n\nCo-Authored-By: x")]
    run(svc.sync())
    time.sleep(1.2)
    run(svc.sync())   # quiet window passed -> one summary
    posts = [e for _, e in ch.sent if e]
    assert len(posts) == 1 and posts[0].title.startswith("🔨 2 new commits")
    run(svc.sync())
    assert len([e for _, e in ch.sent if e]) == 1


def test_recovers_after_downtime():
    svc, ch, db = make()
    db.set("gh.commit_quiet", 1)
    run(svc.sync())
    old = svc.client.heads["main"]
    # bot is "offline" while 3 commits land
    svc2, ch2, _ = make(db=db, gh=svc.client)
    svc.client.heads["main"] = "d" * 40
    svc.client.commits_[(old, "d" * 40)] = [commit(f"{i}" * 40, f"change {i}", "2026-12-09T10:00:00Z") for i in range(3)]
    run(svc2.sync())   # old commits: posted without waiting
    posts = [e for _, e in ch2.sent if e]
    assert len(posts) == 1 and "3 new commits" in posts[0].title


def test_issue_and_pr_once():
    svc, ch, db = make()
    run(svc.sync())
    base = db.get("gh.baseline_at")
    svc.client.issues = [{"number": 7, "title": "Crash", "html_url": "u", "user": {"login": "a"}, "state": "open",
                          "created_at": base, "updated_at": base, "labels": []},
                         {"number": 8, "title": "PR", "html_url": "u", "user": {"login": "a"}, "state": "closed",
                          "created_at": base, "updated_at": base, "closed_at": base, "labels": [],
                          "pull_request": {"merged_at": base}}]
    run(svc.sync()); run(svc.sync())
    titles = [e.title for _, e in ch.sent if e]
    assert sum("Issue #7 opened" in t for t in titles) == 1
    assert sum("PR #8 opened" in t for t in titles) == 1
    assert sum("PR #8 merged" in t for t in titles) == 1


def test_disabled_type_not_posted_but_marked():
    svc, ch, db = make()
    run(svc.sync())
    svc.set_notify("releases", False)
    svc.client.releases_.insert(0, {**svc.client.releases_[0], "id": 9, "published_at": "2026-12-10T21:00:00Z", "html_url": "z"})
    run(svc.sync())
    assert ch.sent == []
    svc.set_notify("releases", True)
    run(svc.sync())
    assert ch.sent == []       # turning it back on doesn't dump old events


def test_webhook_signature():
    body = json.dumps({"a": 1}).encode()
    sig = "sha256=" + hmac.new(b"s3cret", body, hashlib.sha256).hexdigest()
    assert valid_signature("s3cret", body, sig)
    assert not valid_signature("s3cret", body + b" ", sig)
    assert not valid_signature("s3cret", body, None)
    assert not valid_signature("other", body, sig)


def test_layout_embeds_fit():
    ids = {k.key: 123 for c in layout.CATEGORIES for k in c.channels}
    ids[layout.HONEYPOT.key] = 123
    for e in [layout.welcome_embed(), layout.rules_embed(), layout.faq_embed(), layout.roles_embed(), layout.report_embed(),
              layout.github_intro_embed(), *layout.install_embeds(), *layout.farm_embeds()]:
        e = fill_embed(e, ids)
        assert embed_size(e) <= 6000
        assert "{" not in (e.description or "") and all("{" not in f.value for f in e.fields), e.title
    names = [ch.name for c in layout.CATEGORIES for ch in c.channels]
    assert len(names) == len(set(names))
    assert all(len(n) <= 100 for n in names)


def test_join_flow_and_docs():
    from ebau_bot import docs
    keys = {k.key for c in layout.CATEGORIES for k in c.channels} | {layout.HONEYPOT.key}
    roles = {r.key for r in layout.ROLES}
    for q in layout.ONBOARDING:
        assert 1 <= len(q.options) <= 50 and len(q.title) <= 100
        for o in q.options:
            assert o.roles or o.channels, o.title
            assert set(o.roles) <= roles and set(o.channels) <= keys, o.title
    assert set(layout.DEFAULT_CHANNELS) <= keys and len(layout.DEFAULT_CHANNELS) >= 7
    chat = [k for c in layout.CATEGORIES for k in c.channels if k.key in layout.DEFAULT_CHANNELS
            and k.preset in ("public_chat", "member_chat", "public_member_chat", "forum_member_posts")]
    assert len(chat) + 1 >= 5  # + the bot trap
    assert len(layout.screening_rules()) <= 16 and all(len(r) <= 300 for r in layout.screening_rules())
    rows = {}
    for section, *_ in layout.SELF_ROLES:
        rows[section] = rows.get(section, 0) + 1
    assert len(rows) <= 5 and max(rows.values()) <= 5
    assert docs.xp_to_next(1) == 100 and docs.xp_between(1, 3) == docs.xp_to_next(1) + docs.xp_to_next(2)
    assert docs.code_parts("abcdef") == {"lobby": "AB", "server": "CD", "group": "EF"}
    for msg in docs.docs_messages() + docs.workaround_messages():
        assert 1 <= len(msg) <= 10
        assert sum(embed_size(e) for e in msg) <= 6000
        for e in msg:
            assert len(e.description or "") <= 4096 and all(len(f.value) <= 1024 for f in e.fields)
