"""Execute a frozen exact-edition regional OCR workload and emit review evidence."""

from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, is_dataclass, replace
from hashlib import sha256
import json
import math
from pathlib import Path
import random
import re

from .contracts import canonical_json
from .documents import DocumentError
from .ocr_benchmark import align_visible_lines, character_comparison, count_displaced_tokens, holdout_group, visible_lines, within
from .pdf_parse_cache import using_pdf_parse_cache
from .sources import ContentStore


SAMPLE_SEED = 20261201
SAMPLE_COUNT = 30
_NUMERIC_TOKEN = re.compile(r'^[+−-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?%?$', re.ASCII)
_SHA = re.compile(r'^[0-9a-f]{64}$')


@dataclass(frozen=True, slots=True)
class Region:
    source_sha256: str
    page: int
    clip: tuple[float, ...]
    cells: tuple[tuple[str, str], ...]
    origins: tuple[str, ...]


def _serializable(value):
    return asdict(value) if is_dataclass(value) else value


def _decode_items(value):
    return value['regions'] if isinstance(value, dict) else value


def load_regions(region_inputs):
    """Use frozen historical clips only as addresses and group duplicate physical crops."""
    unique = defaultdict(lambda: [set(), set()])
    unavailable = []
    for path in region_inputs:
        for row in _decode_items(json.loads(path.read_bytes())):
            digest, page = row.get('source_sha256'), row.get('physical_page')
            raw_clip = row.get('clip')
            cells = {tuple(cell) for cell in row.get('r84_cells', row.get('cells', []))}
            origins = set(row.get('v2_locator_modes', row.get('origins', []))) or {'engineering_ocr'}
            if not isinstance(digest,str) or not _SHA.fullmatch(digest) or type(page) is not int or page < 1:
                unavailable.append({'source_sha256':digest,'physical_page':page,'clip':raw_clip,'cells':sorted(cells),
                                    'outcome':'EVIDENCE_INSUFFICIENT','reason':'EVIDENCE_UNBOUND'})
                continue
            clip = tuple(float(x) for x in raw_clip) if raw_clip is not None else ()
            if clip and (len(clip) != 4 or not all(math.isfinite(x) for x in clip) or clip[0] >= clip[2] or clip[1] >= clip[3]):
                raise ValueError(f'Invalid physical point region at {digest} page {page}')
            if any(len(cell) != 2 or not all(isinstance(x,str) and x for x in cell) for cell in cells):
                raise ValueError(f'Missing or malformed Project/column lineage at {digest} page {page}')
            current = unique[digest,page,clip]
            current[0].update(cells)
            current[1].update(origins)
    return tuple(Region(d,p,c,tuple(sorted(keys)),tuple(sorted(origins)))
                 for (d,p,c),(keys,origins) in sorted(unique.items())), unavailable


def _edition_index(manifest):
    eligible = defaultdict(dict)
    for edition in manifest['editions']:
        if edition['kind'] != 'pdf' or edition['integrity'] != 'EXACT_SHA':
            continue
        for key in edition['project_ids']:
            eligible[edition['sha256']].setdefault(key, []).append(edition['receipt_sha256'])
    return eligible


def _family_map(regions, project_families, index):
    adjacent = defaultdict(set)
    for region in regions:
        edition = 'sha256:' + region.source_sha256
        projects = {key for key,_ in region.cells} or set(index.get(region.source_sha256,{}))
        adjacent.setdefault(edition,set())
        for project in projects:
            key = 'project:' + project
            family = 'developer:' + project_families[project] if project_families.get(project) else key
            adjacent[edition].add(key)
            adjacent[key].update((edition,family))
            adjacent[family].add(key)
    missing, result = set(adjacent), {}
    while missing:
        stack, connected = [min(missing)], set()
        while stack:
            key = stack.pop()
            if key not in connected:
                connected.add(key)
                stack.extend(adjacent[key] - connected)
        split = holdout_group(*connected)
        missing.difference_update(connected)
        result.update({key[7:]:split for key in connected if key.startswith('sha256:')})
    return result


def _region_identity(region):
    return sha256(canonical_json([region.source_sha256,region.page,region.clip]).encode()).hexdigest()


def _workload_document(region, projects):
    refs = {project: sorted(projects[region.source_sha256][project]) for project,_ in region.cells
            if project in projects.get(region.source_sha256,{})}
    return {'region_id':_region_identity(region),'source_sha256':region.source_sha256,'physical_page':region.page,
            'clip':region.clip or None,'origins':region.origins,'cells':region.cells,'project_editions':refs,
            'requested_point_coordinate_space':'PAGE_DISPLAY_POINTS'}


def _bounds(rect):
    return tuple(float(x) for x in rect)


def _padded(box, region, *, horizontal, vertical):
    return (max(region[0],box[0]-horizontal),max(region[1],box[1]-vertical),
            min(region[2],box[2]+horizontal),min(region[3],box[3]+vertical))


def _native_comparison(region, result, source_pdf, review, state):
    visible = visible_lines(source_pdf[region.page-1], result.clip)
    resource_rows = [r['bbox'] for r in review['rows'] if r['table_kind']=='MINERAL_RESOURCE' and r['category']]
    for line, observed, words in align_visible_lines(visible,result.words):
        if not line.resource_table and any(within(line.bbox,bbox,margin=2) for bbox in resource_rows):
            line = replace(line,resource_table=True)
        key = (region.source_sha256,region.page,line.bbox,line.text)
        state.setdefault(key, (line,observed,region,result.image_sha256,words))


def _image_for_reading(reader, page, token_bbox):
    clip = _padded(token_bbox,_bounds(reader.page_bounds(page)),horizontal=72,vertical=17)
    return reader.render(page,clip=clip)


def _candidate_readings(region, result, population):
    native_control = not any(origin.startswith('reviewed_image') or origin=='engineering_ocr' for origin in region.origins)
    for word in result.words:
        if _NUMERIC_TOKEN.fullmatch(word.text):
            key = region.source_sha256,region.page,tuple(round(n,1) for n in word.bbox),word.text
            sample = {'source_sha256':region.source_sha256,'physical_page':region.page,'checked_clip':result.clip,
                      'value_bbox_on_page':_bounds(word.bbox),'raw_ocr_token':word.text,'ocr_confidence':word.confidence,
                      'native_control_region':native_control,'region_id':_region_identity(region),'ocr_image_sha256':result.image_sha256}
            if key not in population or population[key]['native_control_region'] and not native_control:
                population[key] = sample


def _sample_readings(population):
    randomizer = random.Random(SAMPLE_SEED)
    image_values = [value for _,value in sorted(population.items()) if not value['native_control_region']]
    controls = [value for _,value in sorted(population.items()) if value['native_control_region']]
    samples = randomizer.sample(image_values,min(SAMPLE_COUNT,len(image_values)))
    samples += randomizer.sample(controls,min(SAMPLE_COUNT-len(samples),len(controls)))
    return samples


def _benchmark(lines, path):
    counts, kinds, operations = Counter(), Counter(), Counter()
    receipts = []
    for (digest,page,bbox,_),(line,observed,region,region_image,positioned) in sorted(lines.items()):
        score = character_comparison(line.text,observed)
        counts.update({key:score[key] for key in ('expected_chars','observed_chars','edit_distance','exact_line')})
        kinds.update(score['character_error_classes'])
        operations.update(score['edit_operations'])
        displaced = count_displaced_tokens(line,positioned)
        counts['wrong_column_token_positions'] += displaced
        if score['edit_distance'] or displaced:
            receipts.append({'source_sha256':digest,'physical_page':page,'text_bbox':bbox,'region_id':_region_identity(region),
                             'ocr_image_sha256':region_image,'native_text':line.text,'ocr_text':observed,
                             'wrong_column_token_positions':displaced,**score})
    accuracy = (counts['expected_chars']-counts['edit_distance'])/counts['expected_chars'] if counts['expected_chars'] else None
    return {'lines':len(lines),'expected_chars':counts['expected_chars'],'observed_chars':counts['observed_chars'],
            'edit_distance':counts['edit_distance'],'exact_lines':counts['exact_line'],'unicode_character_accuracy':accuracy,
            'character_error_classes':dict(kinds),'edit_operations':dict(operations),
            'layout_error_classes':{'wrong_column_token_positions':counts['wrong_column_token_positions']},
            'error_ledger_sha256':_write_json(path,receipts),
            'reference':'source-visible horizontal physical lines with Unicode NFC and layout whitespace folded; geometry comparison without rejecting mismatches'}


def _prepare_pairs(native, reader_for, artifacts, split_by_source):
    by_source = defaultdict(list)
    for (digest,page,bbox,_), (line,observed,region,region_image_sha,words) in sorted(native.items()):
        if line.text == observed:
            by_source[digest].append((page,bbox,line,region,region_image_sha,words))
    pairs = []
    for digest, matching in by_source.items():
        family,split = split_by_source[digest]
        with reader_for(digest) as reader:
            for page,bbox,line,region,region_image_sha,words in matching:
                clip = _padded(bbox,_bounds(reader.page_bounds(page)),horizontal=1.5,vertical=0.5)
                image = reader.render(page,clip=clip)
                pairs.append({'source_sha256':digest,'physical_page':page,'region_id':_region_identity(region),
                              'resource_table_line':line.resource_table,'clip':_bounds(image.clip),'text_bbox':bbox,
                              'png_sha256':artifacts.put(image.png),'text_sha256':artifacts.put((line.text+'\n').encode('utf-8')),
                              'region_image_sha256':region_image_sha,'split':split,'source_family_sha256':family,
                              'source_visible_native_equals_region_ocr':True,
                              'ocr_bbox':[word.bbox for word in words]})
    return pairs


def _display_clip(region, page):
    if region.clip and page.rotation and set(region.origins) == {'native_cell'}:
        # V2 native cell coordinates came from unrotated PDF text boxes. Image OCR coordinates are display-space.
        import pymupdf

        return _bounds(pymupdf.Rect(region.clip) * page.rotation_matrix), 'PAGE_NATIVE_POINTS'
    return region.clip or None, 'PAGE_DISPLAY_POINTS'


def _review_one(region, reader, source_pdf, context):
    from .ocr_table_review import review_ocr_tables

    clip, input_space = _display_clip(region,source_pdf[region.page-1])
    result = reader.recognize(region.page,clip=clip)
    review = _serializable(review_ocr_tables(result))
    _native_comparison(region,result,source_pdf,review,context['native'])
    _candidate_readings(region,result,context['numerics'])
    return {'outcome':'CHECKED','requested_point_coordinate_space':input_space,'resolved_clip':result.clip,'ocr_image_sha256':result.image_sha256,
            'policy_sha256':result.policy_sha256,'ocr_runtime':_serializable(result.runtime),
            'word_count':len(result.words),'low_confidence_words':sum(w.low_confidence for w in result.words),
            'low_confidence_characters':sum(len(w.text) for w in result.words if w.low_confidence),'review':review}


def _scan_region_sets(regions, source_store, index, reader_args):
    from .region_ocr import open_region_ocr
    import pymupdf

    context = {'native':{},'numerics':{}}
    processed = []
    batches = defaultdict(list)
    for region in regions:
        batches[region.source_sha256].append(region)
    for digest,batch in sorted(batches.items()):
        if digest not in index:
            processed.extend({**_workload_document(r,index),'outcome':'SOURCE_UNAVAILABLE',
                              'reason':'SOURCE_VERSION_UNBOUND'} for r in batch)
            continue
        try:
            content = source_store.read(digest)
        except FileNotFoundError:
            processed.extend({**_workload_document(r,index),'outcome':'SOURCE_UNAVAILABLE',
                              'reason':'SOURCE_UNAVAILABLE'} for r in batch)
            continue
        with open_region_ocr(content,digest,**reader_args) as reader, pymupdf.open(stream=content,filetype='pdf') as source_pdf:
            for region in batch:
                try:
                    result = _review_one(region,reader,source_pdf,context)
                except DocumentError as error:
                    result = {'outcome':error.outcome,'reason':str(error)}
                processed.append({**_workload_document(region,index),**result})
    return processed,context


def _confidence_and_arithmetic(processed):
    distinct_cells, frozen_role_states = {}, defaultdict(set)
    checks = defaultdict(Counter)
    failing, row_count = Counter(), 0
    column_ids = {'resource_ore_mass':'ore_mt','ore_mass':'ore_mt','grade':'treo_grade_pct','contained_treo_kt':'contained_treo_kt'}
    for region in processed:
        for row in region.get('review',{}).get('rows',[]):
            row_count += 1
            for check, decision in row['arithmetic'].items():
                checks[check][decision['status']] += 1
                if decision['status']=='FAIL':
                    failing[check] += 1
            for cell in row['cells']:
                role = cell['variable']
                key = (region['source_sha256'],region['physical_page'],tuple(round(x,1) for x in cell['bbox']),role)
                confidence = ('BLOCKED_LOW_CONFIDENCE' if cell['low_confidence_words'] else cell['confidence_status'])
                distinct_cells.setdefault(key,set()).add(confidence)
                targets = {role,column_ids.get(role)}
                for frozen in region['cells']:
                    if frozen[1] in targets:
                        frozen_role_states[tuple(frozen)].add(confidence)
    low_blocked = sum('BLOCKED_LOW_CONFIDENCE' in statuses and 'PASS' not in statuses for statuses in distinct_cells.values())
    low_keys = sum('BLOCKED_LOW_CONFIDENCE' in statuses and 'PASS' not in statuses for statuses in frozen_role_states.values())
    return {'arithmetic_check_statuses':{key:dict(counts) for key,counts in checks.items()},
            'arithmetic_failure_classes':dict(failing),'table_rows':row_count,'physical_table_cells':len(distinct_cells),
            'physical_table_cells_blocked_by_confidence':low_blocked,'frozen_catalog_keys_with_matching_ocr_role':len(frozen_role_states),
            'frozen_catalog_keys_blocked_by_confidence':low_keys,
            'low_confidence_words_in_all_regions':sum(r.get('low_confidence_words',0) for r in processed),
            'characters_in_low_confidence_words':sum(r.get('low_confidence_characters',0) for r in processed)}


def _write_json(path, value):
    payload = (canonical_json(value)+'\n').encode('utf-8')
    path.write_bytes(payload)
    return sha256(payload).hexdigest()


def run_ocr_workload(*, manifest_sha256, source_cas, region_inputs, policy_path, model_path, out, project_families=None, parse_cache=None):
    """Hash-check originals and report OCR evidence without projection or source-manifest writes."""
    from .region_ocr import load_region_ocr_policy, open_region_ocr

    source_store, artifact_store = ContentStore(source_cas),ContentStore(out/'cas')
    manifest = json.loads(source_store.read(manifest_sha256))
    regions, unavailable = load_regions(region_inputs)
    reader_args = {'model_path':model_path,'policy':load_region_ocr_policy(policy_path)}
    index = _edition_index(manifest)
    out.mkdir(parents=True,exist_ok=True)
    with using_pdf_parse_cache(parse_cache or out/'parse-cache') as cache:
        processed,context = _scan_region_sets(regions,source_store,index,reader_args)
        samples = _sample_readings(context['numerics'])
        for ordinal,sample in enumerate(samples,1):
            digest = sample['source_sha256']
            with open_region_ocr(source_store.read(digest),digest,**reader_args) as reader:
                image = _image_for_reading(reader,sample['physical_page'],sample['value_bbox_on_page'])
            sample.update(sample_number=ordinal,png_sha256=artifact_store.put(image.png),image_clip=_bounds(image.clip),dpi=image.dpi)
            screenshots = out/'screenshots'
            screenshots.mkdir(exist_ok=True)
            (screenshots/f'{ordinal:02d}-{sample["png_sha256"][:12]}.png').write_bytes(image.png)
        pairs = _prepare_pairs(context['native'],lambda digest:open_region_ocr(source_store.read(digest),digest,**reader_args),
                               artifact_store,_family_map(regions,project_families or {},index))
    split = Counter(item['split'] for item in pairs)
    tables = Counter(item['split'] for item in pairs if item['resource_table_line'])
    run = {'schema':'regional-ocr-workload-v1','source_manifest_sha256':manifest_sha256,
           'workload_input_sha256':[sha256(p.read_bytes()).hexdigest() for p in region_inputs],
           'physical_region_count':len(regions),'region_outcomes':dict(Counter(r['outcome'] for r in processed+unavailable)),
           'benchmark':_benchmark(context['native'],out/'ocr_character_comparison_errors.json'),
           'table_validation':_confidence_and_arithmetic(processed),
           'sampling':{'seed':SAMPLE_SEED,'requested':SAMPLE_COUNT,'sampled':len(samples),'eligible_values':len(context['numerics']),
                       'image_target_values_sampled':sum(not item['native_control_region'] for item in samples),
                       'samples_sha256':_write_json(out/'ocr_screenshot_sample.json',samples)},
           'training_pair_preparation':{'paired_lines':len(pairs),'resource_table_lines':sum(tables.values()),
                                        'split_lines':dict(split),'split_resource_table_lines':dict(tables),
                                        'training_performed':False,'pair_manifest_sha256':_write_json(out/'verified_ocr_line_pairs.json',pairs)},
           'cache':{'warm_view_hits':cache.hits,'cold_view_misses':cache.misses,'cache_unavailable':cache.unavailable},
           'regions_sha256':_write_json(out/'ocr_region_reviews.json',processed+unavailable)}
    _write_json(out/'ocr_workload_receipt.json',run)
    return run
