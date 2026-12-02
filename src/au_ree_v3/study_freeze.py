"""Pin a research cutoff to the closed public acquisition ledger."""

from datetime import datetime
from hashlib import sha256
import json

from .contracts import ContractViolation, canonical_json

SCHEMA = "study-acquisition-freeze-v1"


def _clock(value):
    instant = datetime.fromisoformat(value)
    if instant.utcoffset() is None:
        raise ValueError("An acquisition timestamp requires an explicit offset")
    return instant


def seal_acquisition(requests, *, timezone, sealed_at):
    """Calculate the local cutoff from the last completed request."""
    if not requests:
        raise ValueError("An acquisition freeze requires a completed request ledger")
    finished = []
    for request in requests:
        start, end = (_clock(request[field]) for field in ("started_at", "completed_at"))
        if end < start or not isinstance(request.get("url"), str) or not request["url"]:
            raise ValueError("Invalid acquisition request chronology or locator")
        finished.append(end)
    most_recent = max(finished)
    if _clock(sealed_at) < most_recent:
        raise ValueError("Acquisition freeze precedes the last completed request")
    return {
        "schema": SCHEMA, "timezone": timezone.key, "cutoff": most_recent.astimezone(timezone).date().isoformat(),
        "last_request_completed_at": most_recent.isoformat(), "sealed_at": sealed_at,
        "request_count": len(requests), "requests_sha256": sha256(canonical_json(requests).encode()).hexdigest(),
        "requests": requests,
    }


def read_acquisition_freeze(profile):
    """Read the exact profile-pinned ledger and recompute its cutoff."""
    path = getattr(profile, "acquisition_freeze_path", None)
    if path is None:
        return None
    raw = path.read_bytes()
    receipt = json.loads(raw)
    expected = seal_acquisition(receipt["requests"], timezone=profile.timezone, sealed_at=receipt["sealed_at"])
    if receipt != expected or receipt["cutoff"] != profile.research_cutoff.isoformat():
        raise ContractViolation("Frozen acquisition ledger disagrees with the study cutoff")
    return {**receipt, "sha256": sha256(raw).hexdigest()}


def require_acquisition_open(profile):
    """Require a fresh acquisition profile before contacting external sources."""
    if getattr(profile, "acquisition_freeze_path", None) is not None:
        raise ValueError("The research profile has a sealed source acquisition phase")


def verify_acquisition_closure(profile, manifest, *, require_pin=True):
    """Reject captures after the recorded last public request."""
    freeze = read_acquisition_freeze(profile)
    if freeze is None:
        if require_pin and "acquisition_freeze_sha256" in manifest:
            raise ContractViolation("Source manifest requires its profile-pinned acquisition freeze")
        return None
    if require_pin and manifest.get("acquisition_freeze_sha256") != freeze["sha256"]:
        raise ContractViolation("Source manifest does not bind the exact acquisition freeze")
    end = _clock(freeze["last_request_completed_at"])
    for event in manifest["events"]:
        clock = event.get("acquired_at")
        if clock is not None and _clock(clock) > end:
            raise ContractViolation("An acquisition event falls after the frozen last request")
    return freeze["sha256"]
