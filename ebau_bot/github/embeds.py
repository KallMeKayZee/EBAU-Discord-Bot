"""Discord embeds for GitHub activity. Releases get their own large gold style; everything else is compact."""
from __future__ import annotations

import re
from datetime import datetime

import discord

RELEASE_COLOR = 0xF1C40F    # gold: only real GitHub releases use it
COMMIT_COLOR = 0x2ECC71
PR_OPEN_COLOR = 0x3498DB
PR_MERGED_COLOR = 0x9B59B6
PR_CLOSED_COLOR = 0xE74C3C
ISSUE_OPEN_COLOR = 0x57F287
ISSUE_CLOSED_COLOR = 0x95A5A6
MILESTONE_COLOR = 0xE67E22


def ts(iso: str | None) -> datetime | None:
    if not iso:
        return None
    return datetime.fromisoformat(iso.replace("Z", "+00:00"))


def unix(iso: str | None) -> int | None:
    t = ts(iso)
    return int(t.timestamp()) if t else None


def cut(text: str | None, limit: int) -> str:
    text = (text or "").strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def first_line(text: str | None) -> str:
    return (text or "").strip().splitlines()[0] if (text or "").strip() else ""


def strip_md_links_and_html(text: str) -> str:
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    return text


def parse_sections(body: str) -> tuple[str, dict[str, str]]:
    """Splits a markdown changelog into the text before the first heading and {heading: text}."""
    body = strip_md_links_and_html(body or "").replace("\r\n", "\n")
    intro_lines: list[str] = []
    sections: dict[str, list[str]] = {}
    current: str | None = None
    for line in body.split("\n"):
        m = re.match(r"^\s{0,3}#{1,4}\s+(.+?)\s*#*\s*$", line)
        if m:
            current = m.group(1).strip()
            sections.setdefault(current, [])
            continue
        (sections[current] if current else intro_lines).append(line)
    return "\n".join(intro_lines).strip(), {k: "\n".join(v).strip() for k, v in sections.items()}


def summarize_bullets(text: str, limit: int) -> str:
    """Top-level bullets only, each shortened to its bold lead-in or first sentence."""
    out: list[str] = []
    for line in text.split("\n"):
        m = re.match(r"^[-*]\s+(.*)$", line)  # top level only (no indentation)
        if not m:
            continue
        item = m.group(1).strip()
        bold = re.match(r"^\*\*(.+?)\*\*[:.]?\s*(.*)$", item)
        if bold and len(bold.group(1)) >= 40:
            item = bold.group(1).strip()
        elif bold:
            rest = re.split(r"(?<=[.!?])\s", bold.group(2), maxsplit=1)[0]
            sep = "" if rest[:1] in ",;:." else " "
            item = f"**{bold.group(1).strip()}**{sep}{cut(rest, 110)}".strip()
        else:
            item = re.split(r"(?<=[.!?])\s", item, maxsplit=1)[0]
        out.append("• " + cut(item, 180))
    if not out and text.strip():
        out.append(cut(text, limit))
    result = ""
    for i, line in enumerate(out):
        if len(result) + len(line) + 30 > limit:
            result += f"\n… and {len(out) - i} more"
            break
        result += ("\n" if result else "") + line
    return result


def _section(sections: dict[str, str], *names: str) -> str:
    parts = []
    for key, text in sections.items():
        low = key.lower()
        if any(n in low for n in names) and text:
            parts.append(text)
    return "\n".join(parts)


def release_embed(rel: dict, repo: str, *, test: bool = False) -> discord.Embed:
    tag = rel.get("tag_name") or ""
    name = rel.get("name") or tag
    intro, sections = parse_sections(rel.get("body") or "")
    prerelease = rel.get("prerelease")

    e = discord.Embed(
        title=cut(f"🚀 {name}", 256),
        url=rel.get("html_url"),
        color=RELEASE_COLOR,
        timestamp=ts(rel.get("published_at") or rel.get("created_at")),
    )
    e.set_author(name=("🧪 TEST · " if test else "") + "New Even BETTER Among Us release")
    desc = cut(intro, 700) if intro else ""
    if not desc:
        desc = f"Version **{tag}** is out." + (" This is a **pre-release**." if prerelease else "")
    e.description = desc
    published = unix(rel.get("published_at") or rel.get("created_at"))
    e.add_field(name="Version", value=f"`{tag}`" + (" (pre-release)" if prerelease else ""), inline=True)
    e.add_field(name="Released", value=f"<t:{published}:D>\n<t:{published}:R>" if published else "—", inline=True)
    e.add_field(name="Release name", value=cut(name, 1024), inline=True)

    fixes = _section(sections, "fix", "bug")
    improvements = _section(sections, "added", "changed", "improv", "new", "feature")
    if fixes:
        e.add_field(name="🐞 Bug fixes", value=summarize_bullets(fixes, 1000), inline=False)
    if improvements:
        e.add_field(name="✨ Improvements & new", value=summarize_bullets(improvements, 1000), inline=False)
    if not fixes and not improvements and sections:
        first = next(iter(sections.items()))
        e.add_field(name=cut(first[0], 256), value=summarize_bullets(first[1], 1000) or "—", inline=False)

    assets = rel.get("assets") or []
    if assets:
        lines = []
        for a in assets[:8]:
            size = a.get("size", 0) / (1024 * 1024)
            lines.append(f"[{a['name']}]({a['browser_download_url']}) · {size:.1f} MB")
        e.add_field(name="📥 Downloads", value=cut("\n".join(lines), 1024), inline=False)
    e.add_field(name="🔗 Full changelog", value=f"[Read it on GitHub]({rel.get('html_url')})", inline=False)
    e.set_footer(text=("🧪 Test message · " if test else "") + repo)
    return e


def release_buttons(rel: dict) -> discord.ui.View:
    view = discord.ui.View(timeout=None)
    zips = [a for a in rel.get("assets") or [] if a["name"].lower().endswith(".zip")]
    if zips:
        view.add_item(discord.ui.Button(label=f"Download {zips[0]['name']}", url=zips[0]["browser_download_url"], emoji="📥"))
    view.add_item(discord.ui.Button(label="Release on GitHub", url=rel.get("html_url") or "https://github.com", emoji="🔗"))
    return view


def commits_embed(repo: str, branch: str, commits: list[dict], compare_url: str | None, *, test: bool = False) -> discord.Embed:
    newest = commits[-1]
    if len(commits) == 1:
        c = newest
        msg = c["commit"]["message"]
        e = discord.Embed(title=cut(f"🔨 {first_line(msg)}", 256), url=c["html_url"], color=COMMIT_COLOR,
                          timestamp=ts(c["commit"]["committer"]["date"]))
        rest = "\n".join(msg.strip().splitlines()[1:]).strip()
        rest = re.sub(r"(?im)^(co-authored-by|claude-session):.*$", "", rest).strip()
        if rest:
            e.description = cut(rest, 350)
        e.add_field(name="Author", value=_author(c), inline=True)
        e.add_field(name="Branch", value=f"`{branch}`", inline=True)
        e.add_field(name="Commit", value=f"[`{c['sha'][:7]}`]({c['html_url']})", inline=True)
    else:
        lines = []
        for c in reversed(commits[-10:]):
            when = unix(c["commit"]["committer"]["date"])
            lines.append(f"[`{c['sha'][:7]}`]({c['html_url']}) {cut(first_line(c['commit']['message']), 70)} · "
                         f"{_author(c, plain=True)} <t:{when}:R>")
        if len(commits) > 10:
            lines.append(f"… and {len(commits) - 10} earlier commits")
        e = discord.Embed(title=f"🔨 {len(commits)} new commits on {branch}", url=compare_url or newest["html_url"],
                          description="\n".join(lines), color=COMMIT_COLOR,
                          timestamp=ts(newest["commit"]["committer"]["date"]))
    e.set_author(name=("🧪 TEST · " if test else "") + f"{repo} · {branch}")
    e.set_footer(text=("🧪 Test message · " if test else "") + "Development update")
    return e


def _author(c: dict, plain: bool = False) -> str:
    login = (c.get("author") or {}).get("login")
    name = c["commit"]["author"]["name"]
    if login and not plain:
        return f"[{name}](https://github.com/{login})"
    return name


def pr_embed(repo: str, pr: dict, action: str, *, test: bool = False) -> discord.Embed:
    merged = bool(pr.get("merged_at")) or action == "merged"
    if action == "opened":
        color, status, icon = PR_OPEN_COLOR, "Open", "🔀"
    elif merged:
        color, status, icon = PR_MERGED_COLOR, "Merged", "🟣"
    else:
        color, status, icon = PR_CLOSED_COLOR, "Closed without merging", "⛔"
    verb = {"opened": "opened", "merged": "merged"}.get("merged" if merged and action != "opened" else action, action)
    e = discord.Embed(title=cut(f"{icon} PR #{pr['number']} {verb}: {pr['title']}", 256), url=pr["html_url"], color=color,
                      timestamp=ts(pr.get("merged_at") or pr.get("closed_at") or pr.get("created_at")))
    if pr.get("body"):
        e.description = cut(strip_md_links_and_html(pr["body"]), 400)
    user = pr.get("user") or {}
    e.add_field(name="Author", value=f"[{user.get('login', '?')}]({user.get('html_url', '')})", inline=True)
    e.add_field(name="Status", value=status, inline=True)
    head, base = (pr.get("head") or {}).get("ref"), (pr.get("base") or {}).get("ref")
    if head and base:
        e.add_field(name="Branches", value=f"`{head}` → `{base}`", inline=True)
    if pr.get("changed_files") is not None:
        e.add_field(name="Changes", value=f"+{pr.get('additions', 0)} −{pr.get('deletions', 0)} in {pr['changed_files']} files",
                    inline=True)
    e.set_author(name=("🧪 TEST · " if test else "") + repo)
    e.set_footer(text=("🧪 Test message · " if test else "") + "Pull request")
    return e


def issue_embed(repo: str, issue: dict, action: str, *, test: bool = False) -> discord.Embed:
    opened = action == "opened"
    reason = issue.get("state_reason")
    status = "Open" if opened else ("Closed as not planned" if reason == "not_planned" else "Closed (resolved)")
    e = discord.Embed(title=cut(f"{'🐞' if opened else '✅'} Issue #{issue['number']} {'opened' if opened else 'closed'}: "
                                f"{issue['title']}", 256),
                      url=issue["html_url"], color=ISSUE_OPEN_COLOR if opened else ISSUE_CLOSED_COLOR,
                      timestamp=ts(issue.get("created_at") if opened else issue.get("closed_at")))
    if opened and issue.get("body"):
        e.description = cut(strip_md_links_and_html(issue["body"]), 400)
    user = issue.get("user") or {}
    e.add_field(name="Author", value=f"[{user.get('login', '?')}]({user.get('html_url', '')})", inline=True)
    e.add_field(name="Status", value=status, inline=True)
    labels = ", ".join(l["name"] for l in issue.get("labels") or [])
    if labels:
        e.add_field(name="Labels", value=cut(labels, 1024), inline=True)
    e.set_author(name=("🧪 TEST · " if test else "") + repo)
    e.set_footer(text=("🧪 Test message · " if test else "") + "Issue")
    return e


def milestone_embed(repo: str, ms: dict, action: str, *, test: bool = False) -> discord.Embed:
    done = ms.get("closed_issues", 0)
    total = done + ms.get("open_issues", 0)
    e = discord.Embed(title=cut(f"🏁 Milestone {action}: {ms['title']}", 256), url=ms["html_url"], color=MILESTONE_COLOR,
                      timestamp=ts(ms.get("closed_at") if action == "closed" else ms.get("created_at")))
    if ms.get("description"):
        e.description = cut(ms["description"], 400)
    e.add_field(name="Progress", value=f"{done}/{total} issues closed", inline=True)
    if ms.get("due_on"):
        e.add_field(name="Due", value=f"<t:{unix(ms['due_on'])}:D>", inline=True)
    e.set_author(name=("🧪 TEST · " if test else "") + repo)
    e.set_footer(text=("🧪 Test message · " if test else "") + "Milestone")
    return e
