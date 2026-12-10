"""Bug reports and suggestions: forms -> forum posts, staff status, votes, and GitHub issues."""
from __future__ import annotations

from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands

from .. import layout
from ..github.client import GitHubError
from ..views import FINAL_STATUSES, BugModal, BugView, SuggestionModal, SuggestionView

if TYPE_CHECKING:
    from ..bot import EbauBot

STATUS_COLORS = {"New": 0xED4245, "Confirmed": 0xE67E22, "In progress": 0xF1C40F, "Fixed": 0x57F287,
                 "Duplicate": 0x95A5A6, "Can't reproduce": 0x95A5A6, "Won't fix": 0x4F545C,
                 "Pending": 0x5865F2, "Under review": 0xF1C40F, "Planned": 0x3498DB, "Implemented": 0x57F287,
                 "Declined": 0x4F545C}


def _field(text: str | None, limit: int = 1024) -> str:
    text = (text or "").strip()
    return (text if len(text) <= limit else text[: limit - 1] + "…") or "—"


class Feedback(commands.Cog):
    def __init__(self, bot: "EbauBot"):
        self.bot = bot

    # ---------------- creating ----------------
    def _forum(self, key: str) -> discord.ForumChannel | None:
        ch = self.bot.get_channel(self.bot.db.get(f"chan:{key}") or 0)
        return ch if isinstance(ch, discord.ForumChannel) else None

    @staticmethod
    def _tag(forum: discord.ForumChannel, name: str) -> discord.ForumTag | None:
        return discord.utils.get(forum.available_tags, name=name)

    async def create_bug(self, interaction: discord.Interaction, *, title: str, version: str, what: str, steps: str,
                         platform: str) -> None:
        forum = self._forum("bugs")
        if forum is None:
            await interaction.response.send_message("The bug forum isn't set up yet.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        number = self.bot.db.next_number("bug")
        user = interaction.user
        e = discord.Embed(title=f"🐛 Bug #{number}: {title}"[:256], color=STATUS_COLORS["New"])
        e.set_author(name=user.display_name, icon_url=user.display_avatar.url)
        e.add_field(name="EBAU version", value=_field(version, 100), inline=True)
        e.add_field(name="Store / other mods", value=_field(platform, 200), inline=True)
        e.add_field(name="What happened", value=_field(what), inline=False)
        if steps.strip():
            e.add_field(name="Steps", value=_field(steps), inline=False)
        e.set_footer(text="Status: New")
        tag = self._tag(forum, "New")
        created = await forum.create_thread(name=f"#{number} {title}"[:100], embed=e, view=BugView(self.bot),
                                            applied_tags=[tag] if tag else [],
                                            allowed_mentions=discord.AllowedMentions.none())
        thread = created.thread
        self.bot.db.add_report(thread.id, "bug", number, user.id, title, "New")
        await thread.send(f"Thanks {user.mention}! Please add anything that helps here: screenshots, a clip, and your "
                          "`BepInEx/LogOutput.log` (for the Auto Farm also `Better_Data/AutoFarm/farm-log.txt`). "
                          "The developers will mark the status above.")
        await interaction.followup.send(f"Your bug report is up: {thread.mention}", ephemeral=True)
        await self.bot.modlog(f"🐛 New bug report {thread.mention} by {user.mention}", color=0xED4245)

    async def create_idea(self, interaction: discord.Interaction, *, title: str, idea: str, why: str) -> None:
        forum = self._forum("ideas")
        if forum is None:
            await interaction.response.send_message("The suggestions forum isn't set up yet.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        number = self.bot.db.next_number("idea")
        user = interaction.user
        e = discord.Embed(title=f"💡 Suggestion #{number}: {title}"[:256], description=_field(idea, 4000),
                          color=STATUS_COLORS["Pending"])
        e.set_author(name=user.display_name, icon_url=user.display_avatar.url)
        if why.strip():
            e.add_field(name="Why it would help", value=_field(why), inline=False)
        e.set_footer(text="Status: Pending · vote with the buttons")
        tags = [self._tag(forum, "Pending")]
        first100 = self.bot.db.get("role:first100")
        priority = isinstance(user, discord.Member) and any(r.id == first100 for r in user.roles)
        if priority:
            e.title = ("⭐ " + (e.title or ""))[:256]
            e.color = discord.Color(0xF39C12)
            e.insert_field_at(0, name="⭐ Priority suggestion", inline=False,
                              value="From a 🏅 First 100 member: the developers look at these first.")
            tags.append(self._tag(forum, layout.PRIORITY_TAG[1]))
        tags = [t for t in tags if t]
        created = await forum.create_thread(name=("⭐ " if priority else "") + f"#{number} {title}"[:96], embed=e,
                                            view=SuggestionView(self.bot), applied_tags=tags,
                                            allowed_mentions=discord.AllowedMentions.none())
        self.bot.db.add_report(created.thread.id, "idea", number, user.id, title, "Pending")
        await interaction.followup.send(f"Your suggestion is up: {created.thread.mention}", ephemeral=True)

    # ---------------- status ----------------
    async def set_status(self, interaction: discord.Interaction, status: str) -> None:
        thread = interaction.channel
        if not isinstance(thread, discord.Thread):
            await interaction.response.send_message("Use this inside a report.", ephemeral=True)
            return
        await interaction.response.defer()
        await self.apply_status(thread, status, by=interaction.user)

    async def apply_status(self, thread: discord.Thread, status: str, *, by: discord.abc.User | None = None,
                           note: str = "") -> None:
        rep = self.bot.db.report(thread.id)
        kind = rep["kind"] if rep else ("bug" if status in [t[1] for t in layout.BUG_TAGS] else "idea")
        forum = thread.parent if isinstance(thread.parent, discord.ForumChannel) else None
        statuses = [t[1] for t in (layout.BUG_TAGS if kind == "bug" else layout.IDEA_TAGS)]
        if thread.archived:
            await thread.edit(archived=False)
        if forum:
            keep = [t for t in thread.applied_tags if t.name not in statuses]
            tag = self._tag(forum, status)
            await thread.edit(applied_tags=(keep + ([tag] if tag else []))[:5])
        try:
            starter = thread.starter_message or await thread.fetch_message(thread.id)
            if starter and starter.embeds:
                e = starter.embeds[0]
                e.color = STATUS_COLORS.get(status, e.color)
                e.set_footer(text=f"Status: {status}" + (" · vote with the buttons" if kind == "idea" else ""))
                await starter.edit(embed=e)
        except discord.HTTPException:
            pass
        if rep:
            self.bot.db.set_report(thread.id, status=status)
        who = f" by {by.mention}" if by else ""
        ping = f"<@{rep['author_id']}> " if rep else ""
        await thread.send(f"{ping}Status: **{status}**{who}." + (f" {note}" if note else ""),
                          allowed_mentions=discord.AllowedMentions(users=True))
        await self.bot.modlog(f"{'🐛' if kind == 'bug' else '💡'} {thread.mention} → **{status}**{who}")
        if status in FINAL_STATUSES:
            await thread.edit(archived=True)

    # ---------------- votes ----------------
    async def vote(self, interaction: discord.Interaction, value: int) -> None:
        thread = interaction.channel
        if not isinstance(thread, discord.Thread) or interaction.message is None:
            await interaction.response.send_message("Something went wrong.", ephemeral=True)
            return
        db = self.bot.db
        current = db.user_vote(thread.id, interaction.user.id)
        db.vote(thread.id, interaction.user.id, 0 if current == value else value)
        up, down = db.tally(thread.id)
        await interaction.response.edit_message(view=SuggestionView(self.bot, up, down))

    # ---------------- GitHub ----------------
    async def open_github_issue(self, interaction: discord.Interaction) -> None:
        thread = interaction.channel
        rep = self.bot.db.report(thread.id) if isinstance(thread, discord.Thread) else None
        if not rep:
            await interaction.response.send_message("This isn't a bug report the bot knows.", ephemeral=True)
            return
        if rep.get("github_issue"):
            await interaction.response.send_message(
                f"Already on GitHub: https://github.com/{self.bot.github.repo}/issues/{rep['github_issue']}", ephemeral=True)
            return
        if not self.bot.github.client.authenticated:
            await interaction.response.send_message(
                "No GitHub token is configured, so the bot can't open issues. Set `GITHUB_TOKEN` (a fine-grained "
                "token for this repository with **Issues: Read and write**) on the host.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        starter = thread.starter_message or await thread.fetch_message(thread.id)
        e = starter.embeds[0] if starter and starter.embeds else None
        parts = [f"Reported on the EBAU Discord as bug #{rep['number']}.", ""]
        if e:
            for f in e.fields:
                parts += [f"### {f.name}", f.value, ""]
        try:
            issue = await self.bot.github.client.create_issue(self.bot.github.repo, rep["title"], "\n".join(parts),
                                                              labels=["bug"])
        except GitHubError as ex:
            if ex.status == 422:   # the "bug" label doesn't exist
                issue = await self.bot.github.client.create_issue(self.bot.github.repo, rep["title"], "\n".join(parts))
            else:
                await interaction.followup.send(f"GitHub said: {ex}", ephemeral=True)
                return
        self.bot.db.set_report(thread.id, github_issue=issue["number"])
        await thread.send(f"🐙 Tracked on GitHub: {issue['html_url']}. This post updates when the issue is closed.")
        if rep["status"] == "New":
            await self.apply_status(thread, "Confirmed", by=interaction.user)
        await interaction.followup.send(f"Opened {issue['html_url']}", ephemeral=True)

    async def github_issue_closed(self, issue: dict) -> None:
        rep = self.bot.db.report_by_issue(issue["number"])
        if not rep or rep["status"] in FINAL_STATUSES:
            return
        thread = self.bot.get_channel(rep["thread_id"])
        if thread is None:
            try:
                thread = await self.bot.fetch_channel(rep["thread_id"])
            except discord.HTTPException:
                return
        if isinstance(thread, discord.Thread):
            status = "Won't fix" if issue.get("state_reason") == "not_planned" else "Fixed"
            await self.apply_status(thread, status, note=f"(GitHub issue #{issue['number']} was closed)")

    # ---------------- commands ----------------
    @app_commands.command(name="bug", description="Report a bug in Even BETTER Among Us")
    @app_commands.guild_only()
    async def bug_cmd(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(BugModal(self.bot, await self.bot.latest_tag()))

    @app_commands.command(name="suggest", description="Suggest a feature for Even BETTER Among Us")
    @app_commands.guild_only()
    async def suggest_cmd(self, interaction: discord.Interaction) -> None:
        await interaction.response.send_modal(SuggestionModal(self.bot))


async def setup(bot: "EbauBot") -> None:
    cog = Feedback(bot)
    bot.feedback = cog
    await bot.add_cog(cog)
