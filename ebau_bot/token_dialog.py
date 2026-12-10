"""Small Windows pop-up for saving the bot token (Ctrl+V works in it)."""
from __future__ import annotations

import re
import tkinter as tk
from tkinter import messagebox

from . import config

TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{20,}$")


def clean(raw: str) -> str:
    t = raw.strip().strip('"').strip("'").strip()
    if t.lower().startswith("bot "):
        t = t[4:].strip()
    return t


def run() -> bool:
    root = tk.Tk()
    root.title("EBAU Bot - save token")
    root.attributes("-topmost", True)
    root.resizable(False, False)
    saved = {"ok": False}

    tk.Label(root, text="Paste the bot token (Ctrl+V), then click Save.", padx=12, pady=8).pack()
    entry = tk.Entry(root, show="•", width=60)
    entry.pack(padx=12)
    entry.focus_force()

    def paste_clipboard() -> None:
        try:
            entry.delete(0, tk.END)
            entry.insert(0, root.clipboard_get())
        except tk.TclError:
            messagebox.showwarning("EBAU Bot", "Your clipboard is empty. Click Copy in the Developer Portal first.")

    def save(_event=None) -> None:
        token = clean(entry.get())
        if not TOKEN_RE.match(token):
            messagebox.showerror(
                "EBAU Bot",
                f"That doesn't look like a bot token ({len(token)} characters).\n\n"
                "In the Developer Portal: Bot → Reset Token → Copy, then paste here.",
            )
            return
        config.save_token_dpapi(token)
        try:
            root.clipboard_clear()
            root.clipboard_append(" ")
        except tk.TclError:
            pass
        saved["ok"] = True
        messagebox.showinfo("EBAU Bot", "Saved! The token is stored encrypted for this Windows user.")
        root.destroy()

    row = tk.Frame(root, pady=10)
    row.pack()
    tk.Button(row, text="Paste from clipboard", command=paste_clipboard, width=20).pack(side=tk.LEFT, padx=6)
    tk.Button(row, text="Save", command=save, width=12).pack(side=tk.LEFT, padx=6)
    entry.bind("<Return>", save)
    root.mainloop()
    return saved["ok"]
