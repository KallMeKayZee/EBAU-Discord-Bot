"""The EBAU Discord bot."""
from __future__ import annotations

import logging
import time
from typing import Any

import discord
from discord.ext import commands

from . import config, layout
from .db import Database
from .github import embeds
from .github.service import GitHubService
from .github.webhook import WebhookServer
from .views import AcceptView, BugView, ReportPanelView, RolesView, SuggestionView

log = logging.getLogger("ebau.bot")

COGS = ("ebau_bot.cogs.setup_cog", "ebau_bot.cogs.github_cog", "ebau_bot.cogs.feedback", "ebau_bot.cogs.community",
        "ebau_bot.cogs.security", "ebau_bot.cogs.moderation", "ebau_bot.cogs.tools")


class EbauBot(commands.Bot):
    def __init__(self) -> None:
        intents = discord.Intents.default()
        intents.members = True          # welcome messages and join/leave log
        intents.message_content = True  # deleted/edited message log
        super().__init__(command_prefix=commands.when_mentioned, intents=intents, help_command=None,
                         activity=discord.Activity(type=discord.ActivityType.watching, name="EBAU on GitHub · /help"))
        self.db = Database(config.DATA_DIR / "ebau.db")
        self.github = GitHubService(self, self.db)
        self.feedback: Any = None
        self.webhook: WebhookServer | None = None
        self._release_cache: tuple[float, dict | None] = (0.0, None)
        self._report_times: dict[str, float] = {}

    async def setup_hook(self) -> None:
        for cog in COGS:
            await self.load_extension(cog)
        for view in (AcceptView(self), RolesView(self), ReportPanelView(self), BugView(self), SuggestionView(self)):
            self.add_view(view)
        if config.WEBHOOK_SECRET:
            self.webhook = WebhookServer(self.github, config.WEBHOOK_SECRET)
            try:
                await self.webhook.start()
            except OSError as ex:
                log.error("Webhook server could not start: %s (polling still works)", ex)
        self.github.start()

    async def on_ready(self) -> None:
        log.info("Logged in as %s (%s) in %d server(s)", self.user, self.user.id if self.user else "?", len(self.guilds))
        for guild in self.guilds:
            if config.GUILD_ID and guild.id != config.GUILD_ID:
                continue
            self.tree.copy_global_to(guild=guild)
            try:
                synced = await self.tree.sync(guild=guild)
                log.info("Slash commands ready in %s: %s", guild.name, ", ".join(c.name for c in synced))
            except discord.HTTPException as ex:
                log.error("Could not sync slash commands in %s: %s", guild.name, ex)
        await self.ensure_profile()

    async def ensure_profile(self) -> None:
        """Give the bot its EBAU avatar once (the Developer Portal upload is optional)."""
        if not self.user or self.db.get("profile.avatar_set"):
            return
        path = config.ASSETS_DIR / "bot-avatar.png"
        if self.user.avatar is None and path.exists():
            try:
                await self.user.edit(avatar=path.read_bytes())
                log.info("Set the bot avatar from %s", path.name)
            except discord.HTTPException as ex:
                log.warning("Could not set the bot avatar: %s", ex)
                return
        self.db.set("profile.avatar_set", True)

    async def on_guild_join(self, guild: discord.Guild) -> None:
        log.info("Joined %s", guild.name)
        self.tree.copy_global_to(guild=guild)
        await self.tree.sync(guild=guild)

    async def close(self) -> None:
        await self.github.stop()
        if self.webhook:
            await self.webhook.stop()
        await super().close()

    # ---------------- helpers used across the bot ----------------
    async def modlog(self, text: str, color: int = 0x2B2D31, ping: str | None = None) -> None:
        ch = self.get_channel(self.db.get("chan:mod_log") or 0)
        if isinstance(ch, discord.TextChannel):
            try:
                await ch.send(content=ping, embed=discord.Embed(description=text[:4000], color=color,
                                                                timestamp=discord.utils.utcnow()),
                              allowed_mentions=discord.AllowedMentions(roles=True) if ping
                              else discord.AllowedMentions.none())
            except discord.HTTPException:
                pass

    async def report(self, text: str) -> None:
        """Problems the staff should know about, at most once an hour per kind of problem."""
        key = text[:60]
        if time.time() - self._report_times.get(key, 0) < 3600:
            return
        self._report_times[key] = time.time()
        log.warning(text)
        ch = self.get_channel(self.db.get("chan:bot_log") or 0)
        if isinstance(ch, discord.TextChannel):
            try:
                await ch.send(f"⚠️ {text}"[:2000], allowed_mentions=discord.AllowedMentions.none())
            except discord.HTTPException:
                pass

    async def latest_release(self) -> dict | None:
        at, rel = self._release_cache
        if time.time() - at < 600 and rel:
            return rel
        try:
            releases = [r for r in await self.github.client.releases(self.github.repo) if not r.get("draft")]
        except Exception as ex:
            log.warning("Could not read releases: %s", ex)
            return rel
        rel = releases[0] if releases else None
        self._release_cache = (time.time(), rel)
        return rel

    async def latest_tag(self) -> str | None:
        rel = await self.latest_release()
        return rel.get("tag_name") if rel else None

    async def update_download_panel(self, rel: dict) -> None:
        """Keeps the message in #download showing the newest release."""
        self._release_cache = (time.time(), rel)
        ch = self.get_channel(self.db.get("chan:download") or 0)
        if not isinstance(ch, discord.TextChannel):
            return
        e = embeds.release_embed(rel, self.github.repo)
        e.set_author(name="Newest version (updates by itself)")
        e.add_field(name="How to install", value=f"See <#{self.db.get('chan:install')}>", inline=False)
        view = embeds.release_buttons(rel)
        stored = self.db.panel("download")
        if stored and stored[0] == ch.id:
            try:
                msg = await ch.fetch_message(stored[1])
                await msg.edit(embed=e, view=view)
                return
            except discord.NotFound:
                pass
        msg = await ch.send(embed=e, view=view)
        self.db.set_panel("download", ch.id, msg.id)

    async def github_issue_closed(self, issue: dict) -> None:
        if self.feedback:
            try:
                await self.feedback.github_issue_closed(issue)
            except Exception:
                log.exception("Updating the bug report for GitHub issue #%s failed", issue.get("number"))


__all__ = ["EbauBot", "layout"]
