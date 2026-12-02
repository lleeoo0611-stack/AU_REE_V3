"""Attribute frozen character deletions and measure isolated OCR settings."""

from collections import Counter, defaultdict
from decimal import Decimal

from .ocr_benchmark import align_visible_lines, character_edits, literal_text, visible_lines
from .ocr_model_benchmark import aggregate_scores, score_text
from .ocr_stage_audit import load_frozen_stage_inputs
from .region_ocr import load_region_ocr_policy, open_region_ocr
from .sources import ContentStore


CAUSES = ('confidence_filter', 'no_detected_word_box', 'outside_frozen_clip', 'other')


def _intersects(first, second):
    return min(first[2], second[2]) > max(first[0], second[0]) and min(first[3], second[3]) > max(first[1], second[1])


def _inside(box, bounds, tolerance=.01):
    return (box[0] >= bounds[0]-tolerance and box[1] >= bounds[1]-tolerance
            and box[2] <= bounds[2]+tolerance and box[3] <= bounds[3]+tolerance)


def _tokens(line):
    cursor = 0
    for token, box in line.token_boxes:
        start = line.text.find(token,cursor)
        if start >= 0:
            cursor = start + len(token)
            yield start, cursor, token, box


def _glyph_box(token, bbox, index, glyphs):
    nearby = [(char, box) for char, box in glyphs if _inside(box,bbox) and not char.isspace()]
    if ''.join(char for char,_ in nearby) == token:
        return nearby[index][1]
    return None


def deletion_cause(token_info, character_index, words, clip, glyphs=(), minimum=None):
    """Assign geometric or filter evidence without inferring the recognition engine's internals."""
    if token_info is None:
        return 'other', 'LAYOUT_WHITESPACE_OR_UNBOUND_GLYPH', None
    start, _, token, bbox = token_info
    if not _inside(bbox,clip):
        glyph = _glyph_box(token,bbox,character_index-start,glyphs)
        if glyph is not None and not _inside(glyph,clip):
            return 'outside_frozen_clip', 'NATIVE_GLYPH_CROSSES_CLIP', glyph
    nearby = [word for word in words if _intersects(word.bbox,bbox)]
    if not nearby:
        return 'no_detected_word_box', 'NO_TSV_WORD_OVERLAPS_SOURCE_TOKEN', bbox
    if minimum is not None and any(literal_text(word.text)==token and Decimal(word.confidence)<minimum for word in nearby):
        if not any(Decimal(word.confidence)>=minimum for word in nearby):
            return 'confidence_filter', 'MATCHED_TSV_TOKEN_BELOW_THRESHOLD', bbox
    return 'other', 'OVERLAPPING_TSV_WORD_PRESENT', bbox


def _native_glyphs(page, pymupdf):
    data = page.get_text('rawdict',flags=pymupdf.TEXTFLAGS_WORDS)
    transform = page.rotation_matrix
    return tuple((char['c'],tuple(pymupdf.Rect(char['bbox'])*transform))
                 for block in data['blocks'] for line in block.get('lines',())
                 for span in line['spans'] for char in span['chars'])


def _deletions(line, observed, words, clip, glyphs, region):
    tokens = tuple(_tokens(line))
    for mode,i,_ in character_edits(line.text,observed):
        if mode!='deletion':
            continue
        token = next((entry for entry in tokens if entry[0]<=i<entry[1]),None)
        cause, witness, bbox = deletion_cause(token,i,words,clip,glyphs)
        yield {'case':cause,'witness':witness,'character_index':i,'character':line.text[i],
               'token':token[2] if token else None,'bbox':bbox,'text_bbox':line.bbox,
               'source_sha256':region['source_sha256'],'physical_page':region['physical_page'],'region_id':region['region_id']}


def _emit_setting(rows, native, words, minimum, name, region):
    kept = tuple(w for w in words if Decimal(w.confidence)>=minimum)
    for line, observed, _ in align_visible_lines(native,kept):
        rows[name].append({'partition':'holdout','resource_table':line.resource_table,
                           'source_sha256':region['source_sha256'],'physical_page':region['physical_page'],
                           'region_id':region['region_id'],'text_bbox':line.bbox,
                           **score_text(line.text,observed)})


def _inspect_region(reader, page, ref, region, pymupdf):
    clip, number = region['resolved_clip'], region['physical_page']
    # Preserve the complete geometry alignment, including lines outside the frozen score.
    all_native = visible_lines(page,clip)
    native = [line for line in all_native if (line.bbox,line.text) in ref]
    baseline = reader.recognize(number,clip=clip)
    if len(native)!=len(ref) or baseline.image_sha256!=region['ocr_image_sha256']:
        raise ValueError(f'Frozen geometry or raster changed: {region["region_id"]}')
    result, findings = defaultdict(list), []
    glyphs = _native_glyphs(page,pymupdf)
    for line, observed, _ in align_visible_lines(all_native,baseline.words):
        key = line.bbox,line.text
        if key in ref:
            if observed!=ref[key]:
                raise ValueError(f'Frozen unfiltered OCR changed: {region["region_id"]}')
            findings.extend(_deletions(line,observed,baseline.words,clip,glyphs,region))
    for confidence in (0,60,80):
        _emit_setting(result,all_native,baseline.words,confidence,f'c{confidence}_dpi200',region)
    for dpi in (400,600):
        prediction = reader.recognize(number,clip=clip,dpi=dpi)
        _emit_setting(result,all_native,prediction.words,80,f'c80_dpi{dpi}',region)
    known = {key[0] for key in ref}
    return ({key:[row for row in rows if row['text_bbox'] in known] for key,rows in result.items()},findings)


def audit_frozen_deletions(summary_path, prior_root, source_root, policy_path, model_path):
    """R85 originally scored all TSV words. Apply confidence filtering only in the ablation."""
    import pymupdf

    frozen, regions, previous, pins = load_frozen_stage_inputs(summary_path,prior_root)
    cas = ContentStore(source_root)
    policy = load_region_ocr_policy(policy_path)
    batches = defaultdict(list)
    for region in regions:
        if region['region_id'] in frozen:
            if region['outcome']!='CHECKED' or region['policy_sha256']!=policy.sha256:
                raise ValueError('Frozen OCR source no longer agrees with its policy')
            batches[region['source_sha256']].append(region)
    options, deletions = defaultdict(list), []
    for digest, batch in sorted(batches.items()):
        source = cas.read(digest)
        with open_region_ocr(source,digest,model_path=model_path,policy=policy) as reader, pymupdf.open(stream=source,filetype='pdf') as pdf:
            for region in batch:
                rows, findings = _inspect_region(reader,pdf[region['physical_page']-1],frozen[region['region_id']],region,pymupdf)
                for name, group in rows.items():
                    options[name].extend(group)
                deletions.extend(findings)
    scores = {key:aggregate_scores(rows)['holdout']['all'] for key,rows in sorted(options.items())}
    baseline = previous['benchmark']
    if any(len(rows)!=baseline['lines'] for rows in options.values()) or (
        scores['c0_dpi200']['text']['edit_operations']!=baseline['edit_operations'] or len(deletions)!=baseline['edit_operations']['deletion']
    ):
        raise ValueError('R85 original denominator or edit counts differ')
    counts = Counter(item['case'] for item in deletions)
    return {'schema':'frozen-ocr-deletion-audit-v1','pins':pins,'source_manifest_sha256':previous['source_manifest_sha256'],
            'model_sha256':policy.model_sha256,'policy_sha256':policy.sha256,'causes':{cause:counts[cause] for cause in CAUSES},
            'historical_tsv_confidence_filter':False,'deletions':deletions,'options':scores,'option_rows':options}
