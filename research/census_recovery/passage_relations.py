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
