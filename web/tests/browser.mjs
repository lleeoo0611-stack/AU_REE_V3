import { strict as assert } from "node:assert";
import { createHash } from "node:crypto";
import { mkdir, readFile, readdir } from "node:fs/promises";
import { dirname, extname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { r1ComparisonKeys } from "../assets/release.mjs";
import { reasonLabel } from "../assets/views.mjs";

assert.match(reasonLabel("YIN_MULTIPLE_CUTOFFS_WITH_TYPED_AMOUNT_CONFLICT", "en"), /incompatible cutoff evidence\. \(CUTOFF_CONFLICT\)/);
assert.match(reasonLabel("CUTOFF_CONFLICT", "zh-Hant"), /截止品位證據彼此不相容/);
assert.equal(reasonLabel("uncatalogued historical detail", "en"), "uncatalogued historical detail");

const site = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const repo = dirname(site);
const origin = "https://research.test";
const root = "/research-repo/";
const url = origin + root;
const flags = process.argv.slice(2);
const synthetic = flags.includes("--synthetic");
const data = flags.find(arg => !arg.startsWith("--"));
const capture = process.env.AU_REE_BROWSER_SCREENSHOTS;
const executablePath = process.env.AU_REE_CHROMIUM;
const dependency = process.env.AU_REE_PLAYWRIGHT ? await import(process.env.AU_REE_PLAYWRIGHT) : await import("playwright");
const mimetypes = {
  ".html": "text/html; charset=utf-8", ".js": "text/javascript", ".mjs": "text/javascript", ".css": "text/css",
  ".json": "application/json", ".geojson": "application/geo+json", ".csv": "text/csv",
};
const digest = bytes => createHash("sha256").update(bytes).digest("hex");
const buffer = value => Buffer.from(JSON.stringify(value));
const served = new Map();
const coverageExpected = new Map();
const inputs = new Map();

function envelope(schema_version, release_id, rest) {
  return {schema_version, release_id, ...rest};
}

const displayName = "census_display.json", displayCsvName = "census_display_extended.csv";
const sortedFields = (_, value) => value && typeof value === "object" && !Array.isArray(value)
  ? Object.fromEntries(Object.keys(value).sort().map(key => [key, value[key]])) : value;
const canonicalDigest = value => digest(JSON.stringify(value, sortedFields));

function addMockDisplay(files, releaseId, core) {
  const definition = (field_id, label_zh, label_en, group, data_type, evidence_roles, unit = "as reported") => ({
    field_id, label_zh, label_en, group, data_type, evidence_roles, unit,
    basis: "As reported", purpose: "CENSUS_DISPLAY_ONLY", source_priority: "ISSUER",
    applicability: "Source statement", missing_semantics: "UNKNOWN", validation_rule: "ORIGINAL",
    precision: "AS_REPORTED", display_label: "SOURCE_REPORTED_DISPLAY", version: "v2",
  });
  const columns = [
    definition("resource_estimate_effective_date", "原件估算日期", "Reported estimate date", "resource", "PARTIAL_DATE", ["REPORTED_RESOURCE"]),
    definition("forecast_annual_rate_as_reported", "原報告工程年率", "Reported annual rate", "forecast", "REPORTED_QUANTITY", ["FORECAST"], "tpa"),
  ];
  const source = (project_id, data_role) => ({
    project_id, data_role, source_sha256: "a".repeat(64), source_capture_sha256: "b".repeat(64),
    source_url: "https://example.net/issuer.pdf", publication_date: "2026-11-01", locator: "PDF page 6, Table 1",
    quote: "Reported case from the original\nengineering study.", scope: "Synthetic provenance",
    context: {product: "MREC", as_reported_at: "2026-11-01", source_kind: "ISSUER", temporal_status: "ELIGIBLE"},
  });
  const facts = {}, coverage = {};
  const input = [
    [core[0].id, columns[0].field_id, "2026-09", "REPORTED_RESOURCE", ""],
    [core[0].id, columns[1].field_id, "8,300", "FORECAST", "tpa"],
    [core[1].id, columns[1].field_id, "29,000", "FORECAST", "tpa"],
  ];
  for (const [project, field, value, role, unit] of input) {
    const fact = {...source(project, role), field_id: field, value: unit ? `${value} ${unit}` : value,
      raw_token: value, raw_unit: unit, subject_id: project};
    facts[canonicalDigest(fact)] = fact;
  }
  const projects = core.map(({id}) => ({id, cells: columns.map(column => {
    const claim = Object.entries(facts).find(([, fact]) => fact.project_id === id && fact.field_id === column.field_id);
    return claim ? {state: "PRESENT", value: claim[1].value, fact_ids: [claim[0]]} : {state: "UNKNOWN", value: null, fact_ids: []};
  })}));
  columns.forEach((column, index) => {
    const present = projects.filter(project => project.cells[index].state === "PRESENT").length;
    coverage[column.field_id] = {present, unknown: 93 - present, not_applicable: 0};
  });
  const undated = {...source(core[0].id, "OFFICIAL_REFERENCE"), publication_date: "",
    label: "Unverified geographic reference", state: "EVIDENCE_INSUFFICIENT", reason: "Representative point unproved",
    context: {capture_date: "2026-11-28", feature_effective_date: "UNKNOWN_CONTEXT"}};
  const depositReviews = ["SPECULATIVE_DEPOSIT_STYLE", "SOURCE_REPORTED_DEPOSIT_CONTEXT"].map((role, index) => ({
    ...source(core[index].id, role), publication_date: "", label: role, state: "CANDIDATE",
    reason: "Observed geological language", context: {display_rule:"census-deposit-classification-v1",
      first_proven_public_date:"2026-11-28", policy_sha256:"c".repeat(64), temporal_decision_id:"d".repeat(64)},
  }));
  files.set(displayName, buffer(envelope("web-census-display-v2", releaseId, {
    columns, projects, facts, coverage, review_only: [undated, ...depositReviews],
    contract_sha256: canonicalDigest({schema_version: "census-display-columns-v2", columns}),
  })));
  const csvRows = [["專案ID", ...columns.map(column => column.field_id)], ...projects.map(project => [project.id, ...project.cells.map(cell => cell.value ?? "")])];
  files.set(displayCsvName, Buffer.from(csvRows.map(row => row.map(value => value.includes(",") ? `"${value}"` : value).join(",")).join("\r\n") + "\r\n"));
}

function mockDecision(panel, current) {
  const emptyPanel = {id:"six_domain", status:"INSUFFICIENT_COHORT", eligible_count:0,
    eligible_projects:[], minimum_cohort:2};
  const panels = [panel, emptyPanel];
  if (!current) return {panels};
  const [ordinary, inferred, exclusionCutoff, nonTreo, publicationBound, converted] = Array.from({length:6}, (_, i) => `AU-TEST-${i}`);
  const r1 = [ordinary, inferred, exclusionCutoff, nonTreo, publicationBound, converted];
  const oneCase = {...panel, status:"INSUFFICIENT_COHORT", eligible_count:1, eligible_projects:[ordinary],
    point_rankings:{}, leave_one_out:{}};
  const variant = (r1, composition = panel) => ({r1_comparable_projects:r1, panels:[composition, emptyPanel]});
  return {
    panels, policy_version:"fresh-decision-policy-v3",
    project_criteria:{
      [inferred]: {R1:{scientific_context:{resource_confidence:"INFERRED_ONLY", research_flags:["INFERRED_ONLY"]}}},
      [exclusionCutoff]: {R1:{scientific_context:{cutoff_basis:"TREO_EXCL_CEO2", research_flags:["CUTOFF_TREO_EXCL_CE"]}}},
      [nonTreo]: {R1:{scientific_context:{cutoff_basis:"MREO", research_flags:["CUTOFF_BASIS_NON_TREO"]}}},
      [publicationBound]: {R1:{scientific_context:{research_flags:["ESTIMATE_DATE_UPPER_BOUND_PUBLICATION"]}}},
      [converted]: {R1:{scientific_context:{research_flags:["SPECIES_CONVERTED_CE2O3_TO_CEO2"]}}},
    },
    r1_policy_comparison:{
      all_eligible:variant(r1),
      exclude_inferred_only:variant(r1.filter(id => id !== inferred), oneCase),
      exclude_treo_excl_ceo2:variant(r1.filter(id => id !== exclusionCutoff)),
      exclude_non_treo_cutoff:variant(r1.filter(id => id !== nonTreo)),
      exclude_estimate_date_upper_bound:variant(r1.filter(id => id !== publicationBound)),
      exclude_converted_cerium:variant(r1.filter(id => id !== converted)),
      exclude_all_flags:variant([ordinary], oneCase),
    },
  };
}

async function mockData() {
  const contract = JSON.parse(await readFile(resolve(repo, "config/research_profiles/census_columns_v1.json")));
  const headings = contract.columns;
  for (const id of ["1".repeat(64), "2".repeat(64)]) {
    const current = id[0] === "2";
    const records = {}, projects = [];
    let present = 0, notApplicable = 0;
    for (let i = 0; i < 93; i++) {
      const project = `AU-TEST-${i}`;
      const facts = new Map([[0, project], [3, `Test project ${i}`], [7, i < 30 ? "Western Australia" : "Victoria"]]);
      if (i === 0) facts.set(15, "150");
      if (current) facts.set(1, "Test developer");
      const cells = headings.map((column_id, index) => {
        const value = facts.get(index) ?? null, lineage_id = `${project}:${index}`;
        const inapplicable = current && i === 1 && index === 15;
        const origin = value === null ? "NONE" : index === 15 ? "FORMAL_SELECTION" : "REGISTRY_SNAPSHOT";
        if (value !== null) present++;
        if (inapplicable) notApplicable++;
        records[lineage_id] = {project_id: project, column_id, reason: "TEST_DATA",
          ...(i === 0 && index === 15 ? { source_url: "https://example.net/issuer.pdf", physical_page: 6,
            source_sha256: "a".repeat(64), raw_value: "150", raw_unit: "Mt", evidence_state:"FORMAL_DIRECT" } : {}),
          ...(inapplicable ? {
            reason: "ISSUER_STATES_NO_RESOURCE", evidence_state: "AFFIRMATIVELY_INAPPLICABLE",
            source_url: "https://example.net/issuer.pdf", physical_page: 2, source_sha256: "b".repeat(64),
            metadata: {evidence_type:"RESOURCE_APPLICABILITY_DECISION_16",
              applicability_quote:"Test project 1 has no Mineral Resource estimate.", applicability_public_on:"2026-05-20"},
          } : {})};
        const state = inapplicable ? "NOT_APPLICABLE" : value === null ? "UNKNOWN" : "PRESENT";
        return {value, state, origin:inapplicable ? null : origin, precision: null, lineage_id};
      });
      projects.push({id: project, cells});
    }
    const panel = {
      id: "issuer_resource_composition", status: "PASS", minimum_cohort: 2, eligible_count: 2,
      eligible_projects:["AU-TEST-0","AU-TEST-1"],
      point_rankings: {base:{saw:{"AU-TEST-0":{rank:1,score:.8},"AU-TEST-1":{rank:2,score:.4}}}},
      scenario_weights:{base:{R1:.5,S1:.5}},leave_one_out:{base:[{removed:"R1",projects:{"AU-TEST-0":{rank:2,rank_change:1}}}]},
    };
    const object = {
      "census.json": envelope("web-census-v1", id, {columns:headings.map(x=>({id:x,label:x,display_group:"census"})),projects}),
      "coverage.json": envelope("web-coverage-v1", id, {projects:93,columns:51,cells:4743,cell_states:{PRESENT:present,UNKNOWN:4743-present-notApplicable,NOT_APPLICABLE:notApplicable},formal_direct_cells:1,comparable_project_criteria:4}),
      "census_evidence.json": envelope("web-evidence-v1", id, {entries:records}),
      "mcda.json": envelope("web-mcda-v1", id, mockDecision(panel, current)),
      "gis.geojson": envelope("web-gis-v1", id, {type:"FeatureCollection",features:[],status:"NO_VERIFIED_POINT"}),
    };
    const files = new Map(Object.entries(object).map(([name,payload])=>[name,buffer(payload)]));
    files.set("census.csv", Buffer.from(headings.join(",")+"\n"+projects.map(project=>project.cells.map(cell=>cell.value??"").join(",")).join("\n")+"\n"));
    if (current) addMockDisplay(files, id, projects);
    inputs.set(id, files);
    coverageExpected.set(id, present);
  }
}

async function actualData() {
  assert(data, "Provide the controlled preview data directory or --synthetic");
  const target = resolve(data, "releases");
  for (const id of await readdir(target)) {
    if (!/^[a-f0-9]{64}$/.test(id)) continue;
    const files = new Map();
    for (const name of await readdir(resolve(target,id))) files.set(name,await readFile(resolve(target,id,name)));
    const manifest = JSON.parse(files.get("manifest.json"));
    if (manifest.release_status !== "RESEARCH_CANDIDATE") continue;
    assert.equal(manifest.release_id,id);
    inputs.set(id, files);
    coverageExpected.set(id, JSON.parse(files.get("coverage.json")).cell_states.PRESENT);
  }
}

function stage() {
  const entries = [];
  for (const [id, files] of inputs) {
    const previous = files.get("manifest.json");
    const manifest = previous ?? buffer(envelope("web-research-manifest-v1",id,{
      cutoff:"2026-11-28", release_status:"RESEARCH_CANDIDATE", authorization_sha256:null,
      artifacts:Object.fromEntries([...files].map(([name,bytes])=>[name,{path:name,sha256:digest(bytes)}])),
    }));
    const record = JSON.parse(manifest);
    const prefix = `data/releases/${id}/`;
    for (const [name, bytes] of files) served.set(prefix + name, bytes);
    served.set(prefix + "manifest.json", manifest);
    entries.push({release_id:id,release_status:record.release_status,cutoff:record.cutoff,
      manifest_path:`releases/${id}/manifest.json`,manifest_sha256:digest(manifest)});
  }
  const hasDisplay = entry => Number(inputs.get(entry.release_id).has(displayName));
  const requested = process.env.AU_REE_CANDIDATE_RELEASE_ID;
  if (requested) assert(entries.some(entry => entry.release_id === requested), "Requested candidate is absent");
  const priority = entry => Number(entry.release_id === requested);
  entries.sort((left,right)=>priority(right) - priority(left)
    || (flags.includes("--stage4") ? hasDisplay(right) - hasDisplay(left) : 0)
    || coverageExpected.get(right.release_id)-coverageExpected.get(left.release_id));
  return entries;
}

if (synthetic) await mockData();
else await actualData();
let entries=stage();
assert(entries.length>=2,"Two explicitly identified data versions are required");
const [lead, prior] = entries;
const leadId=lead.release_id, priorId=prior.release_id;
const extended = inputs.get(leadId).has(displayName);
if (flags.includes("--stage4")) assert(extended, "The newer candidate must include the exact Stage 4 display artifacts");
const priorHasDisplay = inputs.get(priorId).has(displayName);
if (flags.includes("--stage4")) assert(!priorHasDisplay, "The Stage 3 version must retain its core-only layout");
const pointerKey = "data/preview.json";
const writePointer = (active = lead, history = entries) => served.set(pointerKey, buffer({
  schema_version:"web-release-pointer-v1",...active,previous_release_id:priorId,releases:history,
}));
writePointer();
const art = (id,file) => `data/releases/${id}/${file}`;
const oldCsv = served.get(art(priorId,"census.csv"));
if (flags.includes("--stage5")) {
  assert(extended && priorHasDisplay && process.env.AU_REE_CANDIDATE_RELEASE_ID === leadId);
  assert.equal(digest(served.get(art(leadId,"census.csv"))), digest(oldCsv));
  const [current, previous] = [leadId, priorId].map(id => JSON.parse(served.get(art(id, displayName))));
  const dateColumn = doc => doc.columns.findIndex(col => col.field_id === "resource_estimate_effective_date");
  const weldDate = doc => doc.projects.find(row => row.id === "AU-efff91a06cf344122d88").cells[dateColumn(doc)];
  assert.equal(weldDate(previous).state, "UNKNOWN");
  assert.equal(weldDate(current).value, "2024-06-30");
  const link = current.facts[weldDate(current).fact_ids[0]];
  assert.equal(link.context.effective_date_role, "SAME_EDITION_LINKED_ESTIMATE_DATE");
  assert.match(link.context.date_link_statement_locator, /^PDF page 2/);
}

const newCensus = JSON.parse(served.get(art(leadId,"census.json")));
const currentMap = JSON.parse(served.get(art(leadId,"gis.geojson")));
const currentDecision = JSON.parse(served.get(art(leadId,"mcda.json")));
const previousDecision = JSON.parse(served.get(art(priorId,"mcda.json")));
const nolansId = "AU-1345edd8165c10930e94";
const nolansSource = "5f72a08840640987e8d619c6d55ca047a2fe26c0194ffd1a46521f76eda7b06f";
const nolansInventoryField = "總TREO蘊藏量_kt";
if (flags.includes("--stage6")) {
  assert(extended && priorHasDisplay && process.env.AU_REE_CANDIDATE_RELEASE_ID === leadId);
  const archive = JSON.parse(served.get(art(priorId,"census.json")));
  const current = newCensus.projects.find(project => project.id === nolansId);
  const old = archive.projects.find(project => project.id === nolansId);
  const evidence = JSON.parse(served.get(art(leadId,"census_evidence.json"))).entries;
  for (const [name, value] of [["礦石蘊藏量_Mt",56],["TREO品位_pct",2.6],[nolansInventoryField,1456]]) {
    const i = newCensus.columns.findIndex(column => column.id === name);
    assert.equal(old.cells[i].value, null);
    assert.equal(Number(current.cells[i].value), value);
    const lineage = evidence[current.cells[i].lineage_id];
    assert.equal(lineage.source_sha256, nolansSource);
    if (name === nolansInventoryField) {
      assert.equal(current.cells[i].origin, "FORMAL_DERIVED");
      assert.equal(lineage.input_observation_ids.length, 2);
    }
  }
}
const populated = newCensus.projects.find(p=>p.cells[15].value !== null);
assert(populated);
const observationValue = populated.cells[15].value;
const exactEvidencePath = art(leadId,"census_evidence.json");
const errors = [];
const metrics = {};
const browser = await dependency.chromium.launch({executablePath, headless:true});
let fault = null;

async function instrument(page) {
  page.on("pageerror", e=>errors.push(String(e)));
  await page.route(origin+"/**", async route=>{
    const request = new URL(route.request().url());
    if (!request.pathname.startsWith(root)) return route.fulfill({status:404,body:"missing"});
    const path = request.pathname.slice(root.length) || "archive.html";
    if (fault?.matches(path)) return route.fulfill(fault.response);
    const cached = served.get(path);
    const file = resolve(site,path);
    if (!cached && !(file.startsWith(resolve(site,"assets")+"/") || file===resolve(site,"archive.html"))) {
      return route.fulfill({status:404,body:"missing"});
    }
    try {
      return route.fulfill({body:cached??await readFile(file),contentType:mimetypes[extname(path)]??"text/plain"});
    } catch { return route.fulfill({status:404,body:"missing"}); }
  });
}

const expectText = (page,id,expr)=>page.waitForFunction(([target,re])=>new RegExp(re).test(document.querySelector(target).textContent),[id,expr.source]);
async function version(page,id) {
  await page.selectOption("#version",id);
  await page.waitForFunction(value=>document.querySelector("#footer-release").textContent===value,id);
}

async function checkMap(page, resourceOnly = false) {
  const ore = newCensus.columns.findIndex(column => column.id === "礦石蘊藏量_Mt");
  const resourceProjects = new Set(newCensus.projects.filter(project => project.cells[ore].state === "PRESENT")
    .map(project => project.id));
  const features = currentMap.features.filter(feature => !resourceOnly || resourceProjects.has(feature.properties.project_id));
  const projects = new Set(features.map(feature => feature.properties.project_id)).size;
  const label = projects ? /已驗證座標/ : currentMap.features.length ? /沒有符合篩選的合格位置/ : /無可驗證座標/;
  await expectText(page, "#map-details", label);
  await expectText(page, "#map-details", new RegExp(`\\b${projects} / 93\\b`));
  assert.equal(await page.locator("#map-details button").count(), features.length);
  return projects;
}

async function checkDecisionPanel(page, panel) {
  await page.selectOption("#panel", panel.id);
  await expectText(page, "#panel-detail", new RegExp(`完整樣本 ${panel.eligible_count}\\b`));
  if (panel.status === "PASS") {
    assert((await page.locator("#panel-detail > .table-scroll table").count()) >= 2);
  } else {
    await expectText(page, "#panel-detail", new RegExp(panel.status));
    assert.equal(await page.locator("#panel-detail > .table-scroll table").count(), 0);
  }
}

async function checkR1Policies(page, decision) {
  const comparison = decision.r1_policy_comparison;
  const ids = r1ComparisonKeys(decision.policy_version, decision.r1_comparison_annex);
  assert.equal(Object.keys(comparison).length, ids.length);
  assert(await page.isVisible("#r1-comparison"));
  assert.deepEqual(await page.locator("#r1-policy option").evaluateAll(rows => rows.map(row => row.value)), ids);
  const results = {};
  for (const id of ids) {
    await page.selectOption("#r1-policy", id);
    const {r1_comparable_projects: projects, panels} = comparison[id];
    await expectText(page, "#r1-coverage", new RegExp(`R1 可比較案例 ${projects.length}$`));
    for (const panel of panels) await checkDecisionPanel(page, panel);
    results[id] = {r1_projects:projects.length, panels:panels.length};
  }
  await page.selectOption("#r1-policy", "all_eligible");
  if (decision.r1_comparison_annex) {
    const annex = page.locator("#r1-annex");
    await annex.locator("summary").click();
    assert(await annex.locator("table").isVisible());
    const expected = decision.r1_comparison_annex.rows.find(row => row.metric === "/r1_comparable_count");
    const row = annex.locator("tbody tr").filter({hasText: /^r1_comparable_count/});
    assert.deepEqual(await row.locator("td").allTextContents(), [
      "r1_comparable_count", ...expected.values.map(value => value ?? "—"),
    ]);
    results.annex_numbers = decision.r1_comparison_annex.columns.reduce((sum, column) => sum + column.numbers, 0);
  }
  return results;
}

async function checkDisplay(page) {
  const json = JSON.parse(served.get(art(leadId, displayName)));
  const facts = Object.values(json.facts);
  const fact = facts.find(item => item.data_role === "FORECAST" && item.field_id === "forecast_annual_rate_as_reported") ?? facts[0];
  const index = json.columns.findIndex(column => column.field_id === fact.field_id);
  const definition = json.columns[index];
  const selected = json.projects.find(row => row.id === fact.project_id).cells[index];
  const present = Object.values(json.coverage).reduce((count, value) => count + value.present, 0);
  const toggle = page.locator("#show-display");
  await toggle.waitFor();
  assert.equal(await toggle.isChecked(), false);
  assert(await page.locator("#download-display").isHidden());
  await toggle.check();
  await expectText(page, "#display-coverage", new RegExp(`${present.toLocaleString("en-US")} / ${(93 * json.columns.length).toLocaleString("en-US")}`));
  await expectText(page, "#table-count", new RegExp(`延伸欄 ${json.columns.length} / ${json.columns.length}`));
  await page.click("#columns summary");
  const group = page.locator("#column-options details").filter({has:page.getByText(definition.label_zh, {exact:true})});
  const groupLabels = { resource:"資源估算", study:"開發研究", forecast:"產量預測", geology:"礦床類型", location:"位置" };
  assert.equal(await group.locator("summary").textContent(), groupLabels[definition.group]);
  await page.click("#columns summary");
  const field = page.locator("#census-table th").filter({hasText:definition.label_zh});
  await field.getByRole("button").click();
  assert.equal(await field.getAttribute("aria-sort"), "ascending");
  if (synthetic) {
    const first = page.locator("#census-table tbody tr").first();
    assert(await first.getByRole("button", {name:/8,300/}).isVisible());
    await field.getByRole("button").click();
    assert.equal(await field.getAttribute("aria-sort"), "descending");
    assert(await first.getByRole("button", {name:/29,000/}).isVisible());
  }
  await page.selectOption("#display-field", `display:${definition.field_id}`);
  await page.selectOption("#display-state", "PRESENT");
  await page.fill("#display-query", "no exact source value");
  await expectText(page, "#table-count", /^0 \/ 93/);
  await page.fill("#display-query", fact.value);
  await page.fill("#search", fact.project_id);
  await expectText(page, "#table-count", /^1 \/ 93/);
  await page.locator("#census-table tbody button").filter({hasText:selected.value}).and(
    page.getByRole("button", {name: `${definition.label_zh} · ${selected.value} · 已核對原件展示`}),
  ).click();
  await page.locator("dialog[open]").waitFor();
  const details = page.locator("#evidence-detail");
  const text = await details.textContent();
  assert([fact.quote, fact.raw_token, fact.scope, fact.source_sha256, fact.source_capture_sha256, fact.locator]
    .every(value => text.includes(value)));
  const source = details.locator("dl").filter({hasText:fact.source_sha256}).filter({hasText:fact.locator}).locator("a").first();
  const link = new URL(await source.getAttribute("href"));
  const physical = fact.locator.match(/\bPDF page (\d+)\b/i);
  if (physical) assert.equal(link.hash, `#page=${physical[1]}`);
  if (process.env.AU_REE_STAGE4_CAS) {
    link.hash = "";
    const bytes = await readFile(resolve(process.env.AU_REE_STAGE4_CAS, "objects", fact.source_sha256));
    assert.equal(digest(bytes), fact.source_sha256);
    const receipts = process.env.AU_REE_STAGE4_CAPTURES ?? resolve(process.env.AU_REE_STAGE4_CAS, "captures");
    const receipt = await readFile(resolve(receipts, `${fact.source_capture_sha256}.json`));
    assert.equal(digest(receipt), fact.source_capture_sha256);
    const context = page.context();
    await context.route(url => url.toString() === link.href, route => route.fulfill({
      body:bytes, contentType:"application/pdf", status:200,
    }));
    const requested = context.waitForEvent("request", request => request.url() === link.href);
    await source.click();
    assert.equal((await requested).url(), link.href);
    metrics.extended_original_source_readback = "PASS";
  }
  await page.keyboard.press("Escape");
  await page.fill("#search", "");
  await page.fill("#display-query", "");
  await page.selectOption("#display-state", "");
  if (json.review_only.length) {
    const [review] = json.review_only;
    const localizedReason = reasonLabel(review.reason, await page.locator("html").getAttribute("lang"));
    await page.fill("#search", review.project_id);
    await page.click("#display-review summary");
    const table = await page.locator("#census-table tbody").textContent();
    assert(!table.includes(review.reason) && !table.includes(localizedReason));
    const grid = json.projects.find(row => row.id === review.project_id);
    const accepted = grid.cells.filter(cell => cell.state === "PRESENT").length;
    assert.equal(await page.locator('#census-table tbody button[title="已核對原件展示"]').count(), accepted);
    await page.locator("#display-review button").filter({hasText:review.label}).first().click();
    const text = await details.textContent();
    assert(text.includes(review.quote) && text.includes(localizedReason) && text.includes(review.source_capture_sha256));
    if (!review.publication_date) {
      const date = review.context.capture_date ?? review.context.first_proven_public_date;
      assert(date && text.includes(date));
    }
    await page.keyboard.press("Escape");
    await page.fill("#search", "");
  }
  const downloading = page.waitForEvent("download");
  await page.click("#download-display");
  const download = await downloading;
  assert.equal(download.suggestedFilename(), `census-display-extended-${leadId}.csv`);
  assert.equal(digest(await readFile(await download.path())), digest(served.get(art(leadId, displayCsvName))));
  await toggle.uncheck();
  assert(await page.locator("#download-display").isHidden());
  metrics.extended_fields_filters_sort_csv_evidence = "PASS";
  metrics.extended_fields = json.columns.length;
  metrics.extended_present_cells = present;
  metrics.extended_review_only_records = json.review_only.length;
}

async function checkPromotedResource(page, find, original, project, contained) {
  const source = "259ebe012c6b6e2048ca2f50f5b47e4c91d9a56e520c97f6deee554d069a54ad";
  const evidence = JSON.parse(served.get(art(leadId, "census_evidence.json"))).entries;
  const result = original(project, contained);
  const derived = evidence[result.lineage_id];
  assert.equal(result.state, "PRESENT");
  assert.equal(result.origin, "FORMAL_DERIVED");
  assert.equal(Number(result.value), 87.22);
  assert.equal(derived.source_sha256, source);
  const estimate = derived.metadata.estimate_date_evidence;
  assert.equal(derived.effective_date, undefined);
  assert.equal(estimate.date, "2023-06-14");
  assert.equal(estimate.source_sha256, source);
  const inputs = ["礦石蘊藏量_Mt", "TREO品位_pct"].map(heading => evidence[original(project, heading).lineage_id]);
  assert.deepEqual(inputs.map(item => [item.raw_value, item.raw_unit]), [["98", "Mt"], ["890", "ppm"]]);
  assert.deepEqual(derived.input_observation_ids, inputs.map(item => item.observation_id));
  assert(inputs.every(item => item.source_sha256 === source && item.scope_id === derived.scope_id && item.locator));
  await page.fill("#search", project);
  await expectText(page, "#table-count", /^1 \/ 93/);
  const cell = find(contained);
  assert.match(await cell.textContent(), /87\.22/);
  assert.equal(await cell.locator(".reported-census-badge").count(), 0);
  await cell.click();
  const details = await page.locator("#evidence-detail").textContent();
  for (const value of [source, derived.formula, derived.locator, estimate.date, estimate.locator, ...derived.input_observation_ids]) {
    assert(value && details.includes(value));
  }
  await page.keyboard.press("Escape");
}

async function checkSourceAttribution(page) {
  const entries = JSON.parse(served.get(art(leadId, "census_evidence.json"))).entries;
  const priorEntries = JSON.parse(served.get(art(priorId, "census_evidence.json"))).entries;
  const rows = Object.values(entries).filter(entry => entry.metadata?.source_attribution_quote);
  assert(rows.length > 0, "Expected original publisher quotations in the candidate");
  assert(!Object.values(priorEntries).some(entry => entry.metadata?.source_attribution_quote));
  const anchor = rows[0];
  const project = newCensus.projects.find(row => row.cells.some(cell => entries[cell.lineage_id] === anchor));
  const index = project.cells.findIndex(cell => entries[cell.lineage_id] === anchor);
  const heading = newCensus.columns[index].id;
  await page.click("#columns summary");
  await page.getByRole("button", {name: "顯示全部 51 欄"}).click();
  await page.click("#columns summary");
  await page.fill("#search", project.id);
  await expectText(page, "#table-count", /^1 \/ 93/);
  await page.locator("#census-table tbody").getByRole("button", {name: new RegExp(`^${heading} ·`)}).click();
  const details = await page.locator("#evidence-detail").textContent();
  assert(details.includes(anchor.metadata.source_attribution_quote));
  assert(details.includes(anchor.source_sha256));
  assert.match(new URL(await page.locator("#evidence-detail a").getAttribute("href")).hash, /^#page=\d+$/);
  await page.keyboard.press("Escape");
  await page.fill("#search", "");
  await page.click("#columns summary");
  await page.getByRole("button", {name: "恢復預設欄位"}).click();
  await page.click("#columns summary");
  metrics.publisher_attribution_rows = rows.length;
  metrics.publisher_attribution_evidence = "PASS";
}

async function checkHistoricalRecoveryEvidence(page) {
  const entries = JSON.parse(served.get(art(leadId, "census_evidence.json"))).entries;
  const priorEntries = JSON.parse(served.get(art(priorId, "census_evidence.json"))).entries;
  const cells = newCensus.projects.flatMap(project => project.cells.flatMap((cell, index) => {
    const entry = entries[cell.lineage_id];
    return entry ? [{project: project.id, heading: newCensus.columns[index].id, entry}] : [];
  }));
  const precision = cells.find(({entry}) => entry.metadata?.printed_precision_reconciliation?.flag);
  assert(precision, "Expected a printed-precision decision backed by original witnesses");
  const previousGrid = JSON.parse(served.get(art(priorId, "census.json")));
  const priorEvidence = ({project, heading}) => {
    const row = previousGrid.projects.find(item => item.id === project);
    return priorEntries[row.cells[previousGrid.columns.findIndex(column => column.id === heading)].lineage_id];
  };
  assert(!priorEvidence(precision)?.metadata?.printed_precision_reconciliation);

  const inspect = async ({project, heading}, tokens) => {
    await page.fill("#search", project);
    await expectText(page, "#table-count", /^1 \/ 93/);
    const button = page.locator("#census-table tbody").getByRole("button", {name: new RegExp(`^${heading} ·`)});
    await button.click();
    const details = await page.locator("#evidence-detail").textContent();
    assert(tokens.every(token => token && details.includes(token)));
    await page.keyboard.press("Escape");
  };
  await page.click("#columns summary");
  await page.getByRole("button", {name: "顯示全部 51 欄"}).click();
  await page.click("#columns summary");
  const proof = precision.entry.metadata.printed_precision_reconciliation;
  assert(proof.positions.length >= 2);
  const labels = {
    PRINTED_PRECISION_RECONCILED: "原報精度區間相容，採最精確數值",
    TABLE_PRECEDENCE: "原報精度區間衝突，依原始表格選值",
  };
  await inspect(precision, [labels[proof.flag], precision.entry.source_sha256, ...proof.positions.map(row => row.locator)]);
  const representative = cells.filter(({entry}) => entry.metadata?.evidence_type === "REPRESENTATIVE_POINT_TENEMENT");
  for (const cell of representative) {
    assert.notEqual(priorEvidence(cell)?.metadata?.evidence_type, "REPRESENTATIVE_POINT_TENEMENT");
    const details = cell.entry.metadata;
    await inspect(cell, [details.dataset_version_date, details.native_id, details.calculation_crs]);
  }
  if (flags.includes("--representative-tenements")) assert(representative.length >= 2);

  const operator = cells.find(({entry}) => entry.metadata?.attribute_role === "ISSUER_SELF_DESCRIBED_OPERATOR");
  if (flags.includes("--issuer-operator-evidence")) assert(operator, "Expected a verified issuer operator");
  if (operator) {
    assert.notEqual(priorEvidence(operator)?.metadata?.attribute_role, "ISSUER_SELF_DESCRIBED_OPERATOR");
    await inspect(operator, [operator.entry.source_sha256, operator.entry.locator, operator.entry.metadata.publication_date]);
    metrics.issuer_operator_evidence_isolation = "PASS";
  }

  const reviews = JSON.parse(served.get(art(leadId, displayName))).review_only;
  const previousReviews = JSON.parse(served.get(art(priorId, displayName))).review_only;
  const tableReview = reviews.find(row => row.context.printed_precision_flag === "TABLE_PRECEDENCE");
  assert(tableReview, "Expected the original table precedence review");
  assert(!previousReviews.some(row => row.context.printed_precision_flag === "TABLE_PRECEDENCE"));
  await page.fill("#search", tableReview.project_id);
  await page.locator("#show-display").check();
  if (await page.locator("#display-review").getAttribute("open") === null) await page.click("#display-review summary");
  await page.locator("#display-review button").filter({hasText: tableReview.label}).first().click();
  const detail = await page.locator("#evidence-detail").textContent();
  assert([tableReview.source_sha256, tableReview.context.printed_precision_readings,
    labels.TABLE_PRECEDENCE].every(token => token && detail.includes(token)));
  await page.keyboard.press("Escape");
  await page.locator("#show-display").uncheck();
  await page.fill("#search", "");
  await page.click("#columns summary");
  await page.getByRole("button", {name: "恢復預設欄位"}).click();
  await page.click("#columns summary");
  metrics.printed_precision_evidence_isolation = "PASS";
  metrics.table_precedence_preview_evidence = "PASS";
  metrics.representative_tenement_browser_cells = representative.length;
}

async function checkReportedCensus(page) {
  assert(!synthetic && extended, "Reported Census regressions require an exact display candidate");
  const doc = JSON.parse(served.get(art(leadId, displayName)));
  const priorDisplay = served.get(art(priorId, displayName));
  const prior = priorDisplay ? JSON.parse(priorDisplay) : null;
  const leadFacts = Object.values(doc.facts), priorFacts = Object.values(prior?.facts ?? {});
  const jupiter = "AU-dac3c8e40326b8244cdb", dubbo = "AU-2cfeb25aefee0c4f95fb";
  const north = "AU-216d0983f6892f9b58f9", treo = "預估年產TREO_t_per_year", ndpr = "預估年產NdPr_t_per_year";
  const product = "產品/產出";
  const body = page.locator("#census-table tbody");
  const find = heading => body.getByRole("button", {name: new RegExp(`^${heading} ·`)});
  const original = (project, heading) => newCensus.projects.find(row => row.id === project)
    .cells[newCensus.columns.findIndex(column => column.id === heading)];
  const verify = async (project, heading, value, badge = "原報值 · 未納入研究") => {
    assert.equal(original(project, heading).state, "UNKNOWN");
    await page.fill("#search", project);
    await expectText(page, "#table-count", /^1 \/ 93/);
    const cell = find(heading);
    assert.match(await cell.textContent(), value);
    assert.equal(await cell.locator(".reported-census-badge").textContent(), badge);
    return cell;
  };
  await page.click("#columns summary");
  await page.getByRole("button", {name: "顯示全部 51 欄"}).click();
  await page.click("#columns summary");
  assert.equal(await page.locator("#census-table th").count(), 51);
  assert.equal(await page.locator("#show-display").isChecked(), false);

  const jupiterCell = await verify(jupiter, treo, /8,300/);
  assert.doesNotMatch(await jupiterCell.textContent(), /9,300/);
  await verify(north, product, /flotation concentrate \(wet\)/);
  assert.equal((await find(treo).textContent()).trim(), "未知");
  await verify(jupiter, product, /Contained TREO in MREC/);
  await verify(nolansId, product, /NdPr oxide/);
  await verify(dubbo, product, /NdPr oxide/);
  const nolans = await verify(nolansId, ndpr, /4,357/);
  await nolans.click();
  const facts = leadFacts.filter(fact => fact.field_id === "forecast_annual_rate_as_reported");
  const witness = facts.find(fact => fact.project_id === nolansId && fact.raw_token === "4,357");
  const annualClarification = facts.find(fact => fact.project_id === nolansId && fact.raw_token === "4,440");
  const dialog = page.locator("#evidence-detail");
  for (const value of [witness.quote, witness.source_sha256, witness.source_capture_sha256, "封存 Census 格"]) {
    assert((await dialog.textContent()).includes(value));
  }
  await page.keyboard.press("Escape");
  if (annualClarification) {
    const aggregate = facts.find(fact => fact.project_id === nolansId && fact.raw_token === "5,013");
    assert(aggregate && aggregate.source_sha256 === annualClarification.source_sha256);
    assert.equal(annualClarification.context.chemical_basis, "NDPR_OXIDE");
    assert.equal(original(nolansId, treo).state, "UNKNOWN");
    assert.doesNotMatch(await find(treo).textContent(), /5,013/);
    await (await verify(nolansId, ndpr, /4,440.*4,357|4,357.*4,440/)).click();
    const detail = await dialog.textContent();
    for (const token of [annualClarification.source_sha256, annualClarification.locator, annualClarification.quote]) {
      assert(token && detail.includes(token));
    }
    await page.keyboard.press("Escape");
    metrics.nolans_forecast_scenarios_and_chemistry = "PASS";
  }
  const dubboCell = await verify(dubbo, ndpr, /1,157.*1,037|1,037.*1,157/);
  assert.match(await dubboCell.textContent(), /years 3–15/);
  assert.match(await dubboCell.textContent(), /Life-of-mine/);
  await dubboCell.click();
  const text = await dialog.textContent();
  assert.match(text, /ANNUAL_TARGET_YEARS_3_15/);
  assert.match(text, /LIFE_OF_MINE_ANNUAL_TARGET/);
  await page.keyboard.press("Escape");

  const resources = doc.review_only.filter(row => row.data_role === "REPORTED_RESOURCE"
    && row.context.display_rule === "as-reported-resource-review-v1" && row.context.display_value
    && row.context.raw_unit && row.context.census_column_id);
  const resourceCells = new Set(), historicalCells = new Set();
  for (const report of resources) {
    const col = newCensus.columns.find(column => column.column_id === report.context.census_column_id);
    assert(col);
    const archived = original(report.project_id, col.id);
    if (archived.state !== "UNKNOWN") {
      await page.fill("#search", report.project_id);
      assert.equal(await find(col.id).locator(".reported-census-badge").count(), 0);
      continue;
    }
    resourceCells.add(`${report.project_id}:${col.id}`);
    if (report.context.recovery_rule) historicalCells.add(`${report.project_id}:${col.id}`);
    const cell = await verify(report.project_id, col.id, /\d/);
    assert((await cell.textContent()).includes(report.context.display_value));
    await cell.click();
    assert((await dialog.textContent()).includes(report.source_capture_sha256));
    assert((await dialog.textContent()).includes(report.context.raw_unit));
    await page.keyboard.press("Escape");
  }

  const alternateEditions = doc.review_only.filter(row => row.context.alternate_edition_review === "YES");
  if (alternateEditions.length) {
    const toggle = page.locator("#show-display");
    const list = page.locator("#display-review");
    await toggle.check();
    for (const alternate of alternateEditions) {
      const context = alternate.context;
      assert.equal(alternate.state, "CANDIDATE");
      assert(!context.census_column_id && newCensus.columns.some(col => col.column_id === context.reviewed_census_column_id));
      await page.fill("#search", alternate.project_id);
      await expectText(page, "#table-count", /^1 \/ 93/);
      if (!(await list.evaluate(element => element.open))) await list.locator("summary").click();
      const projectRows = doc.review_only.filter(row => row.project_id === alternate.project_id);
      const buttons = list.locator("li button");
      assert.equal(await buttons.count(), projectRows.length);
      const button = buttons.nth(projectRows.indexOf(alternate));
      assert((await button.textContent()).includes(alternate.label));
      await button.click();
      const evidence = await dialog.textContent();
      for (const witness of [alternate.locator, alternate.scope, alternate.source_sha256, alternate.source_capture_sha256,
        context.reported_cutoff, context.reported_cutoff_locator]) {
        assert(witness && evidence.includes(witness), `${alternate.label}: missing edition witness ${witness}`);
      }
      await page.keyboard.press("Escape");
    }
    await toggle.uncheck();
    metrics.alternate_reported_resource_editions = alternateEditions.length;
  }

  if (flags.includes("--reported-resources")) assert(resourceCells.size > 0, "Expected original resource cells in the candidate");
  if (flags.includes("--historical-tables")) {
    const review = doc.review_only.filter(row => row.context.recovery_rule === "legacy-resource-source-lane-replay-v1");
    assert(review.length > 0 && historicalCells.size > 0);
    assert(review.every(row => row.state === "CANDIDATE" && row.context.scope_status === "UNBOUND"));
    const oxide = review.find(row => row.context.quantity_role.endsWith("_ppm") && !row.context.census_column_id);
    assert(oxide, "Expected review evidence for concentration in its reported unit");
    await page.fill("#search", oxide.project_id);
    await page.locator("#show-display").check();
    const list = page.locator("#display-review");
    if (!(await list.evaluate(element => element.open))) await list.locator("summary").click();
    await list.getByRole("button").filter({hasText: oxide.label}).first().click();
    assert((await dialog.textContent()).includes(oxide.source_capture_sha256));
    assert((await dialog.textContent()).includes(oxide.context.raw_unit));
    await page.keyboard.press("Escape");
    await page.locator("#show-display").uncheck();
    metrics.historical_table_candidates = review.length;
    metrics.historical_table_overlay_cells = historicalCells.size;
  }
  if (flags.includes("--historical-cohort")) {
    const rule = "historical-resource-cohort-recovery-v1";
    const recovered = resources.filter(report => report.context.recovery_rule === rule);
    assert(recovered.length > 0 && recovered.every(report => report.state === "CANDIDATE"));
    assert(!prior.review_only.some(report => report.context.recovery_rule === rule));
    const named = recovered.filter(report => report.context.scope_status === "NAMED_REPORTED_TABLE");
    const barkly = named.find(report => report.project_id === "AU-ad64122c217f0dbfabc8"
      && report.context.quantity_role === "ore_mt" && report.context.display_value === "40 Mt");
    assert(barkly && /^[a-f0-9]{64}$/.test(barkly.context.candidate_id));
    const column = newCensus.columns.find(column => column.column_id === barkly.context.census_column_id);
    await (await verify(barkly.project_id, column.id, /40 Mt/)).click();
    for (const value of [barkly.locator, barkly.scope, barkly.source_sha256, barkly.context.temporal_decision_id]) {
      assert((await dialog.textContent()).includes(value));
    }
    await page.keyboard.press("Escape");
    metrics.historical_cohort_candidates = recovered.length;
    metrics.historical_cohort_named_table_scope = named.length;
    metrics.historical_cohort_origins = "PASS";
  }
  const derive = flags.includes("--derived-resources");
  const promoted = flags.includes("--formal-resource-promotion");
  const contained = "總TREO蘊藏量_kt", circleValley = "AU-785536db5ff12c25350d";
  if (promoted) {
    assert(!doc.review_only.some(row => row.project_id === circleValley && row.data_role === "DERIVED_RESOURCE"));
    await checkPromotedResource(page, find, original, circleValley, contained);
    metrics.derived_resource_formal_promotion = "PASS";
  } else if (derive) {
    const [entry, ...extra] = doc.review_only.filter(row => row.data_role === "DERIVED_RESOURCE");
    assert.equal(extra.length, 0);
    assert.equal(entry.project_id, circleValley);
    await (await verify(circleValley, contained, /≈87 kt TREO/, "近似衍生值 · 未納入研究")).click();
    const evidence = await dialog.textContent();
    for (const value of ["87.220", "430 ppm TREO-CeO2", entry.context.ore_input_locator,
      entry.context.grade_input_locator, entry.context.tonnage_basis_quote, entry.source_sha256, "封存 Census 格"]) {
      assert(evidence.includes(value));
    }
    await page.keyboard.press("Escape");
    metrics.derived_resource_preview_evidence = "PASS";
  }
  await page.selectOption("#data-filter", "REPORTED_PREVIEW");
  await page.fill("#search", nolansId);
  await expectText(page, "#table-count", /^1 \/ 93/);
  await page.fill("#search", "");
  const heading = page.locator("#census-table th").filter({hasText: ndpr});
  await heading.getByRole("button").click();
  assert.equal(await heading.getAttribute("aria-sort"), "ascending");
  // Multi-scenario cells use the Project ID tie-breaker, even when another
  // newly recovered project sorts above both of these fixed cases.
  const sortedRows = await body.locator("tr").allTextContents();
  const nolansPosition = sortedRows.findIndex(row => row.includes(nolansId));
  const dubboPosition = sortedRows.findIndex(row => row.includes(dubbo));
  assert(nolansPosition >= 0 && dubboPosition >= 0);
  assert(annualClarification ? dubboPosition < nolansPosition : nolansPosition < dubboPosition);
  await page.selectOption("#data-filter", "");

  const downloadEvent = page.waitForEvent("download");
  await page.click("#download");
  const download = await downloadEvent;
  assert.equal(digest(await readFile(await download.path())), digest(served.get(art(leadId, "census.csv"))));

  await page.fill("#search", nolansId);
  await version(page, priorId);
  const priorNolans = priorFacts.find(fact => fact.project_id === nolansId
    && fact.field_id === "forecast_annual_rate_as_reported" && fact.raw_token === "4,357");
  const priorClarification = priorFacts.some(fact => fact.project_id === nolansId
    && fact.field_id === "forecast_annual_rate_as_reported" && fact.raw_token === "4,440");
  const priorForecasts = await find(ndpr).textContent();
  assert.equal(priorForecasts.includes("4,357"), Boolean(priorNolans));
  assert.equal(priorForecasts.includes("4,440"), priorClarification);
  if (derive || promoted) {
    await page.fill("#search", circleValley);
    const earlier = prior?.review_only.find(row => row.project_id === circleValley
      && row.data_role === "DERIVED_RESOURCE" && row.context.census_column_id === "contained_treo_kt");
    if (promoted) assert.equal(earlier?.context.display_value, "≈87 kt TREO");
    const earlierCell = find(contained);
    if (earlier) {
      assert((await earlierCell.textContent()).includes(earlier.context.display_value));
      await earlierCell.click();
      const evidence = await dialog.textContent();
      for (const value of [earlier.source_sha256, earlier.context.ore_input_locator, earlier.context.grade_input_locator]) {
        assert(evidence.includes(value));
      }
      await page.keyboard.press("Escape");
    } else {
      assert.equal((await earlierCell.textContent()).trim(), "未知");
    }
    metrics.derived_resource_preview_version_isolation = "PASS";
  }
  await version(page, leadId);
  await verify(nolansId, ndpr, /4,357/);
  await page.fill("#search", "");
  await page.click("#columns summary");
  await page.getByRole("button", {name: "恢復預設欄位"}).click();
  await page.click("#columns summary");
  metrics.reported_core_census_forecasts_products = "PASS";
  metrics.reported_core_census_canonical_csv = "PASS";
  metrics.reported_core_census_version_isolation = "PASS";
  metrics.reported_core_census_resource_records = resources.length;
  metrics.reported_core_census_resource_cells = resourceCells.size;
}

try {
  const page = await browser.newPage({acceptDownloads:true,viewport:{width:1440,height:985}});
  await instrument(page);
  await page.goto(url);
  await expectText(page,"#status",/尚未正式發布/);
  assert(await page.locator("#workbench").isHidden());
  metrics.no_formal_pointer="PASS";
  served.set("data/latest.json",served.get(pointerKey));
  await page.reload();
  await expectText(page,"#status",/版次內容有誤/);
  assert(await page.locator("#workbench").isHidden());
  served.delete("data/latest.json");
  metrics.formal_pointer_rejects_candidate="PASS";


  const start=performance.now();
  await page.goto(url+"?preview=1");
  await page.locator("#census-table tbody tr").first().waitFor();
  metrics.browser_load_census_wall_ms=Math.round(performance.now()-start);
  const session = await page.context().newCDPSession(page);
  await session.send("Performance.enable");
  const browserMetrics = await session.send("Performance.getMetrics");
  const heap = browserMetrics.metrics.find(item => item.name === "JSHeapUsedSize")?.value;
  if (Number.isFinite(heap)) metrics.browser_js_heap_used_bytes=heap;
  await session.detach();
  assert.equal(await page.locator("#footer-release").textContent(),leadId);
  await expectText(page,"#metrics",new RegExp(coverageExpected.get(leadId).toLocaleString("en-US")));
  await page.click("#columns summary");
  await page.getByRole("button",{name:"顯示全部 51 欄"}).click();
  assert.equal(await page.locator("#census-table th").count(),51);
  await page.getByRole("button",{name:"恢復預設欄位"}).click();
  await page.click("#columns summary");
  await page.click("#next");
  await expectText(page,"#page-info",/13–24/);
  await page.locator("#census-table th").filter({hasText:"礦石蘊藏量_Mt"}).getByRole("button").click();
  await page.waitForSelector('th[aria-sort="ascending"]');
  await page.fill("#search",populated.id);
  await expectText(page,"#table-count",/^1 \/ 93/);
  const numericRow=page.locator("#census-table tbody tr").first();
  await numericRow.getByRole("button",{name:new RegExp(`礦石蘊藏量_Mt.*${observationValue}`)}).click();
  await page.locator("dialog[open]").waitFor();
  await expectText(page,"#evidence-detail",/SHA-256/);
  assert.match(await page.locator("#evidence-detail a").getAttribute("href"),/^https:\/\//);
  await page.keyboard.press("Escape");
  if (synthetic) {
    await page.fill("#search","AU-TEST-1");
    await page.locator("#census-table tbody").getByRole("button",{name:/礦石蘊藏量_Mt.*不適用/}).click();
    await page.locator("dialog[open]").waitFor();
    await expectText(page,"#evidence-detail",/Test project 1 has no Mineral Resource estimate\./);
    await expectText(page,"#evidence-detail",/2026-05-20/);
    assert.equal(new URL(await page.locator("#evidence-detail a").getAttribute("href")).hash, "#page=2");
    await page.keyboard.press("Escape");
    metrics.affirmative_resource_applicability_evidence="PASS";
  }
  await page.fill("#search","");
  const states=await page.locator("#state-filter option").count();
  if (states>2) {
    await page.locator("#state-filter").selectOption({index:2});
    assert.doesNotMatch(await page.locator("#table-count").textContent(),/^93 \/ 93/);
    await page.selectOption("#state-filter","");
  }
  metrics.search_filter_sort_columns_evidence="PASS";
  if (extended) await checkDisplay(page);
  if (flags.includes("--reported-census")) await checkReportedCensus(page);
  if (flags.includes("--publisher-attribution")) await checkSourceAttribution(page);
  if (flags.includes("--historical-recovery-evidence")) await checkHistoricalRecoveryEvidence(page);
  if (flags.includes("--census-fill")) {
    assert(!synthetic, "Census Fill regressions require the exact original candidate and baseline");
    const project = "AU-9bd8e5ed8408cd84d876", heading = "四項磁性元素皆公布";
    const column = newCensus.columns.findIndex(entry => entry.id === heading);
    const current = newCensus.projects.find(entry => entry.id === project).cells[column];
    const oldCensus = JSON.parse(served.get(art(priorId, "census.json")));
    assert.equal(oldCensus.projects.find(entry => entry.id === project).cells[column].state, "UNKNOWN");
    assert.equal(current.value, "是");
    assert.equal(current.origin, "EVIDENCE_REFERENCE");
    const entries = JSON.parse(served.get(exactEvidencePath)).entries;
    const evidence = entries[current.lineage_id];
    assert.equal(evidence.evidence_state, "DESCRIPTIVE_ONLY");
    assert.equal(evidence.input_observation_ids.length, 4);
    assert.deepEqual(evidence.input_observation_ids.map(id => entries[`observation:${id}`].source_column).sort(),
      ["Dy2O3", "Nd2O3", "Pr6O11", "Tb4O7"]);
    await page.click("#columns summary");
    await page.getByRole("button", {name: "顯示全部 51 欄"}).click();
    await page.fill("#search", project);
    await page.locator("#census-table tbody").getByRole("button", {name: new RegExp(`^${heading}.*是`)}).click();
    const dialog = page.locator("#evidence-detail");
    assert.match(await dialog.textContent(), /840 ppm.*p\. 6.*0\.85 kg\/t.*p\. 5/);
    assert.match(await dialog.locator("a").getAttribute("href"), /#page=6$/);
    await page.keyboard.press("Escape");
    await page.fill("#search", "");
    await page.getByRole("button", {name: "恢復預設欄位"}).click();
    await page.click("#columns summary");
    metrics.scoped_magnet_oxide_disclosure = "PASS";
  }
  if (flags.includes("--dated-study-coverage")) {
    assert(!synthetic, "Dated study regression requires the exact research candidate");
    const cases = [
      ["AU-216d0983f6892f9b58f9", "已公布預可行性研究結果", "STUDY_RESULTS_RELEASED", "August 2026", 8],
      ["AU-1345edd8165c10930e94", "已公布最終可行性研究結果", "STUDY_RESULTS_RELEASED", "7 February 2019", 1],
      ["AU-9b667066e6eb66753005", "已完成範疇研究", "COMPLETED", "August 2023", 12],
    ];
    const column = newCensus.columns.findIndex(entry => entry.id === "開發階段");
    const evidence = JSON.parse(served.get(exactEvidencePath)).entries;
    await page.click("#columns summary");
    await page.getByRole("button", {name: "顯示全部 51 欄"}).click();
    for (const [id, label, role, date, physicalPage] of cases) {
      const cell = newCensus.projects.find(entry => entry.id === id).cells[column];
      const proof = evidence[cell.lineage_id];
      assert.equal(cell.origin, "SOURCE_EVIDENCE");
      assert.equal(proof.metadata.attribute_role, role);
      assert.equal(proof.metadata.event_date_token, date);
      assert.equal(proof.physical_page, physicalPage);
      await page.fill("#search", id);
      await page.locator("#census-table tbody").getByRole("button", {name: new RegExp(`^開發階段 · ${label}`)}).click();
      const dialog = page.locator("#evidence-detail");
      assert((await dialog.textContent()).includes(proof.source_sha256));
      assert((await dialog.textContent()).includes(role));
      assert.match(await dialog.locator("a").getAttribute("href"), new RegExp(`#page=${physicalPage}$`));
      await page.keyboard.press("Escape");
    }
    await page.fill("#search", "");
    await page.getByRole("button", {name: "恢復預設欄位"}).click();
    await page.click("#columns summary");
    metrics.dated_study_evidence = "PASS";
  }
  if (flags.includes("--stage3")) {
    assert(!synthetic, "Stage 3 regressions require exact archived candidate data");
    const expectedProducts = [
      ["AU-dac3c8e40326b8244cdb", "2890", 4, "總TREO蘊藏量_kt", 2],
      ["AU-216d0983f6892f9b58f9", "134.560032", 97, "總TREO蘊藏量_kt", 2],
    ];
    expectedProducts.push(["AU-0098e17a63e7c05c213f", "16.8", 3, "磁鐵稀土氧化物蘊藏量_kt", 3]);
    const newEvidence = JSON.parse(served.get(exactEvidencePath)).entries;
    const oldGrid = JSON.parse(served.get(art(priorId,"census.json")));
    await page.click("#columns summary");
    await page.getByRole("button",{name:"顯示全部 51 欄"}).click();
    for (const [id, value, physicalPage, field, inputCount] of expectedProducts) {
      const row = newCensus.projects.find(project => project.id === id);
      const column = newCensus.columns.findIndex(item => item.id === field);
      const current = row.cells[column];
      assert.equal(Number(current.value), Number(value));
      assert.equal(current.origin, "FORMAL_DERIVED");
      const evidence = newEvidence[current.lineage_id];
      assert.equal(evidence.physical_page, physicalPage);
      assert.equal(evidence.input_observation_ids.length, inputCount);
      if (inputCount === 3) {
        assert.equal(evidence.chemical_basis, "PrNdDyTb_REO");
        assert.deepEqual(current.precision.rounding_interval.map(Number), [16.66925, 16.93125]);
      }
      assert(evidence.formula.includes("0.001"));
      const historical = oldGrid.projects.find(project => project.id === id).cells[column].value;
      assert.equal(historical, inputCount === 2 ? current.value : null);
      await page.fill("#search", id);
      await expectText(page,"#table-count",/^1 \/ 93/);
      await page.locator("#census-table tbody").getByRole("button",{name:new RegExp(`^${field}`)}).click();
      const dialog = page.locator("#evidence-detail");
      await page.locator("dialog[open]").waitFor();
      const detail = await dialog.textContent();
      assert(detail.includes(evidence.formula));
      assert(detail.includes(evidence.source_sha256));
      assert(evidence.input_observation_ids.every(id => detail.includes(id)));
      await page.keyboard.press("Escape");
    }

    if (process.env.AU_REE_STAGE3_CAS) {
      const [id, , , field] = expectedProducts.at(-1);
      const project = newCensus.projects.find(row => row.id === id);
      const column = newCensus.columns.findIndex(item => item.id === field);
      const evidence = newEvidence[project.cells[column].lineage_id];
      const bytes = await readFile(resolve(process.env.AU_REE_STAGE3_CAS, "objects", evidence.source_sha256));
      assert.equal(digest(bytes), evidence.source_sha256);
      await page.fill("#search", id);
      await expectText(page, "#table-count", /^1 \/ 93/);
      await page.locator("#census-table tbody").getByRole("button", {name:new RegExp(`^${field}`)}).click();
      const context = page.context();
      const source = evidence.source_url;
      await context.route(url => url.toString() === source, route => route.fulfill({
        body:bytes, contentType:"application/pdf", status:200,
      }));
      const requested = context.waitForEvent("request", request => request.url() === source);
      await page.locator("#evidence-detail a").click();
      assert.equal((await requested).url(), source);
      await page.keyboard.press("Escape");
      metrics.original_source_link_readback = "PASS";
    }
    metrics.exact_derived_evidence_dialogs = expectedProducts.length;
    {
      let checked = 0, preserved = 0;
      const oldEvidence = JSON.parse(served.get(art(priorId,"census_evidence.json"))).entries;
      for (const project of newCensus.projects) {
        for (const [index, cell] of project.cells.entries()) {
          const evidence = newEvidence[cell.lineage_id];
          if (evidence.evidence_state !== "VALIDATED_DESCRIPTIVE") continue;
          const priorCell = oldGrid.projects.find(row => row.id === project.id).cells[index];
          if (priorCell.value !== null) {
            assert.equal(priorCell.value, cell.value);
            assert.equal(oldEvidence[priorCell.lineage_id].source_sha256, evidence.source_sha256);
            preserved++;
          }
          await page.fill("#search", project.id);
          await expectText(page,"#table-count",/^1 \/ 93/);
          const heading = newCensus.columns[index].id;
          await page.locator("#census-table tbody").getByRole("button",{name:new RegExp(`^${heading} · `)}).click();
          await page.locator("dialog[open]").waitFor();
          const detail = await page.locator("#evidence-detail").textContent();
          assert(detail.includes(evidence.source_sha256));
          assert(detail.includes(evidence.locator));
          assert(await page.locator("#evidence-detail a").count());
          await page.keyboard.press("Escape");
          checked++;
        }
      }
      assert.equal(checked, 11);
      assert.equal(preserved, 5);
      metrics.preserved_historical_attributes = preserved;
      metrics.typed_attribute_evidence_dialogs = checked;
      await page.getByRole("button",{name:"恢復預設欄位"}).click();
      await page.click("#columns summary");
    }
  }
  await page.fill("#search","");

  await page.click('[data-tab="map"]');
  metrics.map_visible_projects = await checkMap(page);
  if (currentMap.features.length) {
    await page.locator("#map-details button").first().click();
    await page.locator("#evidence[open]").waitFor();
    assert.match(await page.locator("#evidence-detail a").first().getAttribute("href"), /^https:\/\//);
    await page.keyboard.press("Escape");
  }
  await page.check("#map-only-resource");
  metrics.map_resource_projects = await checkMap(page, true);
  await page.click("#map-compare");
  assert((await page.locator("#compare-table tbody tr").count())>=15);
  await page.selectOption("#compare-metric","resource");
  assert.equal(await page.locator("#compare-table tbody tr").count(),3);
  await page.selectOption("#compare-metric","all");
  const optionIds = await page.locator("#compare-left option").evaluateAll(nodes=>nodes.map(node=>node.value));
  await page.selectOption("#compare-left",optionIds.at(-1));
  await page.click('[data-tab="mcda"]');
  for (const name of ["issuer_resource_composition", "six_domain"]) {
    await checkDecisionPanel(page, currentDecision.panels.find(panel => panel.id === name));
  }
  if (currentDecision.r1_policy_comparison) {
    metrics.r1_policy_comparison = await checkR1Policies(page, currentDecision);
  } else {
    assert(await page.locator("#r1-comparison").isHidden());
  }
  await page.click("#language");
  await expectText(page,"h1",/Rare-earth research overview/);
  await page.click("#language");
  await page.click('[data-tab="census"]');
  metrics.map_ree_mcda_language="PASS";

  if (extended) await page.locator("#show-display").check();
  const before = performance.now();
  await version(page,priorId);
  metrics.browser_history_load_wall_ms=Math.round(performance.now()-before);
  if (currentDecision.r1_policy_comparison) {
    await page.click('[data-tab="mcda"]');
    if (previousDecision.r1_policy_comparison) {
      metrics.historical_r1_policy_comparison = await checkR1Policies(page, previousDecision);
    } else {
      assert(await page.locator("#r1-comparison").isHidden());
      assert(await page.locator("#r1-coverage").isHidden());
    }
    await page.click('[data-tab="census"]');
  }
  await expectText(page,"#metrics",new RegExp(coverageExpected.get(priorId).toLocaleString("en-US")));
  const downloading=page.waitForEvent("download");
  await page.click("#download");
  const download=await downloading;
  assert.equal(download.suggestedFilename(),`census-${priorId}.csv`);
  assert.equal(digest(await readFile(await download.path())),digest(oldCsv));
  assert(new URL(page.url()).searchParams.get("release")===priorId);
  if (priorHasDisplay) {
    await page.locator("#show-display").check();
    const downloading = page.waitForEvent("download");
    await page.locator("#download-display").click();
    const extension = await downloading;
    assert.equal(extension.suggestedFilename(), `census-display-extended-${priorId}.csv`);
    assert.equal(digest(await readFile(await extension.path())), digest(served.get(art(priorId, displayCsvName))));
  } else {
    assert(await page.locator("#show-display").isHidden());
    assert.equal(await page.locator("#download-display").getAttribute("href"), null);
  }
  const priorDisplayHref = await page.locator("#download-display").getAttribute("href");
  await page.click("#refresh");
  await page.locator(".update-button").waitFor();
  assert.equal(await page.locator("#footer-release").textContent(),priorId);
  metrics.history_csv_update_link="PASS";

  fault={matches:path=>path===art(leadId,"coverage.json"),response:{body:served.get(art(priorId,"coverage.json")),contentType:"application/json"}};
  await page.click(".update-button");
  await expectText(page,"#status",/指紋/);
  assert.equal(await page.locator("#footer-release").textContent(),priorId);
  assert.equal(await page.locator("#version").inputValue(),priorId);
  fault={matches:path=>path===art(leadId,"mcda.json"),response:{status:404,body:"missing"}};
  await page.selectOption("#version",leadId);
  await expectText(page,"#status",/缺少必要/);
  assert.equal(await page.locator("#footer-release").textContent(),priorId);
  fault=null;
  metrics.mixed_cache_missing_atomic="PASS";
  if (extended) {
    for (const [name, response, message] of [
      [displayName, {body:buffer({}), contentType:"application/json"}, /指紋/],
      [displayCsvName, {status:404, body:"missing"}, /缺少必要/],
    ]) {
      const download = await page.locator("#download").getAttribute("href");
      fault = {matches:path=>path===art(leadId,name), response};
      await page.selectOption("#version", leadId);
      await expectText(page, "#status", message);
      assert.equal(await page.locator("#footer-release").textContent(), priorId);
      assert.equal(await page.locator("#version").inputValue(), priorId);
      assert.equal(await page.locator("#download").getAttribute("href"), download);
      assert.equal(await page.locator("#show-display").isHidden(), !priorHasDisplay);
      assert.equal(await page.locator("#download-display").getAttribute("href"), priorDisplayHref);
    }
    fault = null;
    metrics.extended_missing_corrupt_keeps_prior_version = "PASS";
  }
  async function rejectedData(file, mutate) {
    const filePath=art(leadId,file), manifestPath=art(leadId,"manifest.json");
    const original=served.get(filePath), originalManifest=served.get(manifestPath);
    const info=JSON.parse(originalManifest);
    const prototype=file.endsWith(".csv") ? original.toString("utf-8") : JSON.parse(original);
    const mutated=mutate(prototype) ?? prototype;
    const body=file.endsWith(".csv") ? Buffer.from(mutated) : buffer(mutated);
    info.artifacts[file].sha256=digest(body);
    const manifest=buffer(info);
    const rehashed={...lead,manifest_sha256:digest(manifest)};
    served.set(filePath,body);
    served.set(manifestPath,manifest);
    writePointer(rehashed,[rehashed,...entries.slice(1)]);
    try {
      await page.goto(url+"?preview=1");
      await expectText(page,"#status",/版次內容有誤/);
      assert(await page.locator("#workbench").isHidden());
    } finally {
      served.set(filePath,original);
      served.set(manifestPath,originalManifest);
      writePointer();
    }
  }
  await rejectedData("gis.geojson", gis=>gis.features.push({
    type:"Feature",id:populated.id,geometry:{type:"Point",coordinates:[120,-27]},
    properties:{project_id:populated.id,geometry_role:"VERIFIED_MINE_POINT",
      longitude_lineage_id:populated.cells[9].lineage_id,latitude_lineage_id:populated.cells[8].lineage_id},
  }));
  await rejectedData("mcda.json", mcda=>{
    mcda.panels.find(item=>item.id==="six_domain").status="PASS";
  });
  await rejectedData("census.json", census=>{
    census.selected_composition ||= {};
    census.selected_composition[populated.id]=[{variable:"mreo_ppm",lineage_id:"absent",unit:"ppm",value:"1"}];
  });
  metrics.rehashed_unqualified_pin_rank_lineage="PASS";
  if (extended) {
    await rejectedData(displayName, payload=>{ payload.release_id=priorId; });
    await rejectedData(displayName, payload=>{ payload.projects.reverse(); });
    await rejectedData(displayName, payload=>{ Object.values(payload.facts)[0].project_id=payload.projects.at(-1).id; });
    await rejectedData(displayName, payload=>{ Object.values(payload.facts)[0].data_role="CANDIDATE"; });
    await rejectedData(displayName, payload=>{ payload.columns[0].basis="Unpinned basis"; });
    await rejectedData(displayName, payload=>{ Object.values(payload.facts)[0].quote="Unpinned original excerpt"; });
    await rejectedData(displayCsvName, payload=>payload.replace(/^專案ID/, "unknown_field_name"));
    const depositReview = JSON.parse(served.get(art(leadId, displayName))).review_only.some(entry =>
      entry.publication_date === "" && entry.context.display_rule === "census-deposit-classification-v1");
    if (depositReview) {
      const firstDeposit = payload => payload.review_only.find(entry =>
        entry.publication_date === "" && entry.context.display_rule === "census-deposit-classification-v1");
      const afterCutoff = new Date(`${lead.cutoff}T00:00:00Z`);
      afterCutoff.setUTCDate(afterCutoff.getUTCDate() + 1);
      await rejectedData(displayName, payload=>{
        firstDeposit(payload).context.first_proven_public_date = afterCutoff.toISOString().slice(0, 10);
      });
      await rejectedData(displayName, payload=>{ delete firstDeposit(payload).context.temporal_decision_id; });
      metrics.undated_deposit_requires_exact_pre_cutoff_evidence = "PASS";
    }
    metrics.extended_rehashed_mixed_role_lineage_csv_refused = "PASS";
  }


  const originalEvidence = served.get(exactEvidencePath);
  const evidence = JSON.parse(originalEvidence);
  const inserted = "<script>window.auReeInjected = 1</script><img src=x onerror=alert(1)>";
  Object.assign(evidence.entries[populated.cells[15].lineage_id],{reason:inserted,source_url:"javascript:alert(1)"});
  const badBytes=buffer(evidence);
  const manifestPath=art(leadId,"manifest.json");
  const originalManifest=served.get(manifestPath);
  const manifest=JSON.parse(originalManifest);
  manifest.artifacts["census_evidence.json"].sha256=digest(badBytes);
  const pollutedManifest=buffer(manifest);
  const injected={...lead,manifest_sha256:digest(pollutedManifest)};
  entries=[injected,...entries.slice(1)];
  served.set(exactEvidencePath,badBytes);
  served.set(manifestPath,pollutedManifest);
  writePointer(injected);
  await page.goto(url+`?preview=1&release=${leadId}&project=${populated.id}`);
  await page.locator("#census-table tbody tr").first().waitFor();
  await page.locator("#census-table tbody").getByRole("button",{name:new RegExp(`礦石蘊藏量_Mt.*${observationValue}`)}).click();
  const detail=page.locator("#evidence-detail");
  assert((await detail.textContent()).includes(inserted));
  assert.equal(await detail.locator("script,img,a").count(),0);
  assert.equal(await page.evaluate(()=>window.auReeInjected),undefined);
  metrics.xss_and_source_link="PASS";
  served.set(exactEvidencePath,originalEvidence);
  served.set(manifestPath,originalManifest);
  entries=[lead,...entries.slice(1)];
  writePointer();
  await page.goto(url+"?preview=1");
  await page.locator("#census-table tbody tr").first().waitFor();

  if (capture) {
    await mkdir(capture,{recursive:true});
    await page.screenshot({path:resolve(capture,"census-desktop.png")});
  }
  const mobile = await browser.newPage({viewport:{width:390,height:844},isMobile:true,deviceScaleFactor:1});
  await instrument(mobile);
  await mobile.goto(url+"?preview=1");
  await mobile.locator("#census-table tbody tr").first().waitFor();
  assert(await mobile.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth));
  if (extended) {
    await mobile.locator("#show-display").check();
    assert(await mobile.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth));
  }
  await mobile.click('[data-tab="map"]');
  assert.equal(await checkMap(mobile), metrics.map_visible_projects);
  if (capture) await mobile.screenshot({path:resolve(capture,"map-mobile.png"),fullPage:true});
  metrics.mobile="PASS";
  if (flags.includes("--stage6")) {
    const lineagePage = await browser.newPage({viewport:{width:1440,height:985}});
    await instrument(lineagePage);
    await lineagePage.goto(url+`?preview=1&project=${nolansId}`);
    await expectText(lineagePage,"#table-count",/^1 \/ 93/);
    await lineagePage.click("#columns summary");
    await lineagePage.getByRole("button",{name:"顯示全部 51 欄"}).click();
    await lineagePage.locator("#census-table tbody").getByRole("button",{name:new RegExp(`^${nolansInventoryField}`)}).click();
    await expectText(lineagePage,"#evidence-detail",new RegExp(nolansSource));
    await lineagePage.close();
    metrics.nolans_source_and_derived_lineage = "PASS";
  }
  assert.deepEqual(errors,[]);
  console.log(JSON.stringify({status:"PASS",runtime:process.version,chromium:browser.version(),
    corpus:synthetic?"SYNTHETIC_BROWSER_FIXTURE":"EXACT_RESEARCH_PREVIEWS",
    versions:[leadId,priorId],metrics},null,2));
} finally {
  await browser.close();
}
