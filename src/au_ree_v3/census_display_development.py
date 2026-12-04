"""Bind dated exploration activity to the display grid and its original document."""

import re

from .census_display_evidence import display_edition_proofs, evidence_timezone, exploration_facts, filed_report_title_cover, source_anchor
from .development import explicit_exploration_event, exploration_code, exploration_event_timing, read_exploration_evidence
from .documents import DocumentError
from .issuer_status import index_scope_aliases
from .resource_table_binding import layout_line_spans, normalize_table_label

SCHEMA = "census-positioned-exploration-v1"
FILED_ACTIVITY = "census-filed-exploration-sampling-v1"
_FIGURE = re.compile(r"\bFigure (?P<number>[1-9][0-9]*)\.$", re.I)
_COMPLETION = re.compile(r"\bcompleted in (?P<date>(?:[1-9][0-9]? )?[A-Za-z]+ 20[0-9]{2})\b", re.I)
_REPLACEMENT_SAMPLING = re.compile(
    r"A detailed grid soil sampling program was initially designed for the first field campaign in "
    r"(?P<date>[A-Za-z]+ 20[0-9]{2})\. However, due to [A-Za-z ]{1,60}, "
    r"field sampling was instead conducted along pre-\s*existing tracks\.",
    re.I,
)


def completed_filed_sampling(quote, token):
    """Require completed substitute sampling in the same dated campaign."""
    match = _REPLACEMENT_SAMPLING.fullmatch(" ".join(quote.split()))
    return bool(match and match["date"] == token)


def _filed_exploration_fact(binding, edition, project, survey, inputs, timezone, cutoff):
    document = survey.document(edition["sha256"])
    covers = {quote for _, _, quote, _ in filed_report_title_cover(document, project, edition)}
    if len(covers) != 1 or not completed_filed_sampling(binding["quote"], binding["event_date_token"]):
        return None
    cover, = covers
    recovered, proofs = display_edition_proofs(edition, inputs, survey, timezone)
    if not recovered:
        return None
    event, token, public_by, anchors, decision = read_exploration_evidence(binding, recovered, document, proofs, cutoff)
    if decision.status != "ELIGIBLE":
        return None
    statement = anchors[0]
    proof = source_anchor(recovered, page=statement.page, quote=statement.quote, locator=statement.locator,
                          published_at=decision.publication_date or "", rule=FILED_ACTIVITY, display_only=True,
                          role="DATED_EXPLORATION_ACTIVITY", temporal_decision_id=decision.decision_id,
                          exact_public_by=public_by, title_cover={"page": cover.page, "locator": cover.locator, "quote": cover.text},
                          native_anchors=[anchor.to_dict() for anchor in anchors])
    return event, token, proof


def link_legacy_exploration(projects, web, selected, inputs, editions, survey, manifest, links, entry):
    timezone, cutoff = evidence_timezone(manifest), manifest["cutoff"]
    scoped = {(pid, e["sha256"]): e for pid, records in editions.items() for e in records}
    for pid, event, token, scope, proof in exploration_facts(inputs, scoped, survey, timezone, cutoff):
        values = {"development_stage_code": exploration_code(bool(selected[pid])),
                  "development_stage_category": "探勘", "development_stage": f"探勘（{token} · {scope}）"}
        if any(value != web[pid][key] for key, value in values.items()):
            continue
        if all((pid, key, value) in links for key, value in values.items()):
            continue
        item = entry(values["development_stage"], "PUBLISHED_EXPLORATION", proof, scope=scope, statement_date=event)
        item["legacy_snapshot_values"] = list(values.values())
        projects[pid]["entries"]["development_stage"].append(item)
        links.update({(pid, key, value): "development_stage" for key, value in values.items()})


def positioned_exploration_quote(document, binding, project):
    """Use one native text column and its explicitly referenced Project figure."""
    page = binding["physical_page"]
    lines = document.locate(page).text.splitlines()
    start, end = binding["statement_lines"]
    caption_line = binding["caption_line"]
    column = binding["column_start"]
    if not 1 <= start < end < caption_line <= len(lines) or end - start > 4 or caption_line - end > 25:
        return None
    parts = []
    for number in range(start, end + 1):
        spans = [item for item in layout_line_spans(lines[number - 1], page, number, disjoint=True)
                 if item.start_column >= column]
        if len(spans) > 1 or spans and spans[0].start_column != column:
            return None
        parts.extend(spans)
    if len(parts) < 2 or (parts[0].line, parts[-1].line) != (start, end):
        return None
    quote = normalize_table_label(" ".join(part.text for part in parts))
    figure = _FIGURE.search(quote)
    dated = _COMPLETION.search(quote)
    if not (figure and dated and explicit_exploration_event(dated["date"], quote)):
        return None
    scope = binding["scope"]
    if scope.casefold() not in {name.casefold() for name in index_scope_aliases(project)}:
        return None
    figure_heading = rf"Figure {figure['number']}:\s+"
    captions = [(number, normalize_table_label(line)) for number, line in enumerate(lines, 1)
                if re.match(figure_heading, line.strip(), re.I)]
    if len(captions) != 1:
        return None
    number, caption = captions[0]
    heading = rf"{figure_heading}{re.escape(scope)} Project\b"
    if (number != caption_line or not re.match(heading, caption, re.I)
            or not re.search(rf"(?<!\w){re.escape(dated['date'])}(?!\w)", caption, re.I)):
        return None
    return quote, dated["date"], {
        "native_fragments": [part.to_dict() for part in parts],
        "project_figure": {"quote": caption, "locator": f"PDF page {page}, line {caption_line}"},
    }


def positioned_exploration_entry(display, project, scoped, selected, inputs, survey, manifest, entry):
    values = display["entries"]["development_stage"]
    if values:
        return
    profile = inputs.get(SCHEMA.replace("-", "_"))
    if profile is None:
        return
    if profile["schema"] != SCHEMA:
        raise ValueError("Unexpected positioned exploration binding schema")
    timezone, cutoff = evidence_timezone(manifest), manifest["cutoff"]
    for binding in profile["bindings"]:
        if binding["project_id"] != project.project_id:
            continue
        sha = binding["source_sha256"]
        edition = scoped.get(sha)
        if not edition or edition["receipt_sha256"] != binding["receipt_sha256"]:
            continue
        try:
            document = survey.document(sha)
            if not document or not (bound := positioned_exploration_quote(document, binding, project)):
                continue
            quote, token, anchors = bound
            recovered, proofs = display_edition_proofs(edition, inputs, survey, timezone)
            if not recovered:
                continue
            event, publication, decision = exploration_event_timing(token, recovered, proofs, cutoff)
        except (DocumentError, OSError, ValueError):
            continue
        if decision.status != "ELIGIBLE":
            continue
        page, scope = binding["physical_page"], binding["scope"]
        proof = source_anchor(recovered, page=page, quote=quote, published_at=publication,
                              locator=anchors["native_fragments"][0]["locator"], **anchors,
                              role="DATED_EXPLORATION_ACTIVITY", temporal_decision_id=decision.decision_id,
                              exploration_code=exploration_code(bool(selected)), rule=SCHEMA, display_only=True)
        values.append(entry(f"探勘（{token} · {scope}）", "PUBLISHED_EXPLORATION", proof, scope=scope,
                            statement_date=event, date_basis="EXPLORATION_ACTIVITY_DATE"))
        return
    for binding in profile.get("filed_bindings", ()):
        if binding["project_id"] != project.project_id:
            continue
        edition = scoped.get(binding["source_sha256"])
        if (not edition or edition["receipt_sha256"] != binding["receipt_sha256"]
                or edition["project_ids"] != [project.project_id]):
            continue
        try:
            fact = _filed_exploration_fact(binding, edition, project, survey, inputs, timezone, cutoff)
        except (DocumentError, OSError, ValueError):
            continue
        if fact:
            event, token, proof = fact
            proof["metadata"]["exploration_code"] = exploration_code(bool(selected))
            values.append(entry(f"探勘（{token} · {project.name}）", "PUBLISHED_EXPLORATION", proof, scope=project.name,
                                statement_date=event, date_basis="EXPLORATION_ACTIVITY_DATE"))
            return
