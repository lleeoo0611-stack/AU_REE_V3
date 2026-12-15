"""Verbatim context for vacant display fields. No formal selections or model labels."""

from collections import defaultdict
from pathlib import Path
import json
import re

from au_ree_v3.census_display_standard import entry
from au_ree_v3.census_display_exports import as_json

POLICY = Path(__file__).resolve().parents[2] / "config/research_profiles/census_reported_context_v1.json"
GEOLOGY = re.compile(
    r"\b(?:clay[- ](?:hosted|based)|regolith[- ]hosted|ionic (?:clay|adsorption|rare earth)|"
    r"ion[- ]adsorption|carbonatites?|laterit\w*|pegmatit\w*|(?:heavy )?mineral sands?|"
    r"palaeochannel\w*|alluvial|xenotime|saprolit\w*|alkaline (?:complex|intrusion)|"
    r"strandlines?|phosphate vein\w*|unconformity[- ]related|(?:sandstone|granite|vein)[- ]hosted|"
    r"hypersaline groundwaters?|intrusive complex|(?:weathered|granitic|kaolinitic) regolith|"
    r"(?:meta[- ]igneous|gneissic) complex|(?:\w+-){2,}gneisses|monzogranite|clay mineralisation|"
    r"kaolin(?=.{0,65}\b(?:dehydrat\w*|altered|halloysite)\b)|"
    r"felsic intrusion[- ]related|colluvial|breccia[- ]hosted|placer deposits?|(?:REE|rare earths?)[- ](?:clay|brine)s?)\b", re.I
)
UNCERTAIN = re.compile(
    r"\b(?:targets?|aims?|potential\w*|prospect\w*|explor\w*|model\w*|"
    r"possible|possibly|interpreted|appears?|suggest\w*|hypothes\w*|likely|"
    r"yet to be tested|to be drill|co-funding|may|might|could|expected|inferred to|conceptual|believed|indicative)\b", re.I
)
UNRELATED = re.compile(
    r"\b(?:not|no|without|never|rejected|superseded|lack\w*|other projects?|compared|analog\w*|"
    r"identical|resemble[s]?|comparable|contrary|dissimilar|global|gold resources?|different|excluded|contrasts?|distinct|unrelated|from typical|home to|due (?:east|west|north|south)|differentiates?|surrounding|company|between|suite of|competitive district|relief|joint venture|similar|unlike|nearby|adjacent|neighbou?r\w*|regional comparison|"
    r"downstream|aquifer|benchmark\w*|peer\w*|worldwide|globally|"
    r"appendix|contents|references|see also|competitor\w*|cancel\w*|abandon\w*)\b|"
    r"\b\d+\s*km\s+(?:north|south|west|east|from)|\b(?:ASX|TSX)\s*:", re.I
)
SETTING = re.compile(
    r"\b(?:deposit\w*|host\w*|prospect\w*|mineralis\w*|explor\w*|target\w*|geology|"
    r"geological|drill samples|resource\w*|interpreted|contains?|occurr\w*|comprises?|potential|"
    r"intersect\w*|identified|mineralization|discovery|located|project|orebody)\b", re.I
)
STUDY = re.compile(r"\b(?:pre[- ]?)?(?:(?:definitive|bankable) )?(?:feasibility|scoping) stud(?:y|ies)\b|\b(?:DFS|PFS|BFS)\b", re.I)
ACTIVE = re.compile(r"\b(?:commenced|underway|under way|ongoing|in progress|undertaking|initiated|conducting)\b", re.I)
PLAN = re.compile(r"\b(?:planned|proposed|intends?|plans?|targeting|expected|aims?|will|proposes?)\b", re.I)
PRODUCT = re.compile(
    r"\b(?:mixed rare earth (?:carbonate|oxide|hydroxide)s?|MREC|MREO|"
    r"(?:monazite|xenotime|rare earths?|heavy mineral) concentrate[s]?|NdPr oxide)\b", re.I
)
PROPOSE = re.compile(r"\b(?:produce|producing|production of|to deliver|to supply|proposed product|will recover)\b", re.I)
CLAUSE = re.compile(r"(?<=[.!?])\s+(?=[A-Z(])|\s*[•▪●]\s*|\s*\|\s*|\s+For personal use only\s+", re.I)


def context(field, text, alias):
    """Return the literal linked phrase, never a normalized scientific observation."""
    anchor = alias.search(text)
    if field == "deposit_type" and anchor and len(text) <= 480 and not re.search(
        r"(?i)\b(?:not|no|never|rejected|abandoned|cancelled|superseded)\b", text
    ):
        model = re.match(r"(?i)^conceptual model\s*[–:-]\s*(clay hosted REE|ionic clay|carbonatite) at ", text)
        if model and anchor.start() == model.end() and re.match(r"(?i) Project\b", text[anchor.end():]):
            return "EXPLORATION_MODEL", model[1], 0
    if not anchor or UNRELATED.search(text) or len(text) > 480:
        return
    if field == "development_stage":
        signal = STUDY.search(text)
        if not signal or re.search(r"complet|result|released|finalised|concluded", text, re.I):
            return
        role = "STUDY_IN_PROGRESS" if ACTIVE.search(text) else "PLANNED_STUDY" if PLAN.search(text) else ""
    elif field == "product":
        signal = PRODUCT.search(text)
        action = PROPOSE.search(text)
        if not signal or not action or not PLAN.search(text) or not 0 <= signal.start() - action.start() < 115:
            return
        role = "PROPOSED_PRODUCT"
    elif field == "deposit_type":
        signal = GEOLOGY.search(text)
        if signal and signal[0].lower() == "monzogranite" and not re.search(
            r"(?i)host(?:ing)?\b.{0,50}\bREE\b", text
        ):
            return
        if not signal or not SETTING.search(text) or re.search(r"(?i)limited is|principally host", text):
            return
        if re.search(r"(?i)\b(?:gold|copper|iron) ore\b", text) and not re.search(
            r"(?i)\b(?:REE|rare earths?)\b", text
        ):
            return
        role = "EXPLORATION_MODEL" if UNCERTAIN.search(text) else "REPORTED_GEOLOGY"
    else:
        return
    distance = max(signal.start() - anchor.end(), anchor.start() - signal.end(), 0)
    if role and distance <= 160:
        value = signal[0]
        if field == "deposit_type":
            broader = re.search(r"(?i)(?:saprolite gold ore|pegmatitic granitoid|(?:[a-z]+ ){0,3}intrusion-related uranium and rare earths|"
                                r"lithium caesium tantalum \(LCT\) pegmatites|magnetic intrusive complex)", text)
            if broader and broader.start() <= signal.start() < broader.end():
                value = broader[0]
        return role, value, distance


LABEL = dict(
    REPORTED_GEOLOGY="地質原文", EXPLORATION_MODEL="探勘模型", PROPOSED_PRODUCT="規劃產品",
    STUDY_IN_PROGRESS="研究進行中", PLANNED_STUDY="研究規劃",
)


PILOT = re.compile(
    r"(?i)\b(?:small[- ]scale production|pilot[- ]scale|demonstration|pilot plant) (?:study|trial|plant) "
    r"(?:will|is expected to) produce (?:between )?[\d,.]+(?:\s*(?:-|–|to|and)\s*[\d,.]+)?\s*"
    r"(?:kg|kilograms?|tonnes?) of (mixed rare earth (?:oxides?|carbonates?)|MREC) "
    r"(?:within|as) an intermediate product\b"
)


def pilot_product(pid, edition, view, alias):
    """Carry a single named cover into the opening pages of a registered project update."""
    from descriptive_evidence import PROJECTS, names

    h = edition["sha256"]
    if set(edition["project_ids"]) != {pid}:
        return
    pages = view.pages(h)[:3]
    if not pages:
        return
    titles = [s.strip() for s in pages[0].splitlines() if alias.search(s)
              and re.fullmatch(r"(?i)\s*[\w &–-]{2,75} project (?:development )?update\s*", s)]
    if len(titles) != 1 or not view.witness(h, 1, titles[0]):
        return
    preceding = ""
    for pg, text in enumerate(pages, 1):
        flat = " ".join(text.split())
        preceding += "\n" + text
        for match in PILOT.finditer(flat):
            clause = re.split(r"[.;!?]",flat[:match.start()])[-1]
            if re.search(r"(?i)\b(?:no|never|not|cancelled|abandoned|unlikely|whether|if)\b", clause):
                continue
            if flat.count(match[0]) != 1 or not view.witness(h, pg, match[0]):
                continue
            if any(names(p).search(preceding) for p in PROJECTS if p != pid):
                return
            if any(re.search(r"(?i)\bproject\b", s) and not alias.search(s)
                   and re.fullmatch(r"[A-Z][\w &–-]{1,75} Project(?: Update)?", s.strip())
                   for s in preceding.splitlines()):
                return
            yield dict(field="product", role="PROPOSED_PRODUCT", term=match[1], distance=0,
                       sha256=h, page=pg, quote=match[0], start=match.start(),
                       relation=dict(heading=titles[0], heading_page=1, pilot_intermediate=True))


def passages(pid, fields, edition, view, cutoff, *, physical_only=False):
    from descriptive_evidence import names, PROJECTS
    if physical_only:
        return list(physical_readings(pid, fields, edition, view, cutoff, PROJECTS))

    sha = edition["sha256"]
    td = edition["temporal_decision"]
    if td["source_sha256"] != sha or td["status"] != "ELIGIBLE" or td["cutoff"] > cutoff:
        return []
    match = names(pid)
    found = []
    for number, page in enumerate(view.pages(sha), 1):
        line = " ".join(page.split())
        if not match.search(line):
            continue
        for quote in CLAUSE.split(line):
            quote = re.split(r"_{6,}", quote, 1)[0].strip()
            if not match.search(quote) or line.count(quote) != 1:
                continue
            for field in sorted(fields):
                hit = context(field, quote, match)
                if hit:
                    role, value, distance = hit
                    found.append(dict(field=field, role=role, term=value, distance=distance,
                                      page=number, start=line.index(quote), quote=quote, sha256=sha))
    from study_reuse import linked_context
    from passage_relations import confirmed
    if "product" in fields:
        found.extend(pilot_product(pid, edition, view, match))
    found.extend(confirmed(pid, fields, edition, view))
    found.extend(physical_readings(pid, fields, edition, view, cutoff, PROJECTS))
    found.extend(linked_context(pid, fields, edition, view))
    return found


def passage_entry(pid, fact, edition, view):
    td, h = edition["temporal_decision"], edition["sha256"]
    quote, page = fact["quote"], fact["page"]
    if not view.witness(h, page, quote) or not view.cas.read(edition["receipt_sha256"]):
        raise ValueError("original passage or receipt missing")
    role = fact["role"]
    meta = dict(
        subject_project=pid, role=role, temporal_decision=td, term=fact["term"],
        display_only=True, mcda_eligible=False, formal=False, purpose="CENSUS_DISPLAY_ONLY",
        capture_sha256=edition["receipt_sha256"], classification="QUOTED_CONTEXT_ONLY",
    )
    if "relation" in fact:
        meta["relation"] = fact["relation"]
    clock = getattr(view, "reconstruction", {}).get(h, {}).get("clock", {})
    if not td["publication_date"] and clock.get("day"):
        meta["publication_evidence"] = clock
    proof = dict(
        sha256=h, url=edition["final_url"], page=page, quote=quote, metadata=meta,
        published_at=td["publication_date"] or clock.get("day") or "",
        locator=f"PDF page {page}, folded characters {fact['start']}:{fact['start'] + len(quote)}",
    )
    label = LABEL[role]
    if role == "PROPOSED_PRODUCT" and fact.get("relation", {}).get("conditional"):
        label = "假設流程產物，非投產"
    if fact.get("relation", {}).get("reader") == "physical-context-v1":
        anchor = fact["relation"].get("anchor")
        if anchor and not view.witness(h, anchor["page"], anchor["quote"]):
            raise ValueError("missing context anchor")
        if fact["relation"].get("legend"):
            label = "政府彙編圖例，限展示"
        if anchor:
            meta["column_fragments"] = [anchor]
        if not proof["published_at"]:
            proof["published_at_upper_bound"] = td["earliest_proven_public_date"]
        if role == "PROPOSED_PRODUCT":
            label = "試驗提及可能副產品，非投產" if re.search(r"(?i)by[- ]product", quote) else "潛在產品組合，非投產"
    if role == "PROPOSED_PRODUCT" and fact.get("relation", {}).get("pilot_intermediate"):
        label = "試驗預計產出的中間產品，非商業生產"
    return entry("〔" + label + "〕" + fact["term"], "SOURCE_EVIDENCE", proof,
                 scope=pid, raw_value=fact["term"], basis=label, statement_date=proof["published_at"])


def read_history(jobs, cutoff):
    path = jobs.root / "history.json"
    if not path.exists():
        return None
    from archive_wa import historical_index

    raw = path.read_bytes()
    data = json.loads(raw)
    return jobs.store.put(raw), data, historical_index(data, jobs.store, cutoff)


def review_point(pid, history, view, cutoff):
    from archive_wa import historical_point

    sha, data, index = history
    addition, status = historical_point(pid, data["assignments"][pid], index, view, cutoff)
    if addition:
        addition["entry"]["evidence"]["metadata"]["history"] = sha
    return dict(history=sha, status=status, entries=[addition["entry"]] if addition else [],
                note=addition["note"] if addition else "")


def profile_context(pid, scope, view, fields, cutoff):
    """An independently named investment card may support quoted context on that card only."""
    from evidence_links import profile_heading
    from study_reuse import linked_context
    from inputs import registry

    allowed = set(fields) & {"development_stage", "product"}
    if not allowed:
        return
    for h, doc in sorted(getattr(view, "reconstruction", {}).items()):
        if h in scope or doc["clock"]["conflict"]:
            continue
        cards = [x for x in doc["sections"] if x["project"] == pid and profile_heading(registry[pid], x)]
        if not cards:
            continue
        for ed in sorted(view.editions[h], key=lambda e: e["receipt_sha256"]):
            td = ed["temporal_decision"]
            if td["source_sha256"] != h or td["status"] != "ELIGIBLE" or td["cutoff"] > cutoff:
                continue
            for fact in linked_context(pid, allowed, ed, view):
                if any(fact["page"] == c["page"] and fact["quote"].startswith(c["quote"]) for c in cards):
                    yield ed, fact, view.evidence_refs[h]
            break


def review(pid, fields, scope, index, view, cutoff, rules, jobs, history):
    policy = json.loads(POLICY.read_bytes())
    allowed = policy["roles"]
    result = {}
    if "coordinates" in fields and history and pid in history[1]["assignments"]:
        versions = [[h, e["receipt_sha256"], e["temporal_decision"]["decision_id"]]
                    for h, e in sorted(scope.items())]
        key = [pid, cutoff, history[0], rules["historic_location"], versions]
        values, ref = jobs.run("boundary", key, lambda: review_point(pid, history, view, cutoff))
        result["coordinates"] = dict(values, ref=ref)
    targets = sorted(fields.intersection(allowed) - {"coordinates"})
    if not targets:
        return result
    readings = defaultdict(list)
    for h, ed in sorted(scope.items()):
        if pid not in index[h]["aliases"] and not (
            pid in ed["project_ids"] and {"product", "deposit_type"}.intersection(targets)
        ):
            continue
        key = [pid, cutoff, targets, h, ed["temporal_decision"]["decision_id"], rules["context"]]
        if hasattr(view, "evidence_refs"):
            key.append(view.evidence_refs[h])
        physical_only = pid not in index[h]["aliases"]
        key.extend([ed["receipt_sha256"], physical_only])
        hits, ref = jobs.run("passages", key,
                             lambda: passages(pid, targets, ed, view, cutoff, physical_only=physical_only))
        for fact in hits:
            if fact["role"] not in allowed[fact["field"]]:
                raise ValueError("unexpected context role")
            readings[fact["field"]].append((fact, ref))

    # Add the exact scoped proof only. It grants no rights to use the
    # remainder of this portfolio document in any other reader.
    editions = dict(scope)
    for ed, fact, ref in profile_context(pid, scope, view, targets, cutoff):
        if fact["role"] not in allowed[fact["field"]]:
            raise ValueError("unexpected card role")
        editions[fact["sha256"]] = ed
        readings[fact["field"]].append((fact, ref))

    result.update(resolve_readings(pid, editions, readings, view, scope))
    return result


def resolve_readings(pid, editions, readings, view, scope):
    result = {}

    def priority(item):
        fact = item[0]
        date = editions[fact["sha256"]]["temporal_decision"]["publication_date"]
        return (not re.search(r"(?i)project is (?:a|an) ", fact["quote"]), fact["distance"], len(fact["quote"]), not date, fact["sha256"], fact["page"])

    for field, items in readings.items():
        direct = [item for item in items if "relation" not in item[0]]
        if not direct and len({(v["role"], v["term"].casefold()) for v, _ in items}) > 1:
            continue
        fact, ref = min(direct or items, key=priority)
        value = passage_entry(pid, fact, editions[fact["sha256"]], view)
        if fact["sha256"] not in scope:
            value["evidence"]["metadata"].update(profile_document=ref, scope_limit="NAMED_PROFILE_ONLY")
        result[field] = dict(
            ref=ref, status=fact["role"], entries=[value], candidate_count=len(items),
            note=(value["basis"] if fact.get("relation", {}).get("reader") == "physical-context-v1"
                  else LABEL[fact["role"]]) + "。保留原文所指對象與限定語。僅供展示，不作正式分類、完工認定或計算輸入。",
        )
    return result


def verify_point(value, view, store, cutoff, verified):
    """Rebuild from the immutable native pair and issuer schedule, even on a warm decision hit."""
    from archive_wa import historical_index, historical_point

    meta = value["evidence"]["metadata"]
    pid = meta["subject_project"]
    if sha := meta.get("nt_history") or meta.get("nt_register"):
        from identity_reuse import territory_points

        if (sha, cutoff) not in verified:
            verified[sha, cutoff] = territory_points(sha, view, cutoff, store)
        answer = verified[sha, cutoff].get(pid)
        return bool(answer and as_json(answer["entry"]) == as_json(value))
    sha = meta["history"]
    key = sha, cutoff
    if key not in verified:
        bundle = json.loads(store.read(sha))
        verified[key] = bundle, historical_index(bundle, store, cutoff)
    bundle, index = verified[key]
    answer, _ = historical_point(pid, bundle["assignments"][pid], index, view, cutoff, output_cas=store)
    if answer:
        answer["entry"]["evidence"]["metadata"]["history"] = meta["history"]
    return bool(answer and as_json(answer["entry"]) == as_json(value))


def physical_readings(pid, fields, edition, view, cutoff, registry):
    """Only an exact registered capture may contribute a typed contextual description."""
    from au_ree_v3.sources import validate_capture_proof
    from zoneinfo import ZoneInfo

    if __package__:
        from .passage_relations import physical_context, inventory_lithology
        from .statement_review import eligibility
    else:
        from passage_relations import physical_context, inventory_lithology
        from statement_review import eligibility

    target = set(fields).intersection({"deposit_type", "product"})
    h = edition["sha256"]
    if not target or not eligibility(edition, pid, h, cutoff):
        return
    if getattr(view, "reconstruction", {}).get(h, {}).get("clock", {}).get("conflict"):
        return
    hits = list(physical_context(registry[pid], registry, target, edition, view))
    if "deposit_type" in target:
        hits.extend(inventory_lithology(registry[pid], edition, view, cutoff))
    for fact in hits:
        ref = edition["receipt_sha256"]
        receipt = json.loads(view.cas.read(ref))
        if pid not in receipt.get("project_ids", ()) or receipt.get("final_url") != edition["final_url"]:
            continue
        proof = validate_capture_proof(view.cas, ref, h, ZoneInfo("Asia/Taipei"))
        if proof.evidence_id in edition["temporal_decision"]["matching_evidence_ids"]:
            yield fact


def recover_gaps(board, index, survey):
    """Replay only the new context reader on unresolved display keys, using the live resolver."""
    from au_ree_v3.registry import load_registry

    registry = {p.project_id: p for p in load_registry(POLICY.with_name("project_registry_2026-11-28.json")).projects}
    allowed = json.loads(POLICY.read_bytes())["roles"]
    if set(index) != set(survey.editions):
        raise ValueError("context inventory mismatch")
    by_project = defaultdict(list)
    def capture_order(ed):
        td = ed["temporal_decision"]
        return (not td["publication_date"], td["earliest_proven_public_date"] or "", ed["receipt_sha256"])

    for h in sorted(index):
        for edition in sorted(survey.editions[h], key=capture_order):
            if edition.get("integrity") == "EXACT_SHA":
                for pid in edition["project_ids"]:
                    by_project[pid].append(edition)
    gains = []
    for row in board["projects"]:
        pid = row["project_id"]
        fields = {f for f in ("deposit_type", "product")
                  if row["cells"][f]["status"] not in {"PRESENT", "NOT_APPLICABLE"}}
        if not fields:
            continue
        readings, editions = defaultdict(list), {}
        for ed in by_project[pid]:
            if ed["sha256"] in editions:
                continue
            for fact in physical_readings(pid, fields, ed, survey, board["cutoff"], registry):
                field = fact["field"]
                if fact["role"] not in allowed[field]:
                    raise ValueError("unexpected context role")
                readings[field].append((fact, ed["receipt_sha256"]))
                editions[ed["sha256"]] = ed
        for field, result in resolve_readings(pid, editions, readings, survey, editions).items():
            gains.append(dict(project_id=pid, column_id=field, entry=result["entries"][0], note=result["note"]))
    return gains


def legend_exclusions(board, survey):
    """Locate exact owner and canonical name in a nonregistered row for audit only."""
    from dataclasses import replace
    from urllib.parse import urlsplit
    from au_ree_v3.issuer_status import index_scope_aliases
    from au_ree_v3.registry import load_registry
    from research.census_recovery.passage_relations import inventory_key
    from research.census_recovery.resource_feedback import inventory_statement, panel

    registry = {p.project_id: p for p in load_registry(POLICY.with_name("project_registry_2026-11-28.json")).projects}
    missing = {p["project_id"] for p in board["projects"]
               if p["cells"]["deposit_type"]["status"] not in ("PRESENT", "NOT_APPLICABLE")}
    held = []
    for h, captures in sorted(survey.editions.items()):
        pending = missing.difference(pid for ed in captures for pid in ed["project_ids"])
        choices = [ed for ed in captures if ed.get("integrity") == "EXACT_SHA" and ed["kind"] == "pdf"
                   and (urlsplit(ed["final_url"]).hostname or "").endswith(".gov.au")
                   and ed["temporal_decision"]["status"] == "ELIGIBLE"]
        if not pending or not choices:
            continue
        ed = min(choices, key=lambda e: e["receipt_sha256"])
        pages = [n for n, raw in enumerate(survey.pages(h), 1) if any(panel(raw.splitlines()))]
        for pid in sorted(pending):
            project = registry[pid]
            alias = project.name.removesuffix(" Project")
            if not pages or alias not in index_scope_aliases(project):
                continue
            table = inventory_statement(replace(project, name=alias), ed, survey, pages, board["cutoff"],
                                        match_owner=True)
            if not table:
                continue
            scope = table["mre_scope"]
            for hit in inventory_key(scope, survey):
                held.append(dict(project_id=pid, column_id="deposit_type", sha256=h, page=hit["page"],
                                 locator=scope["evidence"]["locator"], row=scope["evidence"]["quote"],
                                 reason="A matched project and owner in a ranking do not register a geological source.",
                                 temporal_decision_id=ed["temporal_decision"]["decision_id"],
                                 receipt_sha256=ed["receipt_sha256"], **hit["relation"]["legend"]))
    return held
