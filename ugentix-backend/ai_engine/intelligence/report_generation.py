"""One bounded retry for report writers when a provider signals temporary throttling."""
from ..llm.errors import ProviderError

def report_json(client, system, prompt, *, max_tokens, should_stop=lambda: False):
    try:
        return client.complete_json(system, prompt, max_tokens=max_tokens)
    except ProviderError:
        snapshot = getattr(client, "provider_snapshot", lambda: {})()
        if not isinstance(snapshot, dict) or not any((p.get("health") or {}).get("state") == "rate_limited"
                   for p in snapshot.get("providers", [])):
            raise
        if not client.wait_for_short_cooldown(should_stop, max_wait=60) or should_stop():
            raise
        return client.complete_json(system, prompt, max_tokens=max_tokens)
