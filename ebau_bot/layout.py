"""The EBAU server blueprint: roles, categories, channels, permissions, forum tags and AutoMod.

The builder (cogs/setup_cog.py) makes the server match this, and can be run again at any time:
it creates what is missing, fixes what drifted, and never deletes anything it did not make.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import discord

REPO_URL = "https://github.com/KallMeKayZee/Even-BETTER-Among-Us"
RELEASES_URL = REPO_URL + "/releases"
ISSUES_URL = REPO_URL + "/issues"
BRAND = 0x2ECC71  # EBAU green


@dataclass
class RoleSpec:
    key: str
    name: str
    color: int = 0
    hoist: bool = False
    mentionable: bool = False
    perms: discord.Permissions = field(default_factory=discord.Permissions.none)


P = discord.Permissions

ROLES: list[RoleSpec] = [  # top to bottom
    RoleSpec("developer", "Developer", 0x2ECC71, True, False, P(administrator=True)),
    RoleSpec("moderator", "Moderator", 0x3498DB, True, False,
             P(kick_members=True, ban_members=True, moderate_members=True, manage_messages=True, manage_threads=True,
               manage_nicknames=True, view_audit_log=True, mute_members=True, move_members=True, deafen_members=True)),
    RoleSpec("tester", "Tester", 0xE67E22, True),
    RoleSpec("testing", "Testing", 0xE91E63, False, True),  # pingable: sees the testing channel
    RoleSpec("contributor", "Contributor", 0x9B59B6, True),
    RoleSpec("first100", "🏅 First 100", 0xF39C12, True),
    RoleSpec("member", "Member", 0x99AAB5),
    RoleSpec("release_ping", "📣 Release Ping"),
    RoleSpec("dev_ping", "🔧 Dev Updates"),
    RoleSpec("event_ping", "📢 Announcements Ping"),
    RoleSpec("steam", "Steam"),
    RoleSpec("epic", "Epic Games"),
    RoleSpec("msstore", "Microsoft Store"),
    RoleSpec("mobile", "Mobile"),
    RoleSpec("console", "Console"),
    RoleSpec("farmer", "🌾 Auto Farmer", 0xF1C40F),
    RoleSpec("glitch", "⚡ Glitch Hunter", 0x1ABC9C),
    RoleSpec("lang_en", "🇬🇧 English"),
    RoleSpec("lang_es", "🇪🇸 Español"),
    RoleSpec("lang_pt", "🇧🇷 Português"),
    RoleSpec("lang_ru", "🇷🇺 Русский"),
    RoleSpec("lang_fr", "🇫🇷 Français"),
]
STAFF_ROLE_KEYS = ("developer", "moderator")

# Base permissions for @everyone (channel overwrites decide what they can see)
EVERYONE_PERMS = P(view_channel=True, read_message_history=True, send_messages=True, send_messages_in_threads=True,
                   add_reactions=True, embed_links=True, attach_files=True, use_external_emojis=True,
                   use_external_stickers=True, use_application_commands=True, connect=True, speak=True, stream=True,
                   use_voice_activation=True, change_nickname=True, create_instant_invite=True, create_public_threads=True)

# Permission presets for channels: {role key or "everyone": (allow kwargs, deny kwargs)}
RO = dict(send_messages=False, send_messages_in_threads=False, create_public_threads=False, create_private_threads=False,
          add_reactions=False)
# Who gets in: Discord's own join flow does the gating. New members answer the onboarding questions and must
# accept the rules (rules screening) before they can talk, so public channels are simply open to @everyone.
PRESETS: dict[str, dict[str, tuple[dict, dict]]] = {
    # visible to everyone, nobody but staff writes
    "public_readonly": {"everyone": ({"view_channel": True}, RO)},
    # visible to everyone, everyone chats (once they accepted the rules)
    "public_chat": {"everyone": ({"view_channel": True}, {})},
    # forum: everyone makes posts and replies
    "forum_posts": {"everyone": ({"view_channel": True, "send_messages": True, "send_messages_in_threads": True}, {})},
    # forum: only the bot makes posts (from the /bug and /suggest forms); everyone replies
    "forum_bot_posts": {"everyone": ({"view_channel": True, "send_messages_in_threads": True},
                                     {"send_messages": False, "create_public_threads": False,
                                      "create_private_threads": False})},
    # ticket panel: read only; the bot opens private threads here and adds the member
    "tickets": {"everyone": ({"view_channel": True, "send_messages_in_threads": True},
                             {"send_messages": False, "create_public_threads": False, "create_private_threads": False,
                              "add_reactions": False})},
    # the bot trap: open to everyone on purpose
    "honeypot": {"everyone": ({"view_channel": True, "send_messages": True}, {"attach_files": False,
                                                                             "create_public_threads": False})},
    "testers": {"everyone": ({}, {"view_channel": True}), "tester": ({"view_channel": True}, {}),
                "testing": ({"view_channel": True}, {}), "moderator": ({"view_channel": True}, {})},
    "staff": {"everyone": ({}, {"view_channel": True}), "moderator": ({"view_channel": True}, {})},
    "staff_readonly": {"everyone": ({}, {"view_channel": True}), "moderator": ({"view_channel": True}, RO)},
    "voice": {"everyone": ({"view_channel": True, "connect": True}, {})},
}
# old preset names still used in places
PRESETS["public_member_chat"] = PRESETS["public_chat"]
PRESETS["member_chat"] = PRESETS["public_chat"]
PRESETS["member_readonly"] = PRESETS["public_readonly"]
PRESETS["forum_member_posts"] = PRESETS["forum_posts"]
PRESETS["voice_member"] = PRESETS["voice"]
# chat channels that /lockdown closes
LOCKDOWN_KEYS = ("hello", "general", "glitched", "lobby_codes", "media", "bot_cmds")


@dataclass
class ChannelSpec:
    key: str
    name: str
    kind: str = "text"            # text | news | forum | voice
    preset: str = "member_chat"
    topic: str = ""
    slowmode: int = 0
    tags: list[tuple[str, str]] = field(default_factory=list)   # forum tags (emoji, name)


@dataclass
class CategorySpec:
    key: str
    name: str
    preset: str
    channels: list[ChannelSpec]


BUG_TAGS = [("🆕", "New"), ("✅", "Confirmed"), ("🔧", "In progress"), ("🎉", "Fixed"), ("🔁", "Duplicate"),
            ("❔", "Can't reproduce"), ("🚫", "Won't fix")]
IDEA_TAGS = [("🕐", "Pending"), ("👀", "Under review"), ("📌", "Planned"), ("🎉", "Implemented"), ("🚫", "Declined")]
PRIORITY_TAG = ("⭐", "Priority")   # suggestions from First 100 members
FIRST_100_LIMIT = 100
SUPPORT_TAGS = [("📥", "Install"), ("🌾", "Auto Farm"), ("💥", "Crash"), ("⚡", "Glitched lobby"), ("🖥️", "EBAU Switch"),
                ("❓", "Other"), ("✅", "Solved")]

# The bot trap sits above every category, so it is the first channel a spam bot sees.
HONEYPOT = ChannelSpec("honeypot", "🚫│do-not-text-here", preset="honeypot",
                       topic="⚠️ DO NOT SEND MESSAGES HERE. Anything posted here gets you removed automatically. "
                             "This channel catches spam bots and hacked accounts.")

CATEGORIES: list[CategorySpec] = [
    CategorySpec("start", "❗ Start Here ❗", "public_readonly", [
        ChannelSpec("read_first", "📌│read-here-first", preset="public_readonly",
                    topic="Start here: what EBAU is and where everything is."),
        ChannelSpec("rules", "📜│rules", preset="public_readonly", topic="Rules of the Even BETTER Among Us server."),
        ChannelSpec("roles", "🎭│roles", preset="public_readonly",
                    topic="Change your pings, platform and languages any time (you picked them when you joined)."),
        ChannelSpec("announcements", "📢│announcements", kind="news", preset="public_readonly",
                    topic="New EBAU versions and server news. Follow this channel to get it in your own server."),
        ChannelSpec("hello", "👋│hello", preset="public_member_chat", topic="Say hi! New members are welcomed here."),
    ]),
    CategorySpec("ebau", "📦 Even BETTER Among Us 📦", "member_readonly", [
        ChannelSpec("download", "⬇️│download", preset="member_readonly",
                    topic="The newest EBAU version, always up to date from GitHub."),
        ChannelSpec("install", "📖│install-guide", preset="member_readonly", topic="How to install, update and turn EBAU off."),
        ChannelSpec("farm_guide", "🌾│auto-farm-guide", preset="member_readonly", topic="How to use the Auto Farm, also overnight."),
        ChannelSpec("faq", "❓│faq", preset="member_readonly", topic="Answers to common questions."),
    ]),
    CategorySpec("help", "🆘 Help & Feedback 🆘", "member_readonly", [
        ChannelSpec("report_here", "📝│report-here", preset="member_readonly",
                    topic="Buttons to report a bug, suggest a feature or ask for help."),
        ChannelSpec("bugs", "🐛│bug-reports", kind="forum", preset="forum_bot_posts", tags=BUG_TAGS,
                    topic="Bug reports. Make one with the button in #📝│report-here or /bug, then add logs and "
                          "screenshots in the post."),
        ChannelSpec("ideas", "💡│suggestions", kind="forum", preset="forum_bot_posts", tags=IDEA_TAGS + [PRIORITY_TAG],
                    topic="Feature ideas. Make one with the button in #📝│report-here or /suggest, and vote with the "
                          "buttons."),
        ChannelSpec("support", "🙋│support", kind="forum", preset="forum_member_posts", tags=SUPPORT_TAGS,
                    topic="Ask for help here. One post per problem; say your EBAU version and store "
                          "(Steam, Epic, Microsoft Store) and attach BepInEx/LogOutput.log."),
        ChannelSpec("tickets", "🎫│contact-staff", preset="tickets",
                    topic="Need a moderator in private (a report about a member, an appeal, something sensitive)? "
                          "Press the button: it opens a private thread only you and staff can see."),
    ]),
    CategorySpec("knowledge", "📚 Glitch Lobby Knowledge 📚", "public_readonly", [
        ChannelSpec("docs", "📚│glitch-lobby-docs", preset="public_readonly",
                    topic="How lobby codes, servers and glitched lobbies work, with data and tools. "
                          "Research credit: the AUGL community."),
        ChannelSpec("workarounds", "🔀│workarounds", preset="public_readonly",
                    topic="Fixes for common Among Us annoyances. Read the disclaimer first."),
    ]),
    CategorySpec("community", "💬 Community 💬", "member_chat", [
        ChannelSpec("general", "💬│general", topic="Chat about anything (Among Us related or not). Keep it friendly."),
        ChannelSpec("glitched", "⚡│glitched-lobbies",
                    topic="Glitched lobbies: what works, which regions, what changed. Read #❓│faq first."),
        ChannelSpec("lobby_codes", "🎮│lobby-codes", slowmode=10,
                    topic="Post lobby codes and look for players. Codes only, chat in #💬│general."),
        ChannelSpec("media", "🖼️│clips-and-screenshots", topic="Share Among Us clips and screenshots."),
        ChannelSpec("bot_cmds", "🤖│bot-commands",
                    topic="Use bot commands here: /ebau, /xp, /code, /bug, /suggest, /help."),
        ChannelSpec("voice1", "🔊 Voice 1", kind="voice", preset="voice_member"),
        ChannelSpec("voice2", "🔊 Voice 2", kind="voice", preset="voice_member"),
    ]),
    CategorySpec("dev", "🐙 Development 🐙", "member_readonly", [
        ChannelSpec("github", "🐙│github-updates", preset="member_readonly",
                    topic="Automatic updates from GitHub: releases, commits, pull requests, issues and milestones."),
        ChannelSpec("testing", "🧪│testing", preset="testers", topic="Testers only: try builds before they are released."),
    ]),
    CategorySpec("staff", "🛡️ Staff 🛡️", "staff", [
        ChannelSpec("staff_chat", "🛡️│staff-chat", preset="staff"),
        ChannelSpec("mod_log", "📋│mod-log", preset="staff_readonly",
                    topic="Joins, leaves, deleted and edited messages, report status changes and AutoMod alerts."),
        ChannelSpec("bot_log", "🤖│bot-log", preset="staff_readonly", topic="Bot errors and GitHub sync problems."),
    ]),
]

SELF_ROLES = [  # (section, role key, emoji, label)
    ("Notifications", "release_ping", "📣", "Release Ping"),
    ("Notifications", "dev_ping", "🔧", "Dev Updates"),
    ("Notifications", "event_ping", "📢", "Announcements"),
    ("Notifications", "testing", "🧪", "Testing"),
    ("Platform", "steam", "🕹️", "Steam"),
    ("Platform", "epic", "🟦", "Epic Games"),
    ("Platform", "msstore", "🪟", "Microsoft Store"),
    ("Platform", "mobile", "📱", "Mobile"),
    ("Platform", "console", "🎮", "Console"),
    ("Extras", "farmer", "🌾", "Auto Farmer"),
    ("Extras", "glitch", "⚡", "Glitch Hunter"),
    ("Language", "lang_en", "🇬🇧", "English"),
    ("Language", "lang_es", "🇪🇸", "Español"),
    ("Language", "lang_pt", "🇧🇷", "Português"),
    ("Language", "lang_ru", "🇷🇺", "Русский"),
    ("Language", "lang_fr", "🇫🇷", "Français"),
]

INVITE_REGEX = r"(discord\.gg|discord(app)?\.com/invite|dsc\.gg)/\S+"


def welcome_embed() -> discord.Embed:
    e = discord.Embed(
        title="Welcome to Even BETTER Among Us",
        color=BRAND,
        description=(
            "**Even BETTER Among Us (EBAU)** is a customized build of "
            "[BetterAmongUs](https://github.com/D1GQ/BetterAmongUs) for Among Us on PC. It keeps everything BAU does "
            "and adds more outfit presets, the **Auto Farm** that farms XP and beans by itself in lobbies you host "
            "alone (with routines you build from blocks), a **Spoof IP** region, a Game Summary tab, a lobby timer, "
            "`/scan`, and **CustomRoleTimers** for exact cooldowns and crew vision.\n\n"
            "This is the official server for the mod: downloads, help, bug reports, ideas and development updates."
        ),
    )
    e.add_field(name="Get started", inline=False, value=(
        "1. Download the newest version in <#{download}> and follow <#{install}>.\n"
        "2. Stuck? Post in <#{support}>. Found a bug or have an idea? Use <#{report_here}>.\n"
        "3. Change the roles you picked when you joined in <#{roles}>.\n"
        "4. Curious how glitched lobbies work? Read <#{docs}>."
    ))
    e.add_field(name="🏅 First 100 members", inline=False, value=(
        "The first 100 members get the exclusive **🏅 First 100** role for good, and their suggestions are marked "
        "**⭐ Priority** so the developers look at them first."))
    e.add_field(name="⚠️ Never post in the top channel", inline=False, value=(
        "<#{honeypot}> is a trap for spam bots and hacked accounts. Anything posted there gets the sender removed "
        "automatically."))
    e.add_field(name="Links", inline=False, value=(
        f"[GitHub]({REPO_URL}) · [Releases]({RELEASES_URL}) · [Changelog]({REPO_URL}/blob/main/CHANGELOG.md)"
    ))
    e.set_footer(text="Unofficial fan-made mod. Not affiliated with Innersloth LLC or the BetterAmongUs team.")
    return e


RULES = [
    ("Be respectful", "No harassment, hate speech, slurs, threats or personal attacks. Disagree with ideas, not people."),
    ("Keep it safe for everyone", "No NSFW, gore or shock content, in messages, names or avatars."),
    ("No spam or advertising", "No mass pings, floods, self-promotion or server invites without staff approval."),
    ("Use the right channel", "Help goes in the support forum, bugs and ideas through the buttons in report-here, "
                              "lobby codes in lobby-codes."),
    ("Don't ruin other people's games", "EBAU's tools are for your own lobbies. Don't use them to grief, crash or "
                                        "harass players in public games."),
    ("No selling", "No selling or trading accounts, levels, cosmetics or mod access."),
    ("No cheats or malware", "Don't share cheats, cracked software, token grabbers or suspicious downloads. "
                             "Get EBAU only from the official GitHub."),
    ("Use EBAU at your own risk", "It's unofficial. The Auto Farm relies on server bugs and plays real games on your "
                                  "account; Innersloth can act against that. Use an account you can afford to lose."),
    ("Follow Discord's rules", "[Terms of Service](https://discord.com/terms) and "
                               "[Community Guidelines](https://discord.com/guidelines) apply here."),
    ("Staff have the final say", "If a moderator asks you to stop, stop. Questions about a decision go to a staff "
                                 "member in private."),
]


def rules_embed() -> discord.Embed:
    e = discord.Embed(title="📜 Server rules", color=BRAND)
    e.description = "\n".join(f"**{i}. {t}**\n{d}\n" for i, (t, d) in enumerate(RULES, 1))
    e.set_footer(text="You agreed to these when you joined. Breaking them can get you a warning, a timeout, a kick "
                      "or a ban (3 warnings = an automatic 1-hour timeout).")
    return e


def install_embeds() -> list[discord.Embed]:
    a = discord.Embed(title="📖 Installing Even BETTER Among Us", color=BRAND, description=(
        "One zip has everything (the BepInEx loader and the original BetterAmongUs files are bundled), so nothing "
        "else has to be downloaded. Windows only."))
    a.add_field(name="1. Download", inline=False, value=(
        f"Get `Even-BETTER-Among-Us-vX.Y.Z.zip` (the newest) from <#{{download}}> or the [Releases page]({RELEASES_URL}) "
        "and extract it **anywhere except** the game folder."))
    a.add_field(name="2. Install", inline=False, value=(
        "**Close Among Us**, right-click `Install-EvenBetter.ps1` and choose **Run with PowerShell**. It finds Among Us "
        "on Steam, Epic Games or the Xbox app by itself, backs up your current `BetterAmongUs.dll`, keeps your "
        "`BepInEx.cfg` and copies everything in."))
    a.add_field(name="3. Start the game", inline=False, value=(
        "Start it from its launcher. The first start is slower while BepInEx prepares. A console window says "
        "`EVEN BETTER AMONG US` and the main menu shows **EvenBAU** with the version."))
    a.add_field(name="Guides per store", inline=False, value=(
        f"[Steam]({REPO_URL}/blob/main/docs/install/steam.md) (tested) · "
        f"[Epic Games]({REPO_URL}/blob/main/docs/install/epic-games.md) · "
        f"[Microsoft Store / Xbox app]({REPO_URL}/blob/main/docs/install/microsoft-store.md)"))
    b = discord.Embed(title="Updating, turning it off, removing it", color=BRAND)
    b.add_field(name="Update", inline=False, value=(
        "Download the new zip and run the installer again. Your settings stay. Already on EBAU? You can also just "
        "replace `BetterAmongUs.dll` and `CustomRoleTimers.dll` in `BepInEx/plugins`."))
    b.add_field(name="Turn EBAU off and on", inline=False, value=(
        "In the `EBAU Switch` folder in your Among Us folder: **EBAU OFF.bat** moves every EBAU file aside so the "
        "game starts vanilla, **EBAU ON.bat** puts them back. Nothing is deleted."))
    b.add_field(name="Don't use BAU's in-game updater", inline=False, value=(
        "It checks the original BetterAmongUs and would replace EBAU. Update from the EBAU releases instead."))
    b.add_field(name="Something wrong?", inline=False, value=(
        "Ask in <#{support}> with your EBAU version, your store and `BepInEx/LogOutput.log` attached."))
    return [a, b]


def farm_embeds() -> list[discord.Embed]:
    a = discord.Embed(title="🌾 The Auto Farm", color=0xF1C40F, description=(
        "Farms XP (and beans) by itself in a lobby you host alone: it earns XP from shield cracks, drains the banked "
        "XP between rounds, and runs whole nights through **routines**. Find it on the **Create Game** screen, just "
        "above CREATE GAME. While the farm is on, **Delete** shows and hides its window; otherwise it stays hidden."))
    a.add_field(name="Quick start", inline=False, value=(
        "1. Press **Auto Farm** on the Create Game screen.\n"
        "2. **RUN** tab: press **Run** on **Automatic Level Farm**. The window gets out of the way and it starts.\n"
        "3. Leave it. A small farm bar in the bottom left shows its progress, with **Menu** and **Stop**."))
    a.add_field(name="The window", inline=False, value=(
        "**LIVE**: bars for cracks a second, turn (or drain) time, level with **+N** levels still to come, and "
        "beans; the routine's phase in colour (🟡 Find lobby, 🔵 Test, 🔴 Farm, ⚪ Drain, 🟣 Retry) and the lobby "
        "card (green with **GLITCHED!** when it pays).\n"
        "**RUN**: your routines, presets and the SPOOF card. **Click a routine** to edit its steps with blocks, "
        "Scratch style, then **Done** and **Run**.\n"
        "**ACTION**, **KEYS** (F8 dead switch, F9 actions, F10 run / stop, F6 don't end round, F5 end round), "
        "**SETUP** and **VISUAL** (24 colour themes)."))
    a.add_field(name="Stop", inline=False, value=(
        "**Stop** ends the routine and takes you back to the main menu, from a lobby or a round, and your real "
        "level shows on the account tab right away (no restart or public lobby needed)."))
    b = discord.Embed(title="Running it overnight", color=0xF1C40F)
    b.add_field(name="Before you sleep", inline=False, value=(
        "• Plug the PC in and leave the lid **open** (closing it sleeps the PC).\n"
        "• Keep **Keep the PC awake** and **Resume after a restart** on (SETUP tab). While a routine runs, the farm "
        "restarts Among Us if it freezes, closes or loses its sign-in, and carries on.\n"
        "• Optional safety net: **EBAU FARM WATCHDOG.bat** in the `EBAU Switch` folder."))
    b.add_field(name="Spoof IP", inline=False, value=(
        "Not farming? Pick **Spoof IP** in the region list, type the **IP** and **PORT**, and the lobbies you make "
        "go to that server."))
    b.add_field(name="Be careful", inline=False, value=(
        "The farm relies on server bugs and plays real games on your account. Innersloth can act against that. "
        "Use an account you can afford to lose."))
    b.add_field(name="Full guide", inline=False, value=f"[docs/AUTO-FARM.md]({REPO_URL}/blob/main/docs/AUTO-FARM.md)")
    return [a, b]


FAQ = [
    ("Is it safe? Can I get banned?", "EBAU is unofficial and used at your own risk. Most of it only changes your own "
     "game, but the Auto Farm relies on server bugs and its PlayStation mode reports a platform you don't play on. "
     "Use an account you can afford to lose for farming."),
    ("Where are my logs?", "In your Among Us folder: `BepInEx/LogOutput.log` (starts over every launch). The Auto "
     "Farm writes its lines there too, as `EBAU Farm`."),
    ("The Auto Farm window is gone", "It only shows while the farm is on: press **Delete**, or **Menu** on the farm "
     "bar. When the farm is off, open it with **Auto Farm** on the Create Game screen."),
    ("My level looks wrong after farming", "Press **Stop** on the Auto Farm (1.18.5+): it goes back to the main "
     "menu and shows your real level on the account tab right away."),
    ("The game stutters when I move the mouse fast", "That's a program on your PC that hooks the mouse, not EBAU. "
     "Run **MOUSE LAG TEST.bat** in the `EBAU Switch` folder, or set your mouse to 250-500 Hz."),
    ("How do I play vanilla for a bit?", "Close the game and run **EBAU OFF.bat** in the `EBAU Switch` folder; "
     "**EBAU ON.bat** brings everything back."),
    ("Does it work on Epic, Microsoft Store, Mac, Android?", "Epic and the Microsoft Store should work but are not "
     "tested yet. Mac, Linux, Android and itch.io are not supported."),
    ("I found a bug / have an idea", "Use the buttons in <#{report_here}>, or `/bug` and `/suggest`. "
     "Developers can turn bug reports into GitHub issues."),
]


def faq_embed() -> discord.Embed:
    e = discord.Embed(title="❓ Frequently asked questions", color=BRAND)
    for q, a in FAQ:
        e.add_field(name=q, value=a, inline=False)
    return e


def roles_embed() -> discord.Embed:
    e = discord.Embed(title="🎭 Pick your roles", color=BRAND, description=(
        "You picked some of these when you joined. Press a button to add the role, press it again to remove it.\n\n"
        "**📣 Release Ping**: pinged when a new EBAU version is released\n"
        "**🔧 Dev Updates**: pinged for development news and test builds\n"
        "**📢 Announcements**: pinged for server announcements and events\n"
        "**🧪 Testing**: early test builds, the private testing channel, and a ping when something is up for testing\n"
        "**Platform**: shows which store you play on, so helpers know\n"
        "**🌾 Auto Farmer**: you use the Auto Farm\n"
        "**⚡ Glitch Hunter**: you hunt glitched lobbies\n"
        "**Language**: languages you speak, so others know who to ask"))
    return e


def report_embed() -> discord.Embed:
    e = discord.Embed(title="📝 Report a bug, suggest a feature, get help", color=BRAND, description=(
        "**🐛 Report a bug**: opens a short form. Your report becomes a post in <#{bugs}> where you can add "
        "screenshots and logs, and the developers mark its status.\n\n"
        "**💡 Suggest a feature**: opens a form. Your idea becomes a post in <#{ideas}> that everyone can vote on.\n\n"
        "**🙋 Get help**: make a post in <#{support}> for install problems and questions.\n\n"
        "Before reporting a bug, update to the newest version in <#{download}>."))
    return e


def github_intro_embed() -> discord.Embed:
    return discord.Embed(title="🐙 GitHub updates", color=0x2B2D31, description=(
        f"Everything that happens on [GitHub]({REPO_URL}) shows up here automatically:\n\n"
        "🚀 **Releases** (gold, with changelog and downloads)\n🔨 **Commits** (bundled per push)\n"
        "🔀 **Pull requests** (opened, merged, closed)\n🐞 **Issues** (opened, closed)\n🏁 **Milestones**\n\n"
        "Want a ping for new versions? Take **📣 Release Ping** in <#{roles}>."))


# ---------------- join flow: onboarding questions and the rules screen ----------------
@dataclass
class Option:
    emoji: str
    title: str
    description: str
    roles: tuple[str, ...] = ()
    channels: tuple[str, ...] = ()


@dataclass
class Question:
    title: str
    options: list[Option]
    required: bool = False
    single_select: bool = False


ONBOARDING: list[Question] = [
    Question("Which platform do you play Among Us on?", required=True, options=[
        Option("🕹️", "Steam", "PC, through Steam", roles=("steam",)),
        Option("🟦", "Epic Games", "PC, through the Epic Games launcher", roles=("epic",)),
        Option("🪟", "Microsoft Store / Xbox app", "PC, through the Xbox app", roles=("msstore",)),
        Option("📱", "Mobile", "Android or iPhone (EBAU itself is PC only)", roles=("mobile",)),
        Option("🎮", "Console", "Xbox, PlayStation or Switch (EBAU itself is PC only)", roles=("console",)),
    ]),
    Question("What brings you here?", required=True, options=[
        Option("📦", "Using EBAU", "Downloads, the install guide and the FAQ",
               channels=("download", "install", "faq")),
        Option("🌾", "Auto farming levels", "The Auto Farm guide", roles=("farmer",), channels=("farm_guide",)),
        Option("⚡", "Glitched lobbies", "Live chat, lobby codes and the research docs", roles=("glitch",),
               channels=("glitched", "lobby_codes", "docs", "workarounds")),
        Option("🛠️", "Helping make EBAU better", "Bug reports, suggestions and GitHub updates",
               channels=("bugs", "ideas", "github")),
        Option("💬", "Just hanging out", "Chat, clips and voice", channels=("media", "voice1", "voice2")),
    ]),
    Question("Which pings do you want?", options=[
        Option("📣", "New EBAU versions", "A ping when a release comes out", roles=("release_ping",)),
        Option("🔧", "Development news", "Test builds and dev updates", roles=("dev_ping",)),
        Option("📢", "Server announcements", "Events and server news", roles=("event_ping",)),
        Option("🧪", "Testing", "Try early builds in the private testing channel", roles=("testing",)),
    ]),
    Question("What languages do you speak?", options=[
        Option("🇬🇧", "English", "English", roles=("lang_en",)),
        Option("🇪🇸", "Español", "Spanish", roles=("lang_es",)),
        Option("🇧🇷", "Português", "Portuguese", roles=("lang_pt",)),
        Option("🇷🇺", "Русский", "Russian", roles=("lang_ru",)),
        Option("🇫🇷", "Français", "French", roles=("lang_fr",)),
    ]),
]
# channels everyone sees no matter what they answer (Discord wants 7+, with 5+ people can talk in)
DEFAULT_CHANNELS = ("honeypot", "read_first", "rules", "roles", "announcements", "hello", "general", "bot_cmds",
                    "download", "faq", "report_here", "support", "tickets")

SCREENING_DESCRIPTION = ("The official server of Even BETTER Among Us. Read and accept the rules to start chatting. "
                         "Never post in #do-not-text-here: it is a trap for spam bots.")

# the onboarding welcome screen (shown in the server's guide and to people browsing it)
WELCOME_CHANNELS = [  # (channel key, emoji, description)
    ("read_first", "📌", "Start here"),
    ("download", "⬇️", "Get the newest version"),
    ("support", "🙋", "Ask for help"),
    ("report_here", "📝", "Report bugs, suggest ideas"),
    ("general", "💬", "Chat with everyone"),
]


def screening_rules() -> list[str]:
    return [f"{t}: {d}"[:300] for t, d in RULES]


def ticket_embed() -> discord.Embed:
    return discord.Embed(title="🎫 Contact the staff", color=BRAND, description=(
        "Press **Open a ticket** to talk to the moderators in private: reporting a member, appealing a punishment, "
        "or anything you don't want to post publicly.\n\n"
        "A private thread opens right here that only you and the staff can see. For help with EBAU itself, use "
        "<#{support}> instead, so others can find the answer too."))


def honeypot_embed() -> discord.Embed:
    return discord.Embed(title="🚫 DO NOT SEND MESSAGES HERE", color=0xED4245, description=(
        "This channel is a trap for **spam bots and hacked accounts**, which post in the first channel they find.\n\n"
        "Anything posted here gets the sender **removed from the server automatically** and their messages from "
        "the last hour deleted.\n\n"
        "If that happened to you because your account was hacked: change your password, turn on 2FA, then rejoin."))
