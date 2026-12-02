"""Apply explicitly approved missing-original exceptions to display replacement only."""

from .registry import PROJECT_ID, SHA256


SCHEMA = "census-legacy-display-exceptions-v1"
POLICY_FILE = "census_legacy_display_exceptions_v1.json"
SCOPE = "LEGACY_WEBSITE_REPLACEMENT_ONLY"
KEY_FIELDS = ("project_id", "legacy_column", "legacy_value", "reason")


def _approved_rows(policy):
    if policy["schema"] != SCHEMA or policy["approval"]["scope"] != SCOPE:
        raise ValueError("Invalid Census display exception scope")
    rows = {tuple(r[k] for k in KEY_FIELDS): r["source_sha256"] for r in policy["entries"]}
    if (len(rows) != len(policy["entries"]) or
            any(not PROJECT_ID.fullmatch(key[0]) or not SHA256.fullmatch(sha) for key, sha in rows.items())):
        raise ValueError("Invalid or duplicate Census display exception")
    return rows


def apply_legacy_exceptions(document, audit, policy, website_sha, store):
    """Preserve unresolved values and count only readable, explicitly approved legacy rows."""
    approved = _approved_rows(policy)
    in_scope = (website_sha, document["cutoff"]) == (policy["legacy_website_sha256"], policy["cutoff"])
    projects = {p["project_id"]: p for p in document["projects"]}
    review = document["legacy_website_replacement"]
    allowed = []
    for view, pid, column, value, _, state, reason in audit:
        if view != "WEBSITE" or state != "NEEDS_VERIFICATION" or not in_scope:
            continue
        sha = approved.get((pid, column, value, reason))
        if not sha or store.path(sha).exists():
            continue
        rows = [r for r in projects[pid]["legacy_review"] if
                (r["view"], r["legacy_id"], r["value"], r["outcome"], r["reason"])
                == (view, column, value, state, reason)]
        if len(rows) != 1:
            raise ValueError(f"Approved Census exception is not uniquely readable: {pid} {column}")
        rows[0]["missing_original_exception"] = {"source_sha256": sha, "policy": SCHEMA}
        allowed.append({"project_id": pid, "legacy_column": column, "source_sha256": sha})
    review["approved_missing_originals"] = allowed
    review["unapproved_unresolved"] = review["unresolved"] - len(allowed)
    review["status"] = "PASS" if review["unapproved_unresolved"] == 0 else "BLOCKED"
