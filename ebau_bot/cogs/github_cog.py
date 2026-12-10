"""/github status | sync | settings | test (Manage Server permission by default)."""
from __future__ import annotations

import re
from typing import TYPE_CHECKING, Literal

import discord
from discord import app_commands
from discord.ext import commands

from ..github.client import GitHubError
from ..github.embeds import unix
from ..github.service import NOTIFY_TYPES

if TYPE_CHECKING:
    from ..bot import EbauBot

NotifyType = Literal["releases", "commits", "pulls", "issues", "milestones"]


def rel_time(iso: str | None) -> str:
    t = unix(iso)
    return f"<t:{t}:R>" if t else "never"


class GitHubCog(commands.Cog):
    def __init__(self, bot: "EbauBot"):
        self.bot = bot

    group = app_commands.Group(name="github", description="EBAU GitHub integration",
                               default_permissions=discord.Permissions(manage_guild=True), guild_only=True)

    @property
    def svc(self):
        return self.bot.github

    @group.command(name="status", description="Show the GitHub integration's state and the last synced event")
    async def status(self, interaction: discord.Interaction) -> None:
        db = self.bot.db
        svc = self.svc
        e = discord.Embed(title="GitHub integration status", color=0x2B2D31)
        e.add_field(name="Repository", value=f"[{svc.repo}](https://github.com/{svc.repo})", inline=False)
        ch = svc.updates_channel()
        ann = self.bot.get_channel(db.get("gh.announce_channel") or 0)
        e.add_field(name="Updates channel", value=ch.mention if ch else "⚠️ not set", inline=True)
        e.add_field(name="Release copies", value=ann.mention if ann else "off", inline=True)
        mode = f"polling every {svc.poll_seconds}s"
        if svc.webhook_active:
            mode += " + webhook (real time)"
        e.add_field(name="Mode", value=mode, inline=True)
        e.add_field(name="Last successful sync", value=rel_time(db.get("gh.last_sync")), inline=True)
        last = db.get("gh.last_event")
        e.add_field(name="Last posted event",
                    value=f"{last['kind']}: {last.get('what') or ''} {rel_time(last['at'])}" if last else "none yet", inline=True)
        rate = (f"{svc.client.rate_remaining}/{svc.client.rate_limit}" if svc.client.rate_limit else "not checked yet")
        e.add_field(name="GitHub API", value=f"{rate} requests left · "
                                             f"{'token' if svc.client.authenticated else 'public access'}", inline=True)
        on = [t for t in NOTIFY_TYPES if svc.notify(t)]
        off = [t for t in NOTIFY_TYPES if not svc.notify(t)]
        e.add_field(name="Notifications", value=f"On: {', '.join(on) or 'none'}\nOff: {', '.join(off) or 'none'}", inline=False)
        pend = ", ".join(f"{b} ({len(p.commits)})" for b, p in svc.pending.items())
        e.add_field(name="Commits waiting to be batched", value=pend or "none", inline=True)
        e.add_field(name="Events tracked", value=str(db.seen_count()), inline=True)
        errors = db.last_gh(ok=False, limit=3)
        if errors:
            e.add_field(name="Recent errors", value="\n".join(f"{rel_time(x['at'])} {x['kind']}: {x['detail'][:120]}"
                                                           for x in errors), inline=False)
        if svc.last_error:
            e.set_footer(text=f"Currently failing, retrying automatically: {svc.last_error[:150]}")
        await interaction.response.send_message(embed=e, ephemeral=True)

    @group.command(name="sync", description="Check GitHub now and post anything new")
    @app_commands.describe(repost_latest_release="Post the latest release again (in the updates channel)")
    async def sync(self, interaction: discord.Interaction, repost_latest_release: bool = False) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            stats = await self.svc.sync(force_flush=True)
            msg = f"Synced with **{self.svc.repo}**: {stats['posted']} new notification(s) posted."
            if repost_latest_release:
                releases = [r for r in await self.svc.client.releases(self.svc.repo) if not r.get("draft")]
                if releases:
                    ch = self.svc.updates_channel()
                    from ..github import embeds
                    await ch.send(embed=embeds.release_embed(releases[0], self.svc.repo), view=embeds.release_buttons(releases[0]))
                    await self.bot.update_download_panel(releases[0])
                    msg += f"\nReposted release **{releases[0].get('tag_name')}** in {ch.mention}."
            await interaction.followup.send(msg, ephemeral=True)
        except (GitHubError, RuntimeError) as ex:
            await interaction.followup.send(f"⚠️ Sync failed: {ex}", ephemeral=True)

    @group.command(name="settings", description="Show or change what the GitHub integration posts and where")
    @app_commands.describe(
        notification="Notification type to turn on or off (with 'enabled')",
        enabled="Turn that notification type on or off",
        repository="GitHub repository to watch, as owner/name or its URL",
        channel="Channel for GitHub updates",
        release_copy_channel="Also post releases here (with a role ping)",
        release_ping_role="Role pinged for new releases",
        ping_on_release="Ping the role when a release is posted",
        poll_seconds="How often to check GitHub (0 = automatic)",
        commit_batch_seconds="Wait this long after the last commit before posting a summary",
    )
    async def settings(self, interaction: discord.Interaction, notification: NotifyType | None = None,
                       enabled: bool | None = None, repository: str | None = None,
                       channel: discord.TextChannel | None = None, release_copy_channel: discord.TextChannel | None = None,
                       release_ping_role: discord.Role | None = None, ping_on_release: bool | None = None,
                       poll_seconds: app_commands.Range[int, 0, 3600] | None = None,
                       commit_batch_seconds: app_commands.Range[int, 10, 1800] | None = None) -> None:
        db = self.bot.db
        changes = []
        if notification and enabled is not None:
            self.svc.set_notify(notification, enabled)
            changes.append(f"{notification}: {'on' if enabled else 'off'}")
        elif notification or enabled is not None:
            await interaction.response.send_message("Give both `notification` and `enabled`.", ephemeral=True)
            return
        if repository:
            m = re.search(r"(?:github\.com/)?([\w.-]+/[\w.-]+?)(?:\.git)?/?$", repository.strip())
            if not m:
                await interaction.response.send_message("Use `owner/name` or the repository URL.", ephemeral=True)
                return
            await interaction.response.defer(ephemeral=True, thinking=True)
            try:
                info = await self.svc.client.repo(m.group(1))
            except GitHubError as ex:
                await interaction.followup.send(f"⚠️ Could not open that repository: {ex}", ephemeral=True)
                return
            if info["full_name"] != self.svc.repo:
                db.set("gh.repo", info["full_name"])
                db.set("gh.baseline", None)        # new baseline: don't flood with its history
                self.svc.pending.clear()
                changes.append(f"repository: {info['full_name']} (existing activity there is not re-announced)")
        if channel:
            db.set("gh.updates_channel", channel.id)
            changes.append(f"updates channel: {channel.mention}")
        if release_copy_channel:
            db.set("gh.announce_channel", release_copy_channel.id)
            changes.append(f"release copies: {release_copy_channel.mention}")
        if release_ping_role:
            db.set("gh.ping_role", release_ping_role.id)
            changes.append(f"release ping: {release_ping_role.mention}")
        if ping_on_release is not None:
            db.set("gh.ping_on_release", ping_on_release)
            changes.append(f"ping on release: {'on' if ping_on_release else 'off'}")
        if poll_seconds is not None:
            db.set("gh.poll_seconds", poll_seconds or None)
            changes.append(f"poll every: {poll_seconds or 'automatic'}")
        if commit_batch_seconds is not None:
            db.set("gh.commit_quiet", commit_batch_seconds)
            changes.append(f"commit batch wait: {commit_batch_seconds}s")
        if changes:
            self.svc.poke()
        e = discord.Embed(title="GitHub integration settings", color=0x2B2D31,
                          description=("**Changed:** " + "; ".join(changes)) if changes else None)
        e.add_field(name="Repository", value=self.svc.repo, inline=False)
        ch = self.svc.updates_channel()
        ann = self.bot.get_channel(db.get("gh.announce_channel") or 0)
        role = interaction.guild.get_role(db.get("gh.ping_role") or 0) if interaction.guild else None
        e.add_field(name="Updates channel", value=ch.mention if ch else "not set", inline=True)
        e.add_field(name="Release copies", value=ann.mention if ann else "off", inline=True)
        e.add_field(name="Release ping", value=(role.mention if role else "none") +
                                                ("" if db.get("gh.ping_on_release", True) else " (off)"), inline=True)
        e.add_field(name="Notifications", value="\n".join(f"{'✅' if self.svc.notify(t) else '❌'} {t}" for t in NOTIFY_TYPES),
                    inline=True)
        e.add_field(name="Timing", value=f"poll every {self.svc.poll_seconds}s\ncommit batch wait {self.svc.commit_quiet}s",
                    inline=True)
        if interaction.response.is_done():
            await interaction.followup.send(embed=e, ephemeral=True)
        else:
            await interaction.response.send_message(embed=e, ephemeral=True)

    @group.command(name="test", description="Check the GitHub connection and send sample notifications here")
    async def test(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)
        if not isinstance(interaction.channel, discord.TextChannel):
            await interaction.followup.send("Run this in a text channel.", ephemeral=True)
            return
        try:
            report = await self.svc.test(interaction.channel)
        except Exception as ex:
            report = [f"❌ {type(ex).__name__}: {ex}"]
        ch = self.svc.updates_channel()
        report.append(f"{'✅' if ch else '⚠️'} Updates channel: {ch.mention if ch else 'not set'}")
        await interaction.followup.send("\n".join(report), ephemeral=True)


async def setup(bot: "EbauBot") -> None:
    await bot.add_cog(GitHubCog(bot))
