"""Reopen a completed display checkpoint using only immutable location references."""

from .census_binding_loop import UNSETTLED


def reopen_locations(board, parent, prior, archive, locations, packet):
    expected = parent["inputs"]["field_binding_loop"]
    if (
        not archive["candidate_id"]
        or (archive["candidate_id"] == parent.get("candidate_id") and locations != prior)
        or archive["candidate_id"] not in (expected["baseline_candidate_id"], parent.get("candidate_id"))
        or not packet
        or expected.get("positioned_ocr_sha256") != packet
    ):
        raise ValueError("Location archive or OCR packet does not belong to this checkpoint")
    index = {(a["project_id"], a["column_id"]): a for a in locations["attempts"]}
    gaps = {
        (p["project_id"], f): c["status_reason"]
        for p in board["projects"]
        for f, c in p["cells"].items()
        if c["status"] not in {"PRESENT", "NOT_APPLICABLE"}
    }
    requested = {
        (row["project_id"], row["column_id"])
        for row in prior["terminal_ledger"]
        if row["state"] not in {"PRESENT", "NOT_APPLICABLE"}
    }
    if (
        len(index) != len(locations["attempts"])
        or locations["additional_attempt_index"] != prior["additional_attempt_index"]
    ):
        raise ValueError("Location index was changed or duplicated")
    if not gaps or gaps.keys() != requested or gaps.keys() - index.keys():
        raise ValueError("Incomplete archive for the display worklist")
    # A later complete ledger can re-index the original OCR packet without
    # becoming its producer. Keep that producer pinned across continuations.
    prior["location_parent"] = expected.get("location_parent", archive["candidate_id"])
    prior["attempts"] = [
        {k: index[key][k] for k in ("project_id", "column_id", "before", "attempts")} | {"binding_attempts": []}
        for key in sorted(gaps)
    ]
    for row in prior["terminal_ledger"]:
        key = row["project_id"], row["column_id"]
        if key in gaps:
            row.update(state=UNSETTLED, open_blocker=gaps[key] or index[key]["before"] or "EVIDENCE_UNBOUND")
