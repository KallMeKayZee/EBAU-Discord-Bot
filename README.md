# EBAU Discord bot

The bot of the **Even BETTER Among Us** Discord server. One bot does everything the server needs:

- **GitHub updates** from [KallMeKayZee/Even-BETTER-Among-Us](https://github.com/KallMeKayZee/Even-BETTER-Among-Us):
  releases (a large gold embed with changelog, bug fixes and downloads, also copied to #announcements with a ping),
  commits (bundled per push), pull requests (opened, merged, closed), issues (opened, closed) and milestones.
- **Bug reports**: `/bug` or the button in #report-here opens a form; the report becomes a post in the bug forum.
  Staff set its status from a menu under the report, or turn it into a GitHub issue. When that issue is closed on
  GitHub, the Discord post is marked fixed by itself.
- **Suggestions**: `/suggest` or the button opens a form; the idea becomes a forum post with 👍/👎 voting and a
  staff status (Pending, Under review, Planned, Implemented, Declined).
- **Server builder**: `/setup server` creates or repairs every role, channel, permission, forum tag, AutoMod rule
  and info panel. It is safe to run again; it never deletes anything.
- **Join flow**: Discord onboarding questions (platform, why you're here, pings, languages) that give roles and
  channels, plus the rules screen; the bot gives **Member** once the rules are accepted, and **🏅 First 100** to the
  first 100 members, whose suggestions are tagged **⭐ Priority**.
- **Safety**: a `#do-not-text-here` trap at the top that softbans spam bots and hacked accounts, a cross-channel spam
  catcher, a join-raid alarm that pauses invites, verification level Medium, AutoMod, and a mod log.
- **Moderation**: warnings (3 = 1-hour timeout), purge, slowmode, lockdown, and private staff tickets.
- **Glitch lobby docs** (research from the AUGL community, credited) and `/xp`, `/code`.
- Self roles, welcome messages, `/ebau` (newest version and download) and `/help`.

## Commands

| Command | Who | What |
| --- | --- | --- |
| `/ebau` | everyone | Newest release with download buttons |
| `/bug`, `/suggest` | everyone | Report a bug, suggest a feature |
| `/help` | everyone | What the bot can do |
| `/xp`, `/code` | everyone | XP between levels; split a lobby code into lobby, server and group |
| `/warn`, `/warnings`, `/purge`, `/slowmode`, `/lockdown`, `/unlock` | moderators | Moderation (3 warnings = 1-hour timeout) |
| `/clearwarnings`, `/security settings` | Manage Server | Clear warnings; bot trap, spam and raid settings |
| `/github status` | Manage Server | Repository, channels, last successful sync, last posted event, API limit, recent errors |
| `/github sync` | Manage Server | Check GitHub now (option: post the latest release again) |
| `/github settings` | Manage Server | Turn notification types on/off, change the repository, the channels, the ping role, the timing |
| `/github test` | Manage Server | Check the connection and post one sample of each notification in the current channel |
| `/setup server` | server owner | Build or repair the whole server |

## How the GitHub integration works

Discord's built-in GitHub integration (a GitHub webhook pointed at a Discord webhook URL ending in `/github`)
was checked first. It posts plain, fixed-format messages: a release is a one-line notice without the changelog or
downloads, there is no way to turn single event types on and off from Discord, no `/github` commands, no catch-up
after downtime and no batching control. So this bot uses the GitHub REST API itself:

- **Polling is the source of truth.** Every few minutes it reads the releases, the branch heads, issues and pull
  requests updated since the last check, and milestones. After a restart or an outage it compares what it stored
  with GitHub and posts what it missed. Without a token it polls every 4 minutes (GitHub allows 60 requests an hour
  without one); with `GITHUB_TOKEN` every minute.
- **Webhook (optional, real time).** Set `GITHUB_WEBHOOK_SECRET` and point a GitHub webhook at
  `https://<your host>/github/webhook` (content type `application/json`, same secret, events: releases, pushes,
  pull requests, issues, milestones). Every delivery's `X-Hub-Signature-256` is checked (HMAC SHA-256, constant-time
  compare); anything unsigned or wrong is rejected with 401. Polling keeps running as a safety net.
- **No duplicates.** Every posted event has a key (release ID, commit SHA, `pr:12:merged`, ...) saved in
  `data/ebau.db` after it was posted; a key is never posted again, whether it came from polling, the webhook or a
  GitHub retry. Releases are also checked against the channel's recent messages, so even a lost database can't
  repost one.
- **Release announcements only for real releases.** Only GitHub Release objects that are published (not drafts)
  are announced. Commits and tags never produce a release announcement.
- **Batching.** Commits are collected per branch and posted as one summary once the branch has been quiet for
  90 seconds (or after 10 minutes / 25 commits at most). Old commits found after downtime are posted at once.
- **First run.** The first time a repository is watched, everything that already exists is recorded as seen, so
  the channel is not flooded with history. `/github sync repost_latest_release:true` posts the latest release by hand.
- **Rate limits and failures.** GitHub's rate-limit headers are respected (it waits for the reset), `Retry-After`
  is honoured, network errors and 5xx are retried with backoff, and a failing sync backs off up to 30 minutes and
  keeps trying. Problems are written to `data/logs/bot.log` and to #bot-log (at most once an hour per problem).

## Running it

Needs Python 3.10 or newer.

### On Windows (this PC)

1. Double-click `set-token.bat` and paste the bot token (from the Discord Developer Portal, Bot page). It is saved
   encrypted with Windows DPAPI, readable only by your Windows user on this PC.
2. Double-click `run-bot.bat`. The first start makes a virtual environment and installs the requirements.

### On a host (24/7)

Set these environment variables in the host's panel (never in the code or the repository). If the panel has no
place for them, make a file named `.env` next to `requirements.txt` with lines like `DISCORD_TOKEN=...`
(`.env` is in `.gitignore`, so it never gets committed):

| Variable | Needed | What |
| --- | --- | --- |
| `DISCORD_TOKEN` | yes | The bot token |
| `GITHUB_TOKEN` | no | Fine-grained token, repository *Even-BETTER-Among-Us*, **Contents: Read**, **Issues: Read and write**, **Pull requests: Read**. Faster polling and lets staff open GitHub issues from bug reports |
| `GITHUB_WEBHOOK_SECRET` | no | Turns on the webhook receiver (real time) |
| `PORT` | no | Webhook port (default 8080) |
| `EBAU_DATA_DIR` | no | Where `ebau.db` and the logs go; must survive restarts (default `./data`) |
| `EBAU_GUILD_ID` | no | Only serve this server |

Start command: `python -m ebau_bot` or `python main.py`. A `Dockerfile` is included.

**Wispbyte / Pterodactyl panels:** create a Python server, set the Git repository to this repo (or upload the
files), the start file to `main.py` and the requirements file to `requirements.txt`, then put `DISCORD_TOKEN` in
`.env` with the panel's file manager. The `data` folder on the server keeps the database between restarts.

## Creating the bot (once)

1. [Discord Developer Portal](https://discord.com/developers/applications) → **New Application** → name it `EBAU Bot`.
2. **Bot** page: turn on **Server Members Intent** and **Message Content Intent**. Reset the token and save it
   with `set-token.bat` (or in the host's `DISCORD_TOKEN`).
3. Run `python -m ebau_bot invite <application id>`, open the link and add the bot to the server.
4. In Discord, as the server owner, run `/setup server`.

## Files

- `ebau_bot/layout.py`: the server blueprint (roles, channels, permissions, panel texts). Change it and run
  `/setup server` again.
- `ebau_bot/github/`: the GitHub client, the sync service, the embeds and the webhook receiver.
- `ebau_bot/cogs/`: the slash commands and event handlers.
- `tests/`: offline tests (`python -m pytest tests`).
