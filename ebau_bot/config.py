"""Settings that come from the environment (or a local secrets file), never from the code.

Everything an admin changes at runtime (which channel, which notifications) lives in the database instead,
see db.py and the /github settings command.
"""
from __future__ import annotations

import ctypes
import logging
import os
import sys
from pathlib import Path

log = logging.getLogger("ebau.config")

ROOT = Path(__file__).resolve().parent.parent


def _load_dotenv(path: Path) -> None:
    """KEY=value lines from a .env file (for hosting panels without environment variables). Real env vars win."""
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        value = value.strip().strip('"').strip("'")
        if key.strip() and value:
            os.environ.setdefault(key.strip(), value)


_load_dotenv(ROOT / ".env")
DATA_DIR = Path(os.environ.get("EBAU_DATA_DIR", ROOT / "data")).resolve()
ASSETS_DIR = ROOT / "assets"

# The official EBAU repository. Admins can point the bot at another one with /github settings repo:...
DEFAULT_REPO = os.environ.get("EBAU_GITHUB_REPO", "KallMeKayZee/Even-BETTER-Among-Us")

# Optional: limit the bot to one server
GUILD_ID = int(os.environ["EBAU_GUILD_ID"]) if os.environ.get("EBAU_GUILD_ID", "").isdigit() else None

# Optional GitHub token. Not needed for a public repository: without it the bot polls less often
# (GitHub allows 60 unauthenticated requests an hour). A fine-grained token with read access to the
# repository raises that to 5,000; "Issues: write" also lets staff turn bug reports into GitHub issues.
GITHUB_TOKEN = os.environ.get("GITHUB_TOKEN") or None

# Optional GitHub webhook (real-time updates on a host with a public URL). The secret verifies every
# delivery (HMAC SHA-256); without a secret the webhook server is not started at all.
WEBHOOK_SECRET = os.environ.get("GITHUB_WEBHOOK_SECRET") or None
WEBHOOK_PORT = int(os.environ.get("PORT", os.environ.get("EBAU_WEBHOOK_PORT", "8080")))
WEBHOOK_PATH = os.environ.get("EBAU_WEBHOOK_PATH", "/github/webhook")

TOKEN_FILE = DATA_DIR / "discord-token.dpapi"


def _dpapi(data: bytes, protect: bool) -> bytes:
    """Encrypt or decrypt with Windows DPAPI (only this Windows user on this PC can decrypt)."""

    class Blob(ctypes.Structure):
        _fields_ = [("cbData", ctypes.c_uint32), ("pbData", ctypes.POINTER(ctypes.c_char))]

    buf = ctypes.create_string_buffer(data, len(data))
    blob_in = Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    blob_out = Blob()
    crypt32 = ctypes.windll.crypt32  # type: ignore[attr-defined]
    fn = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    if not fn(ctypes.byref(blob_in), None, None, None, None, 0x1, ctypes.byref(blob_out)):
        raise OSError("DPAPI call failed")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(blob_out.pbData)  # type: ignore[attr-defined]


def save_token_dpapi(token: str) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    TOKEN_FILE.write_bytes(_dpapi(token.strip().encode(), protect=True))


def discord_token() -> str:
    """DISCORD_TOKEN from the environment (cloud hosts), else the DPAPI-encrypted file (this PC)."""
    token = os.environ.get("DISCORD_TOKEN", "").strip()
    if token:
        return token
    if sys.platform == "win32" and TOKEN_FILE.exists():
        return _dpapi(TOKEN_FILE.read_bytes(), protect=False).decode()
    raise SystemExit(
        "No Discord bot token. Set the DISCORD_TOKEN environment variable (or put DISCORD_TOKEN=... in a .env file "
        "next to requirements.txt), "
        "or on Windows run:  python -m ebau_bot set-token"
    )
