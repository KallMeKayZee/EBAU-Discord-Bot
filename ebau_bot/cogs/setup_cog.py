"""/setup server: builds or repairs the whole server from layout.py. Safe to run again at any time."""
from __future__ import annotations

import logging
import re
from datetime import timedelta
from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands

from discord.http import Route

from .. import config, docs, layout
from ..views import ReportPanelView, RolesView

if TYPE_CHECKING:
    from ..bot import EbauBot

log = logging.getLogger("ebau.setup")


def fill(text: str | None, ids: dict[str, int]) -> str | None:
    if not text:
        return text
    return re.sub(r"\{(\w+)\}", lambda m: str(ids.get(m.group(1), m.group(0))), text)


def fill_embed(e: discord.Embed, ids: dict[str, int]) -> discord.Embed:
    e.description = fill(e.description, ids)
    for i, f in enumerate(e.fields):
        e.set_field_at(i, name=f.name, value=fill(f.value, ids), inline=f.inline)
    return e


class Builder:
    def __init__(self, bot: "EbauBot", guild: discord.Guild):
        self.bot = bot
        self.guild = guild
        self.db = bot.db
        self.notes: list[str] = []
        self.roles: dict[str, discord.Role] = {}
        self.channels: dict[str, discord.abc.GuildChannel] = {}

    def note(self, text: str) -> None:
        log.info(text)
        self.notes.append(text)

    async def run(self, *, icon: bool) -> list[str]:
        await self.basics(icon)
        await self.ensure_roles()
        await self.guild.default_role.edit(permissions=layout.EVERYONE_PERMS, reason="EBAU setup")
        self.channels["honeypot"] = await self.ensure_channel(layout.HONEYPOT, None)
        for cat in layout.CATEGORIES:
            category = await self.ensure_category(cat)
            for spec in cat.channels:
                self.channels[spec.key] = await self.ensure_channel(spec, category)
        await self.order_categories()
        await self.put_honeypot_on_top()
        await self.community()
        await self.safety()
        await self.automod()
        await self.panels()
        await self.screening()
        await self.onboarding()
        await self.welcome_screen()
        await self.ensure_invite()
        self.github_defaults()
        self.note("✅ Done")
        return self.notes

    # ---------------- server ----------------
    async def basics(self, icon: bool) -> None:
        kwargs: dict = {}
        if self.guild.name != "Even BETTER Among Us":
            kwargs["name"] = "Even BETTER Among Us"
        icon_file = config.ASSETS_DIR / "icon.png"
        if icon and icon_file.exists():
            kwargs["icon"] = icon_file.read_bytes()
        if kwargs:
            await self.guild.edit(reason="EBAU setup", **kwargs)
            self.note("Server name and icon set" if "icon" in kwargs else "Server name set")

    # ---------------- roles ----------------
    async def ensure_roles(self) -> None:
        created = 0
        for spec in layout.ROLES:
            role = self.guild.get_role(self.db.get(f"role:{spec.key}") or 0) or discord.utils.get(self.guild.roles, name=spec.name)
            if role is None:
                role = await self.guild.create_role(name=spec.name, color=discord.Color(spec.color), hoist=spec.hoist,
                                                    mentionable=spec.mentionable, permissions=spec.perms,
                                                    reason="EBAU setup")
                created += 1
            elif role < self.guild.me.top_role and (role.permissions != spec.perms or role.color.value != spec.color
                                                     or role.hoist != spec.hoist):
                await role.edit(permissions=spec.perms, color=discord.Color(spec.color), hoist=spec.hoist, reason="EBAU setup")
            self.roles[spec.key] = role
            self.db.set(f"role:{spec.key}", role.id)
        # order them under the bot's own role, top to bottom as in layout.ROLES
        top = self.guild.me.top_role.position
        positions = {}
        for i, spec in enumerate(layout.ROLES):
            role = self.roles[spec.key]
            if role < self.guild.me.top_role:
                positions[role] = max(1, top - 1 - i)
        try:
            await self.guild.edit_role_positions(positions, reason="EBAU setup")
        except discord.HTTPException as ex:
            self.note(f"⚠️ Could not order roles: {ex}")
        self.note(f"Roles: {created} created, {len(layout.ROLES) - created} already there")

    def overwrites(self, preset: str) -> dict:
        out: dict = {}
        for target, (allow, deny) in layout.PRESETS[preset].items():
            who = self.guild.default_role if target == "everyone" else self.roles.get(target)
            if who is None:
                continue
            ow = discord.PermissionOverwrite()
            for k, v in allow.items():
                setattr(ow, k, v)
            for k, v in deny.items():
                setattr(ow, k, False)
            out[who] = ow
        # the bot always sees and posts everywhere
        out[self.guild.me] = discord.PermissionOverwrite(view_channel=True, send_messages=True, embed_links=True,
                                                         manage_messages=True, manage_threads=True,
                                                         send_messages_in_threads=True, read_message_history=True)
        return out

    # ---------------- channels ----------------
    def _find(self, key: str, name: str, kind: type) -> discord.abc.GuildChannel | None:
        ch = self.guild.get_channel(self.db.get(f"chan:{key}") or 0)
        if ch is None:
            ch = discord.utils.find(lambda c: c.name == name and isinstance(c, kind), self.guild.channels)
        return ch

    async def ensure_category(self, spec: layout.CategorySpec) -> discord.CategoryChannel:
        cat = self._find(spec.key, spec.name, discord.CategoryChannel)
        ow = self.overwrites(spec.preset)
        if cat is None:
            cat = await self.guild.create_category(spec.name, overwrites=ow, reason="EBAU setup")
            self.note(f"Category {spec.name} created")
        else:
            await cat.edit(overwrites=ow, reason="EBAU setup")
        self.db.set(f"chan:{spec.key}", cat.id)
        return cat  # type: ignore[return-value]

    async def ensure_channel(self, spec: layout.ChannelSpec, category: discord.CategoryChannel | None):
        kind = {"text": discord.TextChannel, "news": discord.TextChannel, "forum": discord.ForumChannel,
                "voice": discord.VoiceChannel}[spec.kind]
        ch = self._find(spec.key, spec.name, kind)
        ow = self.overwrites(spec.preset)
        r = "EBAU setup"
        if ch is None:
            if spec.kind in ("text", "news"):
                ch = await self.guild.create_text_channel(spec.name, category=category, topic=spec.topic or None,
                                                          overwrites=ow, slowmode_delay=spec.slowmode, reason=r)
            elif spec.kind == "forum":
                tags = [discord.ForumTag(name=n, emoji=discord.PartialEmoji(name=e)) for e, n in spec.tags]
                ch = await self.guild.create_forum(spec.name, category=category, topic=spec.topic or None, overwrites=ow,
                                                   available_tags=tags, default_layout=discord.ForumLayoutType.list_view,
                                                   default_sort_order=discord.ForumOrderType.creation_date, reason=r)
            else:
                ch = await self.guild.create_voice_channel(spec.name, category=category, overwrites=ow, reason=r)
            self.note(f"#{spec.name} created")
        else:
            kwargs: dict = {"overwrites": ow, "category": category}
            if spec.kind in ("text", "news", "forum") and spec.topic and getattr(ch, "topic", None) != spec.topic:
                kwargs["topic"] = spec.topic
            if spec.kind in ("text", "news") and spec.slowmode != getattr(ch, "slowmode_delay", 0):
                kwargs["slowmode_delay"] = spec.slowmode
            if spec.kind == "forum" and isinstance(ch, discord.ForumChannel):
                have = {t.name for t in ch.available_tags}
                missing = [discord.ForumTag(name=n, emoji=discord.PartialEmoji(name=e)) for e, n in spec.tags if n not in have]
                if missing:
                    kwargs["available_tags"] = list(ch.available_tags) + missing
            await ch.edit(reason=r, **kwargs)
        self.db.set(f"chan:{spec.key}", ch.id)
        return ch

    # ---------------- community features ----------------
    async def community(self) -> None:
        rules, mod_log, hello = self.channels["rules"], self.channels["mod_log"], self.channels["hello"]
        if "COMMUNITY" not in self.guild.features:
            try:
                await self.guild.edit(community=True, rules_channel=rules, public_updates_channel=mod_log,
                                      explicit_content_filter=discord.ContentFilter.all_members,
                                      verification_level=discord.VerificationLevel.low, reason="EBAU setup")
                self.note("Community features turned on (announcement channel, server rules, welcome screen)")
            except discord.HTTPException as ex:
                self.note(f"⚠️ Could not turn on Community features: {ex}")
        try:
            await self.guild.edit(system_channel=hello,
                                  system_channel_flags=discord.SystemChannelFlags(join_notifications=False,
                                                                                  premium_subscriptions=True,
                                                                                  guild_reminder_notifications=False,
                                                                                  join_notification_replies=False),
                                  description="The official server of Even BETTER Among Us, a customized "
                                              "BetterAmongUs build: downloads, help, bug reports and dev updates.",
                                  reason="EBAU setup")
        except discord.HTTPException as ex:
            self.note(f"⚠️ Could not set the system channel: {ex}")
        ann = self.channels["announcements"]
        if isinstance(ann, discord.TextChannel) and not ann.is_news() and "COMMUNITY" in self.guild.features:
            try:
                await ann.edit(type=discord.ChannelType.news, reason="EBAU setup")
                self.note("#announcements is an announcement channel (others can follow it)")
            except discord.HTTPException as ex:
                self.note(f"⚠️ Could not make #announcements an announcement channel: {ex}")

    async def automod(self) -> None:
        try:
            existing = {r.name: r for r in await self.guild.fetch_automod_rules()}
        except discord.HTTPException as ex:
            self.note(f"⚠️ AutoMod not available: {ex}")
            return
        mod_log = self.channels["mod_log"]
        staff = [self.roles["developer"], self.roles["moderator"]]
        alert = discord.AutoModRuleAction(channel_id=mod_log.id)
        T, TT = discord.AutoModTrigger, discord.AutoModRuleTriggerType
        rules = [
            ("EBAU · Slurs and sexual content", T(type=TT.keyword_preset, presets=discord.AutoModPresets.all()),
             [discord.AutoModRuleAction(custom_message="That message was blocked by the server's filter."), alert]),
            ("EBAU · Spam", T(type=TT.spam), [discord.AutoModRuleAction(), alert]),
            ("EBAU · Mass mentions", T(type=TT.mention_spam, mention_limit=5),
             [discord.AutoModRuleAction(), alert, discord.AutoModRuleAction(duration=timedelta(minutes=10))]),
            ("EBAU · Invite links", T(type=TT.keyword, regex_patterns=[layout.INVITE_REGEX]),
             [discord.AutoModRuleAction(custom_message="Server invites need staff approval."), alert]),
        ]
        made = 0
        for name, trigger, actions in rules:
            if name in existing:
                continue
            if trigger.type in (TT.spam, TT.keyword_preset, TT.mention_spam) and any(
                    r.trigger.type == trigger.type for r in existing.values()):
                continue   # Discord allows only one rule of these kinds
            try:
                await self.guild.create_automod_rule(name=name, event_type=discord.AutoModRuleEventType.message_send,
                                                     trigger=trigger, actions=actions, enabled=True,
                                                     exempt_roles=staff, reason="EBAU setup")
                made += 1
            except discord.HTTPException as ex:
                self.note(f"⚠️ AutoMod rule '{name}' failed: {ex}")
        self.note(f"AutoMod: {made} rules added")

    # ---------------- panels ----------------
    def ids(self) -> dict[str, int]:
        return {k: c.id for k, c in self.channels.items()}

    async def panel(self, key: str, channel_key: str, embeds: list[discord.Embed], view: discord.ui.View | None) -> None:
        ch = self.channels[channel_key]
        embeds = [fill_embed(e, self.ids()) for e in embeds]
        stored = self.db.panel(key)
        if stored and stored[0] == ch.id:
            try:
                msg = await ch.fetch_message(stored[1])  # type: ignore[union-attr]
                await msg.edit(embeds=embeds, view=view)
                return
            except discord.NotFound:
                pass
        msg = await ch.send(embeds=embeds, view=view)  # type: ignore[union-attr]
        self.db.set_panel(key, ch.id, msg.id)

    async def panels(self) -> None:
        support = self.channels["support"]
        support_url = f"https://discord.com/channels/{self.guild.id}/{support.id}"
        await self.panel("honeypot", "honeypot", [layout.honeypot_embed()], None)
        await self.panel("read_first", "read_first", [layout.welcome_embed()], None)
        await self.panel("rules", "rules", [layout.rules_embed()], None)
        await self.panel("roles", "roles", [layout.roles_embed()], RolesView(self.bot))
        await self.panel("install", "install", layout.install_embeds(), None)
        await self.panel("farm_guide", "farm_guide", layout.farm_embeds(), None)
        await self.panel("faq", "faq", [layout.faq_embed()], None)
        await self.panel("report_here", "report_here", [layout.report_embed()], ReportPanelView(self.bot, support_url))
        await self.panel("github_intro", "github", [layout.github_intro_embed()], None)
        from .moderation import TicketView
        await self.panel("tickets", "tickets", [layout.ticket_embed()], TicketView(self.bot))
        for i, msg in enumerate(docs.docs_messages()):
            await self.panel(f"docs_{i}", "docs", msg, None)
        for i, msg in enumerate(docs.workaround_messages()):
            await self.panel(f"workarounds_{i}", "workarounds", msg, None)
        rel = await self.bot.latest_release()
        if rel:
            await self.bot.update_download_panel(rel)
        self.note("Panels posted or updated (bot trap, welcome, rules, roles, guides, FAQ, report buttons, tickets, "
                  "glitch lobby docs, workarounds, download)")

    async def order_categories(self) -> None:
        """Categories in the order of layout.CATEGORIES; anything else (Discord's defaults) goes below them."""
        ours = [self.guild.get_channel(self.db.get(f"chan:{c.key}") or 0) for c in layout.CATEGORIES]
        ours = [c for c in ours if c is not None]
        others = [c for c in self.guild.categories if c not in ours]
        payload = [{"id": c.id, "position": i} for i, c in enumerate(ours + others, start=1)]
        if [c.id for c in sorted(self.guild.categories, key=lambda c: c.position)] == [c["id"] for c in payload]:
            return
        try:
            await self.bot.http.bulk_channel_update(self.guild.id, payload, reason="EBAU setup: category order")
        except discord.HTTPException as ex:
            self.note(f"⚠️ Could not order the categories: {ex}")

    async def put_honeypot_on_top(self) -> None:
        ch = self.channels["honeypot"]
        try:
            if ch.category is not None or ch.position != 0:
                await ch.edit(category=None, position=0, reason="EBAU setup: bot trap goes first")
        except discord.HTTPException as ex:
            self.note(f"⚠️ Could not move the bot trap to the top: {ex}")

    async def safety(self) -> None:
        kwargs = dict(verification_level=discord.VerificationLevel.medium,
                      explicit_content_filter=discord.ContentFilter.all_members,
                      safety_alerts_channel=self.channels["mod_log"], raid_alerts_disabled=False)
        try:
            await self.guild.edit(reason="EBAU setup", **kwargs)
            self.note("Safety: verification Medium (verified email, account older than 5 minutes), media filter for "
                      "everyone, Discord raid alerts to the mod log")
        except discord.HTTPException as ex:
            self.note(f"⚠️ Could not set the safety options: {ex}")

    async def screening(self) -> None:
        """Discord's rules screen: new members must accept the rules before they can talk."""
        payload = {"enabled": True, "description": layout.SCREENING_DESCRIPTION,
                   "form_fields": [{"field_type": "TERMS", "label": "Read and agree to the server rules",
                                    "values": layout.screening_rules(), "required": True}]}
        try:
            await self.bot.http.request(Route("PATCH", "/guilds/{guild_id}/member-verification",
                                              guild_id=self.guild.id), json=payload, reason="EBAU setup")
            self.note("Rules screen on: new members accept the rules before they can talk")
            self.db.set("setup.screening", True)
        except discord.HTTPException as ex:
            self.db.set("setup.screening", False)
            self.note(f"⚠️ Rules screen not set by the bot ({ex.status}): turn it on in Server Settings → "
                      "Safety Setup → \"Members must accept rules before they can talk or DM\"")

    async def onboarding(self) -> None:
        def ids(keys, table):
            return [table[k].id for k in keys if k in table]

        prompts = []
        for q in layout.ONBOARDING:
            options = [discord.OnboardingPromptOption(title=o.title, description=o.description,
                                                      emoji=discord.PartialEmoji(name=o.emoji),
                                                      roles=ids(o.roles, self.roles), channels=ids(o.channels, self.channels))
                       for o in q.options]
            prompts.append(discord.OnboardingPrompt(type=discord.OnboardingPromptType.multiple_choice, title=q.title,
                                                    options=options, single_select=q.single_select,
                                                    required=q.required, in_onboarding=True))
        defaults = [self.channels[k] for k in layout.DEFAULT_CHANNELS if k in self.channels]
        try:
            await self.guild.edit_onboarding(prompts=prompts, default_channels=defaults, enabled=True,
                                             mode=discord.OnboardingMode.default, reason="EBAU setup")
            self.note(f"Onboarding on: {len(prompts)} questions before joining (platform, why you're here, pings, "
                      f"languages), {len(defaults)} default channels")
        except discord.HTTPException as ex:
            self.note(f"⚠️ Onboarding failed: {ex}")

    async def welcome_screen(self) -> None:
        chans = [discord.WelcomeChannel(channel=self.channels[k], description=d, emoji=discord.PartialEmoji(name=e))
                 for k, e, d in layout.WELCOME_CHANNELS if k in self.channels]
        try:
            await self.guild.edit_welcome_screen(enabled=True, welcome_channels=chans, description=(
                "The official home of Even BETTER Among Us: downloads, help, bug reports and glitched lobbies."),
                reason="EBAU setup")
        except discord.HTTPException as ex:
            self.note(f"⚠️ Welcome screen not set: {ex}")

    async def ensure_invite(self) -> None:
        """One permanent invite (never expires, unlimited uses) for GitHub, promotion and the bot trap's DM."""
        url = self.db.get("invite.url")
        code = url.rsplit("/", 1)[-1] if url else None
        try:
            invites = await self.guild.invites()
        except discord.HTTPException:
            invites = []
        if code and any(i.code == code for i in invites):
            self.note(f"Permanent invite: {url}")
            return
        ch = self.channels["read_first"]
        try:
            inv = await ch.create_invite(max_age=0, max_uses=0, unique=True, reason="EBAU permanent invite")
        except discord.HTTPException as ex:
            self.note(f"⚠️ Could not make the permanent invite: {ex}")
            return
        self.db.set("invite.url", inv.url)
        self.db.set("sec.rejoin_invite", inv.url)
        self.note(f"Permanent invite: {inv.url}")

    def github_defaults(self) -> None:
        db = self.db
        if not db.get("gh.updates_channel"):
            db.set("gh.updates_channel", self.channels["github"].id)
        if not db.get("gh.announce_channel"):
            db.set("gh.announce_channel", self.channels["announcements"].id)
        if not db.get("gh.ping_role"):
            db.set("gh.ping_role", self.roles["release_ping"].id)
        self.bot.github.poke()
        self.note(f"GitHub updates go to <#{db.get('gh.updates_channel')}>, releases also to "
                  f"<#{db.get('gh.announce_channel')}> with <@&{db.get('gh.ping_role')}>")


class SetupCog(commands.Cog):
    def __init__(self, bot: "EbauBot"):
        self.bot = bot

    setup_group = app_commands.Group(name="setup", description="Build or repair the EBAU server",
                                     default_permissions=discord.Permissions(administrator=True), guild_only=True)

    @setup_group.command(name="server", description="Create or repair all roles, channels, permissions and panels")
    @app_commands.describe(set_icon="Also set the server icon to the EBAU icon")
    async def server(self, interaction: discord.Interaction, set_icon: bool = True) -> None:
        if interaction.guild is None or interaction.user.id != interaction.guild.owner_id:
            await interaction.response.send_message("Only the server owner can run the setup.", ephemeral=True)
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        try:
            notes = await Builder(self.bot, interaction.guild).run(icon=set_icon)
        except discord.HTTPException as ex:
            log.exception("Setup failed")
            await interaction.followup.send(f"⚠️ Setup stopped: {ex}. Fix the cause and run it again; it continues "
                                            "where it stopped.", ephemeral=True)
            return
        await interaction.followup.send("\n".join(notes)[:1900], ephemeral=True)


async def setup(bot: "EbauBot") -> None:
    await bot.add_cog(SetupCog(bot))
