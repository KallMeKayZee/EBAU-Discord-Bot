"""Server safety: the do-not-text-here trap, cross-channel spam, join raids, and the Member role after the rules."""
from __future__ import annotations

import asyncio
import hashlib
import logging
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands

from .. import layout
from ..views import is_staff

if TYPE_CHECKING:
    from ..bot import EbauBot

log = logging.getLogger("ebau.security")

# defaults, changeable with /security settings
DEFAULTS = {
    "sec.honeypot_action": "softban",   # softban | ban | timeout
    "sec.spam_channels": 3,             # same message in this many channels ...
    "sec.spam_window": 45,              # ... within this many seconds = spam
    "sec.raid_joins": 8,                # this many joins ...
    "sec.raid_window": 60,              # ... within this many seconds = raid
    "sec.raid_pause_minutes": 60,       # how long invites pause after a raid
    "sec.new_account_days": 7,
}


class Security(commands.Cog):
    def __init__(self, bot: "EbauBot"):
        self.bot = bot
        self.recent: dict[tuple[int, str], deque] = defaultdict(deque)   # (user, content hash) -> (time, message)
        self.joins: deque[float] = deque()
        self.raid_until = 0.0
        self.punished: dict[int, float] = {}

    def cfg(self, key: str):
        return self.bot.db.get(key, DEFAULTS[key])

    # ---------------- the Member role, after the rules screen ----------------
    async def give_member(self, member: discord.Member, why: str) -> None:
        role = member.guild.get_role(self.bot.db.get("role:member") or 0)
        if role and role not in member.roles:
            try:
                await member.add_roles(role, reason=why)
            except discord.HTTPException as ex:
                log.warning("Could not give %s the Member role: %s", member, ex)

    async def first_100(self, member: discord.Member) -> None:
        """The first 100 members (not counting staff) get the 🏅 First 100 role, for good."""
        db = self.bot.db
        role = member.guild.get_role(db.get("role:first100") or 0)
        given: list[int] = db.get("first100.members", [])
        if (role is None or member.id in given or member.id == member.guild.owner_id or is_staff(member, self.bot)
                or len(given) >= layout.FIRST_100_LIMIT):
            return
        given.append(member.id)
        db.set("first100.members", given)
        number, left = len(given), layout.FIRST_100_LIMIT - len(given)
        try:
            await member.add_roles(role, reason=f"First 100 member #{number}")
        except discord.HTTPException as ex:
            log.warning("Could not give %s the First 100 role: %s", member, ex)
            return
        hello = member.guild.get_channel(db.get("chan:hello") or 0)
        if isinstance(hello, discord.TextChannel):
            await hello.send(embed=discord.Embed(color=0xF39C12, description=(
                f"🏅 {member.mention} is **First 100 member #{number}**! "
                + (f"{left} spot{'s' if left != 1 else ''} left." if left else "That was the last spot!"))),
                allowed_mentions=discord.AllowedMentions.none())
        await self.bot.modlog(f"🏅 {member.mention} got First 100 #{number} ({left} left)", color=0xF39C12)

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member) -> None:
        if member.bot:
            return
        if not member.pending:
            await self.give_member(member, "Joined (no rules screen)")
            await self.first_100(member)
        await self.check_raid(member)

    @commands.Cog.listener()
    async def on_member_update(self, before: discord.Member, after: discord.Member) -> None:
        if before.pending and not after.pending:
            await self.give_member(after, "Accepted the rules")
            await self.first_100(after)
            await self.bot.modlog(f"✅ {after.mention} accepted the rules", color=0x57F287)

    # ---------------- raids ----------------
    async def check_raid(self, member: discord.Member) -> None:
        now = time.monotonic()
        self.joins.append(now)
        window = self.cfg("sec.raid_window")
        while self.joins and now - self.joins[0] > window:
            self.joins.popleft()
        if len(self.joins) < self.cfg("sec.raid_joins") or now < self.raid_until:
            return
        minutes = self.cfg("sec.raid_pause_minutes")
        self.raid_until = now + minutes * 60
        until = datetime.now(timezone.utc) + timedelta(minutes=minutes)
        paused = ""
        try:
            await member.guild.edit(invites_disabled_until=until, reason="EBAU: join raid detected")
            paused = f" Invites are paused until <t:{int(until.timestamp())}:t>."
        except (discord.HTTPException, TypeError) as ex:
            paused = f" ⚠️ Could not pause invites: {ex}"
        mod = self.bot.db.get("role:moderator")
        await self.bot.modlog(f"🚨 **Possible raid:** {len(self.joins)} joins in {window} seconds.{paused}\n"
                              f"Use `/lockdown` to close the chat channels too.", color=0xED4245,
                              ping=f"<@&{mod}>" if mod else None)

    # ---------------- messages: the trap and cross-channel spam ----------------
    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        if message.author.bot or not isinstance(message.author, discord.Member) or not message.guild:
            return
        if message.channel.id == self.bot.db.get("chan:honeypot"):
            await self.honeypot(message)
            return
        if is_staff(message.author, self.bot):
            return
        await self.check_spam(message)

    async def honeypot(self, message: discord.Message) -> None:
        member: discord.Member = message.author  # type: ignore[assignment]
        action = self.cfg("sec.honeypot_action")
        if is_staff(member, self.bot):
            note = await message.channel.send(
                f"🧪 {member.mention}, you're staff so nothing happens to you. A normal member would have been "
                f"**{action}ned** just now (softban = removed and their last hour of messages deleted). "
                "Both messages disappear in 15 seconds.", allowed_mentions=discord.AllowedMentions(users=True))
            await asyncio.sleep(15)
            for m in (message, note):
                try:
                    await m.delete()
                except discord.HTTPException:
                    pass
            return
        if self.punished.get(member.id, 0) > time.monotonic() - 30:
            return  # already handled (a bot posting several messages at once)
        self.punished[member.id] = time.monotonic()
        content = message.content[:900] or "(no text)"
        invite = await self.rejoin_invite(message.guild)
        why = "Posted in #do-not-text-here (spam bot / hacked account trap)"
        try:
            await member.send(
                f"You were removed from **{message.guild.name}** because you posted in the channel that catches spam "
                "bots and hacked accounts.\n\nIf your account was hacked: change your password, turn on two-factor "
                "authentication, and check Settings → Authorized Apps." +
                (f"\nYou can rejoin here afterwards: {invite}" if invite and action != "ban" else ""))
        except discord.HTTPException:
            pass
        done = ""
        try:
            if action == "timeout":
                await message.delete()
                await member.timeout(timedelta(days=1), reason=why)
                done = "timed out for 1 day"
            else:
                await message.guild.ban(member, reason=why, delete_message_seconds=3600)
                done = "banned"
                if action == "softban":
                    await message.guild.unban(member, reason="Softban: can rejoin after securing the account")
                    done = "softbanned (removed, last hour of messages deleted, can rejoin)"
        except discord.HTTPException as ex:
            done = f"⚠️ could not be removed: {ex}"
        await self.bot.modlog(f"🪤 **Bot trap:** {member.mention} (`{member}`, id {member.id}) posted in "
                              f"{message.channel.mention} and was {done}.\n>>> {content}", color=0xED4245)

    async def rejoin_invite(self, guild: discord.Guild) -> str | None:
        url = self.bot.db.get("sec.rejoin_invite")
        if url:
            return url
        ch = guild.get_channel(self.bot.db.get("chan:read_first") or 0)
        if isinstance(ch, discord.TextChannel):
            try:
                inv = await ch.create_invite(max_age=0, max_uses=0, unique=False, reason="EBAU rejoin link")
                self.bot.db.set("sec.rejoin_invite", inv.url)
                return inv.url
            except discord.HTTPException:
                return None
        return None

    async def check_spam(self, message: discord.Message) -> None:
        text = message.content.strip().lower()
        if len(text) < 8 and not message.attachments:
            return
        digest = hashlib.sha1((text + "|" + ",".join(a.filename for a in message.attachments)).encode()).hexdigest()
        key = (message.author.id, digest)
        now = time.monotonic()
        q = self.recent[key]
        q.append((now, message))
        window = self.cfg("sec.spam_window")
        while q and now - q[0][0] > window:
            q.popleft()
        channels = {m.channel.id for _, m in q}
        if len(channels) < self.cfg("sec.spam_channels"):
            if len(self.recent) > 5000:
                self.recent.clear()
            return
        msgs = [m for _, m in q]
        q.clear()
        member: discord.Member = message.author  # type: ignore[assignment]
        for m in msgs:
            try:
                await m.delete()
            except discord.HTTPException:
                pass
        try:
            await member.timeout(timedelta(days=1), reason="Same message in several channels (spam / hacked account)")
            done = "timed out for 1 day"
        except discord.HTTPException as ex:
            done = f"⚠️ could not be timed out: {ex}"
        await self.bot.modlog(f"📛 **Spam:** {member.mention} posted the same message in {len(channels)} channels "
                              f"within {window}s; {len(msgs)} messages deleted, {done}.\n>>> {message.content[:800]}",
                              color=0xED4245)

    # ---------------- settings ----------------
    group = app_commands.Group(name="security", description="Bot trap, spam and raid settings",
                               default_permissions=discord.Permissions(manage_guild=True), guild_only=True)

    @group.command(name="settings", description="Show or change the bot trap, spam and raid settings")
    @app_commands.describe(trap_action="What happens to someone who posts in #do-not-text-here",
                           spam_channels="Same message in this many channels counts as spam (2-10)",
                           raid_joins="This many joins in a minute counts as a raid (3-50)",
                           raid_pause_minutes="How long invites pause after a raid (10-1440)")
    @app_commands.choices(trap_action=[app_commands.Choice(name=n, value=v) for n, v in (
        ("Softban: remove and delete last hour of messages (can rejoin)", "softban"),
        ("Ban", "ban"), ("Timeout for 1 day", "timeout"))])
    async def settings(self, interaction: discord.Interaction, trap_action: app_commands.Choice[str] | None = None,
                       spam_channels: app_commands.Range[int, 2, 10] | None = None,
                       raid_joins: app_commands.Range[int, 3, 50] | None = None,
                       raid_pause_minutes: app_commands.Range[int, 10, 1440] | None = None) -> None:
        db = self.bot.db
        for key, val in (("sec.honeypot_action", trap_action.value if trap_action else None),
                         ("sec.spam_channels", spam_channels), ("sec.raid_joins", raid_joins),
                         ("sec.raid_pause_minutes", raid_pause_minutes)):
            if val is not None:
                db.set(key, val)
        e = discord.Embed(title="Security settings", color=0x2B2D31)
        e.add_field(name="Bot trap", value=f"<#{db.get('chan:honeypot')}> → **{self.cfg('sec.honeypot_action')}**")
        e.add_field(name="Spam", value=f"same message in **{self.cfg('sec.spam_channels')}** channels within "
                                       f"{self.cfg('sec.spam_window')}s → delete + 1-day timeout")
        e.add_field(name="Raid", value=f"**{self.cfg('sec.raid_joins')}** joins in {self.cfg('sec.raid_window')}s → "
                                       f"pause invites {self.cfg('sec.raid_pause_minutes')} min + alert")
        e.add_field(name="Also on", inline=False, value=(
            "Discord's rules screen and onboarding questions, AutoMod (slurs, spam, mention spam, invite links), "
            "verification level Medium, new-account flags in the mod log."))
        await interaction.response.send_message(embed=e, ephemeral=True)


async def setup(bot: "EbauBot") -> None:
    await bot.add_cog(Security(bot))
