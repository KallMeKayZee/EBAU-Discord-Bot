"""Small Among Us tools: /xp and /code."""
from __future__ import annotations

import re
from typing import TYPE_CHECKING

import discord
from discord import app_commands
from discord.ext import commands

from .. import docs

if TYPE_CHECKING:
    from ..bot import EbauBot

TEST_GROUPS = {"QQ", "WQ", "RW"}


class Tools(commands.Cog):
    def __init__(self, bot: "EbauBot"):
        self.bot = bot

    @app_commands.command(name="xp", description="XP needed between Among Us levels")
    @app_commands.describe(level="Your level now", target="Level you want to reach (default: the next one)")
    async def xp(self, interaction: discord.Interaction, level: app_commands.Range[int, 1, 100000],
                 target: app_commands.Range[int, 2, 100001] | None = None) -> None:
        target = target or level + 1
        if target <= level:
            await interaction.response.send_message("The target has to be higher than your level.", ephemeral=True)
            return
        if target - level > 100000:
            await interaction.response.send_message("That's too far apart, pick a smaller range.", ephemeral=True)
            return
        total = docs.xp_between(level, target)
        e = discord.Embed(title=f"📈 Level {level:,} → {target:,}", color=docs.DOCS_COLOR)
        e.add_field(name="XP needed", value=f"**{total:,}**")
        e.add_field(name=f"Next level ({level:,} → {level + 1:,})", value=f"{docs.xp_to_next(level):,} XP")
        e.add_field(name="In a glitched lobby", inline=False, value=(
            "It treats you as level 1, so about 100 XP per match levels you up: "
            f"roughly **{target - level:,}** matches."))
        e.set_footer(text="Formula from the AUGL community. See the glitch lobby docs for details.")
        await interaction.response.send_message(embed=e)

    @app_commands.command(name="code", description="Break an Among Us lobby code down into lobby, server and group")
    @app_commands.describe(code="A 6-letter lobby code, like ABCDEF")
    async def code(self, interaction: discord.Interaction, code: str) -> None:
        code = code.strip().upper()
        if not re.fullmatch(r"[A-Z]{6}", code):
            await interaction.response.send_message("Give a 6-letter code (4-letter codes are from older versions "
                                                    "and don't split this way).", ephemeral=True)
            return
        p = docs.code_parts(code)
        e = discord.Embed(title=f"🔤 {code}", color=docs.DOCS_COLOR)
        e.add_field(name="Lobby", value=f"`{p['lobby']}`")
        e.add_field(name="Server", value=f"`{p['server']}`")
        e.add_field(name="Server group", value=f"`{p['group']}`")
        if p["group"] in TEST_GROUPS:
            e.add_field(name="🧪 Note", inline=False,
                        value=f"Groups ending in {p['group']} are rare; QQ and WQ are most likely Innersloth test servers.")
        e.set_footer(text="Codes on the same server share the middle and last letters.")
        await interaction.response.send_message(embed=e)


async def setup(bot: "EbauBot") -> None:
    await bot.add_cog(Tools(bot))
