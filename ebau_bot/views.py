"""Buttons, menus and forms. All of them survive bot restarts (fixed custom IDs, registered at startup)."""
from __future__ import annotations

from typing import TYPE_CHECKING

import discord

from . import layout

if TYPE_CHECKING:
    from .bot import EbauBot

BUG_STATUSES = [t[1] for t in layout.BUG_TAGS]
IDEA_STATUSES = [t[1] for t in layout.IDEA_TAGS]
FINAL_STATUSES = {"Fixed", "Duplicate", "Won't fix", "Implemented", "Declined"}


def is_staff(member: discord.abc.User | discord.Member, bot: "EbauBot") -> bool:
    if not isinstance(member, discord.Member):
        return False
    if member.guild_permissions.manage_threads or member.guild_permissions.administrator:
        return True
    staff_ids = {bot.db.get("role:developer"), bot.db.get("role:moderator")}
    return any(r.id in staff_ids for r in member.roles)


class AcceptView(discord.ui.View):
    def __init__(self, bot: "EbauBot"):
        super().__init__(timeout=None)
        self.bot = bot

    @discord.ui.button(label="I've read the rules, let me in", emoji="✅", style=discord.ButtonStyle.success,
                       custom_id="ebau:accept")
    async def accept(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        role = interaction.guild.get_role(self.bot.db.get("role:member") or 0) if interaction.guild else None
        if role is None or not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message("The server isn't set up yet, try again in a minute.", ephemeral=True)
            return
        if role in interaction.user.roles:
            await interaction.response.send_message("You're already in. Have fun!", ephemeral=True)
            return
        await interaction.user.add_roles(role, reason="Accepted the rules")
        roles_ch = self.bot.db.get("chan:roles")
        await interaction.response.send_message(
            f"Welcome in, {interaction.user.mention}! Pick your pings and platform in <#{roles_ch}>.", ephemeral=True)
        await self.bot.modlog(f"✅ {interaction.user.mention} accepted the rules", color=0x57F287)


class RolesView(discord.ui.View):
    def __init__(self, bot: "EbauBot"):
        super().__init__(timeout=None)
        self.bot = bot
        sections = []
        for section, key, emoji, label in layout.SELF_ROLES:
            if section not in sections:
                sections.append(section)
            button = discord.ui.Button(label=label, emoji=emoji, custom_id=f"ebau:role:{key}",
                                       style=discord.ButtonStyle.secondary, row=sections.index(section))
            button.callback = self._make_callback(key)
            self.add_item(button)

    def _make_callback(self, key: str):
        async def callback(interaction: discord.Interaction) -> None:
            member = interaction.user
            role = interaction.guild.get_role(self.bot.db.get(f"role:{key}") or 0) if interaction.guild else None
            if role is None or not isinstance(member, discord.Member):
                await interaction.response.send_message("That role doesn't exist yet.", ephemeral=True)
                return
            if role in member.roles:
                await member.remove_roles(role, reason="Self role")
                await interaction.response.send_message(f"Removed **{role.name}**.", ephemeral=True)
            else:
                await member.add_roles(role, reason="Self role")
                await interaction.response.send_message(f"Added **{role.name}**.", ephemeral=True)
        return callback


class ReportPanelView(discord.ui.View):
    def __init__(self, bot: "EbauBot", support_url: str | None = None):
        super().__init__(timeout=None)
        self.bot = bot
        if support_url:
            self.add_item(discord.ui.Button(label="Get help", emoji="🙋", url=support_url, row=0))

    @discord.ui.button(label="Report a bug", emoji="🐛", style=discord.ButtonStyle.danger, custom_id="ebau:report:bug", row=0)
    async def bug(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        await interaction.response.send_modal(BugModal(self.bot, await self.bot.latest_tag()))

    @discord.ui.button(label="Suggest a feature", emoji="💡", style=discord.ButtonStyle.primary,
                       custom_id="ebau:report:idea", row=0)
    async def idea(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        await interaction.response.send_modal(SuggestionModal(self.bot))


class BugModal(discord.ui.Modal, title="Report a bug"):
    def __init__(self, bot: "EbauBot", version: str | None):
        super().__init__(timeout=900)
        self.bot = bot
        self.what_title = discord.ui.TextInput(label="Short title", max_length=90,
                                               placeholder="Auto Farm stops after a few matches")
        self.version = discord.ui.TextInput(label="EBAU version (main menu shows it)", max_length=20,
                                            default=(version or "").lstrip("v") or None, placeholder="1.17.1")
        self.what = discord.ui.TextInput(label="What happened? What did you expect?", style=discord.TextStyle.paragraph,
                                         max_length=1500)
        self.steps = discord.ui.TextInput(label="Steps to make it happen again", style=discord.TextStyle.paragraph,
                                          max_length=1000, required=False,
                                          placeholder="1. Open Create Game\n2. Press Auto Farm\n3. ...")
        self.platform = discord.ui.TextInput(label="Store and other mods", max_length=120, required=False,
                                             placeholder="Steam, no other mods")
        for item in (self.what_title, self.version, self.what, self.steps, self.platform):
            self.add_item(item)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await self.bot.feedback.create_bug(interaction, title=self.what_title.value, version=self.version.value,
                                           what=self.what.value, steps=self.steps.value, platform=self.platform.value)


class SuggestionModal(discord.ui.Modal, title="Suggest a feature"):
    def __init__(self, bot: "EbauBot"):
        super().__init__(timeout=900)
        self.bot = bot
        self.what_title = discord.ui.TextInput(label="Short title", max_length=90,
                                               placeholder="Auto Farm: stop at a chosen level")
        self.idea = discord.ui.TextInput(label="Your idea", style=discord.TextStyle.paragraph, max_length=1500)
        self.why = discord.ui.TextInput(label="Why would it help?", style=discord.TextStyle.paragraph, max_length=800,
                                        required=False)
        for item in (self.what_title, self.idea, self.why):
            self.add_item(item)

    async def on_submit(self, interaction: discord.Interaction) -> None:
        await self.bot.feedback.create_idea(interaction, title=self.what_title.value, idea=self.idea.value,
                                            why=self.why.value)


class BugView(discord.ui.View):
    """Under every bug report: staff set the status or open a GitHub issue."""

    def __init__(self, bot: "EbauBot"):
        super().__init__(timeout=None)
        self.bot = bot

    @discord.ui.select(custom_id="ebau:bug:status", placeholder="Staff: set status",
                       options=[discord.SelectOption(label=name, emoji=emoji) for emoji, name in layout.BUG_TAGS])
    async def status(self, interaction: discord.Interaction, select: discord.ui.Select) -> None:
        if not is_staff(interaction.user, self.bot):
            await interaction.response.send_message("Only staff can change the status.", ephemeral=True)
            return
        await self.bot.feedback.set_status(interaction, select.values[0])

    @discord.ui.button(label="Open GitHub issue", emoji="🐙", style=discord.ButtonStyle.secondary, custom_id="ebau:bug:github")
    async def github(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        if not is_staff(interaction.user, self.bot):
            await interaction.response.send_message("Only staff can do this.", ephemeral=True)
            return
        await self.bot.feedback.open_github_issue(interaction)


class SuggestionView(discord.ui.View):
    def __init__(self, bot: "EbauBot", up: int = 0, down: int = 0):
        super().__init__(timeout=None)
        self.bot = bot
        self.up_button.label = str(up)
        self.down_button.label = str(down)

    @discord.ui.button(label="0", emoji="👍", style=discord.ButtonStyle.success, custom_id="ebau:sugg:up")
    async def up_button(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        await self.bot.feedback.vote(interaction, 1)

    @discord.ui.button(label="0", emoji="👎", style=discord.ButtonStyle.danger, custom_id="ebau:sugg:down")
    async def down_button(self, interaction: discord.Interaction, _: discord.ui.Button) -> None:
        await self.bot.feedback.vote(interaction, -1)

    @discord.ui.select(custom_id="ebau:sugg:status", placeholder="Staff: set status",
                       options=[discord.SelectOption(label=name, emoji=emoji) for emoji, name in layout.IDEA_TAGS])
    async def status(self, interaction: discord.Interaction, select: discord.ui.Select) -> None:
        if not is_staff(interaction.user, self.bot):
            await interaction.response.send_message("Only staff can change the status.", ephemeral=True)
            return
        await self.bot.feedback.set_status(interaction, select.values[0])
