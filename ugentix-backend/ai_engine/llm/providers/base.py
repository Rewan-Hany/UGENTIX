"""The provider-independent interface every adapter implements.

A caller describes *what it wants* - text or JSON, an image, a tool call, a grounded search - and never which
provider serves it. :class:`ModelRequest` carries the whole conversation so a switch mid-run can replay it, and
:class:`ModelResponse` carries the usage, the citations and the finish reason so a switch does not lose them.

Capabilities are checked here, before the request leaves the process: a provider that cannot do vision or tool
calls refuses the request instead of half-answering it.
"""
from __future__ import annotations

import abc
import hashlib
import json
import time
from dataclasses import dataclass, field
from typing import Iterator

from ..capabilities import Capabilities, require_capabilities
from ..errors import BAD_RESPONSE, CAPABILITY, ProviderError, TransportError, classify_response, classify_transport
from ..transport import HttpTransport, HttpResponse, UrllibTransport


@dataclass
class ProviderConfig:
    """Everything one provider needs. Model ids come from the environment, never from a constant table."""

    name: str
    api_key: str = ""
    model: str = ""
    base_url: str = ""
    timeout_s: float = 45.0
    max_output_tokens: int = 800
    temperature: float | None = 0.3
    extra: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        """Never includes the key: only whether one is present."""
        return {"name": self.name, "model": self.model, "base_url": self.base_url,
                "has_api_key": bool(self.api_key), "timeout_s": self.timeout_s,
                "max_output_tokens": self.max_output_tokens}


@dataclass
class ModelRequest:
    """One logical model call, in provider-neutral terms."""

    system: str = ""
    user: str = ""
    history: list[dict] = field(default_factory=list)      # [{"role": "user"|"assistant", "text": ...}]
    images: list[dict] = field(default_factory=list)       # [{"mime_type": ..., "data_b64": ...}] or {"url": ...}
    json_mode: bool = False
    json_schema: dict | None = None
    tools: list[dict] = field(default_factory=list)        # [{"name", "description", "parameters"}]
    tool_choice: str = "auto"
    temperature: float | None = None
    max_tokens: int | None = None
    model: str | None = None
    search: bool = False
    metadata: dict = field(default_factory=dict)

    def required_features(self, search_feature: str = "search_grounding") -> list[str]:
        need = ["text"]
        if self.json_mode or self.json_schema:
            need.append("structured_json")
        if self.images:
            need.append("vision")
        if self.tools:
            need.append("tool_calling")
        if self.search:
            need.append(search_feature)
        return need

    def fingerprint(self) -> str:
        """Stable id of the request contents: lets the manager prove a switch replayed the same conversation."""
        payload = json.dumps({"system": self.system, "user": self.user, "history": self.history,
                              "images": [i.get("url") or i.get("data_b64", "")[:32] for i in self.images],
                              "json": bool(self.json_mode or self.json_schema), "tools": self.tools,
                              "search": self.search}, sort_keys=True, default=str)
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


@dataclass
class Usage:
    prompt_tokens: int = 0
    completion_tokens: int = 0

    @property
    def total_tokens(self) -> int:
        return int(self.prompt_tokens) + int(self.completion_tokens)

    def as_dict(self) -> dict:
        return {"prompt_tokens": int(self.prompt_tokens), "completion_tokens": int(self.completion_tokens),
                "total_tokens": self.total_tokens}


@dataclass
class ModelResponse:
    text: str
    provider: str
    model: str
    usage: Usage = field(default_factory=Usage)
    latency_ms: float = 0.0
    tool_calls: list[dict] = field(default_factory=list)
    citations: list[dict] = field(default_factory=list)
    finish_reason: str = ""
    raw_meta: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {"provider": self.provider, "model": self.model, "usage": self.usage.as_dict(),
                "latency_ms": self.latency_ms, "tool_calls": self.tool_calls, "citations": self.citations,
                "finish_reason": self.finish_reason}


class BaseProvider(abc.ABC):
    """One model provider behind the neutral interface."""

    name: str = ""
    capabilities: Capabilities = Capabilities()
    search_feature: str = "search_grounding"
    requires_key: bool = True
    default_base_url: str = ""

    def __init__(self, config: ProviderConfig, transport: HttpTransport | None = None):
        self.cfg = config
        if not self.cfg.base_url:
            self.cfg.base_url = self.default_base_url
        if config.name:
            self.name = config.name      # instance name: "openai" and "openai_compatible" share one adapter class
        self._transport = transport or UrllibTransport()

    # --- configuration -----------------------------------------------------------------------------------
    @property
    def configured(self) -> bool:
        if not self.cfg.model:
            return False
        return bool(self.cfg.api_key) if self.requires_key else True

    def check_policy(self, policy):
        policy.check_provider(self.cfg.name, base_url=self.cfg.base_url)

    def missing_reason(self) -> str:
        if not self.cfg.model:
            return f"no model configured for {self.name}; set the model variable for this provider"
        if self.requires_key and not self.cfg.api_key:
            return f"no API key configured for {self.name}"
        return ""

    def status(self) -> dict:
        return {"provider": self.name, "configured": self.configured, "model": self.cfg.model,
                "base_url": self.cfg.base_url, "capabilities": self.capabilities.as_dict(),
                "reason": self.missing_reason()}

    def close(self) -> None:
        self._transport.close()

    # --- contract ----------------------------------------------------------------------------------------
    def complete(self, request: ModelRequest) -> ModelResponse:
        require_capabilities(self.name, self.capabilities, request.required_features(self.search_feature))
        started = time.perf_counter()
        response = self._complete(request)
        response.latency_ms = round((time.perf_counter() - started) * 1000, 1)
        response.provider = response.provider or self.name
        return response

    @abc.abstractmethod
    def _complete(self, request: ModelRequest) -> ModelResponse: ...

    def stream(self, request: ModelRequest) -> Iterator[str]:  # pragma: no cover - overridden where supported
        raise ProviderError(self.name, CAPABILITY, "does not support streaming")

    def search(self, query: str, max_results: int = 5) -> list[dict]:  # pragma: no cover - overridden
        """Live web search through the provider's own grounding. Returns [{title, url, snippet, retrieved_at}]."""
        raise ProviderError(self.name, CAPABILITY, "does not support web search")

    # --- http --------------------------------------------------------------------------------------------
    def _post(self, url: str, payload: dict, headers: dict) -> HttpResponse:
        try:
            response = self._transport.post(url, payload, headers, self.cfg.timeout_s)
        except TransportError as exc:
            raise classify_transport(self.name, exc) from exc
        if response.status >= 400:
            raise classify_response(self.name, response.status, response.body, response.headers,
                                    secrets=(self.cfg.api_key,))
        if not response.body.strip():
            raise ProviderError(self.name, BAD_RESPONSE, "the provider returned an empty body",
                                http_status=response.status)
        return response

    def _json(self, response: HttpResponse) -> dict:
        data = response.json()
        if not data:
            raise ProviderError(self.name, BAD_RESPONSE, "the provider returned a body that is not a JSON object",
                                http_status=response.status, detail={"body_head": response.body[:200]})
        return data
