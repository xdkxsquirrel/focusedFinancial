"""Thread-safe, rate-limited, gzip disk-cached HTTP client for SEC EDGAR."""

from __future__ import annotations

import gzip
import hashlib
import json
import tempfile
import threading
import time
import zlib
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

import requests

from focused_financial.engine.config import (
    APP_USER_AGENT,
    SEC_MAX_REQUESTS_PER_SECOND,
    AppConfig,
)
from focused_financial.engine.errors import SecClientError

# Per-request socket timeout (seconds) for SEC EDGAR downloads.
HTTP_TIMEOUT_SECONDS: float = 30.0
# Maximum retry attempts after transient HTTP 429/5xx or transport errors.
MAX_RETRIES: int = 3
# Exponential backoff base delay (seconds): 0.5s, 1.0s, 2.0s.
BACKOFF_BASE_SECONDS: float = 0.5
# HTTP status codes that merit retry with backoff.
RETRYABLE_STATUS_CODES: frozenset[int] = frozenset({429, 500, 502, 503, 504})
HTTP_NOT_FOUND: int = 404
HTTP_OK_MIN: int = 200
HTTP_OK_MAX: int = 299
BYTES_PER_MEGABYTE: int = 1024 * 1024


class SecNotFoundError(SecClientError):
    """Raised when SEC EDGAR responds with HTTP 404 for a requested resource."""


class IdentityMissingError(SecClientError):
    """Raised when no SEC EDGAR User-Agent contact identity is configured."""


@dataclass(frozen=True)
class HttpResponse:
    """Minimal immutable HTTP response returned by an HttpTransport."""

    status_code: int
    content: bytes
    headers: Mapping[str, str] = field(default_factory=dict)


class HttpTransport(Protocol):
    """Protocol abstracting HTTP GET execution for offline unit testing."""

    def get(
        self,
        url: str,
        headers: Mapping[str, str],
        timeout: float,
    ) -> HttpResponse:
        """Perform an HTTP GET request and return an HttpResponse."""


class RequestsTransport:
    """Default HTTP transport backed by a pooled requests.Session."""

    def __init__(self) -> None:
        self._session = requests.Session()

    def get(
        self,
        url: str,
        headers: Mapping[str, str],
        timeout: float,
    ) -> HttpResponse:
        """Fetch url via requests.Session, wrapping network errors as SecClientError."""
        try:
            resp = self._session.get(url, headers=dict(headers), timeout=timeout)
        except requests.RequestException as exc:
            raise SecClientError(f"SEC HTTP request failed for {url}: {exc}") from exc
        return HttpResponse(
            status_code=int(resp.status_code),
            content=resp.content,
            headers=dict(resp.headers),
        )


class _RateLimiter:
    """Thread-safe spacing limiter enforcing SEC EDGAR's <= 10 requests/second rule."""

    def __init__(
        self,
        max_per_second: float,
        clock: Callable[[], float],
        sleeper: Callable[[float], None],
    ) -> None:
        self._min_interval = 1.0 / max_per_second
        self._clock = clock
        self._sleeper = sleeper
        self._lock = threading.Lock()
        self._next_slot = 0.0

    def acquire(self) -> None:
        """Reserve the next request slot and sleep if required to stay within rate limits."""
        with self._lock:
            now = self._clock()
            wait = max(0.0, self._next_slot - now)
            self._next_slot = max(now, self._next_slot) + self._min_interval
        if wait > 0.0:
            self._sleeper(wait)


def _retry_delay(headers: Mapping[str, str], attempt: int) -> float:
    """Compute retry delay honoring a numeric Retry-After header when present."""
    raw_header = headers.get("Retry-After") or headers.get("retry-after") or ""
    try:
        parsed = float(raw_header.strip())
        if parsed > 0.0:
            return parsed
    except ValueError:
        pass
    return BACKOFF_BASE_SECONDS * float(2**attempt)


def _read_gzip_cache(path: Path, ttl: float | None) -> bytes | None:
    """Return cached bytes when path exists, is within ttl, and decompresses cleanly."""
    if not path.is_file():
        return None
    try:
        if ttl is not None and (time.time() - path.stat().st_mtime) > ttl:
            return None
        return gzip.decompress(path.read_bytes())
    except (OSError, EOFError, zlib.error):
        return None


def _write_gzip_cache(path: Path, payload: bytes) -> None:
    """Atomically compress and persist payload to path."""
    path.parent.mkdir(parents=True, exist_ok=True)
    compressed = gzip.compress(payload)
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            dir=path.parent,
            prefix=".sec-",
            suffix=".tmp",
            delete=False,
        ) as handle:
            tmp_path = Path(handle.name)
            handle.write(compressed)
        tmp_path.replace(path)
    except OSError:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)
        raise


class SecClient:
    """Rate-limited, gzip disk-cached HTTP client for SEC EDGAR endpoints."""

    def __init__(
        self,
        config: AppConfig,
        *,
        transport: HttpTransport | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleeper: Callable[[float], None] = time.sleep,
    ) -> None:
        self._config = config
        self._cache_dir = config.paths.sec_cache_dir
        self._transport: HttpTransport = transport or RequestsTransport()
        self._sleeper = sleeper
        self._limiter = _RateLimiter(SEC_MAX_REQUESTS_PER_SECOND, clock, sleeper)

    def _headers(self) -> dict[str, str]:
        """Build SEC fair-access headers, raising IdentityMissingError if unset."""
        identity = (self._config.edgar_identity or "").strip()
        if not identity:
            raise IdentityMissingError(
                "SEC EDGAR identity is required. Set EDGAR_IDENTITY or edgar_identity in settings."
            )
        return {
            "User-Agent": f"{APP_USER_AGENT} ({identity})",
            "Accept-Encoding": "gzip, deflate",
        }

    def _cache_path(self, url: str) -> Path:
        """Return the SHA-1 keyed .gz cache file path for url."""
        digest = hashlib.sha1(url.encode("utf-8"), usedforsecurity=False).hexdigest()
        return self._cache_dir / f"{digest}.gz"

    def _fetch_with_retries(self, url: str, headers: Mapping[str, str]) -> bytes:
        """Execute rate-limited HTTP GET with bounded exponential backoff retries."""
        for attempt in range(MAX_RETRIES + 1):
            self._limiter.acquire()
            try:
                resp = self._transport.get(url, headers, HTTP_TIMEOUT_SECONDS)
            except SecClientError:
                if attempt >= MAX_RETRIES:
                    raise
                self._sleeper(BACKOFF_BASE_SECONDS * float(2**attempt))
                continue

            if HTTP_OK_MIN <= resp.status_code <= HTTP_OK_MAX:
                return resp.content
            if resp.status_code == HTTP_NOT_FOUND:
                raise SecNotFoundError(f"SEC resource not found (404): {url}")
            if resp.status_code in RETRYABLE_STATUS_CODES and attempt < MAX_RETRIES:
                self._sleeper(_retry_delay(resp.headers, attempt))
                continue
            raise SecClientError(f"SEC HTTP {resp.status_code} for {url}")
        raise SecClientError(f"SEC request exhausted retries for {url}")

    def get_bytes(
        self,
        url: str,
        *,
        ttl: float | None = None,
        cache: bool = True,
        force: bool = False,
    ) -> bytes:
        """Fetch raw response bytes from disk cache or SEC EDGAR."""
        cache_path = self._cache_path(url)
        if cache and not force:
            cached = _read_gzip_cache(cache_path, ttl)
            if cached is not None:
                return cached
        payload = self._fetch_with_retries(url, self._headers())
        if cache:
            _write_gzip_cache(cache_path, payload)
        return payload

    def get_text(
        self,
        url: str,
        *,
        ttl: float | None = None,
        cache: bool = True,
        force: bool = False,
    ) -> str:
        """Fetch and UTF-8 decode a text/HTML SEC EDGAR resource."""
        raw = self.get_bytes(url, ttl=ttl, cache=cache, force=force)
        return raw.decode("utf-8", errors="replace")

    def get_json(
        self,
        url: str,
        *,
        ttl: float | None = None,
        cache: bool = True,
        force: bool = False,
    ) -> Any:
        """Fetch and deserialize a JSON SEC EDGAR API response."""
        text = self.get_text(url, ttl=ttl, cache=cache, force=force)
        try:
            return json.loads(text)
        except ValueError as exc:
            raise SecClientError(f"Invalid JSON from SEC for {url}: {exc}") from exc

    def prune_cache(self, max_bytes: int | None = None) -> int:
        """Evict oldest cached .gz files until cache size is within limit."""
        if not self._cache_dir.is_dir():
            return 0
        limit = self._config.cache_limit_mb * BYTES_PER_MEGABYTE if max_bytes is None else max_bytes
        entries = sorted(
            ((p.stat().st_mtime, p.stat().st_size, p) for p in self._cache_dir.glob("*.gz")),
            key=lambda item: item[0],
        )
        total = sum(size for _, size, _ in entries)
        removed = 0
        for _, size, path in entries:
            if total <= limit:
                break
            path.unlink(missing_ok=True)
            total -= size
            removed += 1
        return removed
