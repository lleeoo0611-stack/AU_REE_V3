"""Scope-local display proofs. Keep original wording and distinguish dated source from current facts."""

from collections import defaultdict
from datetime import datetime
from functools import lru_cache
import re
from urllib.parse import urlsplit
import inputs as z
from au_ree_v3.census_display_standard import entry
from au_ree_v3.census_display_evidence import source_anchor
from au_ree_v3.census_field_binding import (
    descriptive_value,
    reported_tenement_numbers,
    FIELD_RULES,
    latest_title_list,
    newest_binding,
)
from au_ree_v3.contracts.temporal import TemporalDecision, TemporalEvidence, evaluate_temporal
from au_ree_v3.census_input_diagnosis import CensusSourceSurvey
from au_ree_v3.development import (
    review_development_language,
    reported_calendar_date,
    publication_calendar_date,
    publication_milestone_matches,
)
from au_ree_v3.exchange_listing import same_registered_issuer, canonical_issuer_name
from au_ree_v3.issuer_status import index_scope_aliases
from au_ree_v3.researcher_resource_rules import publication_bound
from au_ree_v3.resource_table_binding import layout_line_spans
from au_ree_v3.sources import ContentStore, validate_edition_proofs
from zoneinfo import ZoneInfo

ROOT = z.W / "descriptive"
PROJECTS = z.registry
KEYS = z.keys("descriptive")
FIELD = defaultdict(set)
for i, f in KEYS:
    FIELD[i].add(f)
SITE = ContentStore(ROOT / "cas")
CONTACTS = defaultdict(list)
for capture in z.read(ROOT / "contacts.json"):
    if capture["temporal_decision"]["status"] != "ELIGIBLE":
        continue
    for issuer in capture["project_ids"]:
        CONTACTS[issuer].append(capture)


def clean(t):
    return " ".join(t.split())


def evidence(p, l, q):
    return dict(page=p, locator=f"PDF page {p}, line {l}", quote=clean(q))


def entries(i, f):
    return z.pr[i]["cells"][f]["entries"]


def short_name(project):
    n = re.split(
        r" — |\b(?:rare earths?|mineral sands?|ree|exploration|Li[–-]REE|critical minerals?|project|scandium|niobium|lithium)\b",
        project.name,
        1,
        flags=re.I,
    )
    return n[0].strip(" –-")


@lru_cache(None)
def names(i):
    reg = PROJECTS[i]
    names = set(index_scope_aliases(reg))
    short = short_name(reg)
    if len(short) >= 4 and sum(short_name(x).lower() == short.lower() for x in PROJECTS.values()) == 1:
        names.add(short)
    items = [re.escape(q).replace("–", r"[–/ -]") for q in sorted(names, key=lambda x: (-len(x), x))]
    return re.compile(r"(?<!\w)(?:" + "|".join(items or ["(?!)"]) + r")(?!\w)", re.I)


def proof_day(t):
    if not t or t["status"] != "ELIGIBLE" or t["cutoff"] > z.board["cutoff"]:
        return {}
    return publication_bound(TemporalDecision(**t), z.board["cutoff"])


def publication(editions):
    by = defaultdict(lambda: defaultdict(list))
    for ed in editions:
        t = ed["temporal_decision"]
        if "cutoff" not in t:
            proof = validate_edition_proofs(z.store, ed, ZoneInfo("Asia/Taipei"))
            td = evaluate_temporal(
                source_sha256=ed["sha256"],
                cutoff=z.board["cutoff"],
                observation_role="DOCUMENT",
                publication_date=ed["publication_date"],
                available_date=ed["available_date"],
                acquired_at=ed["acquired_at"],
                reacquired_at=ed["reacquired_at"],
                evidence=proof,
            )
            if t["decision_id"] != td.decision_id:
                raise ValueError("Inconsistent abbreviated temporal receipt")
            t = td.to_dict()
            ed = dict(ed, temporal_decision=t)
        if not proof_day(t) or t["source_sha256"] != ed["sha256"]:
            continue
        for i in FIELD.keys() & set(ed["project_ids"]):
            by[ed["sha256"]][i].append(ed)
    for h in sorted(by):
        for i in sorted(by[h]):
            candidates = by[h][i]
            ed = min(
                candidates,
                key=lambda q: (
                    not q["temporal_decision"]["publication_date"],
                    q["temporal_decision"]["cutoff"] != z.board["cutoff"],
                    proof_day(q["temporal_decision"])["publication_sort_day"],
                    q["receipt_sha256"],
                ),
            )
            yield h, i, ed


def historical_studies():
    """Re-read the archived study's native claim and the linked announcement archive."""
    results = {}
    for i in sorted(FIELD):
        if "development_stage" not in FIELD[i]:
            continue
        for a in entries(i, "latest_study"):
            p = a["evidence"]
            m = p.get("metadata", {})
            if not m.get("publisher_archive_sha256") or not m.get("publication_anchor"):
                continue
            h = p["sha256"]
            view = CensusSourceSurvey([dict(sha256=h, kind="pdf")], z.store.root)
            ref = m["publisher_archive_sha256"]
            if not all(z.store.path(d).is_file() for d in [ref, h, m["intake_sha256"]]):
                continue
            archive = z.store.read(ref)
            intake = z.store.read(m["intake_sha256"])
            token = m["publication_anchor"]
            day = publication_calendar_date(token["quote"])
            native = [p, token, m["mine_scope"], m["study_outcome"]]
            if h.encode() not in intake or m["publisher_archive"].split("#")[-1].encode() not in archive:
                continue
            if not all(view.witness(h, x["page"], x["quote"]) for x in native):
                continue
            proof = TemporalEvidence(h, "PUBLISHER_EDITION_RECORD", day, m["publisher_archive"], ref)
            stamp = evaluate_temporal(
                source_sha256=h, cutoff=z.board["cutoff"], publication_date=day, observation_role="DOCUMENT", evidence=[proof]
            )
            results[i] = dict(
                sha256=h,
                archive_sha256=ref,
                intake_sha256=m["intake_sha256"],
                url=p["url"],
                page=p["page"],
                quote=p["quote"],
                locator=p["locator"],
                date_anchor=token,
                date=day,
                stamp=stamp.to_dict(),
                prior_temporal_decision_id=m["temporal_decision_id"],
                role="HISTORICAL_COMPLETION_ONLY",
                scope=a["scope"],
                outcome=m["study_outcome"],
                mine_scope=m["mine_scope"],
                archive_ref=m["publisher_archive"],
            )
    return results


def issuer_office(i, p, lines, record):
    for j, s in enumerate(lines):
        match = re.search(r"\bUnlisted (Private|Public) Company\b", s, re.I)
        if not match or j < 1:
            continue
        company = lines[j - 1]
        asset = s[: match.start()].strip()
        if not same_registered_issuer(PROJECTS[i].developer, company):
            continue
        if not names(i).search(asset):
            continue
        page = evidence(p, j + 1, s)
        issuer = evidence(p, j, company)
        record(
            "listing",
            match[0],
            page,
            "PUBLISHER_REPORTED_UNLISTED_TYPE",
            "出版者對該法人的歷史直報，未核實現況。公眾公司不等於上市公司。",
            issuer=issuer,
            asset=asset,
        )
        return page


def exchange_line(i, p, lines, record):
    identity = next(
        (evidence(p, k + 1, s) for k, s in enumerate(lines) if same_registered_issuer(s, PROJECTS[i].developer)),
        None,
    )
    if identity:
        for j, s in enumerate(lines):
            tag = re.search(r"\b(LSE|ASX|AIM|TSX|NYSE)\s*:\s*([A-Z]{2,6})\b", s)
            if (
                tag
                and names(i).search(s)
                and canonical_issuer_name(identity["quote"]).split()[0] in s.lower().split()
            ):
                record(
                    "listing",
                    tag[0],
                    evidence(p, j + 1, s),
                    "PUBLISHED_EXCHANGE_IDENTIFIER",
                    "原件所載交易所及代碼，僅供歷史辨識，未證實目前狀態。",
                    issuer=identity,
                )


def studies(i, p, raw, lines, page, record):
    if page:
        for n, s in enumerate(lines):
            if not re.search(r"^Project Status\b", s, re.I):
                continue
            spans = layout_line_spans(raw[n], p, n + 1, disjoint=True)
            if len(spans) < 2:
                continue
            limit = spans[1].start_column - 1
            pieces = []
            for j in range(n + 1, min(len(lines), n + 9)):
                token = clean(raw[j][:limit])
                if not token:
                    continue
                if re.match("Offtake|Capital Cost|Employment", token, re.I):
                    break
                pieces.append(evidence(p, j + 1, token))
            statement = " ".join(a["quote"] for a in pieces)
            match = re.match(
                r"(Feasibility Study) [–-] completed in (20\d\d)(?: and updated.{0,65}?recently in (\w+ 20\d\d))?",
                statement,
                re.I,
            )
            if match and match[2] <= z.board["cutoff"][:4]:
                value = match[1] + " · " + match[2] + (" · 更新 " + match[3] if match[3] else "")
                record(
                    "latest_study",
                    value,
                    pieces[0],
                    "DATED_COMPLETED_STUDY",
                    "按專案狀態欄所載完成年份與更新月展示，未納入進行中的重編研究。",
                    subject=page,
                    completed=match[2],
                    update=match[3],
                    column_fragments=pieces,
                    column_end=limit,
                )
        for j, s in enumerate(lines):
            m = re.match(r"^(PFS|DFS|BFS) completed in ([A-Za-z]+ 20\d\d)", s)
            if not m or not j or not names(i).search(lines[j - 1]):
                continue
            date = reported_calendar_date(m[2])
            if date <= z.board["cutoff"]:
                record(
                    "latest_study",
                    m[1] + " · " + date,
                    evidence(p, j + 1, s),
                    "DATED_COMPLETED_STUDY",
                    "已完成研究的原報月份。排除仍預期或進行中的更新。",
                    subject=page,
                    completed=date,
                    subject_clause=evidence(p, j, lines[j - 1]),
                )
    for j, s in enumerate(lines):
        if not re.search(r"\bcompleted for\b", s, re.I):
            continue
        match = re.search(
            r"\b(20\d\d) (Definitive Feasibility Study|Pre-Feasibility Study|Scoping Study) completed for ([^,.]+)",
            s,
            re.I,
        )
        if not match or not names(i).search(match[3]) or match[1] > z.board["cutoff"][:4]:
            continue
        language = review_development_language(s)
        att = descriptive_value("development_stage", s)
        if not att or att.get("claim_role") != "COMPLETED":
            continue
        record(
            "latest_study",
            att["value"] + " · " + match[1],
            evidence(p, j + 1, s),
            "DATED_COMPLETED_STUDY",
            "原報明示同範圍研究的完成年份。未將較晚公告日或較大範圍的更新當作該年。",
            meaning=att,
            completed=match[1],
            roles=language,
            subject=match[3],
        )


def domain_proof(i, h, record):
    """Join PDF contact block to a real public homepage and its literal legal name."""
    for ed in CONTACTS.get(i, ()):
        website = z.read(ROOT / "routes.json")
        route = next(
            r for r in website if r["url"] == ed["url"] and r.get("capture_sha256") == ed["receipt_sha256"]
        )
        witness = next((q for q in route["witnesses"] if q["sha256"] == h and q["project_id"] == i), None)
        if not witness:
            continue
        html = SITE.read(ed["sha256"]).decode("utf-8", "replace")
        page = z.survey.pages(h)
        identity = re.search(r"(?is)<title[^>]*>([^<>]+)</title>", html)
        if not identity:
            continue
        reg = PROJECTS[i]
        printed = clean(re.split(" [-–|] ", identity[1])[0])
        issuer = next(
            (
                evidence(n, j, s)
                for n, body in enumerate(page, 1)
                for j, s in enumerate(body.splitlines(), 1)
                if printed.casefold() in clean(s).casefold()
            ),
            None,
        )
        alias = next(
            (
                evidence(n, j, s)
                for n, body in enumerate(page, 1)
                for j, s in enumerate(body.splitlines(), 1)
                if names(i).search(clean(s))
            ),
            None,
        )
        if not alias:
            continue
        host = urlsplit(ed["final_url"]).hostname.removeprefix("www.")
        if not urlsplit(ed["url"]).hostname.endswith(host):
            continue
        if not same_registered_issuer(printed, reg.developer):
            if not issuer:
                continue
            company = canonical_issuer_name(reg.developer).removesuffix(" pty ltd")
            if company != canonical_issuer_name(printed):
                if not reg.listing_code or not re.search(
                    rf"\b{re.escape(printed)}\s*\(?ASX(?:\s+Code)?\s*:\s*{re.escape(reg.listing_code)}\b",
                    clean(page[0]),
                    re.I,
                ):
                    continue
        record(
            "issuer_website",
            ed["final_url"],
            evidence(witness["page"], witness["line"], witness["quote"]),
            "ORIGINAL_ISSUER_REFERENCE",
            "原件網域經發行人首頁名稱及專案核對，非檔案寄存主機。",
            issuer=issuer,
            project_anchor=alias,
            contact=ed["url"],
            html_title=clean(identity[1]),
            site_sha256=ed["sha256"],
            site_capture=ed["receipt_sha256"],
            site_temporal=ed["temporal_decision"],
        )


def title_codes(i, p, raw, lines, record):
    for j, s in enumerate(lines):
        if not reported_tenement_numbers(s):
            continue
        text = clean(" ".join(lines[max(0, j - 2) : j + 1]))
        if re.search(
            r"\b(?:surrender|references?|adjoining|adjacent|nearby|outside|other licence|scandium mineralisation)\b",
            text,
            re.I,
        ):
            continue
        direct = re.search(r"([\w– -]{2,45}?) project within ((?:RL|EL|ML|ELA)\s*\d{3,6})\b", text, re.I)
        if direct and names(i).search(direct[1]):
            record(
                "tenements",
                direct[2],
                evidence(p, f"{j}-{j + 1}", direct[0][names(i).search(direct[1]).start() :]),
                "SAME_PROJECT_TITLE_CLAUSE",
                "已核對開發專案所在礦權，未將另一区域併入。",
            )
        heading = next(
            (
                evidence(p, k + 1, t)
                for k, t in enumerate(lines[:4])
                if names(i).search(t) and "project" in t.lower()
            ),
            None,
        )
        if heading and re.search(
            r"\btenement area is secured by (?:retention |exploration |mining )?licen[sc]e\b", s, re.I
        ):
            record(
                "tenements",
                " · ".join(reported_tenement_numbers(s)),
                evidence(p, j + 1, s),
                "PROJECT_TENEMENT_SCHEDULE",
                "專案專屬表列明的礦權，未認定現行權屬。",
                subject=heading,
            )
        group = re.search(r"\bBlocks? (\d)\s*and (\d)\b", text, re.I)
        if not group or not re.search(rf"\bBlocks? {group[1]}\s*and {group[2]}\b", PROJECTS[i].name, re.I):
            continue
        if not re.search(
            r"\b(?:MRE|resource).*\b(?:REE|rare earth)\b.*(?:comprises|hosted within) four exploration licen[sc]es",
            text,
            re.I,
        ):
            continue
        alias = short_name(PROJECTS[i]).replace("Mount ", "Mt ")
        if not any(a.casefold() in text.casefold() for a in [alias, short_name(PROJECTS[i])]):
            continue
        codes = reported_tenement_numbers(s)
        if len(codes) == 4:
            record(
                "tenements",
                " · ".join(codes),
                evidence(p, f"{j - 1}-{j + 1}", text),
                "SAME_PROJECT_TITLE_CLAUSE",
                "同一估算分區專屬礦權清單，不推定目前持有情形。",
            )


from au_ree_v3.development import (
    publication_milestone_policy_definition,
    explicit_exploration_event,
    exploration_activity_matches,
)
from types import SimpleNamespace

MILESTONE = publication_milestone_policy_definition()
DATES = re.compile(
    r"\b(?:[0-3]?\d(?:st|nd|rd|th)? )?(?:January|February|March|April|May|June|July|August|September|October|November|December) 20\d{2}\b",
    re.I,
)
REE = re.compile(r"\b(?:rare earths?|H?REE[s]?|TREO|REO|NdPr)\b", re.I)


def verified_source_date(pages):
    for p, body in enumerate(pages[:3], 1):
        for ix, l in enumerate(body.splitlines(), 1):
            q = clean(l)
            if p != 1 and not q.startswith("Publication date:"):
                continue
            m = DATES.search(q)
            if m and (
                q == m[0]
                or re.match(
                    r"^(?:ASX (?:release|announcement)|publication date:?)\s*[|:/-]*\s*" + re.escape(m[0]), q, re.I
                )
            ):
                try:
                    return {**evidence(p, ix, q), "day": publication_calendar_date(m[0])}
                except ValueError:
                    continue


def report_scope(i, h):
    return [a["evidence"] for a in entries(i, "mre_scope") if a["evidence"].get("sha256") == h]


def mineral_milestone(i, h, body, record):
    """Apply the existing milestone matcher to native spans, with role-specific anchors on one page."""
    scope = report_scope(i, h)
    revised = revised_scope(i, h)
    if revised:
        scope = [revised["scope"]]
    if not scope or not REE.search(body):
        return
    text = clean(body)[:4000]
    title = names(i).search(text)
    if not title:
        return
    notice = re.search(MILESTONE["publication_notice"], text[:325], re.I)
    issuer = re.search(MILESTONE["publisher"], text, re.I)
    date = DATES.search(text[:325], notice.start() if notice else 0) if revised else DATES.search(text[:325])
    action = re.search(MILESTONE["publication_action"], text, re.I)
    result = re.search(MILESTONE["outcome_value"], text, re.I)
    if not all((notice, issuer, date, action, result)):
        return
    try:
        day = publication_calendar_date(date[0])
    except ValueError:
        return
    if len(day) != 10 or day > z.board["cutoff"]:
        return
    end = max(title.end(), issuer.end(), result.end(), action.end())
    stop = text.find(". ", end)
    end = stop + 1 if 0 <= stop - end < 450 else min(end + 160, len(text))
    header = text[:end]
    if not REE.search(header):
        return
    claim = header[min(notice.start(), date.start(), title.start(), issuer.start()) :]
    fields = {
        "DEVELOPMENT_STAGE_CLAIM": claim,
        "DEVELOPMENT_PROJECT_SCOPE": title[0],
        "DEVELOPMENT_PUBLICATION_DATE": text[: max(date.end(), notice.end())],
        "DEVELOPMENT_PUBLICATION_ISSUER": issuer[0],
        "DEVELOPMENT_PUBLICATION_TITLE": header,
        "DEVELOPMENT_PUBLISHED_RESULT": header,
    }
    spans = []
    for role, q in fields.items():
        at = text.index(q)
        spans.append(
            SimpleNamespace(role=role, source_sha=h, page=1, quote=q, text_span={"start": at, "end": at + len(q)})
        )
    if publication_milestone_matches("MRE", date[0], spans):
        record(
            "development_stage",
            "已公布礦產資源估算（不晚於 " + day + "）",
            dict(page=1, locator=f"PDF page 1, first {len(header)} folded characters", quote=header),
            "DATED_MRE_RELEASE",
            "同範圍已公布的資源估算，日期僅為完成上界，不推定生產狀態。",
            publication_date=day,
            rule_ref="E-20",
            mre_scope=scope,
            revision=revised,
            anchor_spans={a.role: a.text_span for a in spans},
        )


def geology(i, p, lines, record, extra):
    for j, q in enumerate(lines):
        if not names(i).search(q):
            continue
        if re.search(
            r"\b(?:peers?|analogues?|whereas|compared|such as|adjacent|nearby|target|nearest|close(?:st)? to|excluding|similar to)\b",
            q,
            re.I,
        ):
            match = re.search(
                r"\b(?:whereas|while) (at [^,.;]{3,45} the REEs? (?:is|are) hosted in [^,;.]{4,150}?)(?= and require|[.;])",
                q,
                re.I,
            )
            if match and names(i).search(match[1]):
                extra(
                    "deposit_type",
                    evidence(p, j + 1, match[1]),
                    "AFFIRMATIVE_HOST_CLAUSE",
                    "僅保存本案原文賦存子句，現有受控詞表無該類別。排除對照礦床分類。",
                )
            continue
        for offset in (1, 2):
            if j + offset > len(lines):
                continue
            phrase = clean(" ".join(lines[j : j + offset]))
            if re.search(
                r"\b(?:including|peer|analogue|compared|potential|nearby|adjacent|conceptual|outside|similar|elsewhere|surrounding|proposed|elsewhere|prospectivity|regional|targets?)\b",
                phrase,
                re.I,
            ):
                continue
            if not REE.search(phrase) and "heavy mineral sand" not in phrase.lower():
                continue
            desc = descriptive_value("deposit_type", phrase)
            if re.search(
                r"\b(?:combined|and the|prospectus|limited|table|figure|other|nearby|within [^ ]+ of)\b", phrase, re.I
            ):
                continue
            if not re.search(
                r"\b(?:is an?|is hosted|are hosted|hosts?|confirmed|identified|occurs? in|discovered|intersected|contains?)\b",
                phrase,
                re.I,
            ):
                continue
            if desc:
                record(
                    "deposit_type",
                    desc["value"],
                    evidence(p, j + 1, phrase),
                    "CONTROLLED_GEOLOGICAL_DESCRIPTION",
                    "同案受控詞表肯定句，未推定萃取性或化學流程。",
                    meaning=desc,
                    rule_ref="F-6/F-19",
                )
            elif offset == 1 and re.search(
                r"(?:REE(?:s| mineralisation)?|Rare earths?)\b.{0,55}\b(?:is|are) (?:predominantly )?hosted in ",
                phrase,
                re.I,
            ):
                extra(
                    "deposit_type",
                    evidence(p, j + 1, phrase),
                    "AFFIRMATIVE_HOST_CLAUSE",
                    "保留原件明示賦存語句，礦物或圍岩原文不足以核定既有礦床分類。",
                )


def activity(i, p, lines, record):
    for j, s in enumerate(lines):
        if not names(i).search(s):
            continue
        claim = re.search(
            r"\b[\w-]+ (?:have|has) been operating the [^.]{2,45}? mine(?: and concentrator)? since (?:19|20)\d\d\b",
            s,
            re.I,
        )
        if claim and names(i).search(claim[0]):
            record(
                "development_stage",
                "礦場及選礦廠自 " + claim[0][-4:] + " 年營運（原報）",
                evidence(p, j + 1, claim[0]),
                "DIRECT_OPERATING_ASSERTION",
                "原件明示礦場實際營運，僅限當時直報。未將過去可研、擴建或下游工廠當作現況。",
            )
        if not REE.search(s) or re.search(
            r"\b(?:planned|not|no |adjacent|references?|other|target|ongoing|gold|lithium|copper)\b", s, re.I
        ):
            continue
        for m in DATES.finditer(s):
            if explicit_exploration_event(m[0], s):
                day = publication_calendar_date(m[0])
                if day <= z.board["cutoff"]:
                    record(
                        "development_stage",
                        "探勘（" + day + "）",
                        evidence(p, j + 1, s),
                        "DATED_EXPLORATION_EVENT",
                        "保留活動日期，未推定任何後續研究已完成。",
                        event_date=day,
                        rule_ref="E-5",
                    )


def latest_announcement(i, h, p, lines, record, clock):
    day = clock["published_at"]
    if not day:
        return
    registered = [
        a["evidence"]
        for target in z.pr
        for a in entries(target, "latest_announcement")
        if a["value"] == day and a["evidence"].get("sha256") == h
    ]
    if not registered:
        return
    for j, s in enumerate(lines):
        if not names(i).search(s):
            continue
        if (
            re.search(r"(^|\W)(?:[^ ]+ +){0,5}(?:Li|REE|rare earths?)\s*[–/-]?\s*REE?\b", s, re.I)
            and re.search(r"\bproject\b", s, re.I)
            and not re.search(r" (?:and|or) ", s, re.I)
        ):
            record(
                "latest_announcement",
                day,
                evidence(p, j + 1, s),
                "REGISTERED_ANNOUNCEMENT_DATE",
                "已查合格原件中最後點名的公告日，只反映歷史披露，不用於目前身分或營運判定。",
                publication=registered[0],
                current_issuer_check=False,
            )


def issuer_news():
    """Require both a public news dateline and matching timestamp metadata. Strip navigation and other news."""
    from au_ree_v3.documents import DocumentCache

    view = DocumentCache()
    news = defaultdict(list)
    for e in z.read(ROOT / "editions.json"):
        if e["kind"] != "html":
            continue
        h = e["sha256"]
        active = [i for i in e["project_ids"] if "latest_announcement" in FIELD.get(i, ())]
        if not active:
            continue
        clock = proof_day(e["temporal_decision"])
        if not clock:
            continue
        content = SITE.read(h)
        tag = re.search(
            r'<meta\s+property="article:published_time"\s+content="(20\d\d-\d\d-\d\d)T[^"]+"',
            content.decode("utf-8", "replace"),
        )
        if not tag or tag[1] > clock["publication_sort_day"]:
            continue
        frags = view.html(content, h).fragments
        label = datetime.strptime(tag[1], "%Y-%m-%d").strftime("%B %-d, %Y")
        date = next((n for n, r in enumerate(frags) if clean(r.text) == label), None)
        if date is None:
            continue
        article = []
        for q in frags[date + 1 :]:
            text = clean(q.text)
            if re.search(
                r"^(?:share on social|read more|related news|latest updates|recent posts|previous|next|copyright)",
                text,
                re.I,
            ):
                break
            article.append(q)
        for i in active:
            sites = [x["final_url"] for x in CONTACTS.get(i, ())] + [
                a["value"] for a in entries(i, "issuer_website")
            ]
            host = urlsplit(e["final_url"]).hostname.removeprefix("www.")
            if not any(urlsplit(x).hostname.removeprefix("www.") == host for x in sites):
                continue
            q = next((r for r in article if len(clean(r.text)) > 38 and names(i).search(clean(r.text))), None)
            if not q:
                continue
            proof = TemporalEvidence(h, "PUBLISHER_EDITION_RECORD", tag[1], e["final_url"], h)
            stamp = evaluate_temporal(
                source_sha256=h,
                publication_date=tag[1],
                cutoff=z.board["cutoff"],
                observation_role="DOCUMENT",
                acquired_at=e["acquired_at"],
                evidence=[proof],
            )
            if stamp.status != "ELIGIBLE":
                continue
            day = tag[1]
            cite = dict(page=None, quote=clean(q.text), locator=q.locator)
            news[i].append(
                dict(
                    field="latest_announcement",
                    role="ISSUER_NEWS_DATELINE",
                    rule_id="R-BIND-DESCRIPTIVE",
                    sha256=h,
                    **cite,
                    **publication_bound(stamp, z.board["cutoff"]),
                    value=day,
                    candidate_value=day,
                    clause=dict(value=day),
                    note="發行人官網已讀新聞正文點名專案。採網頁發布日期，排除活動日期和其他新聞連結。",
                    metadata=dict(
                        published_tag=tag[0], origin_temporal=e["temporal_decision"], source_kind="html"
                    ),
                    source_date=dict(day=day, locator=frags[date].locator, quote=label),
                    receipt=e["receipt_sha256"],
                    url=e["final_url"],
                )
            )
    return news


def revised_scope(i, h):
    revised = z.ev.get("new_statement", {})
    if i != revised.get("project_id") or revised["source"]["sha256"] != h:
        return {}
    event = revised["publication"]
    if not z.store.path(event["index_sha256"]).is_file():
        return {}
    index = z.store.read(event["index_sha256"])
    if event["item"]["documentKey"].encode() not in index:
        return {}
    for a in [
        event["release"],
        revised["scope"],
        revised["issuer"],
        revised["project_link"],
        *revised["captions"],
    ]:
        if not z.survey.witness(h, a["page"], a["quote"]):
            return {}
    return dict(
        publication=event,
        scope=revised["scope"],
        issuer=revised["issuer"],
        project_link=revised["project_link"],
        statement_id=revised["statement_id"],
    )


def actual_activity(i, h, body, record):
    text = clean(body)
    if not REE.search(text[:1100]):
        return
    title = names(i).search(text[:440])
    match = DATES.search(text[:340])
    if not title or not match or title.start() <= match.start():
        return
    try:
        day = publication_calendar_date(match[0])
    except ValueError:
        return
    if len(day) != 10 or day > z.board["cutoff"]:
        return
    cut = match.end()
    head = text[:cut]
    maxlen = 820
    para = text[cut : cut + maxlen]
    # A report mentioning unrelated projects must not supply the result of the first.
    if re.search(
        "quarterly|annual report|previous announc|previous drilling|gold|copper|uranium|planned|exploration target",
        text[: cut + maxlen],
        re.I,
    ):
        return
    ore = report_scope(i, h)
    completed = re.search(
        r"\b(?:Mineral Resource Estimate|MRE)(?:\s+\(MRE\))? completed for [^.;:]{4,180}", para, re.I
    )
    if completed and ore and names(i).search(completed[0]) and REE.search(completed[0]):
        norm = re.sub(r"\s+\(MRE\)", "", completed[0])
        typed = descriptive_value("development_stage", norm)
        if typed and typed["code"] == "MRE" and typed["claim_role"] == "COMPLETED":
            record(
                "development_stage",
                "已完成礦產資源估算（不晚於 " + day + "）",
                dict(page=1, locator=f"PDF page 1, folded offset {cut + completed.start()}", quote=completed[0]),
                "DATED_MRE_RELEASE",
                "明示已完成的資源估算。公告日為時間上界，未作可研或生產判定。",
                publication_date=day,
                release_header=head,
                normalized_role=norm,
                typed=typed,
                mre_scope=ore,
                rule_ref="E-20",
            )
    if ore:
        return

    def anchored(start, end, role):
        return SimpleNamespace(
            page=1, source_sha=h, text_span=dict(start=start, end=end), role=role, quote=text[start:end]
        )

    when = anchored(0, cut, "DEVELOPMENT_EXPLORATION_RESULTS_DATE")
    name = anchored(title.start(), title.end(), "DEVELOPMENT_PROJECT_SCOPE")
    for m in re.finditer(r"[.;•▪](?=\s|$)", para):
        if m.end() + cut <= title.end():
            continue
        clause = anchored(cut + 1, cut + m.end(), "DEVELOPMENT_STAGE_CLAIM")
        if not REE.search(clause.quote):
            continue
        if not exploration_activity_matches(match[0], clause, name, [when]):
            continue
        if re.search(
            r"\b(?:commodity|old|historical|previous|planned|expected|nearby|no|metallurgical|off[- ]?take)\b",
            clause.quote,
            re.I,
        ):
            return
        if "targeting" in clause.quote.lower() and not re.search(r"\bhas commenced\b", clause.quote, re.I):
            return
        record(
            "development_stage",
            "探勘活動公告（" + day + "）",
            dict(page=1, locator=f"PDF page 1, folded offset {cut + 1}", quote=clause.quote),
            "DATED_EXPLORATION_EVENT",
            "本案已揭露的探勘活動。日期為公告日期，未推定後續研究進度或正式資源估算。",
            event_date=day,
            release_header=head,
            claim=clause.text_span,
            scope_span=name.text_span,
            rule_ref="E-5",
        )
        break


def project_schedule(pid, page, raw, record, listing):
    """Read dated, row-labelled annual schedules even when the project precedes the licence."""
    from au_ree_v3.census_field_binding import named_schedule_rows

    if not listing:
        return
    lines = raw.splitlines()
    dates = list(re.finditer(r"\bheld at (\d{1,2} [A-Za-z]+ 20\d{2})\b", clean(raw), re.I))
    if len(dates) != 1:
        return
    try:
        as_of = publication_calendar_date(dates[0][1])
    except ValueError:
        return
    if as_of > listing["day"]:
        return
    others = [names(other) for other in z.registry if other != pid]
    matches = named_schedule_rows(lines, page, names(pid), others)
    for n, title, header_line in matches:
        record("tenements", title, evidence(page, n, lines[n-1]), "PROJECT_TENEMENT_SCHEDULE",
               f"原報逐列標示專案的礦權清單，截至 {as_of}，非目前權屬認定。",
               schedule_date=as_of, issuer_index=listing, schedule_header=evidence(page, header_line, lines[header_line-1]))


PROSPECT_NOTE = "限同版原報的具名礦區或礦點，依既有賦存詞彙展示，不外推至整案或推定離子吸附。"


def locate(body, p, quote):
    if body.count(quote) == 1:
        start = body.index(quote)
        return dict(
            page=p, quote=quote, locator=f"PDF page {p}, folded characters {start}:{start + len(quote)}"
        )


def prospect_descriptions(pid, pages, capture):
    from au_ree_v3.census_field_binding import prospect_caption, confirmed_prospect_host
    from au_ree_v3.deposit_classification import INTERPRETED_VERSION, INTERPRETED_SHA

    cover = clean(pages[0])
    reg = PROJECTS[pid]
    if not prospect_caption(reg, cover):
        return
    if any(prospect_caption(other, cover) for key, other in PROJECTS.items() if key != pid):
        return
    for page, raw in enumerate(pages, 1):
        text = clean(raw)
        for quote, scope, meaning, caption in confirmed_prospect_host(reg, cover, text):
            anchor = locate(text, page, quote)
            link = locate(cover, 1, caption)
            if anchor and link:
                capture("deposit_type", meaning["value"], anchor, "CONTROLLED_GEOLOGICAL_DESCRIPTION",
                        PROSPECT_NOTE, scope=scope, rule_ref="F-6/F-19", meaning=meaning,
                        rules_sha256=INTERPRETED_SHA, classification_version=INTERPRETED_VERSION,
                        column_fragments=[link])
