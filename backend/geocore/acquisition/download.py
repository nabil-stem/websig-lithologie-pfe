"""Resumable, integrity-checked HTTP downloads (Earthdata bearer token or netrc)."""

from __future__ import annotations

import hashlib
import logging
import os
import re
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import requests
from requests.auth import AuthBase

logger = logging.getLogger(__name__)

DEFAULT_AUTH_HOSTS = (".earthdata.nasa.gov", ".earthdatacloud.nasa.gov")
TIMEOUT_S = (30.0, 120.0)
MAX_REDIRECTS = 10
RETRYABLE_HTTP_STATUS = {408, 425, 429, 500, 502, 503, 504}
_CONTENT_RANGE = re.compile(r"bytes\s+(\d+)-(\d+)/(\d+|\*)")

Progress = Callable[[float, str, str], None]


class DownloadError(Exception):
    """Download failed for good (HTTP error, retries exhausted, size or checksum mismatch)."""


class RetryableDownloadError(DownloadError):
    """The transfer can be retried after a network failure or integrity mismatch."""


class _RetryableError(Exception):
    pass


class _BearerAuth(AuthBase):
    """Bearer header; replaces requests' netrc lookup for allowed hosts. Token never in repr."""

    def __init__(self, token: str) -> None:
        self._token = token

    def __call__(self, request):
        request.headers["Authorization"] = f"Bearer {self._token}"
        return request

    def __repr__(self) -> str:
        return "_BearerAuth(<redacted>)"


def _safe_url(url: str) -> str:
    """URL without query string, credentials or fragment, for logs and error messages."""
    parts = urlsplit(url)
    host = parts.hostname or ""
    port = f":{parts.port}" if parts.port else ""
    return f"{parts.scheme}://{host}{port}{parts.path}"


def host_allowed(url: str, auth_hosts: Sequence[str]) -> bool:
    """True when the URL host matches a suffix of auth_hosts.

    ``.example.org`` matches ``example.org`` and any subdomain; ``example.org`` matches the same
    hosts (never ``evilexample.org``). An entry with a port (``127.0.0.1:8080``) must match
    ``host:port`` exactly.
    """
    parts = urlsplit(url)
    host = (parts.hostname or "").lower().rstrip(".")
    if not host:
        return False
    for entry in auth_hosts:
        entry = entry.lower().strip()
        if not entry:
            continue
        if ":" in entry.lstrip("."):
            if parts.port is not None and f"{host}:{parts.port}" == entry.lstrip("."):
                return True
            continue
        bare = entry.lstrip(".")
        if host == bare or host.endswith("." + bare):
            return True
    return False


def _hash_name(algorithm: str) -> str:
    wanted = re.sub(r"[-_\s]", "", algorithm.lower())
    for name in sorted(hashlib.algorithms_available):
        if re.sub(r"[-_\s]", "", name.lower()) == wanted:
            return name
    raise DownloadError(f"Unsupported checksum algorithm: {algorithm}")


def _file_digest(path: Path, algorithm: str) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, algorithm).hexdigest().lower()


def _verify(path: Path, expected_size: int | None, checksum: str | None,
            algorithm: str | None) -> tuple[bool, str | None]:
    """Return (ok, reason). Checks size first (cheap), then checksum."""
    size = path.stat().st_size
    if expected_size is not None and size != expected_size:
        return False, f"size {size} B != expected {expected_size} B"
    if checksum is not None and algorithm is not None:
        digest = _file_digest(path, algorithm)
        if digest != checksum.strip().lower():
            return False, f"{algorithm} checksum mismatch"
    return True, None


def _request(session, url: str, headers: dict, bearer_token: str | None,
             auth_hosts: Sequence[str]):
    """GET with manual redirects: the bearer token goes only to allowed hosts, and never again
    once the chain has left the allowed hosts (requests' netrc applies to other hosts)."""
    trusted = True
    for _ in range(MAX_REDIRECTS + 1):
        use_token = bool(bearer_token) and trusted and host_allowed(url, auth_hosts)
        if not host_allowed(url, auth_hosts):
            trusted = False
        response = session.get(
            url, headers=headers, stream=True, allow_redirects=False, timeout=TIMEOUT_S,
            auth=_BearerAuth(bearer_token) if use_token else None,
        )
        if response.is_redirect or response.status_code in (301, 302, 303, 307, 308):
            location = response.headers.get("Location")
            response.close()
            if not location:
                raise DownloadError(f"Redirect without Location from {_safe_url(url)}")
            next_url = urljoin(url, location)
            logger.debug("download redirect %s -> %s", _safe_url(url), _safe_url(next_url))
            url = next_url
            continue
        return response
    raise DownloadError("Too many redirects")


def _format_progress(done: int, total: int | None) -> str:
    if total:
        return f"{done / 1e6:.0f} / {total / 1e6:.0f} Mo"
    return f"{done / 1e6:.0f} Mo"


def download_file(
    url,
    dest: Path,
    *,
    session=None,
    bearer_token: str | None = None,
    expected_size: int | None = None,
    checksum: str | None = None,
    checksum_algorithm: str | None = None,
    chunk_size=4 << 20,
    max_retries: int = 5,
    backoff_s: float = 2.0,
    progress: Progress | None = None,
    auth_hosts: Sequence[str] = DEFAULT_AUTH_HOSTS,
    partial_path: Path | None = None,
) -> dict:
    """Download url to dest through ``dest.part`` with resume, backoff and verification.

    After a network error the next attempt sends ``Range: bytes=<n>-``; a 206 appends, a 200
    restarts from 0. ``max_retries`` is the number of retries after the first attempt, waiting
    ``backoff_s * 2**k``. A size or checksum mismatch deletes the partial file and raises
    DownloadError (no final file). An already complete and verified dest makes no network call.
    Supply ``partial_path`` alongside ``dest`` on the same filesystem to isolate concurrent transfers.
    Returns {"path", "bytes", "checksum_verified", "resumed", "attempts"}.
    """
    dest = Path(dest)
    part = partial_path if partial_path is not None else dest.with_suffix(dest.suffix + ".part")
    if (checksum is None) != (checksum_algorithm is None):
        raise DownloadError("checksum and checksum_algorithm must be given together")
    algorithm = _hash_name(checksum_algorithm) if checksum_algorithm else None
    if dest.exists():
        ok, _ = _verify(dest, expected_size, checksum, algorithm)
        if ok:
            if partial_path is not None:
                part.unlink(missing_ok=True)
            return {"path": str(dest), "bytes": dest.stat().st_size,
                    "checksum_verified": checksum is not None, "resumed": False, "attempts": 0}
        logger.warning("existing %s failed verification, downloading again", dest.name)
    dest.parent.mkdir(parents=True, exist_ok=True)
    own_session = session is None
    session = session or requests.Session()
    resumed = False
    attempts = 0
    safe = _safe_url(str(url))
    try:
        while True:
            attempts += 1
            try:
                if _attempt(session, str(url), part, bearer_token, auth_hosts, expected_size,
                            chunk_size, progress):
                    resumed = True
                break
            except _RetryableError as exc:
                if attempts > max_retries:
                    raise RetryableDownloadError(
                        f"Download of {safe} failed after {attempts} attempts: {exc}"
                    ) from None
                delay = backoff_s * 2 ** (attempts - 1)
                logger.warning("download %s interrupted (%s), retry %d/%d in %.1f s",
                               safe, exc, attempts, max_retries, delay)
                time.sleep(delay)
        ok, reason = _verify(part, expected_size, checksum, algorithm)
        if not ok:
            part.unlink(missing_ok=True)
            raise RetryableDownloadError(f"Integrity check failed for {safe}: {reason}")
        os.replace(part, dest)
    finally:
        if own_session:
            session.close()
    size = dest.stat().st_size
    if progress:
        progress(1.0, "download", _format_progress(size, size))
    return {"path": str(dest), "bytes": size, "checksum_verified": checksum is not None,
            "resumed": resumed, "attempts": attempts}


def _attempt(session, url: str, part: Path, bearer_token: str | None,
             auth_hosts: Sequence[str], expected_size: int | None, chunk_size: int,
             progress: Progress | None) -> bool:
    """One GET; returns True if it resumed with a 206. Raises _RetryableError on network faults."""
    offset = part.stat().st_size if part.exists() else 0
    if expected_size is not None and offset > expected_size:
        part.unlink()
        offset = 0
    if expected_size is not None and offset == expected_size and offset > 0:
        return False  # the previous attempt got every byte; verification decides
    headers = {"Range": f"bytes={offset}-"} if offset else {}
    try:
        response = _request(session, url, headers, bearer_token, auth_hosts)
    except requests.exceptions.SSLError:
        raise
    except (requests.ConnectionError, requests.Timeout) as exc:
        reason = "DNS lookup failed" if "Failed to resolve" in str(exc) else type(exc).__name__
        raise _RetryableError(reason) from None
    with response:
        status = response.status_code
        if status == 416 and offset:
            total = _content_range_total(response.headers.get("Content-Range"))
            if total == offset:
                return False
            part.unlink(missing_ok=True)
            raise _RetryableError("HTTP 416, restarting from 0")
        if status in RETRYABLE_HTTP_STATUS:
            raise _RetryableError(f"HTTP {status}")
        if status not in (200, 206):
            raise DownloadError(f"HTTP {status} for {_safe_url(response.url or url)}")
        resumed = False
        total = None
        if status == 206:
            match = _CONTENT_RANGE.match(response.headers.get("Content-Range", ""))
            if not match or int(match.group(1)) != offset:
                part.unlink(missing_ok=True)
                raise _RetryableError("unexpected Content-Range, restarting from 0")
            total = None if match.group(3) == "*" else int(match.group(3))
            mode, done, resumed = "ab", offset, True
        else:
            length = response.headers.get("Content-Length")
            total = int(length) if length and length.isdigit() else None
            mode, done = "wb", 0
        total = total or expected_size
        started, initial_bytes = time.monotonic(), done
        try:
            with part.open(mode) as stream:
                for chunk in response.iter_content(chunk_size=chunk_size):
                    if not chunk:
                        continue
                    stream.write(chunk)
                    done += len(chunk)
                    if progress:
                        fraction = min(done / total, 1.0) if total else 0.0
                        message = _format_progress(done, total)
                        elapsed = time.monotonic() - started
                        if total and done < total and elapsed >= 1:
                            rate = (done - initial_bytes) / elapsed
                            seconds = max(1, round((total - done) / rate))
                            minutes, seconds = divmod(seconds, 60)
                            message += f" · temps restant estimé {minutes} min {seconds} s"
                        progress(fraction, "download", message)
        except (requests.ConnectionError, requests.Timeout,
                requests.exceptions.ChunkedEncodingError,
                requests.exceptions.ContentDecodingError) as exc:
            raise _RetryableError(type(exc).__name__) from None
        if total is not None and done < total:
            raise _RetryableError(f"connection closed at {done}/{total} B")
        return resumed


def _content_range_total(value: str | None) -> int | None:
    if not value:
        return None
    match = re.match(r"bytes\s+\*/(\d+)", value)
    return int(match.group(1)) if match else None
