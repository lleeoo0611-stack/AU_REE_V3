"""Compare source-visible PDF glyphs and independently rendered OCR words."""

from collections import Counter, defaultdict
from dataclasses import dataclass
from hashlib import sha256
import re
from unicodedata import normalize

from .table_geometry import PositionedText, group_words_by_line, join_positioned_text


_SUBSCRIPTS = '₀₁₂₃₄₅₆₇₈₉'
_CHEMISTRY = re.compile(r'\b(?:Ce[2₂]O[3₃]|Pr[6₆]O[1₁][1₁]|(?:La|Ce|Pr|Nd|Sm|Eu|Gd|Tb|Dy|Ho|Er|Tm|Yb|Lu|Y)[0-9₀-₉]*O[0-9₀-₉]+)\b', re.I)
_RESOURCE_TABLE_LINE = re.compile(r'^\s*(?:total(?:\s+(?:inferred|indicated|measured))?|(?:measured|indicated|inferred)(?:\s+(?:resource|and indicated|total))?)\s*[:*]?\s+[\d,.]', re.I)
_RESOURCE_CONTEXT = re.compile(r'\b(?:mineral resource|JORC|TREO|T(?:R|O)EO|cut[ -]?off|contained REO)\b', re.I)


@dataclass(frozen=True, slots=True)
class VisibleLine:
    text: str
    bbox: tuple[float, float, float, float]
    resource_table: bool
    token_boxes: tuple[tuple[str,tuple[float, float, float, float]], ...] = ()


def literal_text(text):
    """Ignore layout whitespace while preserving literal Unicode scientific tokens."""
    return normalize('NFC', ' '.join(text.split()))


def within(box, region, *, margin=0.0):
    x, y = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    return region[0]-margin <= x <= region[2]+margin and region[1]-margin <= y <= region[3]+margin


def union_boxes(boxes):
    return tuple((min if i < 2 else max)(b[i] for b in boxes) for i in range(4))


def _trace_symbols(page, transform):
    import pymupdf

    drawings = page.get_bboxlog()
    images = [(i, pymupdf.Rect(b) * transform) for i, (role, b) in enumerate(drawings) if role == 'fill-image']
    symbols = defaultdict(list)
    for span in page.get_texttrace():
        if span['type'] == 3 or span['opacity'] <= 0:
            continue
        for code, _, _, bounds in span['chars']:
            rect = pymupdf.Rect(bounds) * transform
            if not chr(code).isspace() and not any(i > span['seqno'] and img.contains(rect) for i, img in images):
                symbols[int((rect.y0+rect.y1)/2)//16].append((code, rect))
    return symbols


def _native_visible(word, rect, symbols):
    # Text trace records actual PDF paint operators. The word's glyphs must originate from paint rather than an OCR overlay.
    bands = range(int(rect.y0)//16-1,int(rect.y1)//16+2)
    counts = Counter(code for band in bands for code,glyph in symbols.get(band,())
                     if rect.contains(glyph.tl) or rect.intersects(glyph))
    return bool(counts) and not (Counter(map(ord, word)) - counts)


def visible_lines(page, region):
    """Read visible native words in one source region, excluding invisible and image-covered operators."""
    import pymupdf

    matrix = page.rotation_matrix
    symbols = _trace_symbols(page, matrix)
    text = page.get_textpage(flags=pymupdf.TEXTFLAGS_WORDS)
    upright = set()
    for block in text.extractDICT()['blocks']:
        for index,line in enumerate(block.get('lines',())):
            dx,dy = line['dir']
            if dx * matrix.a + dy * matrix.c > .99 and abs(dx * matrix.b + dy * matrix.d) < .01:
                upright.add((block['number'],index))
    words = []
    for x0,y0,x1,y1,raw,block,line,_ in text.extractWORDS():
        rect = pymupdf.Rect(x0,y0,x1,y1) * matrix
        if (block,line) in upright and within(rect,region) and _native_visible(raw,rect,symbols):
            words.append(PositionedText(literal_text(raw), tuple(rect)))
    resource_context = bool(_RESOURCE_CONTEXT.search(page.get_text()))
    output = []
    for row in group_words_by_line(words):
        line = join_positioned_text(row)
        output.append(VisibleLine(line.text,line.bbox,resource_context and bool(_RESOURCE_TABLE_LINE.search(line.text)),
                                  tuple((item.text,item.bbox) for item in row)))
    return tuple(output)


def align_visible_lines(lines, words, *, padding=4):
    """Assign each recognized word to its nearest reachable native line using boxes only."""
    assigned = [[] for _ in lines]
    for word in words:
        y = (word.bbox[1] + word.bbox[3]) / 2
        nearby = [(abs(y - (line.bbox[1]+line.bbox[3])/2), i) for i,line in enumerate(lines)
                  if within(word.bbox, line.bbox, margin=padding)]
        if nearby:
            assigned[min(nearby)[1]].append(word)
    for line, row in zip(lines, assigned, strict=True):
        observed = literal_text(' '.join(word.text for word in sorted(row,key=lambda w:(w.bbox[0],w.bbox[1]))))
        yield line, observed, row


def count_displaced_tokens(line, words):
    """Count uniquely read numeric tokens whose horizontal position crosses a column gap."""
    native = defaultdict(list)
    observed = defaultdict(list)
    for value,bounds in line.token_boxes:
        native[value].append(bounds)
    for word in words:
        observed[literal_text(word.text)].append(word.bbox)
    return sum(
        len(boxes) == len(observed.get(value,())) == 1
        and any(char.isdigit() for char in value)
        and (observed[value][0][0] > boxes[0][2] + 4 or observed[value][0][2] < boxes[0][0] - 4)
        for value, boxes in native.items()
    )


def character_edits(expected, actual):
    # Explicit unit-cost Unicode Levenshtein edits. Ties prefer same axial order on every replay.
    lengths = [list(range(len(actual)+1))] + [[i] + [0]*len(actual) for i in range(1,len(expected)+1)]
    for i,a in enumerate(expected,1):
        for j,b in enumerate(actual,1):
            lengths[i][j] = min(lengths[i-1][j]+1,lengths[i][j-1]+1,lengths[i-1][j-1]+int(a!=b))
    i,j = len(expected),len(actual)
    reverse = []
    while i or j:
        if i and j and lengths[i][j] == lengths[i-1][j-1] + int(expected[i-1] != actual[j-1]):
            i,j = i-1,j-1
            if expected[i] != actual[j]:
                reverse.append(('substitution',i,j))
        elif i and lengths[i][j] == lengths[i-1][j]+1:
            i -= 1
            reverse.append(('deletion',i,j))
        else:
            j -= 1
            reverse.append(('insertion',i,j))
    return reversed(reverse)


def _type(text, index):
    char = text[index:index+1]
    if not char:
        return None
    if char in _SUBSCRIPTS or any(m.start()<=index<m.end() for m in _CHEMISTRY.finditer(text)):
        return 'chemical_formula'
    if char == '%' or any(m.start()<=index<m.end() for m in re.finditer(r'(?<![A-Za-z])ppm(?![A-Za-z])',text,re.I)):
        return 'percent_or_ppm'
    if char in '.,' and any(part.isdigit() for part in (text[index-1:index],text[index+1:index+2])):
        return 'decimal_or_thousands_separator'
    if char in '|¦_─│—':
        return 'table_line_like_glyph'
    return None


def character_comparison(expected, actual):
    edits, errors = Counter(), Counter()
    for operation,i,j in character_edits(expected,actual):
        edits[operation] += 1
        category = (_type(expected,i) if operation != 'insertion' else None) or (
            _type(actual,j) if operation != 'deletion' else None)
        errors[category or 'other_character'] += 1
    distance = sum(edits.values())
    return {'expected_chars':len(expected), 'observed_chars':len(actual), 'edit_distance':distance,
            'exact_line':int(distance==0), 'edit_operations':dict(edits), 'character_error_classes':dict(errors)}


def holdout_group(*keys):
    """Keep all extracts from one connected source/project evidence family in one split."""
    family = sha256('\n'.join(sorted(keys)).encode()).hexdigest()
    return family, 'HOLDOUT' if int(family[:8],16) % 5 == 0 else 'TRAIN'
