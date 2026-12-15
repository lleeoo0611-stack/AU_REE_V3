"""Synchronise dated reviews and expose original context without borrowing grades or scope."""

import re

from au_ree_v3.census_display_standard import cell, entry
from au_ree_v3.census_display_exports import as_json, digest
from descriptive_evidence import names
from materialize import archived_review, refresh_reviews
from reported_context import GEOLOGY, STUDY, UNCERTAIN, passage_entry

SECTION = re.compile(r"\b(?:project|tenements?|prospect|deposit|geology|exploration)\b", re.I)
TABLE = re.compile(r"(?i)^\s*(?:table\s*[\d.-]+\s*[:\-–.]?|(?:ore reserve|resource) category\b)")
RESOURCE = re.compile(r"(?i)\b(?:mineral resource|MRE|JORC|resource estimates?)\b")
GRADE = re.compile(r"(?i)\b(?:TREO|TREYO|REO|NdPr|monazite|Nb2O5|THM|HM|heavy minerals?)\b")
PRODUCT_TEST = re.compile(r"(?i)\b(?:testwork|test work|concentrate|MREC|recovery|flotation)\b")
INTERCEPT = re.compile(r"(?i)\b\d+(?:\.\d+)?\s*m\s*(?:@|at)\s*[\d,.]+\s*(?:ppm|%)")
LABEL = dict(RESOURCE_ROW="同版資源表原文", ASSAY="試驗或產品組成", NON_RESOURCE="鑽孔或探勘目標",
             RESERVE="儲量原文", STUDY="研究或計畫原文", REFERENCE="資源提及，未選定估算")


def open_review(pid, project, window, work, cols):
    if not window or not archived_review(project, window["window"]):
        return
    cols.add("mre_status")
    project["cells"]["mre_status"] = cell()
    work[pid, "mre_status"] = dict(
        project_id=pid, column_id="mre_status", group="A", added=False, category="DATA_GAP",
        display_status="PRESENT", evidence={}, method="disclosure", task="更新查閱窗", outcome="BLOCKED",
        reason="新查閱窗未支持前次查閱結論。", next="核對同案資源聲明、估算日期及材料。",
    )


def negative_review(pid, review, project, scope, view):
    """Same C1 test as complete_project_resource_review. One source line locates the search, never proves absence."""
    if not review or project["mre_details"] or project["cells"]["mre_status"]["entries"]:
        return
    window = review["window"]
    if not window["no_mre_in_reviewed_sources"] or window["resource_mentions"]:
        return
    sources = sorted(r["source_sha256"] for r in window["reviewed"])
    for row in window["reviewed"]:
        h = row["source_sha256"]
        for page in row["pages"]:
            text = view.pages(h)[page - 1]
            quote = next((s.strip() for s in text.splitlines() if names(pid).search(s)), "")
            if not quote or not view.witness(h, page, quote):
                continue
            ed = scope[h]
            meta = dict(display_only=True, formal=False, mcda_eligible=False, role="REVIEW_WINDOW",
                        window_digest=digest(as_json(window)), temporal_decision=ed["temporal_decision"],
                        capture_sha256=ed["receipt_sha256"])
            anchor = dict(sha256=h, page=page, url=ed["final_url"], quote=quote,
                          locator=f"PDF page {page}, project anchor only", reviewed_sha256=sources, metadata=meta)
            item = entry("已查原件未見 MRE", "REVIEWED_ORIGINALS", anchor, scope=pid,
                         basis=f"{window['since']} – {window['cutoff']}，只涵蓋查閱清單中的可讀頁")
            return dict(entries=[item], ref=review["reference"], status="REVIEW_WINDOW",
                        note="案名只作定位。查閱結果依完整清單判定，不代表不適用或未曾估算。")


def annotation(edition, page, quote, role, pid, **extra):
    td = edition["temporal_decision"]
    meta = dict(role=role, subject_project=pid, display_only=True, formal=False, mcda_eligible=False,
                capture_sha256=edition["receipt_sha256"], temporal_decision_id=td["decision_id"], **extra)
    proof = dict(sha256=edition["sha256"], url=edition["final_url"], page=page, quote=quote,
                 locator=f"PDF page {page}", metadata=meta, published_at=td.get("publication_date") or "")
    return entry(LABEL[role], "SOURCE_EVIDENCE", proof, basis="原件摘錄，限詳情，不納入彙總或排名", scope=pid)


def same_statement(project, scope, view):
    """Only print the bound estimate block. Stop at the next table or reserve heading."""
    for item in project["cells"]["mre_scope"]["entries"]:
        anchor = item["evidence"]
        h, pg = anchor.get("sha256"), anchor.get("page")
        if h not in scope or not pg:
            continue
        lines = view.pages(h)[pg - 1].splitlines()
        key = " ".join(str(item["value"]).casefold().split())
        starts = [j for j, s in enumerate(lines) if len(key) > 7 and key in " ".join(s.casefold().split())]
        if len(starts) != 1:
            continue
        start = starts[0]
        stop = next((j for j in range(start + 1, min(start + 26, len(lines))) if TABLE.search(lines[j])),
                    min(start + 26, len(lines)))
        part = lines[start:stop]
        totals = [j for j, s in enumerate(part) if re.search(r"(?i)\btotal\b.{0,22}\d", s) and len(re.findall(r"\d+", s)) >= 3]
        if totals:
            quote = " ".join(" ".join(part[:totals[-1] + 1]).split())
            if GRADE.search(quote) and len(quote) <= 1800 and view.witness(h, pg, quote):
                yield annotation(scope[h], pg, quote, "RESOURCE_ROW", project["project_id"],
                                 statement_id=item["statement_id"], statement=key)


def quote_role(text):
    if INTERCEPT.search(text) or re.search(r"\bexploration target\b", text, re.I):
        return "NON_RESOURCE"
    if re.search(r"\b(?:ore|mineral) reserves?\b", text, re.I):
        return "RESERVE"
    if PRODUCT_TEST.search(text) and GRADE.search(text):
        return "ASSAY"
    if STUDY.search(text) and re.search(r"(?i)\b(?:results?|commenced|planned|completed|production|released)\b", text):
        return "STUDY"
    if RESOURCE.search(text) and GRADE.search(text):
        return "REFERENCE"


def sections(lines, alias):
    """Preserve original layout. A new project heading, figure or table closes the section."""
    for j, line in enumerate(lines):
        if not alias.search(line) or len(line.strip()) > 110 or not SECTION.search(line):
            continue
        if re.search(r"(?i)\b(?:other|nearby|adjacent|figure|table|map|tenement schedule|references)\b", line):
            continue
        part = [line]
        for s in lines[j+1:j+14]:
            if re.search(r"(?i)^\s*(?:table|figure|appendix)\b", s) or re.search(r"(?i)\bproject\b", s) and not alias.search(s):
                break
            part.append(s)
            if GEOLOGY.search(" ".join(part[1:])) and re.search(r"[.!?]", s):
                text = " ".join(" ".join(part).split())
                if re.search(r"(?i)\b(?:gold project|regional|technical discussion|contents|chinese|worldwide|another project)\b", text):
                    break
                if len(text) <= 780 and not re.search(r"(?i)\b(?:similar|unrelated|other|adjacent|nearby|compared|rejected|not|never|no)\b", text):
                    signal = GEOLOGY.search(text)
                    end = re.search(r"[.!?](?: |$)", text[signal.end():])
                    if end:
                        yield text[:signal.end()+end.start()+1]
                break


def excerpts(pid, pages, numbers, unique):
    from inputs import registry
    alias = names(pid)
    for pg in sorted(numbers):
        raw = pages[pg-1]
        for role, term, quote in linked_setting(" ".join(raw.split()), alias, registry[pid].name):
            yield pg, role, quote, term
        if pg in unique:
            for text in sections(raw.splitlines(), alias):
                host = re.search(r"(?i)\bhost rocks comprising (.{12,220})[.]$", text)
                if host and GEOLOGY.search(host[1]):
                    yield pg, "REPORTED_GEOLOGY", text, host[0].rstrip(".")
                elif (UNCERTAIN.search(text) or re.search("(?i)tentative|fractionated|potentially", text)):
                    yield pg, "EXPLORATION_MODEL", text, GEOLOGY.search(text)[0]
        for clause in re.split(r"(?<=[.!?])\s+(?=[A-Z])|[▪●•]", " ".join(raw.split())):
            if not 30 <= len(clause) <= 420 or not alias.search(clause):
                continue
            if role := quote_role(clause):
                yield pg, role, clause.strip(), ""


def read_context(project, index, scope, view, jobs, rule, window, fields, context):
    pid = project["project_id"]
    found = {}
    for row in same_statement(project, scope, view):
        found["RESOURCE_ROW"] = row
    geo, reports = [], []
    for h, ed in sorted(scope.items()):
        td = ed["temporal_decision"]
        if td["source_sha256"] != h or td["status"] != "ELIGIBLE":
            raise ValueError("invalid context clock")
        if "deposit_type" in fields and (model := tenure_model(pid, project, ed, view)):
            reports.append(model)
        aliases = index[h]["aliases"]
        numbers = aliases.get(pid, [])
        if not numbers:
            continue
        unique = sorted(set(numbers).difference(*(v for k, v in aliases.items() if k != pid)))
        rows, ref = jobs.run("section_context", [h, pid, numbers, unique, rule],
                             lambda: [list(x) for x in excerpts(pid, view.pages(h), numbers, unique)])
        for pg in numbers:
            text = view.pages(h)[pg-1]
            if "wt%" not in text or "concentrate" not in text.lower():
                continue
            for values, total, quote, caption in concentrate_panels(text.splitlines(), names(pid)):
                if view.witness(h, pg, quote):
                    found["concentrate:" + digest(as_json([caption, values, total]))] = annotation(
                        ed, pg, quote, "ASSAY", pid, oxide_rows=values, columns=["wt%"],
                        total_in_concentrate=total, product_caption=caption, material="concentrate")
        if "PRODUCT_PANEL" not in found:
            for pg in numbers:
                text = view.pages(h)[pg-1]
                if "wt% in MREC" not in text:
                    continue
                for values, total, quote in product_panels(pid, text.splitlines(), names(pid)):
                    if view.witness(h, pg, quote):
                        found["PRODUCT_PANEL"] = annotation(ed, pg, quote, "ASSAY", pid, oxide_rows=values,
                            columns=["wt% in MREC", "wt% as % of TREO"], total_in_mrec=total)
        for pg, role, quote, term in rows:
            if not view.witness(h, pg, quote):
                continue
            if role in {"REPORTED_GEOLOGY", "EXPLORATION_MODEL"}:
                geo.append((len(quote), h, pg, quote, ref, role, term))
            elif role not in found and not re.search(r"(?i)US\$|\$/kg|basket price|price assumptions", quote):
                found[role] = annotation(ed, pg, quote, role, pid)
    if reports and "deposit_type" not in context:
        context["deposit_type"] = dict(entries=[reports[0]], ref=digest(as_json(reports)), status="EXPLORATION_MODEL",
                                       note="官方報告的專案名稱與礦權號一致，內文描述探勘目標，非證實礦床。")
    if geo and "deposit_type" in fields and "deposit_type" not in context:
        _, h, pg, quote, ref, role, term = min(geo)
        fact = dict(sha256=h, page=pg, quote=quote, term=term, role=role,
                    start=" ".join(view.pages(h)[pg-1].split()).index(quote))
        context["deposit_type"] = dict(entries=[passage_entry(pid, fact, scope[h], view)], ref=ref,
                                       status=fact["role"], note="具名章節的原報地質背景或探勘模型，不得推定為已證實礦床。")
    if negative := negative_review(pid, window, project, scope, view):
        context["mre_status"] = negative
    return [found[k] for k in sorted(found)]


def refresh(doc, work, reviewed, inputs, store):
    if "disclosure_details" not in inputs:
        return {}
    import json
    windows = {i: r["evidence"]["resource_review"]["window"] for (i, f), r in reviewed.items()
               if "resource_review" in r["evidence"]}
    changed = refresh_reviews(doc, windows)
    for row in changed:
        d = work[row["project_id"], row["column_id"]]
        if row["action"] == "ARCHIVE_REVIEW":
            d["reopened"] = True
    details = json.loads(store.read(inputs["disclosure_details"]))
    for project in doc["projects"]:
        i = project["project_id"]
        if i in details:
            project["disclosure_details"] = details[i]
    return dict(review_changes=changed, disclosure_details=details)


def closed_panel(rows, totals):
    from au_ree_v3.comparability import TOTAL_REO_15
    from au_ree_v3.normalization import reported_interval

    return set(rows) == set(TOTAL_REO_15) and all(
        sum(reported_interval(r[k])[1] for r in rows.values()) <= reported_interval(v)[2]
        and sum(reported_interval(r[k])[2] for r in rows.values()) >= reported_interval(v)[1]
        for k, v in enumerate(totals)
    )


def concentrate_panels(lines, alias):
    """Read a named product assay in its own mass basis. Preserve the printed subscripts."""
    import unicodedata
    from decimal import Decimal

    compact = [" ".join(x.split()) for x in lines if x.strip()]
    for i, title in enumerate(compact[:-17]):
        if not re.fullmatch(r"(?i)table\s+\d+[.:]? rare earth oxide grade of (?:the )?[\w -]+ concentrate\.?", title):
            continue
        if not alias.search(title) or not re.fullmatch(r"(?i)oxide grade \(wt%\)", compact[i+1]):
            continue
        tail = re.fullmatch(r"(?i)TREO \(incl\. Y\) (\d+(?:\.\d+)?)", compact[i+17])
        if not tail or not 0 < Decimal(tail[1]) <= 100:
            continue
        rows = {}
        for raw in compact[i+2:i+17]:
            m = re.fullmatch(r"([A-Za-z0-9]+) (\d+(?:\.\d+)?)", unicodedata.normalize("NFKC", raw))
            if not m or m[1] in rows or not 0 < Decimal(m[2]) < 100:
                break
            rows[m[1]] = [m[2]]
        if closed_panel(rows, [tail[1]]):
            yield rows, tail[1], " ".join(compact[i:i+18]), title


def product_panels(pid, lines, alias):
    """Keep the two printed percentages separate, check closure with printed rounding intervals."""
    from au_ree_v3.normalization import reported_interval

    for j, line in enumerate(lines):
        if not re.fullmatch(r"REOs?\s+wt% in MREC\s+wt% as % of TREO", line.strip(), re.I):
            continue
        head = " ".join(lines[max(0, j-4):j])
        if not alias.search(head) or not re.search(r"(?i)composition of MREC", head):
            continue
        rows = {}
        for s in lines[j+1:]:
            if not s.strip():
                continue
            if m := re.fullmatch(r"\s*TREO\s+(\d+(?:\.\d+)?)\s*", s):
                total = m[1]
                if closed_panel(rows, [total, "100.000000"]):
                    yield rows, total, " ".join(" ".join(lines[max(0, j-4):lines.index(s, j+1)+1]).split())
                break
            tokens = s.strip().split()
            if len(tokens) != 3 or tokens[0] in rows or not all(
                re.fullmatch(r"\d+(?:\.\d+)?", x) and 0 < reported_interval(x)[0] < 100 for x in tokens[1:]
            ):
                break
            rows[tokens[0]] = tokens[1:]


def dated_scope(pid, window, index):
    """Do not extrapolate a filing with no project pages to a project-level negative."""
    if not window or not window["window"]["no_mre_in_reviewed_sources"]:
        return window
    source = window["window"]
    named = [r["source_sha256"] for r in source["reviewed"]
             if set(index[r["source_sha256"]]["aliases"].get(pid, [])) & set(r["pages"])]
    return dict(window, window=dict(source, named_documents=sorted(named),
                no_mre_in_reviewed_sources=bool(named), inventory_negative=True))


def tenure_model(pid, project, ed, view):
    """A government report must repeat the exact tenement and project on its cover."""
    from urllib.parse import urlsplit
    from public_intake import values

    if urlsplit(ed["url"]).hostname != "geoscience.nt.gov.au":
        return
    h = ed["sha256"]
    pages = view.pages(h)
    cover = " ".join(pages[0].split())
    anchor = names(pid).search(cover[:180])
    if not anchor or not re.match(r"\s+Project\b", cover[anchor.end():], re.I):
        return
    held = {str(t).replace(" ", "").upper() for t in values({pid: project}, pid, "tenements")}
    printed = {s.replace(" ", "").upper() for s in re.findall(r"\bEL\s*\d{4,6}\b", cover[:220], re.I)}
    if not printed or not printed <= held or not re.search(r"(?i)\b(?:annual|relinquishment|final) report\b", cover[:200]):
        return
    for n, body in enumerate(pages[1:4], 2):
        text = " ".join(body.split())
        for s in re.split(r"(?<=\.)\s+", text):
            signal = re.search(r"(?i)\balluvial (?:REEs?|rare earths?|deposits?)\b", s)
            if not signal or not re.search(r"(?i)\b(?:potential|prospective|targets?)\b", s):
                continue
            if re.search(r"(?i)\b(?:no|not|another|adjacent|similar|neighbouring|other projects?)\b", s):
                continue
            if not re.search(r"(?i)\b(?:REEs?|rare earths?)\b", s) or len(s) > 630:
                continue
            title = cover[:220].rsplit(" ", 1)[0]
            if not view.witness(h, 1, title) or not view.witness(h, n, s):
                continue
            fact = dict(sha256=h, page=n, quote=s, term="alluvial", role="EXPLORATION_MODEL", start=text.index(s))
            result = passage_entry(pid, fact, ed, view)
            result["evidence"]["metadata"].update(tenements=sorted(printed),
                column_fragments=[dict(page=1, quote=title, locator="PDF page 1, report title and tenure")])
            return result


def linked_setting(text, alias, name):
    """Read a literal project/setting relation, not the nearest rock name on the page."""
    for token in alias.finditer(text):
        left, right = text[max(0, token.start()-135):token.start()], text[token.end():token.end()+175]
        host = re.search(r"(?i)\b((?:intrusive|regolith|saprolite|clay|granite)[- ]hosted) "
                         r"(?:rare earth|REE) mineralis(?:ation|ations) (?:across|at|within) (?:the )?$", left)
        if host and not re.search(r"(?i)\b(?:no|not|never|unlikely|possible|possible analogue|adjacent|similar)\b", left):
            yield "REPORTED_GEOLOGY", host[1], text[token.start()-len(host[0]):token.end()]
        model = re.match(r"(?i)\s+REE\s+\((IAD|ionic adsorption|ion adsorption|carbonatite)\)", right)
        if model and re.search(r"(?i)exploration (?:focus|targets?)\b", left):
            yield "EXPLORATION_MODEL", model[0].strip(), text[token.start():token.end()+model.end()]
        terrain = re.match(r"(?i)(?:\s+(?:Li[-–]REE|REE|rare earths?))? Project(?: Tenements)? "
                           r"(?:are (?:favorably )?located within|is located in|in|lies within)"
                           r"[^.!?,;]{1,68}?\b((?:gneiss|granitoid[-‐– ]greenstone|greenstone|granite) terra(?:in|ne))\b", right)
        if terrain and not re.search(r"(?i)\b(?:near|adjacent|other|neighbouring)\b", terrain[0]):
            yield "REPORTED_GEOLOGY", terrain[1], text[token.start():token.end()+terrain.end()]
        deposit = re.match(r"(?i) is an? ([\w() -]{1,60} (uranium|REE|rare earth) deposit)\b", right)
        subject = re.search(r"(?i)\bexploration model (?:being )?investigated by [\w.-]+ at $", left)
        if deposit and subject and deposit[2].lower() in name.lower():
            yield "EXPLORATION_MODEL", deposit[1], text[token.start()-len(subject[0]):token.end()+deposit.end()]
