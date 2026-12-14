"""The strict real-data policy, as executable rules instead of a paragraph in a document.

The engine has no mock provider and produces no simulated results. What is left to enforce is the endpoint rule: in strict
mode (``UGENTIX_STRICT_REAL_DATA=1``) a configurable provider or search endpoint that points at this machine or a private
address is refused, so a saved local stand-in server cannot quietly replace a real API.

The managed writer has no configurable endpoint and verifies its model and engine in strict mode.
Nothing here fabricates a result: refusing is always the outcome, never a substitute answer.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Mapping
from urllib.parse import urlparse

from .llm.errors import POLICY, ProviderError

LOCAL_HOSTS = {"localhost", "127.0.0.1", "0.0.0.0", "::1", "host.docker.internal", ""}


def host_of(url: str) -> str:
    return (urlparse(url or "").hostname or "").lower()


def is_local_endpoint(url: str) -> bool:
    host = host_of(url)
    if host in LOCAL_HOSTS:
        return True
    return host.startswith("127.") or host.endswith(".local") or host.startswith("192.168.") or \
        host.startswith("10.") or host.startswith("172.16.")


@dataclass(frozen=True)
class DataPolicy:
    strict: bool = False

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "DataPolicy":
        env = os.environ if env is None else env
        return cls(strict=str(env.get("UGENTIX_STRICT_REAL_DATA", "")).strip().lower() in ("1", "true", "yes", "on"))

    def check_provider(self, name: str, *, base_url: str = "") -> None:
        if self.strict and base_url and is_local_endpoint(base_url):
            raise ProviderError(provider=name, kind=POLICY,
                                message=f"strict real-data mode refuses a local endpoint ({host_of(base_url)})",
                                detail={"host": host_of(base_url)})

    def as_dict(self) -> dict:
        return {"strict_real_data": self.strict,
                "mock_provider": "none: the package ships no mock provider and no simulated results",
                "local_endpoints": "custom local endpoints refused; managed writer requires verified files" if self.strict else "allowed"}
