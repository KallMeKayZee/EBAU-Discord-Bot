"""The glitch lobby knowledge channels.

Summarized from research shared in the AUGL (Among Us Glitched Lobbies) Discord, mainly by Ahece II, with
the Shields settings blob by frenchfoodman and the player.amogus method by ShurikChap.
"""
from __future__ import annotations

import math

import discord

DOCS_COLOR = 0x1ABC9C
WARN_COLOR = 0xE67E22
CREDIT = ("Research from the AUGL (Among Us Glitched Lobbies) community, mainly Ahece II, with "
          "frenchfoodman and ShurikChap. Summarized here with credit.")


def code_parts(code: str) -> dict[str, str]:
    code = code.strip().upper()
    return {"lobby": code[0:2], "server": code[2:4], "group": code[4:6]}


def xp_to_next(level: int) -> int:
    """XP needed to go from `level` to `level + 1` (formula from the AUGL community)."""
    return math.floor(800 * math.log10(level + 9) + 25 * 1.07 ** (level - 1) - 725)


def xp_between(start: int, end: int) -> int:
    return sum(xp_to_next(n) for n in range(start, end))


def docs_messages() -> list[list[discord.Embed]]:
    """Each inner list is one message (Discord allows 6000 characters per message)."""
    intro = discord.Embed(title="📚 Glitch lobby docs", color=DOCS_COLOR, description=(
        "How lobby codes and servers work, what is known about glitched lobbies, and tools to work with them.\n\n"
        "**Contents**\n"
        "🔤 The anatomy of a code\n🌐 One IP, many codes\n🔬 Observations and hypotheses\n"
        "🧠 How a lobby might become glitched\n🧪 What's the deal with QQ codes?\n"
        "⏱️ Long-lived vs short-lived codes\n📈 XP per level\n📡 Servers to test your ping on\n"
        "🐍 Measure your ping to every glitched lobby\n⚙️ Settings blobs\n\n"
        "Bot tools: `/code ABCDEF` breaks a code down, `/xp` works out XP between levels."))
    intro.set_footer(text=CREDIT)

    anatomy = discord.Embed(title="🔤 The anatomy of a code", color=DOCS_COLOR, description=(
        "Take the code **ABCDEF**:\n\n"
        "**EF** (last two letters): the **server group** (cluster). Most end in F or G; a few end in QQ, RW or WQ. "
        "Different groups don't share IP addresses.\n"
        "**CD** (middle two): the **server** inside that group, from AA to ZZ.\n"
        "**AB** (first two): the **lobby** on that server, from AA to ZZ."))
    one_ip = discord.Embed(title="🌐 One IP, many codes", color=DOCS_COLOR, description=(
        "Pressing **Create Game** sends an HTTPS PUT to `https://matchmaker*.among.us/api/games` (`*` is nothing for "
        "NA, `-eu` or `-as`). The reply names the game server:\n"
        "```json\n{ \"IP\": 3169589162, \"Port\": 22123 }\n```"
        "The IP is a little-endian number. Each IP has 1 to 15 ports open at once (22023, 22123, 22223 …), and each "
        "IP + port pair holds one code.\n\n"
        "**What that shows**\n"
        "• Whether a lobby is glitched depends on one single server inside a cluster.\n"
        "• Servers come in chunks: a whole cluster is scaled up or down for player traffic.\n"
        "• The server that hands out the IP is not the one that runs your game.\n\n"
        "**Why it matters**\n"
        "• With a map of glitched lobbies to IP and port you can build a server list that only returns glitched "
        "servers, so nobody has to reroll codes.\n"
        "• The reply can be changed, so you can keep a code of your choice and use it whenever you want."))

    research = discord.Embed(title="🔬 Observations and hypotheses", color=DOCS_COLOR)
    research.add_field(name="Observation 1: codes rotate", inline=False, value=(
        "On the same IP and port, GGGG turned into EZDG one day and back into GGGG later."))
    research.add_field(name="Hypothesis 1 ❌ false", inline=False, value=(
        "*Glitch codes patch and come back because codes rotate.* A code can stay on the same server and still "
        "patch and unpatch."))
    research.add_field(name="Hypothesis 2 ❌ false", inline=False, value=(
        "*All codes patching at once was caused by the code rotation system.* Short-lived codes patch independently "
        "of rotation."))
    research.add_field(name="Observation 2: server updates", inline=False, value=(
        "The indie cube update and earlier ones confirm one cause: deploying an Among Us server update or patch. "
        "The mechanism that makes a lobby glitched is still unknown."))
    research.add_field(name="Hypothesis 3: fake glitched lobbies", inline=False, value=(
        "A stronger version of a glitched lobby: it doesn't remember your level, and it doesn't level you up either. "
        "Possibly depends on the type of update. Seen on every port of one IP at once."))
    research.add_field(name="Hypothesis 4: port or whole IP", inline=False, value=(
        "Different updates seem to hit a single port or a whole IP. Glitched lobbies sometimes come in bursts "
        "(every port of an IP), other times one lobby on one server."))
    research.add_field(name="Observation 3", inline=False, value=(
        "A glitch code can patch for one person when a lobby ends. How is unknown."))
    research.add_field(name="Open question", inline=False, value=(
        "Can someone force a server to update or crash in a way that makes it glitched?"))

    mechanism = discord.Embed(title="🧠 How a lobby might become glitched", color=DOCS_COLOR, description=(
        "A likely explanation, told as a conversation between the game server and the level database:"))
    mechanism.add_field(name="Normal server", inline=False, value=(
        "Doesn't know you yet → asks the database for your level → caches it → works out your XP → if you level "
        "up, asks the database to add 1 → done."))
    mechanism.add_field(name="Glitched server", inline=False, value=(
        "Asks for your level, but **the request fails** → falls back to treating you as a brand new **level 1** "
        "player → works out XP as if you were level 1 → asks the database to add 1, which **works**. Level 1 only "
        "needs 100 XP, so you level up almost every match. This is what the Auto Farm's glitch lobbies use."))
    mechanism.add_field(name="Fake glitched server", inline=False, value=(
        "Same as glitched, but the **\"add 1\" request fails too**, so you never level up."))

    qq = discord.Embed(title="🧪 What's the deal with QQ codes?", color=DOCS_COLOR, description=(
        "Codes ending in **QQ** (rarely **WQ**) are most likely Innersloth's **test servers**.\n\n"
        "The evidence: an exploit that gave players server-level authority leaked into a public mod menu. A day or "
        "two later, only the QQ and WQ servers had it patched while Innersloth said a fix was coming, so the fix was "
        "apparently tested there live. The patch then went to every server except QQ (kept as a fallback), and "
        "four days later it was everywhere."))
    lived = discord.Embed(title="⏱️ Long-lived vs short-lived codes", color=DOCS_COLOR, description=(
        "Glitched lobbies show up most between **18:00 and 20:00 UTC**, possibly when Innersloth pushes updates.\n\n"
        "**Long-lived codes** pile up over time and only go away when the code switches to another one on the same "
        "IP. They can last more than a week.\n\n"
        "**Short-lived codes** patch through a different mechanism that only appeared with the 2025 wave of glitch "
        "patches, which is why their number goes up and down all the time."))

    xp = discord.Embed(title="📈 XP per level", color=DOCS_COLOR, description=(
        "XP needed to go from level **N** to **N + 1** (formula from the AUGL community):\n"
        "```\nfloor( 800 · log10(N + 9) + 25 · 1.07^(N − 1) − 725 )\n```"
        "Add these up for the total between two levels. There's no simple inverse, so use a table.\n\n"
        f"Level 1 → 2 needs **{xp_to_next(1)} XP**, which is why a glitched lobby that treats you as level 1 levels "
        f"you up with a ~100 XP match. For comparison: level 100 → 101 needs {xp_to_next(100):,} XP and "
        f"level 1000 → 1001 needs {xp_to_next(1000):,} XP.\n\nTry `/xp` in the bot channel."))

    servers = discord.Embed(title="📡 Innersloth servers to test your ping on", color=DOCS_COLOR, description=(
        "```\nNA  San Francisco  74.207.246.69\nNA  San Jose       172.240.144.137\nNA  Dallas         198.89.44.12\n"
        "NA  St Louis       192.155.97.13\nNA  Chicago        170.23.113.137\nNA  Washington     66.242.3.146\n\n"
        "EU  London         176.58.105.147\nEU  Netherlands    170.23.250.140\nEU  Luxembourg     170.23.236.212\n"
        "EU  Germany        92.205.37.30    (offline)\n\nAS  Singapore      213.179.200.72\n"
        "AS  Hong Kong      156.59.199.234\nAS  Shizuoka       156.59.26.234\nAS  Tokyo          129.227.54.118\n"
        "AS  Dallas         209.192.163.142\n```"))
    servers.add_field(name="Converting IP formats", inline=False, value=(
        "The game uses little-endian decimal IPs. In Python:\n"
        "```py\nimport socket, struct\nsocket.inet_ntoa(struct.pack('<I', 3169589162))     # -> dotted\n"
        "struct.unpack('<I', socket.inet_aton('176.58.108.61'))[0]  # -> decimal\n```"
        "Or in CyberChef: [dotted → decimal](https://gchq.github.io/CyberChef/#recipe=Change_IP_format('Dotted%20"
        "Decimal','Hex')Swap_endianness('Hex',4,true)Change_IP_format('Hex','Decimal')) · "
        "[decimal → dotted](https://gchq.github.io/CyberChef/#recipe=Change_IP_format('Decimal','Hex')"
        "Swap_endianness('Hex',4,true)Change_IP_format('Hex','Dotted%20Decimal'))"))

    script = discord.Embed(title="🐍 Measure your ping to every glitched lobby", color=DOCS_COLOR, description=(
        "Pings every server in AUGL's live glitched-lobby list and ranks them (Python 3, no extra packages):\n"
        "```py\n"
        "import json, platform, re, socket, struct, subprocess, urllib.request\n"
        "from concurrent.futures import ThreadPoolExecutor\n\n"
        "URL = \"https://api.augl.net/v1/glitched.json\"\nCOUNT, TIMEOUT, WORKERS = 20, 2, 20\n\n"
        "if platform.system() == \"Windows\":\n"
        "    PING = [\"ping\", \"-n\", str(COUNT), \"-w\", str(TIMEOUT * 1000)]\nelse:\n"
        "    PING = [\"ping\", \"-c\", str(COUNT), \"-W\", str(TIMEOUT)]\n\n"
        "def ping(ip):\n"
        "    out = subprocess.run(PING + [ip], capture_output=True, text=True).stdout\n"
        "    return [float(t) for t in re.findall(r\"time[=<]\\s*([\\d.]+)\", out)]\n\n"
        "req = urllib.request.Request(URL, headers={\"User-Agent\": \"Mozilla/5.0\"})\n"
        "servers = json.load(urllib.request.urlopen(req, timeout=15))\n"
        "hosts = {}\nfor s in servers:\n"
        "    ip = socket.inet_ntoa(struct.pack(\"<I\", s[\"Ip\"]))\n"
        "    hosts.setdefault(ip, []).append(s[\"code\"])\n\n"
        "with ThreadPoolExecutor(WORKERS) as pool:\n    results = pool.map(ping, hosts)\n\n"
        "avg = lambda t: sum(t) / len(t) if t else float(\"inf\")\n"
        "ranked = sorted(zip(hosts.items(), results), key=lambda r: avg(r[1]))\n"
        "for rank, ((ip, codes), t) in enumerate(ranked, 1):\n"
        "    stats = f\"{len(t)}/{COUNT}  min {min(t):.0f}ms  avg {avg(t):.0f}ms\" if t else \"dormant\"\n"
        "    print(f\"{rank:>2}. {ip:<16} {stats:<32} {' '.join(codes)}\")\n"
        "```"
        "On macOS the timeout is in milliseconds, not seconds."))
    script.set_footer(text="Script by Ahece II (AUGL). The list comes from api.augl.net.")

    blobs = discord.Embed(title="⚙️ Settings blobs", color=DOCS_COLOR, description=(
        "Game settings shared as one text blob. Paste it with a mod that can import settings.\n\n"
        "**Shields** (by frenchfoodman)\n"
        "```\nC4wAAAEAZA8AAQAAAAAAQEDAgFhJwIBYSW8SgzpWRWLSApZJAQAAAAAADwAAAAAAAQEBAAMKBQAAAAMAAAEA/wIAAAACAAAAAAQAD2QDAAAA"
        "CgEDAA9kAgAAAAAJAAAAAgAAAFoKAAAAAwAAAAAACAAAAAIAAAAADAAAAAEAAAASAA9kAQAAAxMAAAABAAAA\n```"
        "Have a game mode to add? Post it in the glitched-lobbies channel and a moderator will add it here."))

    return [[intro], [anatomy, one_ip], [research], [mechanism, qq, lived], [xp], [servers], [script], [blobs]]


def workaround_messages() -> list[list[discord.Embed]]:
    disclaimer = discord.Embed(title="⚠️ Disclaimer", color=WARN_COLOR, description=(
        "Innersloth considers some of these unfair or undesirable. You use them at your own risk; the EBAU team is "
        "not responsible for what happens to your account."))
    disconnect = discord.Embed(title="📵 Reset the disconnect penalty (ban points)", color=WARN_COLOR, description=(
        "Leaving games builds up \"ban points\" and blocks you from playing for a while. Three ways to reset them:"))
    disconnect.add_field(name="Option 1 (easiest): a mod menu", inline=False, value=(
        "Many free mod menus block ban points by default. Not possible on iPhone without heavy sideloading, so use "
        "option 2 there."))
    disconnect.add_field(name="Option 2: the system clock", inline=False, value=(
        "Set the date and time to manual.\n"
        "**Method 1:** move the clock **one day ahead**, press Online, enter a lobby, close the game and set the time "
        "back to normal.\n"
        "**Method 2** (if method 1 fails): move the clock **one day back**, press Online, enter a lobby and set the "
        "time back to normal while still in the lobby. Play until the level screen, then leave or continue."))
    disconnect.add_field(name="Option 3: edit player.amogus (by ShurikChap)", inline=False, value=(
        "1. Close Among Us.\n"
        "2. Open the file. **Steam, Epic, itch:** press Win + R and paste "
        "`%AppData%\\..\\LocalLow\\Innersloth\\Among Us\\player.amogus`, then open it with a text editor. "
        "**Android:** it's next to `regionInfo.json`.\n"
        "3. Find `\"ban\"` and clear its value so it reads `\"ban\": \"\",`\n"
        "4. Save and start Among Us again."))
    decrypt = discord.Embed(title="🔐 Decrypting player.amogus", color=WARN_COLOR, description=(
        "The `age`, `store`, `ads` and `ban` fields are base64 text XOR'd with the bytes 0, 1, 2 … 211 "
        "(about the weakest encryption possible):\n"
        "```py\nimport base64\n\ndef xor(cipher64):\n    key = bytes(range(212))\n"
        "    cipher = base64.b64decode(cipher64)\n    return bytes(a ^ b for a, b in zip(cipher, key))\n```"))
    decrypt.set_footer(text=CREDIT)
    return [[disclaimer], [disconnect, decrypt]]
