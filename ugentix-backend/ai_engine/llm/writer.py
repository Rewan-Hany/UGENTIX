"""Optional on-device report writer. Cloud search and its API keys stay separate."""
from __future__ import annotations

import atexit
import hashlib
import json
import zipfile
from functools import lru_cache
import os
import secrets
import socket
import subprocess
import threading
import time
from dataclasses import replace
from pathlib import Path

import httpx

from ..policy import DataPolicy
from .capabilities import Capabilities
from .client import LLMClient, LLMConfig, provider_configs
from .errors import ProviderError, SERVER, POLICY
from .manager import FailoverSettings, ProviderManager, providers_from_config
from .providers import ProviderConfig
from .providers.compat import OpenAICompatProvider

MODEL = "Qwen3-4B-Instruct-2507-Q4_K_M.gguf"
ALIAS = "ugentix-qwen3"
_lock = threading.RLock()
_process = None
_url = ""
_token = ""
_count = 0


MODEL_SHA = "3605803b982cb64aead44f6c1b2ae36e3acdb41d8e46c8a94c6533bc4c67e597"
ENGINE_SHA = "54d8616d3d0578d1244d015a2a8c3402da8acff10c6e5be25f439ba4f4ff48d9"


def _hash(stream):
    digest = hashlib.sha256()
    for data in iter(lambda: stream.read(1024 * 1024), b""):
        digest.update(data)
    return digest.hexdigest()


@lru_cache(maxsize=2)
def _verified(model, archive, binaries, stamps):
    # Cache only while every file's timestamp and size match the checked installation.
    with archive.open("rb") as stream:
        if _hash(stream) != ENGINE_SHA:
            return False
    with zipfile.ZipFile(archive) as package:
        for binary in binaries:
            with package.open(binary.name) as source, binary.open("rb") as installed:
                if _hash(source) != _hash(installed):
                    return False
    with model.open("rb") as stream:
        return _hash(stream) == MODEL_SHA


def local_files():
    directory = os.environ.get("UGENTIX_LOCAL_WRITER_DIR", "").strip()
    if not directory and os.name == "nt" and os.environ.get("UGENTIX_PUBLIC") != "1":
        marker = Path(__file__).resolve().parents[2] / ".local-writer-path"
        if marker.is_file():
            try:
                directory = marker.read_text("utf-8-sig").strip()
            except (OSError, UnicodeError):
                return None
    if not directory:
        return None
    root = Path(directory)
    if not root.is_absolute():
        return None
    binary = root / "engine" / ("llama-server.exe" if os.name == "nt" else "llama-server")
    model = root / MODEL
    if not binary.is_file() or not model.is_file():
        return None
    if DataPolicy.from_env().strict:
        archive = root / "engine.zip"
        try:
            binaries = (binary, *sorted(binary.parent.glob("*.dll")))
            stamps = tuple((p.stat().st_size, p.stat().st_mtime_ns) for p in (model, archive, *binaries))
            if not _verified(model, archive, binaries, stamps):
                return None
        except (OSError, KeyError, zipfile.BadZipFile):
            return None
    return binary, model


def writer_status():
    enabled = bool(local_files()) and LLMConfig.from_env().mode != "off"
    process = _process
    return {"enabled": enabled, "model": ALIAS if enabled else "",
            "running": process is not None and process.poll() is None, "answered": _count}


@atexit.register
def shutdown():
    global _process
    with _lock:
        if _process is not None and _process.poll() is None:
            _process.terminate()
            try:
                _process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                _process.kill()
                _process.wait()
        _process = None


def _start(http):
    global _process, _url, _token
    if _process is not None and _process.poll() is None:
        return
    paths = local_files()
    if not paths:
        raise OSError("Missing local model")
    binary, model = paths
    # Never pass cloud tokens, database settings or user credentials to the model process.
    allowed = {"SYSTEMROOT", "WINDIR", "TEMP", "TMP", "PATH", "LOCALAPPDATA", "USERPROFILE", "HOME"}
    env = {k: v for k, v in os.environ.items() if k.upper() in allowed}
    # Store model runtime temporary files next to the installed engine.
    env.update(TEMP=str(binary.parent), TMP=str(binary.parent))
    for layers in ("16", "0"):
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        _url = f"http://127.0.0.1:{port}"
        _token = secrets.token_hex(32)
        args = [str(binary), "-m", str(model), "--host", "127.0.0.1", "--port", str(port),
                "--alias", ALIAS, "-c", "12288", "-np", "1", "-ngl", layers,
                "-t", "6", "--sleep-idle-seconds", "180", "--no-webui", "--api-key", _token]
        _process = subprocess.Popen(args, cwd=binary.parent, env=env, stdin=subprocess.DEVNULL,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        deadline = time.monotonic() + 60
        while _process.poll() is None and time.monotonic() < deadline:
            try:
                if http.get(_url + "/health", headers={"Authorization": "Bearer " + _token}, timeout=1).is_success:
                    return
            except httpx.HTTPError:
                pass
            time.sleep(0.35)
        shutdown()
    raise OSError("Local model did not start")


def _source_labels(value, mapping):
    """Shorten source identifiers, never source text. Reverse before the normal evidence checks."""
    if isinstance(value, list):
        return [_source_labels(item, mapping) for item in value]
    if not isinstance(value, dict):
        return value
    output = {}
    for key, item in value.items():
        if key in ("id", "quote_id") and isinstance(item, str):
            output[key] = mapping.get(item, item)
        elif key == "evidence_ids" and isinstance(item, list):
            output[key] = [mapping.get(i, i) if isinstance(i, str) else i for i in item]
        else:
            output[key] = _source_labels(item, mapping)
    return output


def _compact_request(request):
    if not request.json_mode or not request.user.lstrip().startswith("{"):
        return request, {}
    try:
        body = json.loads(request.user)
    except ValueError:
        return request, {}
    rows = body.get("evidence") or body.get("sources")
    if not isinstance(rows, list) or not rows or not all(
            isinstance(row, dict) and str(row.get("id", "")).startswith("ev-") for row in rows):
        return request, {}
    labels = {row["id"]: f"S{index}" for index, row in enumerate(rows, 1)}
    return replace(request, user=json.dumps(_source_labels(body, labels), ensure_ascii=False)), {
        label: key for key, label in labels.items()}


def _plan_schema(body):
    """Constrain local plan generation to supplied references and fields, never prescribe conclusions."""
    evidence = [r["id"] for r in body.get("evidence", [])]
    findings = [r["finding_id"] for r in body.get("findings", [])]
    props = {k: {"type": "string", "minLength": 2, "maxLength": size}
             for k, size in (("title", 85), ("owner", 42), ("why", 190), ("action", 200), ("verify", 155))}
    if evidence:
        props["evidence_ids"] = {"type": "array", "items": {"enum": evidence},
                                 "minItems": 0 if findings else 1, "maxItems": 2}
    if findings:
        props["finding_id"] = {"enum": findings + ([""] if evidence else [])}
    task = {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}
    return {"type": "object", "properties": {"items": {"type": "array", "items": task,
            "minItems": 1, "maxItems": 3 if findings else 2}}, "required": ["items"],
            "additionalProperties": False}


class LocalWriter(OpenAICompatProvider):
    name = "local_writer"
    requires_key = False
    capabilities = Capabilities(text=True, structured_json=True)

    def check_policy(self, policy):
        # No configurable server URL is used. Only our pinned, privately launched process may run.
        if policy.strict and (not DataPolicy.from_env().strict or not local_files()):
            raise ProviderError(self.name, POLICY, "The managed writer is not verified")

    def _complete(self, request):
        global _count
        # One context at a time fits a 4 GB GPU. Do not route localhost over a proxy.
        try:
            with _lock, httpx.Client(trust_env=False, timeout=self.cfg.timeout_s) as http:
                _start(http)
                short, refs = _compact_request(request)
                payload = self.build_payload(replace(short, model=ALIAS))
                if request.json_mode and '"hypotheses_and_experiments":' in short.user:
                    body = json.loads(short.user)
                    if isinstance(body, dict) and "hypotheses_and_experiments" in body:
                        payload["response_format"] = {"type": "json_object", "schema": _plan_schema(body)}
                response = http.post(_url + "/v1/chat/completions", json=payload,
                                     headers={"Authorization": "Bearer " + _token})
                response.raise_for_status()
                result = self.parse_reply(response.json(), ALIAS)
                if refs:
                    result.text = json.dumps(_source_labels(json.loads(result.text), refs), ensure_ascii=False)
                _count += 1
                return result
        except (OSError, httpx.HTTPError, ValueError, subprocess.SubprocessError) as exc:
            raise ProviderError(self.name, SERVER, "Local writer unavailable: " + type(exc).__name__) from exc


def writer_client(config=None, *, local_first=True, registry=None):
    """Use the four configured cloud slots after the writer, or before it for browser decisions."""
    cfg = config or LLMConfig.from_env()
    if not local_files() or cfg.mode == "off":
        return LLMClient(cfg, registry=registry)
    local = LocalWriter(ProviderConfig(name="local_writer", model=ALIAS, base_url="http://127.0.0.1",
                                       timeout_s=210, temperature=0.2, max_output_tokens=cfg.max_output_tokens))
    cloud = providers_from_config(provider_configs(cfg))
    settings = FailoverSettings.from_env()
    settings.max_retries_per_provider = 0
    settings.max_attempts_per_call = max(settings.max_attempts_per_call, len(cloud) + 1)
    if local_first:
        settings.primary, settings.fallback = local.name, cfg.provider
    manager = ProviderManager([*cloud, local], settings=settings, registry=registry)
    if not cfg.ready:
        cfg = replace(cfg, provider="openai_compatible", model=ALIAS, base_url=local.cfg.base_url)
    return LLMClient(cfg, manager=manager)
