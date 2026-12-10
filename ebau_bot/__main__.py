"""Start the bot:  python -m ebau_bot            (run)
                 python -m ebau_bot set-token  (Windows: save the bot token encrypted for this user)
                 python -m ebau_bot invite <application id>  (print the link that adds the bot to a server)
"""
from __future__ import annotations

import getpass
import logging
import sys
from logging.handlers import RotatingFileHandler

from . import config

INVITE_PERMISSIONS = 8  # Administrator: the setup creates roles, channels, AutoMod rules and panels


def setup_logging() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # Windows consoles default to cp1252
        except (AttributeError, ValueError):
            pass
    (config.DATA_DIR / "logs").mkdir(parents=True, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s")
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    console = logging.StreamHandler(sys.stdout)
    console.setFormatter(fmt)
    root.addHandler(console)
    file = RotatingFileHandler(config.DATA_DIR / "logs" / "bot.log", maxBytes=2_000_000, backupCount=5, encoding="utf-8")
    file.setFormatter(fmt)
    root.addHandler(file)
    logging.getLogger("discord.http").setLevel(logging.WARNING)



def _read_clipboard() -> str:
    import subprocess
    out = subprocess.run(["powershell", "-NoProfile", "-Command", "Get-Clipboard -Raw"],
                         capture_output=True, text=True, timeout=15)
    return (out.stdout or "").strip()


def _clear_clipboard() -> None:
    import subprocess
    subprocess.run(["powershell", "-NoProfile", "-Command", "Set-Clipboard -Value ' '"],
                   capture_output=True, timeout=15)


def main(argv: list[str]) -> None:
    cmd = argv[1] if len(argv) > 1 else "run"
    if cmd == "set-token":
        if sys.platform != "win32":
            sys.exit("set-token is for Windows. On a host, set the DISCORD_TOKEN environment variable instead.")
        try:
            from .token_dialog import run as token_dialog
            ok = token_dialog()
        except ImportError:
            ok = None
        if ok is not None:
            print("Token saved." if ok else "Closed without saving.")
            return
        token = getpass.getpass("Paste the bot token (it stays hidden) and press Enter: ").strip()
        if len(token) < 50 or token.count(".") != 2:
            sys.exit("That doesn't look like a bot token. Nothing was saved.")
        config.save_token_dpapi(token)
        print(f"Saved, encrypted for this Windows user: {config.TOKEN_FILE}")
        return
    if cmd == "invite":
        if len(argv) < 3 or not argv[2].isdigit():
            sys.exit("Usage: python -m ebau_bot invite <application id>")
        print(f"https://discord.com/oauth2/authorize?client_id={argv[2]}&permissions={INVITE_PERMISSIONS}"
              "&integration_type=0&scope=bot+applications.commands")
        return
    if cmd != "run":
        sys.exit(__doc__)
    setup_logging()
    from .bot import EbauBot
    bot = EbauBot()
    bot.run(config.discord_token(), log_handler=None)


if __name__ == "__main__":
    main(sys.argv)
