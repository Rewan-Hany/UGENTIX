"""One bounded retry for report writers when a provider signals temporary throttling."""
from ..llm.errors import ProviderError

#: How long a report writer may wait for a parked provider. A run is a background job, and a section that comes out
#: empty because the provider's breaker opened mid-run is a failure the reader sees.
WAIT_S = 60.0


def report_json(client, system, prompt, *, max_tokens, should_stop=lambda: False):
    try:
        return client.complete_json(system, prompt, max_tokens=max_tokens)
    except ProviderError:
        snapshot = getattr(client, "provider_snapshot", lambda: {})()
        # A rate limit is not the only way a provider parks itself: a breaker opened by a burst of calls during the
        # run leaves it just as unusable, so both count as worth waiting out.
        if not isinstance(snapshot, dict):
            raise
        parked = [row.get("health") or {} for row in snapshot.get("providers", [])]
        if not any(h.get("state") in ("rate_limited", "circuit_open", "unavailable")
                   for h in parked):
            raise
        if not client.wait_for_short_cooldown(should_stop, max_wait=WAIT_S) or should_stop():
            raise
        return client.complete_json(system, prompt, max_tokens=max_tokens)
