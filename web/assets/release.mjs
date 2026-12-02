import {DISPLAY_CSV, DISPLAY_JSON, DISPLAY_SCHEMA, readExtendedDisplay} from "./display.mjs";
import reasonCatalog from "./reason_codes_v2.json" with {type: "json"};

const shaPattern = /^[a-f0-9]{64}$/;
const diagnosticFile = "census_diagnostics.json";
const diagnosticSchema = "web-census-diagnostics-v1";
const datePattern = /^\d{4}-\d{2}-\d{2}$/;
const artifacts = {
  "census.json": "web-census-v1",
  "census_evidence.json": "web-evidence-v1",
  "coverage.json": "web-coverage-v1",
  "mcda.json": "web-mcda-v1",
  "gis.geojson": "web-gis-v1",
  "census.csv": null,
};

export class ReleaseError extends Error {
  constructor(code) {
    super(code);
    this.code = code;
  }
}

function check(condition, reason = "badRelease") {
  if (!condition) throw new ReleaseError(reason);
}

function isRecord(value) {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function decode(raw) {
  try {
    return JSON.parse(new TextDecoder("utf-8", {fatal: true}).decode(raw));
  } catch {
    throw new ReleaseError("badRelease");
  }
}

async function request(url, cache, signal) {
  let response;
  try {
    response = await fetch(url, {cache, signal, redirect: "error", credentials: "same-origin"});
  } catch (error) {
    if (error.name === "AbortError") throw error;
    throw new ReleaseError("networkError");
  }
  return response;
}

export async function verified(url, expected, signal) {
  check(shaPattern.test(expected));
  const response = await request(url, "default", signal);
  check(response.ok, "missingArtifact");
  const bytes = await response.arrayBuffer();
  check(globalThis.crypto?.subtle, "secureOrigin");
  const digest = await crypto.subtle.digest("SHA-256", bytes);
  const hex = Array.from(new Uint8Array(digest), byte => byte.toString(16).padStart(2, "0")).join("");
  check(hex === expected, "digestMismatch");
  return bytes;
}

function versionEntry(entry, preview) {
  const status = preview ? "RESEARCH_CANDIDATE" : "FORMAL_CURRENT";
  check(isRecord(entry) && shaPattern.test(entry.release_id) && datePattern.test(entry.cutoff));
  check(entry.release_status === status || (!preview && entry.release_status === "FORMAL_PUBLISHED"));
  check(entry.manifest_path === `releases/${entry.release_id}/manifest.json`);
  check(shaPattern.test(entry.manifest_sha256));
  return entry;
}

export async function readPointer(base, preview, signal) {
  const pointerURL = new URL(preview ? "data/preview.json" : "data/latest.json", base);
  const response = await request(pointerURL, "no-cache", signal);
  if (response.status === 404) throw new ReleaseError(preview ? "missingPreview" : "noFormal");
  check(response.ok, "networkError");
  const pointer = decode(await response.arrayBuffer());
  check(isRecord(pointer) && pointer.schema_version === "web-release-pointer-v1");
  const active = versionEntry(pointer, preview);
  const entries = new Map([[active.release_id, active]]);
  if (Object.hasOwn(pointer, "releases")) {
    check(Array.isArray(pointer.releases));
    for (const item of pointer.releases) {
      const version = versionEntry(item, preview);
      const earlier = entries.get(version.release_id);
      check(!earlier || earlier.manifest_sha256 === version.manifest_sha256);
      if (!earlier) entries.set(version.release_id, version);
    }
  }
  return {active, entries, pointerURL};
}

function readCensus(census, evidence) {
  check(Array.isArray(census.columns) && census.columns.length === 51);
  check(Array.isArray(census.projects) && census.projects.length === 93 && isRecord(evidence.entries));
  const columnIds = census.columns.map(col => col.id);
  check(columnIds.every(id => typeof id === "string" && id.length > 0) && new Set(columnIds).size === 51);
  check(columnIds[0] === "專案ID");
  const projectIds = new Set(), states = {PRESENT:0, UNKNOWN:0, NOT_APPLICABLE:0};
  for (const project of census.projects) {
    check(typeof project.id === "string" && project.id && !projectIds.has(project.id));
    projectIds.add(project.id);
    check(Array.isArray(project.cells) && project.cells.length === 51 && project.cells[0].value === project.id);
    for (const [index, cell] of project.cells.entries()) {
      check(Object.hasOwn(states, cell.state));
      states[cell.state] += 1;
      check(cell.state === "PRESENT" ? typeof cell.value === "string" : cell.value === null);
      const link = evidence.entries[cell.lineage_id];
      check(isRecord(link) && link.project_id === project.id && link.column_id === columnIds[index]);
    }
  }
  const composition = census.selected_composition ?? {};
  check(isRecord(composition));
  for (const [projectId, selections] of Object.entries(composition)) {
    check(projectIds.has(projectId) && Array.isArray(selections));
    const variables = new Set();
    for (const item of selections) {
      const entry = evidence.entries[item?.lineage_id];
      check(typeof item?.variable === "string" && !variables.has(item.variable) && item.unit === "ppm"
        && typeof item.value === "string" && Number.isFinite(Number(item.value))
        && entry?.project_id === projectId && entry.column_id === item.variable
        && entry.evidence_state === "FORMAL_DIRECT" && shaPattern.test(entry.source_sha256)
        && shaPattern.test(entry.observation_id));
      variables.add(item.variable);
    }
  }
  check(evidence.entries && Object.keys(evidence.entries).length >= 4743);
  return {projectIds, columnIds, states};
}

function checkGeography(gis, census, columnIds, evidence) {
  check(gis.type === "FeatureCollection" && Array.isArray(gis.features));
  const longitudeIndex = columnIds.indexOf("經度"), latitudeIndex = columnIds.indexOf("緯度");
  const checked = new Set();
  const sites = new Map(census.projects.map(project => [project.id, project.cells]));
  const locationRoles = ["VERIFIED_MINE_POINT", "VERIFIED_DEPOSIT_POINT"];
  const officialRoles = ["OFFICIAL_MINE_POINT", "OFFICIAL_DEPOSIT_POINT"];
  const shared = ["source_sha256", "geometry_role", "temporal_decision_id", "locator", "scope_id", "crs"];
  for (const feature of gis.features) {
    check(Array.isArray(feature.geometry?.coordinates) && feature.geometry.coordinates.length === 2);
    const [longitude, latitude] = feature.geometry.coordinates;
    const props = feature.properties;
    check(feature.type === "Feature" && feature.geometry.type === "Point"
      && typeof longitude === "number" && typeof latitude === "number"
      && longitude >= -180 && longitude <= 180 && latitude >= -90 && latitude <= 90
      && isRecord(props) && sites.has(props.project_id) && feature.id === props.project_id
      && !checked.has(props.project_id));
    const [lon, lat] = [longitudeIndex, latitudeIndex].map(index => sites.get(props.project_id)[index]);
    const representative = lon.origin === "REPRESENTATIVE_POINT_TENEMENT";
    const government = representative || lon.origin === "GOVERNMENT_SITE_POINT";
    const allowedRoles = representative ? ["REPRESENTATIVE_POINT_TENEMENT"] : government ? officialRoles : locationRoles;
    check(lon.state === "PRESENT" && lat.state === "PRESENT"
      && (government || ["FORMAL_DIRECT","FORMAL_SELECTION"].includes(lon.origin)) && lon.origin === lat.origin
      && allowedRoles.includes(props.geometry_role)
      && lon.lineage_id === props.longitude_lineage_id && lat.lineage_id === props.latitude_lineage_id
      && Number(lon.value) === longitude && Number(lat.value) === latitude);
    const left = evidence.entries[lon.lineage_id], right = evidence.entries[lat.lineage_id];
    check(left.temporal_status === "ELIGIBLE" && right.temporal_status === "ELIGIBLE"
      && left.geometry_role === props.geometry_role && ["EPSG:4326","OGC:CRS84"].includes(left.crs)
      && shaPattern.test(left.source_sha256) && shaPattern.test(left.temporal_decision_id)
      && shared.every(key => left[key] && left[key] === right[key]));
    if (government) {
      check([left, right].every(item => item.evidence_state === "VALIDATED_DESCRIPTIVE"
        && item.metadata?.evidence_type === lon.origin && item.metadata.display_only === true
        && shaPattern.test(item.metadata.version_reference_sha256)
        && /^\d{4}-\d{2}(?:-\d{2})?$/.test(item.metadata.dataset_version_date))
        && ["version_reference_sha256", "dataset_version_date", "native_id"].every(key =>
          left.metadata[key] && left.metadata[key] === right.metadata[key]));
    }
    if (representative) {
      check(left.metadata.coordinate_method === "UNION_AREA_CENTROID_AUSTRALIAN_ALBERS_TO_WGS84"
        && left.metadata.calculation_crs === "EPSG:3577" && left.metadata.version_reference_sha256 === left.source_sha256
        && Array.isArray(left.metadata.tenements) && left.metadata.tenements.length > 0
        && left.metadata.tenements.map(row => row.licence).join(", ") === left.metadata.native_id
        && JSON.stringify(left.metadata.tenements) === JSON.stringify(right.metadata.tenements));
    }
    checked.add(props.project_id);
  }
  const paired = census.projects.filter(project => project.cells[longitudeIndex]?.state === "PRESENT"
    && project.cells[latitudeIndex]?.state === "PRESENT");
  check(paired.length === checked.size);
}

function checkPanels(panels, projectIds) {
  check(Array.isArray(panels));
  const panelIds = new Set();
  for (const panel of panels) {
    check(isRecord(panel) && typeof panel.id === "string" && !panelIds.has(panel.id));
    panelIds.add(panel.id);
    const {eligible_projects: eligible, eligible_count: count, minimum_cohort: min} = panel;
    check(Number.isInteger(count) && Number.isInteger(min) && min >= 2 && Array.isArray(eligible)
      && count === eligible.length && count === new Set(eligible).size && eligible.every(id => projectIds.has(id)));
    const ranks = panel.point_rankings ?? {}, sensitivity = panel.leave_one_out ?? {};
    check(isRecord(ranks) && isRecord(sensitivity));
    if (count < min) {
      check(panel.status === "INSUFFICIENT_COHORT" && !Object.keys(ranks).length && !Object.keys(sensitivity).length);
      continue;
    }
    const scenarios = Object.values(ranks);
    check(panel.status === "PASS" && scenarios.length > 0);
    for (const methods of scenarios) {
      check(isRecord(methods) && Object.keys(methods).length > 0);
      for (const rows of Object.values(methods)) {
        check(isRecord(rows) && Object.keys(rows).length === count
          && eligible.every(id => Number.isFinite(rows[id]?.score) && Number.isFinite(rows[id]?.rank)));
      }
    }
  }
  return panelIds;
}

export function r1ComparisonKeys(version, annex) {
  if (annex !== undefined) return version === "fresh-decision-policy-v4" ? ["all_eligible", "strict"] : [];
  const base = ["all_eligible", "exclude_inferred_only", "exclude_treo_excl_ceo2"];
  if (version === "fresh-decision-policy-v2") return [...base, "exclude_both"];
  const reviewed = [...base, "exclude_non_treo_cutoff", "exclude_estimate_date_upper_bound",
    "exclude_converted_cerium", "exclude_all_flags"];
  if (version === "fresh-decision-policy-v3") return reviewed;
  if (version === "fresh-decision-policy-v4") {
    return [...reviewed, "exclude_treo_without_y2o3", "exclude_r80_method_flags"];
  }
  return [];
}

function checkNumericAnnex(annex) {
  check(isRecord(annex) && Array.isArray(annex.columns) && annex.columns.length > 0 && Array.isArray(annex.rows));
  const counts = new Map();
  for (const column of annex.columns) {
    check(isRecord(column) && typeof column.id === "string" && !counts.has(column.id)
      && Array.isArray(column.excludes) && column.excludes.every(flag => typeof flag === "string")
      && Number.isInteger(column.numbers) && column.numbers > 0);
    counts.set(column.id, 0);
  }
  let previous = "";
  for (const row of annex.rows) {
    check(isRecord(row) && typeof row.metric === "string" && row.metric.startsWith("/") && row.metric > previous
      && Array.isArray(row.values) && row.values.length === annex.columns.length && row.values.some(value => value !== null));
    for (const [index, token] of row.values.entries()) {
      if (token === null) continue;
      check(typeof token === "string" && /^-?(?:0|[1-9]\d*)(?:\.\d+)?(?:e[+-]?\d+)?$/i.test(token)
        && Number.isFinite(Number(token)));
      const column = annex.columns[index].id;
      counts.set(column, counts.get(column) + 1);
    }
    previous = row.metric;
  }
  check(annex.columns.every(column => counts.get(column.id) === column.numbers));
}

function checkDecision(mcda, projectIds) {
  const panelIds = checkPanels(mcda.panels, projectIds);
  const comparison = mcda.r1_policy_comparison;
  const annex = mcda.r1_comparison_annex;
  const variants = r1ComparisonKeys(mcda.policy_version, annex);
  if (annex !== undefined) checkNumericAnnex(annex);
  if (comparison === undefined && variants.length === 0) return;
  check(variants.length > 0 && isRecord(comparison)
    && Object.keys(comparison).length === variants.length);
  for (const variant of variants) {
    const group = comparison[variant];
    check(isRecord(group) && Array.isArray(group.r1_comparable_projects));
    const ids = group.r1_comparable_projects;
    check(ids.length === new Set(ids).size && ids.every(id => projectIds.has(id)));
    const available = checkPanels(group.panels, projectIds);
    check(available.size === panelIds.size && [...available].every(id => panelIds.has(id)));
  }
}

function addDiagnostics(data, census, evidence) {
  check(isRecord(data.cells) && Object.keys(data).length === 3 && Object.keys(data.cells).length > 0);
  const states = new Map(census.projects.flatMap(project => project.cells.map(cell => [cell.lineage_id, cell.state])));
  const known = code => typeof code === "string" && Object.hasOwn(reasonCatalog.codes, code);
  for (const [lineage, entry] of Object.entries(data.cells)) {
    check(states.has(lineage) && isRecord(entry) && Object.keys(entry).length === 3 && known(entry.final_reason));
    const gate = entry.blocking_gate, reason = entry.blocking_reason;
    check((gate === null && reason === null) || (known(gate) && reasonCatalog.codes[gate].category === "ENGINEERING"
      && known(reason) && states.get(lineage) === "UNKNOWN"));
    Object.assign(evidence.entries[lineage], entry);
  }
}

export async function readVersion(pointer, releaseId, signal) {
  const entry = pointer.entries.get(releaseId);
  check(entry, "unknownVersion");
  const manifestURL = new URL(entry.manifest_path, pointer.pointerURL);
  const manifest = decode(await verified(manifestURL, entry.manifest_sha256, signal));
  check(isRecord(manifest) && manifest.schema_version === "web-research-manifest-v1"
    && manifest.release_id === releaseId && manifest.cutoff === entry.cutoff
    && manifest.release_status === entry.release_status && isRecord(manifest.artifacts));
  const hasDisplay = Object.hasOwn(manifest.artifacts, DISPLAY_JSON);
  check(hasDisplay === Object.hasOwn(manifest.artifacts, DISPLAY_CSV));
  const hasDiagnostics = Object.hasOwn(manifest.artifacts, diagnosticFile);
  check(!(hasDisplay || hasDiagnostics) || (entry.release_status === "RESEARCH_CANDIDATE" && manifest.authorization_sha256 === null));
  const expected = {...artifacts};
  if (hasDisplay) Object.assign(expected, {[DISPLAY_JSON]: DISPLAY_SCHEMA, [DISPLAY_CSV]: null});
  if (hasDiagnostics) expected[diagnosticFile] = diagnosticSchema;
  check(Object.keys(manifest.artifacts).length === Object.keys(expected).length);
  const files = await Promise.all(Object.entries(expected).map(async ([name, schema]) => {
    const artifact = manifest.artifacts[name];
    check(isRecord(artifact) && artifact.path === name);
    const bytes = await verified(new URL(artifact.path, manifestURL), artifact.sha256, signal);
    if (schema === null) return [name, bytes];
    const data = decode(bytes);
    check(isRecord(data) && data.release_id === releaseId && data.schema_version === schema);
    return [name, data];
  }));
  const data = Object.fromEntries(files);
  const census = data["census.json"], evidence = data["census_evidence.json"];
  const {projectIds, columnIds, states} = readCensus(census, evidence);
  if (hasDiagnostics) addDiagnostics(data[diagnosticFile], census, evidence);
  const map = data["gis.geojson"];
  checkGeography(map, census, columnIds, evidence);
  const coverage = data["coverage.json"], mcda = data["mcda.json"];
  const counts = coverage.cell_states;
  check(coverage.projects === 93 && coverage.columns === 51 && coverage.cells === 4743
    && isRecord(counts) && Object.keys(states).every(key => counts[key] === states[key])
    && counts.PRESENT + counts.UNKNOWN + counts.NOT_APPLICABLE === 4743
  );
  checkDecision(mcda, projectIds);
  const display = hasDisplay ? await readExtendedDisplay(data[DISPLAY_JSON], data[DISPLAY_CSV], census,
    {check, sourceURL: publicSourceURL, cutoff: manifest.cutoff}) : null;
  return {entry, manifest, census, evidence, coverage, mcda, map, columnIds, csv: data["census.csv"], display};
}

export function publicSourceURL(value, page) {
  if (typeof value !== "string") return null;
  try {
    const url = new URL(value);
    const host = url.hostname;
    const hostIsPublic = /^(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z][a-z0-9-]*$/i.test(host)
      && !/\.(?:local|localhost|internal|example|test|invalid|onion)$/i.test(host);
    if (url.protocol !== "https:" || url.username || url.password || url.port || !hostIsPublic) return null;
    if (Number.isInteger(page) && page > 0) url.hash = `page=${page}`;
    return url.href;
  } catch {
    return null;
  }
}
