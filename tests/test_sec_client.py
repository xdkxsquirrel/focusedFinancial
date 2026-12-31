"""Unit tests for the rate-limited, gzip disk-cached SEC EDGAR client."""

from __future__ import annotations

import os
import time
from collections.abc import Mapping
from pathlib import Path

import pytest

from focused_financial.engine.config import APP_USER_AGENT, AppConfig
from focused_financial.engine.errors import SecClientError
from focused_financial.engine.paths import PathResolveContext, resolve_runtime_paths
from focused_financial.engine.sec_client import (
    HttpResponse,
    IdentityMissingError,
    SecClient,
    SecNotFoundError,
)


class _FakeTransport:
    """Deterministic in-memory HTTP transport recording calls and replaying responses."""

    def __init__(self, responses: list[HttpResponse | Exception]) -> None:
        self._responses = list(responses)
        self.calls: list[tuple[str, dict[str, str], float]] = []

    def get(
        self,
        url: str,
        headers: Mapping[str, str],
        timeout: float,
    ) -> HttpResponse:
        """Record request metadata and return the next queued response or raise error."""
        self.calls.append((url, dict(headers), timeout))
        nxt = self._responses.pop(0)
        if isinstance(nxt, Exception):
            raise nxt
        return nxt


def _make_config(tmp_path: Path, identity: str | None = "Jane Doe jane@example.com") -> AppConfig:
    """Build an AppConfig pointing at tmp_path for isolated SecClient tests."""
    paths = resolve_runtime_paths(PathResolveContext(frozen=False, env={}, source_root=tmp_path))
    return AppConfig(paths=paths, edgar_identity=identity)


def test_missing_identity_raises_before_network_call(tmp_path: Path) -> None:
    """Verify IdentityMissingError is raised with zero transport calls when unset."""
    transport = _FakeTransport([HttpResponse(200, b"{}")])
    client = SecClient(_make_config(tmp_path, identity=None), transport=transport)

    with pytest.raises(IdentityMissingError):
        client.get_bytes("https://data.sec.gov/test.json")

    assert transport.calls == []


def test_rate_limiter_enforces_spacing_via_injected_clock(tmp_path: Path) -> None:
    """Verify consecutive requests honor the 0.1s minimum interval (<= 10 req/s)."""
    now = [100.0]
    sleeps: list[float] = []

    def fake_clock() -> float:
        return now[0]

    def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)
        now[0] += seconds

    transport = _FakeTransport(
        [HttpResponse(200, b"a"), HttpResponse(200, b"b"), HttpResponse(200, b"c")]
    )
    client = SecClient(
        _make_config(tmp_path),
        transport=transport,
        clock=fake_clock,
        sleeper=fake_sleep,
    )

    assert client.get_text("https://data.sec.gov/1", cache=False) == "a"
    assert client.get_text("https://data.sec.gov/2", cache=False) == "b"
    assert client.get_text("https://data.sec.gov/3", cache=False) == "c"

    assert len(sleeps) == 2
    assert sleeps[0] == pytest.approx(0.1)
    assert sleeps[1] == pytest.approx(0.1)
    assert transport.calls[0][1]["User-Agent"] == f"{APP_USER_AGENT} (Jane Doe jane@example.com)"


def test_gzip_cache_hit_ttl_expiry_force_and_no_cache(tmp_path: Path) -> None:
    """Verify gzip caching, TTL expiry, force refresh, and cache=False non-persistence."""
    transport = _FakeTransport(
        [
            HttpResponse(200, b'{"v": 1}'),
            HttpResponse(200, b'{"v": 2}'),
            HttpResponse(200, b'{"v": 3}'),
            HttpResponse(200, b"large filing"),
        ]
    )
    client = SecClient(
        _make_config(tmp_path),
        transport=transport,
        clock=lambda: 1.0,
        sleeper=lambda _: None,
    )
    url = "https://data.sec.gov/api/xbrl/companyfacts/CIK0000320193.json"

    assert client.get_json(url, ttl=3600) == {"v": 1}
    assert client.get_json(url, ttl=3600) == {"v": 1}
    assert len(transport.calls) == 1

    # Force refresh bypasses valid disk cache.
    assert client.get_json(url, ttl=3600, force=True) == {"v": 2}
    assert len(transport.calls) == 2

    # Backdate cache mtime beyond TTL to trigger re-fetch.
    cache_files = list(tmp_path.joinpath("data", "sec_cache").glob("*.gz"))
    assert len(cache_files) == 1
    stale = time.time() - 7200
    os.utime(cache_files[0], (stale, stale))
    assert client.get_json(url, ttl=60) == {"v": 3}
    assert len(transport.calls) == 3

    # cache=False must not write a new .gz file.
    assert client.get_text("https://www.sec.gov/Archives/big.htm", cache=False) == "large filing"
    assert len(list(tmp_path.joinpath("data", "sec_cache").glob("*.gz"))) == 1


def test_http_404_and_retryable_429_503_handling(tmp_path: Path) -> None:
    """Verify 404 raises SecNotFoundError without retries while 429/503 back off and retry."""
    sleeps: list[float] = []
    transport = _FakeTransport(
        [
            HttpResponse(404, b"missing"),
            HttpResponse(429, b"slow down", headers={"Retry-After": "1.5"}),
            HttpResponse(503, b"unavailable"),
            HttpResponse(200, b"recovered"),
            HttpResponse(503, b"down"),
            HttpResponse(503, b"down"),
            HttpResponse(503, b"down"),
            HttpResponse(503, b"down"),
        ]
    )
    client = SecClient(
        _make_config(tmp_path),
        transport=transport,
        clock=lambda: 10.0,
        sleeper=sleeps.append,
    )

    with pytest.raises(SecNotFoundError):
        client.get_bytes("https://data.sec.gov/missing", cache=False)
    assert len(transport.calls) == 1

    assert client.get_text("https://data.sec.gov/flaky", cache=False) == "recovered"
    assert 1.5 in sleeps

    with pytest.raises(SecClientError):
        client.get_bytes("https://data.sec.gov/always-down", cache=False)


def test_prune_cache_evicts_oldest_files_first(tmp_path: Path) -> None:
    """Verify prune_cache deletes oldest mtime .gz entries until within max_bytes."""
    cfg = _make_config(tmp_path)
    cfg.paths.ensure_writable_dirs()
    client = SecClient(cfg, transport=_FakeTransport([]))

    base = time.time() - 1000
    created: list[Path] = []
    for idx in range(3):
        path = cfg.paths.sec_cache_dir / f"entry_{idx}.gz"
        path.write_bytes(b"x" * 100)
        ts = base + idx * 100
        os.utime(path, (ts, ts))
        created.append(path)

    evicted = client.prune_cache(max_bytes=150)

    assert evicted == 2
    assert not created[0].exists()
    assert not created[1].exists()
    assert created[2].exists()
