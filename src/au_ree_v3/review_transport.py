"""Explicit, content-addressed, no-retry transport for advisory reviews only."""
from hashlib import sha256
import json
import os
import ssl

from .contracts import canonical_json

ENDPOINT = "https://api.openai.com/v1/responses"


def post(body, *, credential="OPENAI_API_KEY"):
    import httpx
    key = os.environ.get(credential)
    if not key:
        raise RuntimeError("missing OpenAI credential")
    headers = {"Authorization": "Bearer " + key, "Content-Type": "application/json"}
    try:
        response = httpx.post(ENDPOINT, content=body, headers=headers, timeout=60,
                              follow_redirects=False, verify=ssl.create_default_context())
    except (httpx.HTTPError, ValueError, OSError):
        raise RuntimeError("provider transport failure") from None
    if response.status_code != 200:
        quota = False
        if response.status_code == 429:
            try:
                quota = response.json()["error"]["code"] == "insufficient_quota"
            except (ValueError, TypeError, KeyError):
                pass
        reason = " insufficient_quota" if quota else ""
        raise RuntimeError(f"provider HTTP {response.status_code}{reason}")
    if key.encode() in response.content:
        raise RuntimeError("unsafe response")
    return response.content


def capture(store, body, approved, send):
    """One explicit request hash. Serialize concurrent calls and never retry automatically."""
    import fcntl

    key = sha256(body).hexdigest()
    if key != approved:
        raise ValueError("unapproved request")
    cache = store.root / "page-review"
    cache.mkdir(parents=True, mode=0o700, exist_ok=True)
    marker = cache / key
    with (cache / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if marker.is_symlink():
            raise ValueError("unexpected symbolic link")
        if marker.exists():
            return sha256(marker.read_bytes()).hexdigest()
        reply = store.put(send(body))
        receipt = store.put((canonical_json(dict(request=key, response=reply)) + "\n").encode())
        os.link(store.path(receipt), marker)
        return receipt
