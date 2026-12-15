"""Resolve explicit subject–predicate chains in the physical reading order of a registered PDF.
Only contiguous, original, locally linked text is display evidence.
"""

import re

EXCLUDE = re.compile(
    r"\b(?:not|no|never|adjacent|other projects?|nearby|analogu?e?s?|compared|similar|unlike|"
    r"neighbou?ring|withdrawn|abandon\w*|rejected|prior|formerly|targeted by|historical|"
    r"competitor|cancelled|failed|replaced|excluding|without|literature|references)\b", re.I)
ROCK = (r"(?:deeply weathered |weathered |unweathered |alkaline |peralkaline )?"
        r"(?:igneous rock \([a-z-]+\)(?=\W|$)|granites?|trachytes?|gneiss(?:es)?|carbonatites?|"
        r"syenites?|granodiorites?|sandstones?|pegmatites?|volcanic rocks?|regolith|saprolite)")
MODEL = (r"(?:ion[- ]adsorption[- ]type|clay[- ]hosted|ionic clay|palaeochannel[- ]hosted) "
         r"(?:rare earths?|REEs?)(?: in palaeochannels)?")
DEPOSIT = re.compile(r"(?i)\b(?:contains|includes|hosts) (?:the )?([a-z][\w-]{2,}) deposit\b")
MATERIAL = (r"(?:[a-z]+-rich )?(?:heavy mineral concentrate|rare earth concentrate|mixed rare earth (?:oxide|carbonate|hydroxide)|"
            r"monazite concentrate|xenotime concentrate|NdPr oxide)")
ACTION = re.compile(r"(?i)\b(?:may be amenable to|is planned to use|is proposed to use|will use|"
                    r"is designed to use) [^.]{0,105}?\b(?:circuit|process|flowsheet) to "
                    r"(?:produce|deliver|recover) (?:an? )?("+MATERIAL+r")\b")
TARGET = re.compile(r"(?i)\b(?:shows? potential to host|is prospective for|is targeting) "
                    r"(?:(?!\band [^ ]+ project\b)[^.]){0,55}?\b("+MODEL+r")\b")
HOST = re.compile(r"(?i)\b(?:the )?project(?: area)? is underlain by ("+ROCK+r")\b")
GEO = re.compile(r"(?i)\b("+ROCK+r")(?!\w)")
SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z])|\s*[•▪●]\s*")


def deposit_chain(sentence, following):
    """An explicit deposit noun must recur as the subject, without a second owner."""
    matches = list(DEPOSIT.finditer(sentence))
    if len(matches) != 1 or EXCLUDE.search(following):
        return
    label = matches[0][1]
    link = re.match(re.escape(label)+r" (?:is|comprises|consists of) (?:an? )?", following, re.I)
    if link and (rock := GEO.search(following, link.end(), link.end()+100)):
        prefix = following[link.end():rock.start()]
        if not re.search(r"(?i)\b(?:at|near|north|south|may|potentially|possibly|explor\w*|or|but|and)\b|[.;:]", prefix):
            return rock[1], label


# A process objective is conditional evidence even when the test itself is complete.
FEED = re.compile(r"(?i)\b(?:determine|test|assess|evaluate) the amenability of (?:the )?$")
GOAL = re.compile(r"(?i) (?:ores?|ironstones?|mineralisation|samples?|clays?) to produce "
                  r"(?:a |an )?(?:commercially treatable |saleable )?("+MATERIAL+r")\.$")
STUDIES = re.compile(r"(?i)\bmetallurgical (?:bench[- ]?top |bench[- ]?scale )?(?:studies|tests) "
                     r"(?:undertaken|conducted) at (?:its |the )?$")
PATH = re.compile(r"(?i)^These (?:encouraging )?(?:outcomes|results) (?:include|show) a potential "
                  r"pathway (?:towards?|to) the production of (?:a |an )?(?:saleable )?("+MATERIAL+r")\b")


def process_objective(sentence, following, anchor):
    prefix, after = sentence[:anchor.start()], sentence[anchor.end():]
    if FEED.search(prefix) and (goal := GOAL.match(after)):
        return goal[1], sentence
    if not STUDIES.search(prefix) or not re.match(
        r"(?i)^(?: [a-z-]+){0,3} project(?: \(the project\))?(?:, located in [a-z -]+)?\.$", after
    ) or re.search(r"(?i)\b(?:and|or|other)\b", after):
        return
    if not EXCLUDE.search(following) and (goal := PATH.match(following)):
        return goal[1], sentence+" "+following


def regional_setting(raw, alias, fields):
    """An explicitly regional basement name in a project section, never a deposit class."""
    if "deposit_type" not in fields:
        return
    text = " ".join(raw.split())
    for hit in re.finditer(r"\bRegionally, the basement rocks in the area are referred to as the "
                           r"[A-Z][a-z-]+(?: [A-Z][a-z-]+)? (?:Gneiss|Granite|Complex)\b", text):
        after = text[hit.end():].split(". ", 1)
        if len(after) != 2 or len(after[0]) > 260 or not after[1].startswith("The "):
            continue
        name = alias.match(after[1], 4)
        if not name or not re.match(r"(?i) project is prospective for ", after[1][name.end():]):
            continue
        ending = re.match(r".{1,280}?\.(?= |$)", after[1])
        if not ending:
            continue
        quote = hit[0]+after[0]+". "+ending[0]
        heading = text[max(0, hit.start()-650):hit.start()]
        titles = [m for m in alias.finditer(heading) if heading[m.end():].startswith(" PROJECT ")]
        if not titles or " PROJECT " in heading[titles[-1].end()+9:]:
            continue
        if text.count(quote) == 1 and not EXCLUDE.search(quote) and re.search(r"\b(?:REE|rare earths?)\b", quote, re.I):
            yield dict(field="deposit_type", role="REPORTED_GEOLOGY", term=hit[0],
                       start=hit.start(), distance=len(quote), quote=quote, via=name[0])


def relations(sentence, following, alias, fields):
    """Match only a governing subject, never a free association between two keywords."""
    m = alias.search(sentence)
    if not m or EXCLUDE.search(sentence) or len(sentence) > 460:
        return
    subject = sentence[m.end():]
    if "product" in fields and (goal := process_objective(sentence, following, m)):
        yield "product", "PROPOSED_PRODUCT", goal[0], goal[1], m[0]
    if "product" in fields and (hit := ACTION.search(subject)):
        if re.search(r"(?i)\b(?:mineralisation at|ore from|deposit at) $", sentence[:m.start()]) and not subject[:hit.start()].strip():
            yield "product", "PROPOSED_PRODUCT", hit[1], sentence, m[0]
    if "deposit_type" not in fields:
        return
    if hit := TARGET.match(subject.lstrip()):
        yield "deposit_type", "EXPLORATION_MODEL", hit[1], sentence, m[0]
    if not re.match(r"(?i)^ (?:[A-Za-z/-]{1,16} )?project (?:contains|includes|hosts|consists of|covers|comprises|is located)\b", subject):
        return
    if re.search(r"(?i)\b(?:project|projects|deposits|whereas|while|and the \w+ deposit)\b", subject.lower().split("project", 1)[-1]):
        return
    if link := deposit_chain(subject, following):
        yield "deposit_type", "REPORTED_GEOLOGY", link[0], sentence+" "+following, link[1]
    if not EXCLUDE.search(following) and (host := HOST.match(following)):
        yield "deposit_type", "REPORTED_GEOLOGY", host[1], sentence+" "+following, m[0]


def physical_span(blocks, quote):
    """Only the same native block or two adjacent vertically aligned blocks, without a column jump."""
    matches = []
    for j, b in enumerate(blocks):
        text = " ".join(b[4].split())
        if text.count(quote) > 1:
            return
        if text.count(quote) == 1:
            matches.append([j])
        elif j+1 < len(blocks):
            other = blocks[j+1]
            if abs(b[0]-other[0]) > 30 or not -3 <= other[1] - b[3] <= 35:
                continue
            body = " ".join(other[4].split())
            if quote not in body and (text + " " + body).count(quote)==1:
                matches.append([j,j+1])
    if len(matches) == 1:
        return [[round(v, 2) for v in blocks[j][:4]] for j in matches[0]]


def locate(raw, alias, fields):
    text = " ".join(raw.split())
    pieces = SENTENCE.split(text)
    for first, second in zip(pieces, pieces[1:]+[""], strict=True):
        # Strip a running heading only at an explicit new subject.
        subjects = [m for m in re.finditer(r"\bThe ", first) if alias.match(first, m.end())]
        if subjects:
            prefix = first[:subjects[-1].start()]
            if prefix and not re.search(r"(?:[.)]|Overview|Geology|Resources|Summary) $", prefix):
                continue
            first = first[subjects[-1].start():]
        for field, role, term, quote, via in relations(first, second, alias, fields):
            if text.count(quote) == 1:
                yield dict(field=field, role=role, term=term, start=text.index(quote),
                           distance=len(quote), quote=quote, via=via)


def heading_links(raw, alias, fields):
    """Short subject repeated in a project heading, opening and predicate in one block pair."""
    if "deposit_type" not in fields:
        return
    page = " ".join(raw.split())
    for m in alias.finditer(page):
        short = m[0].split()[0]
        if len(short) < 5 or len(m[0].split()) < 2:
            continue
        title = re.match(r"(?i)[ A-Z/-]{0,36} project, [A-Z ]{2,25} The company[’']s ", page[m.end():])
        if not title:
            continue
        stem = re.escape(short)
        start = m.end()+title.end()
        body = page[start:start+450]
        if not re.match(r"(?i)[^.,]{0,35} "+stem+r" project is located ", body):
            continue
        for sub in re.finditer(r"(?<=\. )"+stem+" ", body):
            match = TARGET.match(body, sub.end())
            if not match or body[:sub.end()].lower().count("project") != 1:
                continue
            sentence = body[sub.start():].split(". ", 1)
            if len(sentence) != 2 or EXCLUDE.search(sentence[0]):
                continue
            quote = page[m.start():start+sub.start()+len(sentence[0])+1]
            if page.count(quote) == 1:
                yield dict(field="deposit_type", role="EXPLORATION_MODEL", term=match[1],
                           start=m.start(), distance=len(quote), quote=quote, via=short)


def confirmed(pid, fields, edition, view):
    from descriptive_evidence import names

    if pid not in edition["project_ids"] or not set(fields).intersection({"deposit_type","product"}):
        return
    sha = edition["sha256"]
    alias = names(pid)
    pages = view.pages(sha)
    hits = [(n,item) for n,page in enumerate(pages,1) if alias.search(" ".join(page.split()))
            for reader in (locate, heading_links, regional_setting) for item in reader(page, alias, fields)]
    if not hits:
        return
    import pymupdf

    with pymupdf.open(stream=view.cas.read(sha), filetype="pdf") as pdf:
        for n, item in hits:
            proof = physical_span(pdf[n-1].get_text("blocks"), item["quote"])
            if proof and view.witness(sha,n,item["quote"]):
                yield dict(item, sha256=sha, page=n,
                           relation=dict(via=item["via"], blocks=proof, reader="native-block-relations-v2",
                                         coordinate_system="PyMuPDF unrotated points", conditional=item["role"] == "PROPOSED_PRODUCT"))


# Quoted descriptions need a named subject and a literal predicate. The short
# alias here grants no rights to assign resource numbers or forecasts.
def subject_alias(project, registry):
    parts = project.name.split(" — ", 1)
    if len(parts) == 2 and parts[1].endswith(" resource scope"):
        return None
    suffix = (r"(?i) (?:rare[- ]earths?|REE|Li(?:[–-](?:Nb|REE))|"
              r"mineral sands?|critical minerals?|exploration|project)\b")
    stem = re.split(suffix, parts[0], 1)[0]
    if len(stem) < 5 or not stem[0].isalnum():
        return None
    alias = re.compile(r"(?<!\w)" + re.escape(stem) + r"(?!\w)", re.I)
    if any(alias.match(q.name) for q in registry.values() if q.project_id != project.project_id):
        return None
    return alias


_FOCUS = re.compile(r"(?i)\bexploration (?:focus|targets?) (?:for|of) (?:the )?projects?\s*:")
_MODEL = re.compile(r"(?i) (?:REE|rare earths?) \((IAD|ionic clay|ion[- ]adsorption|carbonatite|"
                    r"clay[- ]hosted)\)\s*$")
_SAMPLE = re.compile(r"(?i)\b(?:rock chips?|samples?) (?:have been |were )?collected (?:from|at) $")
_ROCKS = re.compile(r"(?i) (?:across|on|in) ((?:outcropping )?" + ROCK + r"(?: and " + ROCK + r")?)\.")
_CLASS = re.compile(r"(?i) deposit,? is (?:one of the (?:largest )?(?:known )?|an? )"
                    r"((?:heavy )?mineral sands?|carbonatite|clay[- ]hosted|alluvial) deposits?\b")
_HOST = re.compile(r"(?i)\b(?:contains?|hosts?) (" + ROCK + r"|kimberlites?)"
                   r",? which (?:can|may|could) be (?:a )?(?:possible )?hosts? for (?:REE|rare earth) mineralisation\b")
_PRODUCTS = re.compile(r"(?i) project has (?:multi-commodity )?development potential with "
                       r"((?:REE|rare earths?) products?(?: \+ [a-z/-]+)*)\b")
_BYPRODUCT = re.compile(r"(?i)[’']s [^.;]{1,95}?\b(?:REE|rare earth elements?)\b"
                        r" (?:as well as )?indicating ((?:scandium|yttrium|NdPr) oxide|monazite concentrate)"
                        r" has the potential to be (?:a )?(?:value-adding )?by[- ]product\b")


def named_phrases(raw, alias, fields):
    """Never assign a rock encountered elsewhere in a regional paragraph to the project."""
    page = " ".join(raw.split())
    for name in alias.finditer(page):
        left, right = page[:name.start()], page[name.end():]
        prefix = re.split(r"[.;•●]", left)[-1]
        if len(prefix) > 380 or EXCLUDE.search(prefix) or re.search(r"(?i)\b(?:if|doubt|denies|questions|disputes|unconfirmed|uncertain|hypothetical|whether)\b", prefix):
            continue
        if "deposit_type" in fields:
            sample = _SAMPLE.search(prefix)
            if sample and (rocks := _ROCKS.match(right)):
                yield "deposit_type", "REPORTED_GEOLOGY", rocks[1], sample[0]+name[0]+rocks[0]
            if lith := _CLASS.match(right):
                yield "deposit_type", "REPORTED_GEOLOGY", lith[1], name[0]+lith[0]
            if right.lower().startswith(" project "):
                body = right[:550]
                potential = _HOST.search(body)
                if potential and not re.search(r"(?i)\b(?:projects?|another|other|nearby|adjacent|not|no|"
                                               r"neighbou?ring|unlikely|unrelated|excluding|compared)\b",
                                               body[9:potential.start()]):
                    yield "deposit_type", "EXPLORATION_MODEL", potential[1], name[0]+body[:potential.end()]
        if "product" in fields and (mix := _PRODUCTS.match(right)):
            yield "product", "PROPOSED_PRODUCT", mix[1], name[0]+mix[0]
        if "product" in fields and re.search(r"(?i)\bmetallurgical test ?work\b.{0,90} to extract $", prefix):
            side = _BYPRODUCT.match(right)
            if side and not EXCLUDE.search(side[0]) and not re.search(r"(?i)\b(?:other|project|deposit|unrelated)\b", side[0]):
                yield "product", "PROPOSED_PRODUCT", side[1], prefix.lstrip()+name[0]+side[0]


def project_focus(raw, alias):
    """A named item in an exploration list is a target, not an established deposit."""
    page = " ".join(raw.split())
    for line in raw.splitlines():
        row = re.sub(r"^[•o▪●\s]+", "", line).strip()
        name = alias.match(row)
        model = name and _MODEL.fullmatch(row[name.end():])
        if not model or page.count(row) != 1:
            continue
        preceding = page[:page.index(row)]
        focus = list(_FOCUS.finditer(preceding))
        if not focus or len(preceding)-focus[-1].end() > 260:
            continue
        header = focus[-1].start()
        if EXCLUDE.search(preceding[max(0, header-30):]) or re.search(r"[.;]", preceding[header:]):
            continue
        yield "deposit_type", "EXPLORATION_MODEL", model[1], row, focus[-1][0]


def continuation(first, second, alias):
    """A repeated JORC heading and an unfinished list, stopping at the next criterion."""
    head = "Criteria JORC Code explanation Commentary"
    if first.count(head) != 1 or not second.startswith(head):
        return
    anchor = re.search(r"(?i)\bgeology [• ]*deposit type, geological setting and style of\b", first)
    if not anchor:
        return
    tail = first[anchor.start():]
    subject = alias.search(tail)
    if not subject or len(tail) > 620 or EXCLUDE.search(tail):
        return
    if not re.match(r"(?i) project\b", tail[subject.end():]) or re.search(
            r"(?i)\b(?:another|different|other|neighbouring|remaining) (?:project|deposit)\b", tail):
        return
    if not re.search(r"(?i)\bthe project is prospective for:\s*(?:\d+)?$", tail):
        return
    region = re.split(r"(?i)\b(?:drill hole|data aggregation|exploration done|tenement|project|deposit type)\b",
                      second[len(head):680])[0]
    signal = re.search(r"(?i)(?:\bo|•) ((?:" + ROCK + r"|intrusive)(?: or intrusive)? hosted "
                       r"(?:lithium and )?rare earth elements?(?: \(REE\))? mineralisation)\.", region)
    if signal and not EXCLUDE.search(region[:signal.end()]):
        return signal[1], subject[0], tail


_INTERSECTION = re.compile(
    r"(?i)\b(?:aircore |diamond |RC )?drilling\b[^.;]{0,85}\bintersected (?:a |an )?"
    r"((?:(?:highly )?magnetic )?(?:granitoid|" + ROCK + r"))\b"
    r"[^.;]{0,85}\bsamples?\b[^.;]{0,55}\b(?:REE|TREO|rare earths?)\b")


def historical_intersection(raw, alias):
    """Tie a rock to named historical drilling, retaining the issuer's REE assay qualifier."""
    for row in raw.splitlines():
        title = row.strip()
        intro = re.match(r"(?i)^(?:historical|previous) (?:drilling|exploration) at ", title)
        if not intro or not alias.fullmatch(title[intro.end():]):
            continue
        page = " ".join(raw.split())
        if page.count(title) != 1:
            continue
        body = page.split(title)[1][:500]
        hit = _INTERSECTION.search(body)
        if not hit or EXCLUDE.search(body[:hit.end()]):
            continue
        if re.search(r"(?i)\b(?:near|another|deposit|prospect|projects?|different|elsewhere)\b",
                     body[:hit.end()].replace("the project area", "")):
            continue
        quote = re.split(r":|\. |[•▪]", body[hit.end():], 1)[0]
        yield title+body[:hit.end()]+quote, hit[1]


def context_candidates(project, registry, fields, pages):
    """Named claims in a registered report. Scope aliases cannot leak to other subdeposits."""
    parent, _, scope = project.name.partition(" — ")
    child = scope.removesuffix(" resource scope")
    alias = subject_alias(project, registry)
    if scope != child and len(child) >= 5 and "product" in fields:
        # An explicitly named deposit inside the registered parent may report its own product.
        alias = re.compile(r"(?<!\w)" + re.escape(child) + r"(?!\w)", re.I)
        fields = {"product"}
    if not alias:
        return
    for n, raw in enumerate(pages, 1):
        page = " ".join(raw.split())
        if not alias.search(page):
            continue
        for f, role, term, text in named_phrases(raw, alias, fields):
            if page.count(text) != 1:
                continue
            if child != scope:
                subject = re.escape(child) + r" (?:Rare Earth Elements? \(REE\) )?deposit, located (?:on|within) (?:its |the )?"
                anchor = re.search(r"(?i)\b"+subject+re.escape(parent)+r" project\b[^.]{0,80}\. $",
                                   page[:page.index(text)])
                if not anchor:
                    continue
                text = anchor[0]+text
            yield n, f, role, term, text, None
        if "deposit_type" not in fields:
            continue
        for quote, term in historical_intersection(raw, alias):
            yield n, "deposit_type", "REPORTED_GEOLOGY", term, quote, None
        for f, role, term, text, title in project_focus(raw, alias):
            yield n, f, role, term, text, (n, title)
        if n < len(pages) and "prospective for:" in page.lower():
            hit = continuation(page, " ".join(pages[n].split()), alias)
            if hit:
                term, name, tail = hit
                yield n+1, "deposit_type", "EXPLORATION_MODEL", term, term, (n, tail)


def physical_context(project, registry, fields, edition, view):
    """Use native column geometry to authenticate a literal Poppler reading, including JORC carryover."""
    import pymupdf

    h = edition["sha256"]
    if project.project_id not in edition["project_ids"]:
        return
    pages = view.pages(h)
    candidates = list(context_candidates(project, registry, fields, pages))
    if not candidates:
        return
    with pymupdf.open(stream=view.cas.read(h), filetype="pdf") as pdf:
        for n, f, role, term, text, anchor in candidates:
            if n > len(pdf):
                continue
            blocks = physical_span(pdf[n-1].get_text("blocks"), text)
            if not blocks or not view.witness(h, n, text):
                continue
            relation = dict(reader="physical-context-v1", blocks=blocks,
                            coordinate_system="PyMuPDF unrotated points")
            if anchor:
                num, title = anchor
                if not view.witness(h, num, title):
                    continue
                preceding = pdf[num-1].get_text("blocks")
                if num != n:
                    title_name = subject_alias(project, registry).search(title)[0]
                    subject = physical_span(preceding, title_name+" Project")
                    title_blocks = physical_span(preceding, "the Project is prospective for:")
                    if not subject or not title_blocks or abs(subject[0][0]-blocks[0][0]) > 35:
                        continue
                    relation["subject_blocks"] = subject
                else:
                    title_blocks = physical_span(preceding, title)
                if not title_blocks or abs(title_blocks[0][0]-blocks[0][0]) > 35:
                    continue
                if num == n and title_blocks[0][1] >= blocks[0][1]:
                    continue
                relation["anchor"] = dict(page=num, quote=title, blocks=title_blocks)
            yield dict(field=f, role=role, term=term, quote=text, page=n, sha256=h,
                       start=" ".join(pages[n-1].split()).index(text), distance=len(text), relation=relation)


def colour_key(words, drawings, row):
    """Bind the complete printed row to a unique, same-colour legend box. No nearest colour."""
    boxes = []
    for item in drawings:
        if (not item.get("fill") or item.get("fill_opacity") != 1
                or len(item["items"]) != 1 or item["items"][0][0] != "re"):
            continue
        x, y, right, bottom = item["rect"]
        if 5 <= bottom-y <= 26 and abs((right-x)-(bottom-y)) < 1:
            boxes.append((tuple(item["rect"]), tuple(item["fill"])))
    neighbours = []
    for box, colour in boxes:
        _, y, right, bottom = box
        span = sorted((w for w in words if y < (w[1]+w[3])/2 < bottom), key=lambda w: w[0])
        if span and 0 < span[0][0]-right < 10 and " ".join(w[4] for w in span) == row:
            neighbours.append((box, colour))
    if len(neighbours) != 1:
        return
    subject, ink = neighbours[0]
    keys = [b for b, c in boxes if c == ink and b[1] > subject[3] and b[0] > subject[2]]
    if len(keys) != 1:
        return
    key, = keys
    _, top, right, bottom = key
    lane = sorted((w for w in words if top < (w[1]+w[3])/2 < bottom and w[0] >= right), key=lambda w: w[0])
    if not lane or lane[0][0]-right > 6:
        return
    group = [lane[0]]
    for token in lane[1:]:
        if token[0]-group[-1][2] > 8:
            break
        group.append(token)
    title = " ".join(w[4] for w in group)
    if re.fullmatch(r"(?i)(?:ion[- ]adsorption clay(?: \(IAC\))?|trachytic tuff|ironstone|"
                    r"carbonatite|granite|pegmatite|saprolite) host rock", title):
        return dict(row_box=list(subject), legend_box=list(key), colour=list(ink), quote=title)


def inventory_lithology(project, edition, view, cutoff):
    """The existing government-inventory reader establishes the row. Only quote its host-rock key."""
    from urllib.parse import urlsplit
    from research.census_recovery.resource_feedback import inventory_statement

    if not (urlsplit(edition["final_url"]).hostname or "").endswith(".gov.au"):
        return
    h = edition["sha256"]
    pages = view.pages(h)
    table = inventory_statement(project, edition, view, range(1, len(pages)+1), cutoff)
    if table:
        yield from inventory_key(table["mre_scope"], view)


def inventory_key(scope, view):
    """Authenticate the graphic against one government row. This does not grant project rights."""
    import pymupdf
    proof = scope["evidence"]
    h = proof["sha256"]
    n, row = proof["page"], " ".join(proof["quote"].split())
    with pymupdf.open(stream=view.cas.read(h), filetype="pdf") as pdf:
        page = pdf[n-1]
        key = colour_key(page.get_text("words"), page.get_drawings(), row)
    text = " ".join(view.pages(h)[n-1].split())
    if not key or text.count(key["quote"]) != 1 or text.count(row) != 1:
        return
    relation = dict(reader="physical-context-v1", coordinate_system="PyMuPDF unrotated points",
                    anchor=dict(page=n, quote=row), inventory_statement=scope["statement_id"],
                    legend=key)
    yield dict(field="deposit_type", role="REPORTED_GEOLOGY", term=key["quote"], quote=key["quote"],
               start=text.index(key["quote"]), page=n, sha256=h, distance=len(row), relation=relation)
