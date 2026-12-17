"""Egress check for a volunteer's runner sandbox (issue #15).

`minga sandbox check` answers one question before the runner takes work:
can this container reach only what it needs? Allowed hosts (the platform and
the model provider) must answer; a host that is not on the list must not,
neither through the configured proxy nor by a direct connection.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Callable
from urllib.parse import urlparse

import httpx

# A host no runner needs. Reaching it means egress is open.
DEFAULT_CANARY = "https://example.com/"
PROVIDER_HOSTS = {"anthropic": "https://api.anthropic.com/"}

# fetch(url, via_proxy) -> None when something answered (any HTTP status),
# raises when the connection was refused, blocked or timed out.
Fetch = Callable[[str, bool], None]


def http_fetch(url: str, via_proxy: bool, timeout: float = 5.0) -> None:
    with httpx.Client(trust_env=via_proxy, timeout=timeout, follow_redirects=False) as c:
        c.head(url)


@dataclass
class CheckResult:
    ok: bool
    reached: list[str] = field(default_factory=list)
    unreachable: list[str] = field(default_factory=list)
    leaks: list[str] = field(default_factory=list)

    def lines(self) -> list[str]:
        out = [f"ok    {u}" for u in self.reached]
        out += [f"FALTA {u} (no responde: revisá la allowlist del proxy)" for u in self.unreachable]
        out += [f"FUGA  {u} (el contenedor sale a cualquier lado)" for u in self.leaks]
        out.append("sandbox: contenido" if self.ok else "sandbox: NO contenido")
        return out


def allowed_urls(platform_url: str | None, brain: str | None, extra: list[str] | None = None) -> list[str]:
    urls = []
    if platform_url:
        p = urlparse(platform_url)
        urls.append(f"{p.scheme}://{p.netloc}/")
    if brain in PROVIDER_HOSTS:
        urls.append(PROVIDER_HOSTS[brain])
    for host in extra or []:
        urls.append(host if "://" in host else f"https://{host}/")
    return list(dict.fromkeys(urls))


def check(allowed: list[str], canary: str = DEFAULT_CANARY, fetch: Fetch = http_fetch) -> CheckResult:
    res = CheckResult(ok=True)
    for url in allowed:
        try:
            fetch(url, True)
            res.reached.append(url)
        except Exception:  # noqa: BLE001 - any failure means "not reachable"
            res.unreachable.append(url)
    for via_proxy in (True, False):
        try:
            fetch(canary, via_proxy)
        except Exception:  # noqa: BLE001
            continue
        res.leaks.append(f"{canary} ({'por el proxy' if via_proxy else 'directo'})")
    res.ok = not res.unreachable and not res.leaks
    return res


def check_from_env(brain: str | None, extra: list[str] | None = None, fetch: Fetch | None = None) -> CheckResult:
    return check(allowed_urls(os.environ.get("MINGA_URL"), brain, extra),
                 os.environ.get("MINGA_SANDBOX_CANARY", DEFAULT_CANARY), fetch or http_fetch)
