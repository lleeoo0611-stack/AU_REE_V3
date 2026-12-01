"""Audit successive OCR candidate stages against an unchanged native-text reference."""

from collections import Counter, defaultdict
from dataclasses import replace
import gzip
from hashlib import sha256
import json
from time import monotonic

from .contracts import canonical_json
from .ocr_benchmark import align_visible_lines, character_comparison, literal_text, visible_lines
from .ocr_stage_variants import CELL_WHITELIST, PREPROCESSING, consensus_words, contrast_variant, read_numeric_cells, read_variant
from .ocr_table_review import review_ocr_tables
from .region_ocr import load_region_ocr_policy, open_region_ocr
from .sources import ContentStore


STAGES = ('baseline', 'preprocessing', 'cell_segmentation_whitelist', 'consensus')
_REQUIRED = ('ore_mt', 'grade', 'contained_treo_kt')


def _sha(payload):
    return sha256(payload).hexdigest()


def load_frozen_stage_inputs(round_summary, prior_root):
    """Authenticate the R85 denominator, including its earlier mismatches."""
    summary = json.loads(round_summary.read_bytes())
    prior = summary['ocr']['dual_proofs']['common_sha256']
    decoded = {}
    for name in ('ocr_character_comparison_errors.json', 'verified_ocr_line_pairs.json', 'ocr_region_reviews.json', 'ocr_workload_receipt.json'):
        payload = (prior_root / name).read_bytes()
        if _sha(payload) != prior[name]:
            raise ValueError(f'Frozen R85 input SHA differs: {name}')
        decoded[name] = json.loads(payload)
    objects = ContentStore(prior_root / 'cas')
    frozen = defaultdict(dict)
    for row in decoded['ocr_character_comparison_errors.json']:
        _reference_row(frozen, row, row['native_text'], row['ocr_text'])
    for row in decoded['verified_ocr_line_pairs.json']:
        if not objects.read(row['png_sha256']).startswith(b'\x89PNG\r\n\x1a\n'):
            raise ValueError('R85 exact reference crop must be a PNG')
        text = objects.read(row['text_sha256']).decode('utf-8').removesuffix('\n')
        _reference_row(frozen, row, text, text)
    count = sum(map(len,frozen.values()))
    expected = decoded['ocr_workload_receipt.json']['benchmark']
    if count != expected['lines'] or sum(len(key[1]) for rows in frozen.values() for key in rows) != expected['expected_chars']:
        raise ValueError('Frozen R85 comparison denominator changed')
    return frozen, decoded['ocr_region_reviews.json'], decoded['ocr_workload_receipt.json'], prior


def _reference_row(frozen, row, native, recognized):
    bbox, region = tuple(row['text_bbox']),row['region_id']
    if literal_text(native) != native or (bbox,native) in frozen[region]:
        raise ValueError('R85 frozen benchmark has duplicate or nonliteral reference rows')
    frozen[region][bbox,native] = recognized


def _line_results(region, native, reference, words, *, verify_baseline=False):
    results = []
    for line, observed, _ in align_visible_lines(native, words):
        key = line.bbox,line.text
        if key not in reference:
            continue
        if verify_baseline and observed != reference[key]:
            raise ValueError(f'R85 frozen source line replay differs: {region["source_sha256"]} {region["physical_page"]} {line.bbox}')
        results.append({'text_bbox':line.bbox,'native_text':line.text,'ocr_text':observed,
                        **character_comparison(line.text,observed)})
    if len(results) != len(reference):
        raise ValueError(f'R85 frozen native line geometry is incomplete for {region["region_id"]}')
    return results


def missing_operand(role, cells):
    """Identify the first material impediment for a specific arithmetic operand."""
    candidates = [cell for cell in cells if cell['variable']==role]
    if not candidates:
        unresolved = any(cell['raw_token'] and not cell['variable'] for cell in cells)
        return {'operand':role,'reason':'FIELD_BINDING_UNBOUND' if unresolved else 'MISSING_REQUIRED_INPUT',
                'detail':'No verified column role for printed number(s)' if unresolved else 'No reported operand candidate'}
    if len(candidates) != 1:
        return {'operand':role,'reason':'FIELD_BINDING_UNBOUND','detail':'Multiple columns claim the same operand role'}
    cell = candidates[0]
    where = {'operand':role,'raw_token':cell['raw_token'],'raw_unit':cell['raw_unit'],'bbox':cell['bbox']}
    if not cell['raw_token']:
        return {**where,'reason':'MISSING_REQUIRED_INPUT','detail':'The row lacks a literal reported value'}
    if not cell['raw_unit']:
        return {**where,'reason':'UNIT_UNBOUND','detail':'The printed unit is unavailable or unresolved'}
    if cell['low_confidence_words']:
        return {**where,'reason':'EVIDENCE_UNBOUND','detail':'A required value, header, unit, scope or row anchor is below confidence',
                'low_confidence_words':cell['low_confidence_words']}
    missing = sorted(a for a,words in cell['anchors'].items() if not words)
    if missing or cell['confidence_status'] != 'PASS':
        return {**where,'reason':'EVIDENCE_UNBOUND','detail':'No verified original locator for required field evidence',
                'missing_witnesses':missing}
    return None


def _blocked_operands(check, row, result):
    if result['status'] != 'BLOCKED':
        return []
    if check == 'row_tonnes_grade_content':
        roles = tuple(result.get('missing', _REQUIRED))
    elif check == 'class_total':
        roles = ('ore_mt',)
    else:
        known = sorted({c['variable'] for c in row['cells'] if (c['variable'] or '').endswith('_ppm')})
        roles = ('grade', *(known or ['oxide_grade_ppm']))
    first = [issue for role in roles if (issue := missing_operand(role,row['cells'])) is not None]
    if not first:
        detail = {'class_total':'No eligible compatible and unique preceding classification operands',
                  'oxide_sum_treo':'Species or denominator is unavailable or cannot be normalized',
                  'row_tonnes_grade_content':'Declared mass and grade units cannot be normalized'}[check]
        first.append({'operand':check,'reason':result['reason'],'detail':detail})
    return first


def arithmetic_rows(region, review):
    """Preserve every row's actual checks and first missing operand(s) from the current binder."""
    findings = []
    for row in review['rows']:
        checks = {}
        for key,result in row['arithmetic'].items():
            blockers = _blocked_operands(key,row,result)
            checks[key] = {**result, 'first_missing_operand':blockers[0] if blockers else None,
                           'missing_operand_details':blockers}
        findings.append({'source_sha256':region['source_sha256'],'physical_page':region['physical_page'],
                         'region_id':region['region_id'],'row_bbox':row['bbox'],'row_label':row['row_label'],
                         'native_candidate_caption':row['caption'],'table_kind':row['table_kind'],
                         'category':row['category'],'arithmetic':checks,'formal_admission':row['formal_admission']})
    return findings


def _review(reader, region, policy, model_path, timings):
    page = region['physical_page']
    clip = region['resolved_clip']
    start = monotonic()
    image = reader.render(page,clip=clip)
    baseline = reader.recognize(page,clip=clip)
    if baseline.image_sha256 != region['ocr_image_sha256'] or image.sha256 != baseline.image_sha256:
        raise ValueError(f'R85 original raster fingerprint changed: {region["region_id"]}')
    base_review = review_ocr_tables(baseline)
    timings['baseline'] += monotonic()-start
    start = monotonic()
    normalized = contrast_variant(image)
    preprocessed = replace(baseline, image_sha256=normalized.sha256,
                           words=read_variant(normalized,policy,model_path) if normalized.sha256!=image.sha256 else baseline.words)
    pre_review = review_ocr_tables(preprocessed)
    timings['preprocessing'] += monotonic()-start
    start = monotonic()
    words,trials = read_numeric_cells(reader,page,normalized,preprocessed.words,pre_review,policy,model_path)
    isolated = replace(preprocessed,words=words)
    isolated_review = review_ocr_tables(isolated)
    timings['cell_segmentation_whitelist'] += monotonic()-start
    start = monotonic()
    combined, conflicts = consensus_words(baseline.words,preprocessed.words,isolated.words,trials,
                                          contrast_has_distinct_pixels=normalized.sha256!=image.sha256)
    consensus = replace(preprocessed,words=combined)
    consensus_review = review_ocr_tables(consensus)
    timings['consensus'] += monotonic()-start
    views = tuple(zip((baseline,preprocessed,isolated,consensus),(base_review,pre_review,isolated_review,consensus_review),strict=True))
    return views, {'original_sha256':image.sha256,'contrast_sha256':normalized.sha256,'isolated_trials':trials,
                   'consensus_nonagreements':conflicts}


def _summarize(rows, line_rows):
    dispositions = defaultdict(Counter)
    reasons = defaultdict(Counter)
    full = 0
    for row in rows:
        active = [result for result in row['arithmetic'].values() if result['status']!='NOT_RUN']
        full += bool(active) and all(result['status']=='PASS' for result in active)
        for key, result in row['arithmetic'].items():
            dispositions[key][result['status']] += 1
            if witness := result['first_missing_operand']:
                reasons[key][witness['reason']] += 1
    edits, errors = Counter(),Counter()
    for row in line_rows:
        edits.update(row['edit_operations'])
        errors.update(row['character_error_classes'])
    count = sum(row['expected_chars'] for row in line_rows)
    distance = sum(edits.values())
    return {'status':'EXECUTED','line_count':len(line_rows),'expected_characters':count,
            'exact_lines':sum(row['exact_line'] for row in line_rows),'character_error_rate':distance/count,
            'unicode_character_accuracy':1-distance/count,'edit_operations':dict(edits),'character_error_classes':dict(errors),
            'table_rows':len(rows),'fully_arithmetic_passed_rows':full,
            'arithmetic_by_check':{key:dict(counts) for key,counts in dispositions.items()},
            'first_missing_operands_by_reason':{key:dict(counts) for key,counts in reasons.items()}}


def _write(path, value, *, compress=False):
    body = (canonical_json(value)+'\n').encode('utf-8')
    if compress:
        body = gzip.compress(body,mtime=0)
    path.write_bytes(body)
    return _sha(body)


def run_ocr_stage_audit(*, round_summary, prior_root, source_cas, policy_path, model_path, out):
    """Re-run all eligible regions and compare candidate stages without persisting any scientific value."""
    import PIL
    import pymupdf

    frozen, regions, previous, fingerprints = load_frozen_stage_inputs(round_summary,prior_root)
    source = ContentStore(source_cas)
    manifest_sha = previous['source_manifest_sha256']
    manifest = json.loads(source.read(manifest_sha))
    policy = load_region_ocr_policy(policy_path)
    eligible = {e['sha256'] for e in manifest['editions'] if e['integrity']=='EXACT_SHA' and e['kind']=='pdf'}
    batches = defaultdict(list)
    for region in regions:
        if region['outcome']=='CHECKED':
            if region['source_sha256'] not in eligible or region['policy_sha256']!=policy.sha256:
                raise ValueError('R85 eligible edition or OCR policy differs from its frozen record')
            batches[region['source_sha256']].append(region)
    findings, line_rows = defaultdict(list),defaultdict(list)
    timings = defaultdict(float)
    image_trials = []
    for digest,batch in sorted(batches.items()):
        raw = source.read(digest)
        with open_region_ocr(raw,digest,model_path=model_path,policy=policy) as reader, pymupdf.open(stream=raw,filetype='pdf') as pdf:
            for region in batch:
                views, trials = _review(reader,region,policy,model_path,timings)
                ref = frozen.get(region['region_id'],{})
                native = visible_lines(pdf[region['physical_page']-1],region['resolved_clip']) if ref else ()
                for name,(result,review) in zip(STAGES,views,strict=True):
                    stage_rows = _line_results(region,native,ref,result.words,verify_baseline=name=='baseline')
                    line_rows[name].extend({'region_id':region['region_id'],'source_sha256':digest,
                                            'physical_page':region['physical_page'],**row} for row in stage_rows)
                    findings[name].extend(arithmetic_rows(region,review))
                image_trials.append({'region_id':region['region_id'],'source_sha256':digest,'physical_page':region['physical_page'],**trials})
    out.mkdir(parents=True,exist_ok=True)
    stage_results = {name:_summarize(findings[name],line_rows[name]) for name in STAGES}
    true_baseline = stage_results['baseline']
    historical = previous['benchmark']
    if (true_baseline['line_count'],true_baseline['expected_characters'],true_baseline['edit_operations']) != (
        historical['lines'],historical['expected_chars'],historical['edit_operations'],
    ) or len(findings['baseline']) != previous['table_validation']['table_rows']:
        raise ValueError('R85 frozen baseline character or arithmetic population did not reproduce')
    stage_results['postcorrection'] = {'status':'NOT_RUN','reason':'VALIDATION_NOT_RUN',
                                       'detail':'No independent literal correction rule authorized by the existing research policy'}
    result = {'schema':'ocr-stage-audit-v1','source_manifest_sha256':manifest_sha,
              'frozen_artifact_sha256':{key:fingerprints[key] for key in ('ocr_character_comparison_errors.json',
                                           'verified_ocr_line_pairs.json','ocr_region_reviews.json','ocr_workload_receipt.json')},
              'ocr_policy_sha256':policy.sha256,'engine':policy.engine,'language_model_sha256':policy.model_sha256,
              'renderer':policy.renderer,'pillow_version':PIL.__version__, 'preprocessing':PREPROCESSING,
              'cell_psm':7,'cell_whitelist':CELL_WHITELIST,'confidence_threshold':policy.minimum_word_confidence,
              'regions_executed':len(image_trials),'frozen_source_unavailable':len(regions)-len(image_trials),
              'stages':stage_results,'changed_raster_regions':sum(t['original_sha256']!=t['contrast_sha256'] for t in image_trials),
              'isolated_numeric_trials':sum(len(t['isolated_trials']) for t in image_trials),
              'consensus_nonagreements':sum(t['consensus_nonagreements'] for t in image_trials),
              'rows_sha256':_write(out/'arithmetic_rows.json.gz',findings,compress=True),
              'lines_sha256':_write(out/'stage_lines.json.gz',line_rows,compress=True),
              'variants_sha256':_write(out/'variant_inputs.json.gz',image_trials,compress=True)}
    _write(out/'stage_audit_receipt.json',result)
    _write(out/'stage_audit_timing.json',{'runtime_seconds_preprocess_recognize_bind':dict(timings)})
    return result
