"""Verified file downloads that can resume and be cancelled."""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from pathlib import Path

import httpx


class DownloadError(Exception):
    pass


async def fetch(url: str, target: Path, *, sha256: str = "", size: int = 0, progress: Callable[[int, int], None] | None = None, client: httpx.AsyncClient | None = None) -> Path:
    """Download to target. The file appears under its real name only when it is complete and its checksum fits."""
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_name(target.name + ".part")
    own = client is None
    http = client or httpx.AsyncClient(follow_redirects=True, timeout=httpx.Timeout(30, read=60))
    try:
        have = part.stat().st_size if part.exists() else 0
        headers = {"Range": f"bytes={have}-"} if have else {}
        async with http.stream("GET", url, headers=headers) as response:
            if response.status_code == 416:  # the partial file is already complete or useless
                part.unlink()
                raise DownloadError("The unfinished download could not be continued. Start it again.")
            if response.status_code >= 400:
                raise DownloadError(f"{httpx.URL(url).host} answered with status {response.status_code}.")
            resumed = response.status_code == 206
            done = have if resumed else 0
            total = done + int(response.headers.get("content-length") or 0) or size
            with part.open("ab" if resumed else "wb") as out:
                async for chunk in response.aiter_bytes(1 << 18):
                    out.write(chunk)
                    done += len(chunk)
                    if progress:
                        progress(done, total)
    except httpx.HTTPError as exc:
        raise DownloadError(f"The download stopped: {exc or type(exc).__name__}. Start it again to continue where it ended.") from exc
    finally:
        if own:
            await http.aclose()
    if sha256:
        digest = hashlib.sha256()
        with part.open("rb") as file:
            while block := file.read(1 << 20):
                digest.update(block)
        if digest.hexdigest() != sha256:
            part.unlink()
            raise DownloadError("The downloaded file is damaged or was changed (checksum mismatch), so it was deleted.")
    part.replace(target)
    return target
