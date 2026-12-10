"""Welcome messages, the mod log, and the /ebau and /help commands."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands

from .. import layout
from ..github import embeds

if TYPE_CHECKING:
    from ..bot import EbauBot


class Community(commands.Cog):
    def __init__(self, bot: "EbauBot"):
        self.bot = bot

    def _ch(self, key: str) -> discord.TextChannel | None:
        ch = self.bot.get_channel(self.bot.db.get(f"chan:{key}") or 0)
        return ch if isinstance(ch, discord.TextChannel) else None

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member) -> None:
        if member.bot:
            return
        hello = self._ch("hello")
        if hello:
            db = self.bot.db
            e = discord.Embed(color=layout.BRAND, description=(
                f"Welcome {member.mention}! 👋 Start in <#{db.get('chan:read_first')}>, grab EBAU in "
                f"<#{db.get('chan:download')}>, and ask anything in <#{db.get('chan:support')}>."))
            e.set_thumbnail(url=member.display_avatar.url)
            await hello.send(embed=e, allowed_mentions=discord.AllowedMentions(users=True))
        age = (datetime.now(timezone.utc) - member.created_at).days
        await self.bot.modlog(f"📥 {member.mention} joined (account {age} days old)" + (" ⚠️ new account" if age < 7 else ""),
                              color=0x57F287)

    @commands.Cog.listener()
    async def on_member_remove(self, member: discord.Member) -> None:
        await self.bot.modlog(f"📤 {member} left", color=0x95A5A6)

    @commands.Cog.listener()
    async def on_member_ban(self, guild: discord.Guild, user: discord.User) -> None:
        await self.bot.modlog(f"🔨 {user} was banned", color=0xED4245)

    @commands.Cog.listener()
    async def on_message_delete(self, message: discord.Message) -> None:
        if message.author.bot or not message.guild or self._is_staff_channel(message.channel):
            return
        text = message.content or "(no text)"
        files = f"\n📎 {len(message.attachments)} attachment(s)" if message.attachments else ""
        await self.bot.modlog(f"🗑️ Message by {message.author.mention} deleted in {message.channel.mention}:\n"
                              f">>> {text[:1500]}{files}", color=0xE67E22)

    @commands.Cog.listener()
    async def on_message_edit(self, before: discord.Message, after: discord.Message) -> None:
        if before.author.bot or not before.guild or before.content == after.content or self._is_staff_channel(before.channel):
            return
        await self.bot.modlog(f"✏️ {before.author.mention} edited a message in {before.channel.mention} "
                              f"([jump]({after.jump_url})):\n**Before:** {before.content[:700]}\n**After:** {after.content[:700]}",
                              color=0x3498DB)

    def _is_staff_channel(self, channel) -> bool:
        staff = {self.bot.db.get("chan:mod_log"), self.bot.db.get("chan:bot_log"), self.bot.db.get("chan:staff_chat")}
        return getattr(channel, "id", None) in staff

    @app_commands.command(name="ebau", description="The newest Even BETTER Among Us version and where to get it")
    async def ebau(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(thinking=True)
        rel = await self.bot.latest_release()
        if rel:
            await interaction.followup.send(embed=embeds.release_embed(rel, self.bot.github.repo),
                                            view=embeds.release_buttons(rel))
        else:
            await interaction.followup.send(f"Releases: {layout.RELEASES_URL}")

    @app_commands.command(name="help", description="What the EBAU bot can do")
    async def help(self, interaction: discord.Interaction) -> None:
        e = discord.Embed(title="EBAU bot", color=layout.BRAND, description=(
            "`/ebau`: newest version and download\n"
            "`/bug`: report a bug (becomes a post in the bug forum)\n"
            "`/suggest`: suggest a feature (everyone can vote)\n"
            "`/xp`: XP needed between levels · `/code`: break a lobby code down\n"
            f"Talk to staff in private: <#{self.bot.db.get('chan:tickets')}>\n"
            f"Roles: <#{self.bot.db.get('chan:roles')}> · Help: <#{self.bot.db.get('chan:support')}>"))
        if isinstance(interaction.user, discord.Member) and interaction.user.guild_permissions.manage_guild:
            e.add_field(name="Admins", value="`/github status · sync · settings · test`\n`/setup server`: build or "
                                             "repair the server layout (safe to run again)\n`/security settings`")
        if isinstance(interaction.user, discord.Member) and interaction.user.guild_permissions.moderate_members:
            e.add_field(name="Moderators", inline=False, value=(
                "`/warn` (3 = 1-hour timeout) · `/warnings` · `/clearwarnings` · `/purge` · `/slowmode` · "
                "`/lockdown` · `/unlock`"))
        await interaction.response.send_message(embed=e, ephemeral=True)


async def setup(bot: "EbauBot") -> None:
    await bot.add_cog(Community(bot))
