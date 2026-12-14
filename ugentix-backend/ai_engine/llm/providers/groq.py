"""Groq adapter (official Groq API, OpenAI-compatible chat completions).

Groq is the fallback provider: when Gemini is rate-limited, out of quota or failing, the same call is replayed
here, so it has to cover text, structured JSON, function calling and streaming. Two limits are stated rather than
papered over:

* **no web search.** Groq exposes no search or grounding API. The market layer therefore falls back to Tavily
  (or Brave / Serper) as the optional independent search provider when Gemini grounding is unavailable. This
  adapter never pretends to have searched the web.
* **vision only on the models that have it.** Groq serves text-only and multimodal models side by side, so the
  capability is derived from the configured model id (and can be forced with ``GROQ_VISION``), never assumed.
"""
from __future__ import annotations

import json
from typing import Iterator

from ..capabilities import Capabilities
from ..errors import BAD_RESPONSE, CAPABILITY, ProviderError
from .base import BaseProvider, ModelRequest, ModelResponse, Usage

#: Model-id fragments of the multimodal families Groq serves. Anything else is treated as text-only, because
#: claiming vision a model does not have turns into a failed run halfway through.
VISION_MODEL_HINTS = ("llama-4", "llama-3.2-11b-vision", "llama-3.2-90b-vision", "vision", "-vl", "qwen2.5-vl",
                      "qwen3-vl", "pixtral", "gemma-3")


def model_supports_vision(model: str) -> bool:
    name = (model or "").lower()
    return any(hint in name for hint in VISION_MODEL_HINTS)


class GroqProvider(BaseProvider):
    name = "groq"
    default_base_url = "https://api.groq.com/openai/v1"
    capabilities = Capabilities(text=True, structured_json=True, vision=False, tool_calling=True, streaming=True,
                                search_grounding=False, web_search=False)

    # --- capabilities (per configured model) ------------------------------------------------------------
    @property
    def capabilities(self) -> Capabilities:  # type: ignore[override]
        forced = self.cfg.extra.get("vision")
        vision = bool(forced) if forced is not None else model_supports_vision(self.cfg.model)
        return Capabilities(text=True, structured_json=True, vision=vision, tool_calling=True, streaming=True,
                            search_grounding=False, web_search=False)

    def _url(self) -> str:
        return f"{self.cfg.base_url.rstrip('/')}/chat/completions"

    def _headers(self) -> dict:
        return {"Authorization": f"Bearer {self.cfg.api_key}"}

    # --- request building ---------------------------------------------------------------------------------
    def build_payload(self, request: ModelRequest) -> dict:
        messages: list[dict] = []
        system = request.system or ""
        # JSON object mode requires an explicit JSON instruction even for Arabic-only prompts.
        if (request.json_mode or request.json_schema) and "json" not in system.lower():
            system = (system + " Return one valid JSON object.").strip()
        if system:
            messages.append({"role": "system", "content": system})
        for message in request.history:
            role = "assistant" if str(message.get("role")) in ("assistant", "model") else "user"
            text = str(message.get("text") or "")
            if text:
                messages.append({"role": role, "content": text})
        content: object = request.user
        if request.images:
            parts: list[dict] = [{"type": "text", "text": request.user}]
            for image in request.images:
                url = image.get("url") or f"data:{image.get('mime_type') or 'image/png'};base64,{image.get('data_b64', '')}"
                parts.append({"type": "image_url", "image_url": {"url": url}})
            content = parts
        messages.append({"role": "user", "content": content})
        payload: dict = {"model": request.model or self.cfg.model, "messages": messages,
                         "temperature": request.temperature if request.temperature is not None
                         else (self.cfg.temperature if self.cfg.temperature is not None else 0.3),
                         "max_tokens": request.max_tokens or self.cfg.max_output_tokens}
        if request.json_mode or request.json_schema:
            payload["response_format"] = {"type": "json_object"}
            if payload["model"] in ("openai/gpt-oss-20b", "openai/gpt-oss-120b"):
                payload["reasoning_effort"] = "low"
                payload["reasoning_format"] = "hidden"
        if request.tools:
            payload["tools"] = [{"type": "function",
                                 "function": {"name": str(t.get("name") or "")[:64],
                                              "description": str(t.get("description") or "")[:1024],
                                              "parameters": t.get("parameters") or {"type": "object",
                                                                                    "properties": {}}}}
                                for t in request.tools]
            payload["tool_choice"] = request.tool_choice or "auto"
        return payload

    # --- parsing ------------------------------------------------------------------------------------------
    def parse_reply(self, data: dict, model: str) -> ModelResponse:
        choices = data.get("choices") or []
        if not choices:
            raise ProviderError(self.name, BAD_RESPONSE, "the reply carried no choices")
        choice = choices[0] or {}
        message = choice.get("message") or {}
        text = message.get("content")
        if isinstance(text, list):  # some deployments return content parts
            text = "".join(p.get("text", "") for p in text if isinstance(p, dict))
        text = str(text or "")
        tool_calls = []
        for call in message.get("tool_calls") or []:
            function = (call or {}).get("function") or {}
            arguments = function.get("arguments")
            if isinstance(arguments, str):
                try:
                    arguments = json.loads(arguments or "{}")
                except ValueError:
                    arguments = {"_raw": arguments}
            tool_calls.append({"name": str(function.get("name") or ""), "arguments": arguments or {},
                               "id": (call or {}).get("id") or ""})
        finish = str(choice.get("finish_reason") or "")
        if not text and not tool_calls:
            usage_raw = data.get("usage") or {}
            reasoning = str(message.get("reasoning") or message.get("reasoning_content") or "")
            if finish == "length":
                # A reasoning model can spend the whole output budget thinking and never write the answer.
                # That is an actionable configuration problem, not a broken reply, so say which one it is.
                raise ProviderError(
                    self.name, BAD_RESPONSE,
                    "the model used its whole output budget before writing an answer (finish_reason=length); "
                    "raise LLM_MAX_OUTPUT_TOKENS or choose a model that does not reason first",
                    detail={"finish_reason": finish, "reasoning_chars": len(reasoning),
                            "completion_tokens": int(usage_raw.get("completion_tokens") or 0)})
            raise ProviderError(self.name, BAD_RESPONSE, f"the reply carried no text (finish_reason={finish or 'unknown'})",
                                detail={"finish_reason": finish, "reasoning_chars": len(reasoning)})
        usage_raw = data.get("usage") or {}
        usage = Usage(prompt_tokens=int(usage_raw.get("prompt_tokens") or 0),
                      completion_tokens=int(usage_raw.get("completion_tokens") or 0))
        return ModelResponse(text=text, provider=self.name, model=model, usage=usage, tool_calls=tool_calls,
                             citations=[], finish_reason=finish,
                             raw_meta={"search": False, "note": "Groq has no web-search API"})

    # --- provider contract --------------------------------------------------------------------------------
    def _complete(self, request: ModelRequest) -> ModelResponse:
        model = request.model or self.cfg.model
        response = self._post(self._url(), self.build_payload(request), self._headers())
        return self.parse_reply(self._json(response), model)

    def stream(self, request: ModelRequest) -> Iterator[str]:
        payload = {**self.build_payload(request), "stream": True}
        for line in self._transport.stream(self._url(), payload, self._headers(), self.cfg.timeout_s):
            if not line.startswith("data:"):
                continue
            chunk = line[5:].strip()
            if not chunk or chunk == "[DONE]":
                continue
            try:
                data = json.loads(chunk)
            except ValueError:
                continue
            for choice in data.get("choices") or []:
                delta = (choice or {}).get("delta") or {}
                if isinstance(delta.get("content"), str) and delta["content"]:
                    yield delta["content"]

    def search(self, query: str, max_results: int = 5) -> list[dict]:
        raise ProviderError(self.name, CAPABILITY,
                            "Groq has no web-search API; the market layer falls back to Tavily, Brave or Serper",
                            detail={"fallback": "tavily"})
