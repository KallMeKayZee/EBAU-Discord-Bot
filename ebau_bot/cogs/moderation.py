"""Moderation: warnings (3 = automatic timeout), purge, slowmode, lockdown, and private staff tickets."""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands

from .. import layout
from ..views import is_staff

if TYPE_CHECKING:
    from ..bot import EbauBot

log = logging.getLogger("ebau.moderation")
WARN_LIMIT = 3
WARN_TIMEOUT = timedelta(hours=1)
MOD = discord.Permissions(moderate_members=True)


# ---------------- tickets ----------------
class TicketModal(discord.ui.Modal, title="Contact the staff"):
    subject = discord.ui.TextInput(label="What is it about?", max_length=80,
                                   placeholder="Reporting a member, an appeal, something private …")
    details = discord.ui.TextInput(label="Details", style=discord.TextStyle.paragraph, max_length=1500,
                                   placeholder="Who, what, when. Add screenshots in the thread afterwards.")

    def __init__(self, bot: "EbauBot"):
        super().__init__()
        self.bot = bot

    async def on_submit(self, interaction: discord.Interaction) -> None:
        channel = interaction.channel
        user = interaction.user
        if not isinstance(channel, discord.TextChannel) or not isinstance(user, discord.Member):
            await interaction.response.send_message("Use the button in the contact-staff channel.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        number = (self.bot.db.get("ticket.count") or 0) + 1
        self.bot.db.set("ticket.count", number)
        thread = await channel.create_thread(name=f"🎫 {number} · {user.display_name}"[:100],
                                             type=discord.ChannelType.private_thread, invitable=False,
                                             auto_archive_duration=10080, reason=f"Ticket by {user}")
        await thread.add_user(user)
        e = discord.Embed(title=f"Ticket #{number}: {self.subject.value}", description=self.details.value,
                          color=layout.BRAND)
        e.set_author(name=str(user), icon_url=user.display_avatar.url)
        e.set_footer(text="Only you and the staff can see this thread. Add screenshots here.")
        mod = self.bot.db.get("role:moderator")
        await thread.send(content=f"{user.mention}" + (f" <@&{mod}>" if mod else ""), embed=e,
                          view=TicketCloseView(self.bot),
                          allowed_mentions=discord.AllowedMentions(users=True, roles=True))
        await interaction.followup.send(f"Your private ticket is open: {thread.mention}", ephemeral=True)
        await self.bot.modlog(f"🎫 {user.mention} opened ticket #{number}: {self.subject.value} ({thread.mention})",
                              color=0x3498DB)


class TicketView(discord.ui.View):
    def __init__(self, bot: "EbauBot"):
        super().__init__(timeout=None)
        self.bot = bot

    @discord.ui.button(label="Open a ticket", emoji="🎫", style=discord.ButtonStyle.primary, custom_id="ebau:ticket:open")
    async def open(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        await interaction.response.send_modal(TicketModal(self.bot))


class TicketCloseView(discord.ui.View):
    def __init__(self, bot: "EbauBot"):
        super().__init__(timeout=None)
        self.bot = bot

    @discord.ui.button(label="Close ticket", emoji="🔒", style=discord.ButtonStyle.secondary,
                       custom_id="ebau:ticket:close")
    async def close(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        thread = interaction.channel
        if not isinstance(thread, discord.Thread):
            return
        await interaction.response.send_message(f"🔒 Ticket closed by {interaction.user.mention}. Staff can reopen it "
                                                "by sending a message here.")
        await self.bot.modlog(f"🔒 {interaction.user.mention} closed {thread.mention}", color=0x95A5A6)
        await thread.edit(archived=True)


# ---------------- commands ----------------
class Moderation(commands.Cog):
    def __init__(self, bot: "EbauBot"):
        self.bot = bot

    @app_commands.command(name="warn", description="Warn a member (3 warnings = automatic 1-hour timeout)")
    @app_commands.default_permissions(moderate_members=True)
    @app_commands.guild_only()
    @app_commands.describe(member="Who to warn", reason="Why (they get it in a DM)")
    async def warn(self, interaction: discord.Interaction, member: discord.Member, reason: str) -> None:
        if member.bot or is_staff(member, self.bot):
            await interaction.response.send_message("You can't warn bots or staff.", ephemeral=True)
            return
        count = self.bot.db.add_warn(member.id, interaction.user.id, reason[:500])
        extra = ""
        if count >= WARN_LIMIT and count % WARN_LIMIT == 0:
            try:
                await member.timeout(WARN_TIMEOUT, reason=f"{count} warnings")
                extra = " and was timed out for 1 hour"
            except discord.HTTPException as ex:
                extra = f" (timeout failed: {ex})"
        dm = True
        try:
            await member.send(f"⚠️ You got a warning in **{interaction.guild.name}**: {reason}\n"
                              f"That's warning {count}. Every {WARN_LIMIT} warnings means a 1-hour timeout.")
        except discord.HTTPException:
            dm = False
        await interaction.response.send_message(
            f"⚠️ {member.mention} warned (warning {count}){extra}." + ("" if dm else " Their DMs are closed."),
            ephemeral=True)
        await self.bot.modlog(f"⚠️ {interaction.user.mention} warned {member.mention} (warning {count}){extra}: "
                              f"{reason}", color=0xF1C40F)

    @app_commands.command(name="warnings", description="List a member's warnings")
    @app_commands.default_permissions(moderate_members=True)
    @app_commands.guild_only()
    async def warnings(self, interaction: discord.Interaction, member: discord.Member) -> None:
        rows = self.bot.db.warns(member.id)
        if not rows:
            await interaction.response.send_message(f"{member.mention} has no warnings.", ephemeral=True)
            return
        lines = [f"**{i}.** {reason} · by <@{mod}> · <t:{int(datetime.fromisoformat(at).timestamp())}:R>"
                 for i, (_, mod, reason, at) in enumerate(rows, 1)]
        e = discord.Embed(title=f"Warnings for {member}", description="\n".join(lines)[:4000], color=0xF1C40F)
        await interaction.response.send_message(embed=e, ephemeral=True)

    @app_commands.command(name="clearwarnings", description="Remove all of a member's warnings")
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.guild_only()
    async def clearwarnings(self, interaction: discord.Interaction, member: discord.Member) -> None:
        n = self.bot.db.clear_warns(member.id)
        await interaction.response.send_message(f"Removed {n} warning(s) from {member.mention}.", ephemeral=True)
        await self.bot.modlog(f"🧹 {interaction.user.mention} cleared {n} warning(s) of {member.mention}")

    @app_commands.command(name="purge", description="Delete recent messages in this channel")
    @app_commands.default_permissions(manage_messages=True)
    @app_commands.guild_only()
    @app_commands.describe(amount="How many messages to check (1-100)", member="Only delete this member's messages")
    async def purge(self, interaction: discord.Interaction, amount: app_commands.Range[int, 1, 100],
                    member: discord.Member | None = None) -> None:
        channel = interaction.channel
        if not isinstance(channel, (discord.TextChannel, discord.Thread, discord.VoiceChannel)):
            await interaction.response.send_message("Use this in a text channel.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        deleted = await channel.purge(limit=amount, check=(lambda m: m.author == member) if member else None,
                                      reason=f"Purge by {interaction.user}")
        await interaction.followup.send(f"🧹 Deleted {len(deleted)} message(s).", ephemeral=True)
        await self.bot.modlog(f"🧹 {interaction.user.mention} purged {len(deleted)} message(s) in {channel.mention}"
                              + (f" from {member.mention}" if member else ""), color=0xE67E22)

    @app_commands.command(name="slowmode", description="Set slowmode in a channel (0 turns it off)")
    @app_commands.default_permissions(manage_messages=True)
    @app_commands.guild_only()
    @app_commands.describe(seconds="Seconds between messages per person (0-21600)")
    async def slowmode(self, interaction: discord.Interaction, seconds: app_commands.Range[int, 0, 21600],
                       channel: discord.TextChannel | None = None) -> None:
        channel = channel or interaction.channel  # type: ignore[assignment]
        if not isinstance(channel, discord.TextChannel):
            await interaction.response.send_message("Pick a text channel.", ephemeral=True)
            return
        await channel.edit(slowmode_delay=seconds, reason=f"Slowmode by {interaction.user}")
        await interaction.response.send_message(f"🐢 Slowmode in {channel.mention}: {seconds}s.", ephemeral=True)
        await self.bot.modlog(f"🐢 {interaction.user.mention} set slowmode in {channel.mention} to {seconds}s")

    def chat_channels(self, guild: discord.Guild) -> list[discord.abc.GuildChannel]:
        out = []
        for key in layout.LOCKDOWN_KEYS:
            ch = guild.get_channel(self.bot.db.get(f"chan:{key}") or 0)
            if ch is not None:
                out.append(ch)
        return out

    @app_commands.command(name="lockdown", description="Close the chat channels and pause invites (for raids)")
    @app_commands.default_permissions(moderate_members=True)
    @app_commands.guild_only()
    @app_commands.describe(hours="How long invites stay paused (1-24)", reason="Shown in the chat channels")
    async def lockdown(self, interaction: discord.Interaction, hours: app_commands.Range[int, 1, 24] = 2,
                       reason: str = "Raid protection") -> None:
        guild = interaction.guild
        await interaction.response.defer(ephemeral=True, thinking=True)
        closed = []
        for ch in self.chat_channels(guild):
            ow = ch.overwrites_for(guild.default_role)
            ow.send_messages = False
            ow.add_reactions = False
            await ch.set_permissions(guild.default_role, overwrite=ow, reason=f"Lockdown by {interaction.user}")
            closed.append(ch)
            if isinstance(ch, discord.TextChannel):
                await ch.send(embed=discord.Embed(title="🔒 This channel is locked", color=0xED4245,
                                                  description=f"{reason}. It opens again soon."))
        until = datetime.now(timezone.utc) + timedelta(hours=hours)
        try:
            await guild.edit(invites_disabled_until=until, reason=f"Lockdown by {interaction.user}")
            inv = f"Invites paused until <t:{int(until.timestamp())}:t>."
        except (discord.HTTPException, TypeError) as ex:
            inv = f"⚠️ Could not pause invites: {ex}"
        self.bot.db.set("sec.locked", True)
        await interaction.followup.send(f"🔒 Locked {len(closed)} channels. {inv} Use `/unlock` to open again.",
                                        ephemeral=True)
        await self.bot.modlog(f"🔒 {interaction.user.mention} locked the server: {reason}. {inv}", color=0xED4245)

    @app_commands.command(name="unlock", description="Open the chat channels and invites again")
    @app_commands.default_permissions(moderate_members=True)
    @app_commands.guild_only()
    async def unlock(self, interaction: discord.Interaction) -> None:
        guild = interaction.guild
        await interaction.response.defer(ephemeral=True, thinking=True)
        for ch in self.chat_channels(guild):
            ow = ch.overwrites_for(guild.default_role)
            ow.send_messages = None
            ow.add_reactions = None
            await ch.set_permissions(guild.default_role, overwrite=ow, reason=f"Unlock by {interaction.user}")
            if isinstance(ch, discord.TextChannel):
                await ch.send(embed=discord.Embed(title="🔓 Unlocked", color=0x57F287,
                                                  description="Chat is open again. Thanks for waiting!"))
        try:
            await guild.edit(invites_disabled_until=None, reason=f"Unlock by {interaction.user}")
        except (discord.HTTPException, TypeError):
            pass
        self.bot.db.set("sec.locked", False)
        await interaction.followup.send("🔓 Unlocked.", ephemeral=True)
        await self.bot.modlog(f"🔓 {interaction.user.mention} unlocked the server", color=0x57F287)


async def setup(bot: "EbauBot") -> None:
    await bot.add_cog(Moderation(bot))
    bot.add_view(TicketView(bot))
    bot.add_view(TicketCloseView(bot))
