"""Source interface and a read-only HTTP helper."""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

DEFAULT_TIMEOUT = 2.0
MAX_BYTES = 8 * 1024 * 1024


@dataclass(frozen=True)
class Result:
    """Outcome of one fetch. Exactly one of data / error is meaningful."""

    ok: bool
    data: dict[str, Any] = field(default_factory=dict)
    error: str = ""
    fetched_at: float = field(default_factory=time.time)

    @staticmethod
    def success(data: dict[str, Any]) -> Result:
        return Result(True, data)

    @staticmethod
    def failure(error: str) -> Result:
        return Result(False, {}, error)


class Source(ABC):
    """A dashboard data source. fetch() never raises."""

    name = "source"

    @abstractmethod
    def _fetch(self) -> dict[str, Any]: ...

    def fetch(self) -> Result:
        try:
            return Result.success(self._fetch())
        except Exception as exc:  # noqa: BLE001 - a panel must degrade, never crash the UI
            return Result.failure(f"{type(exc).__name__}: {exc}")


def get_json(url: str, token: str = "", timeout: float = DEFAULT_TIMEOUT, header: str = "") -> Any:
    """GET a JSON document. http(s) only; the token goes in a header, never in the URL."""
    if not url.startswith(("http://", "https://")):
        raise ValueError("only http(s) URLs are allowed")
    req = urllib.request.Request(url, method="GET", headers={"Accept": "application/json"})
    if token:
        if header:
            req.add_header(header, token)
        else:
            req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 - scheme checked above
            body = resp.read(MAX_BYTES + 1)
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"HTTP {exc.code} from {exc.url.split('?')[0]}") from None
    except urllib.error.URLError as exc:
        raise RuntimeError(f"unreachable: {exc.reason}") from None
    if len(body) > MAX_BYTES:
        raise RuntimeError("response too large")
    return json.loads(body)
