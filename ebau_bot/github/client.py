"""A small GitHub REST client: ETag caching, rate-limit handling and retries with backoff."""
from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any

import aiohttp

from .. import config
from ..db import Database

log = logging.getLogger("ebau.github")

API = "https://api.github.com"


class GitHubError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(f"GitHub {status}: {message}")
        self.status = status


class GitHubClient:
    def __init__(self, db: Database, token: str | None = config.GITHUB_TOKEN):
        self.db = db
        self.token = token
        self._session: aiohttp.ClientSession | None = None
        self.rate_remaining: int | None = None
        self.rate_limit: int | None = None
        self.rate_reset: float = 0.0

    @property
    def authenticated(self) -> bool:
        return bool(self.token)

    async def session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            headers = {
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
                "User-Agent": "EBAU-Discord-Bot",
            }
            if self.token:
                headers["Authorization"] = f"Bearer {self.token}"
            self._session = aiohttp.ClientSession(headers=headers, timeout=aiohttp.ClientTimeout(total=30))
        return self._session

    async def close(self) -> None:
        if self._session and not self._session.closed:
            await self._session.close()

    def _note_rate(self, resp: aiohttp.ClientResponse) -> None:
        try:
            if "X-RateLimit-Remaining" in resp.headers:
                self.rate_remaining = int(resp.headers["X-RateLimit-Remaining"])
                self.rate_limit = int(resp.headers.get("X-RateLimit-Limit", 0))
                self.rate_reset = float(resp.headers.get("X-RateLimit-Reset", 0))
        except ValueError:
            pass

    async def _wait_for_rate(self) -> None:
        if self.rate_remaining is not None and self.rate_remaining <= 1 and self.rate_reset > time.time():
            wait = min(self.rate_reset - time.time() + 2, 3700)
            log.warning("GitHub rate limit reached; waiting %.0f s", wait)
            await asyncio.sleep(wait)

    async def request(self, method: str, path: str, *, params: dict | None = None, body: Any = None,
                      cache: bool = True, attempts: int = 4) -> Any:
        """Calls the API. GET responses are cached by ETag: an unchanged resource costs nothing when
        authenticated and returns the cached body. Retries network errors, 5xx and secondary rate limits."""
        url = path if path.startswith("http") else API + path
        if params:
            url += "?" + "&".join(f"{k}={v}" for k, v in params.items())
        delay = 2.0
        for attempt in range(1, attempts + 1):
            await self._wait_for_rate()
            headers = {}
            cached = self.db.etag(url) if (cache and method == "GET") else None
            if cached:
                headers["If-None-Match"] = cached[0]
            try:
                s = await self.session()
                async with s.request(method, url, headers=headers, json=body) as resp:
                    self._note_rate(resp)
                    if resp.status == 304 and cached:
                        return json.loads(cached[1])
                    text = await resp.text()
                    if resp.status in (200, 201):
                        data = json.loads(text) if text else None
                        if cache and method == "GET" and resp.headers.get("ETag"):
                            self.db.set_etag(url, resp.headers["ETag"], text)
                        return data
                    if resp.status == 204:
                        return None
                    if resp.status in (403, 429) and (resp.headers.get("Retry-After")
                                                      or resp.headers.get("X-RateLimit-Remaining") == "0"):
                        wait = float(resp.headers.get("Retry-After") or max(self.rate_reset - time.time(), 60))
                        log.warning("GitHub rate limited (%s); waiting %.0f s", resp.status, wait)
                        await asyncio.sleep(min(wait + 1, 3700))
                        continue
                    if resp.status >= 500 and attempt < attempts:
                        raise aiohttp.ClientResponseError(resp.request_info, (), status=resp.status)
                    message = text[:200]
                    try:
                        message = json.loads(text).get("message", message)
                    except (ValueError, AttributeError):
                        pass
                    raise GitHubError(resp.status, message)
            except (aiohttp.ClientError, asyncio.TimeoutError) as ex:
                if attempt >= attempts:
                    raise GitHubError(0, f"network error: {ex}") from ex
                log.warning("GitHub request failed (%s), retry %d in %.0f s", ex, attempt, delay)
                await asyncio.sleep(delay)
                delay = min(delay * 3, 120)
        raise GitHubError(0, "gave up after retries")

    async def get(self, path: str, **params: Any) -> Any:
        return await self.request("GET", path, params=params or None)

    # convenience calls
    async def repo(self, repo: str) -> dict:
        return await self.get(f"/repos/{repo}")

    async def releases(self, repo: str) -> list[dict]:
        return await self.get(f"/repos/{repo}/releases", per_page=10)

    async def branches(self, repo: str) -> list[dict]:
        return await self.get(f"/repos/{repo}/branches", per_page=50)

    async def compare(self, repo: str, base: str, head: str) -> dict:
        return await self.request("GET", f"/repos/{repo}/compare/{base}...{head}", cache=False)

    async def commits(self, repo: str, sha: str, per_page: int = 10) -> list[dict]:
        return await self.request("GET", f"/repos/{repo}/commits", params={"sha": sha, "per_page": per_page}, cache=False)

    async def issues_since(self, repo: str, since: str) -> list[dict]:
        return await self.get(f"/repos/{repo}/issues", state="all", sort="updated", direction="desc",
                              since=since, per_page=50)

    async def pull(self, repo: str, number: int) -> dict:
        return await self.request("GET", f"/repos/{repo}/pulls/{number}", cache=False)

    async def milestones(self, repo: str) -> list[dict]:
        return await self.get(f"/repos/{repo}/milestones", state="all", sort="due_on", per_page=50)

    async def create_issue(self, repo: str, title: str, body: str, labels: list[str] | None = None) -> dict:
        payload: dict[str, Any] = {"title": title, "body": body}
        if labels:
            payload["labels"] = labels
        return await self.request("POST", f"/repos/{repo}/issues", body=payload, cache=False, attempts=2)
