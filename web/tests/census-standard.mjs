import {strict as assert} from "node:assert";
import {createHash} from "node:crypto";
import {readFile} from "node:fs/promises";
import {resolve} from "node:path";
import {fileURLToPath} from "node:url";

const web = fileURLToPath(new URL("../", import.meta.url));
const origin = "https://census.research.test";
const entry = "census-standard.html";
const pin = bytes => createHash("sha256").update(bytes).digest("hex");
const encode = data => Buffer.from(JSON.stringify(data));
const fileType = {html: "text/html", mjs: "text/javascript", css: "text/css", json: "application/json", csv: "text/csv"};
const playwright = process.env.AU_REE_PLAYWRIGHT ? await import(process.env.AU_REE_PLAYWRIGHT) : await import("playwright");
const source = "https://research.gov.au/report.pdf";
const hash = "b".repeat(64);
const candidate = process.argv[2];

async function fixture() {
  const {columns} = JSON.parse(await readFile(resolve(web, "../config/research_profiles/census_display_standard_v1.json")));
  const evidence = {sha256: hash, page: 4, quote: "Original issuer note", url: source};
  const value = text => ({value: text, unit: "", badges: [], evidence});
  const missing = (status = "NEEDS_VERIFICATION", reviewed_sha256 = []) => ({
    status, entries: [], status_reason: "NO_SELECTED_MRE", reviewed_sha256,
  });
  const shown = entry => ({status: "PRESENT", entries: [value(entry)], status_reason: null, reviewed_sha256: []});
  const projects = Array.from({length: 93}, (_, i) => {
    const name = `Project ${i + 1}`;
    const cells = Object.fromEntries(columns.map(c => [c.id, missing()]));
    Object.assign(cells, {project_name: shown(name), state: shown("WA"),
      mre_status: shown("已查原件未見 MRE"),
      mre_date: missing("NO_MRE_IN_REVIEWED_SOURCES", [hash])});
    return {name, project_id: `AU-${(i + 1).toString(16).padStart(20, "0")}`, cells, legacy_review: [],
      review: [], mre_details: [{...value("Reported Total"), badges: ["TOTAL_ONLY"]}]};
  });

  projects[0].cells.mre_date.mre_review = {
    measurement_count: 1, sample: {...evidence, exclusion: "OTHER_COMMODITY", context_quote: "1 g/t Au"},
  };
  projects[0].cells.el_y2o3 = shown("120");
  Object.assign(projects[0].cells.el_y2o3.entries[0], {
    unit: "ppm", badges: ["VERIFIED"], context: {historical_mix: "歷史原報合計，分級回算與原報值不符"},
  });
  projects[0].cells.ndpr = shown("0.25");
  Object.assign(projects[0].cells.ndpr.entries[0], {
    origin: "DISPLAY_DERIVATION", unit: "%", badges: ["CALCULATED"],
    evidence: {...evidence, metadata: {material: {basis: "HEAVY_MINERAL"}, rounding_interval: ["0.24", "0.26"],
      operands: [{species: "Nd2O3", value: "0.20", unit: "%", evidence: {...evidence, locator: "column 3"}},
        {species: "Pr6O11", value: "0.05", unit: "%", evidence: {...evidence, locator: "column 4"}}]}},
  });
  projects[0].legacy_review.push({view: "WEBSITE", legacy_id: "ore_mt", value: "12.5", target: "mre_status",
    outcome: "NEEDS_VERIFICATION", reason: "EVIDENCE_UNBOUND",
    missing_original_exception: {source_sha256: hash, policy: "census-legacy-display-exceptions-v1"}});
  const figures = {core_present: [1, 2], core_determined: [1, 2], expanded_present: [1, 3], full_grid_present: [1, 3],
    by_column: Object.fromEntries(columns.map(c => [c.id, [1, 93]])),
    by_project: Object.fromEntries(projects.map(p => [p.project_id, [3, 44]]))};
  const doc = {candidate_id: "a".repeat(64), schema_version: "census-display-standard-v1", cutoff: "2026-12-01",
    columns, projects, coverage: {exclude_reviewed_no_mre: figures, include_reviewed_no_mre: figures},
    verified_formal_entries: 91, verified_grid_cells: 66, verified_core_cells: 19, verified_expanded_cells: 47,
    formal_verification_counts: {CORE: 19, EXPANDED_E: 47, REVIEW: 25, MERGED_IN_CELL: 0, NOT_FOUND: 0}};
  const files = {"census.json": encode(doc), "census.csv": Buffer.from("project,value"),
    "census_long.csv": Buffer.from("project,value"), "formal_verification.csv": Buffer.from("project_id,legacy_column_id")};
  return {...files, "manifest.json": encode({candidate_id: doc.candidate_id, status: "RESEARCH_CANDIDATE",
    artifacts: Object.fromEntries(Object.entries(files).map(([name, bytes]) => [name, pin(bytes)]))})};
}

const artifactNames = ["manifest.json", "census.json", "census.csv", "census_long.csv", "formal_verification.csv"];
const files = candidate ? Object.fromEntries(await Promise.all(artifactNames.map(async file =>
  [file, await readFile(resolve(candidate, file))]))) : await fixture();
const doc = JSON.parse(files["census.json"]);
const base = `/data/census-standard/${doc.candidate_id}/`;
const pageURL = `${origin}/${entry}?candidate=${doc.candidate_id}&sha256=${pin(files["manifest.json"])}`;
let chromium;
for (const width of [1366, 390]) {
  const browser = await playwright.chromium.launch({executablePath: process.env.AU_REE_CHROMIUM, headless: true});
  try {
    chromium = browser.version();
    const page = await browser.newPage({viewport: {width, height: 844}, acceptDownloads: true});
    const problems = [];
    page.on("pageerror", error => problems.push(String(error)));
    await page.route("**/*", async route => {
      const url = new URL(route.request().url());
      const path = url.pathname;
      if (url.origin !== origin) return route.abort();
      const type = path.split(".").at(-1);
      if (path.startsWith(base) && files[path.slice(base.length)]) {
        return route.fulfill({body: files[path.slice(base.length)], contentType: fileType[type]});
      }
      if (path === `/${entry}` || /^\/assets\/[a-z0-9_.-]+$/i.test(path)) {
        return route.fulfill({body: await readFile(resolve(web, path.slice(1))), contentType: fileType[type]});
      }
      return route.abort();
    });
    await page.goto(pageURL);
    await page.locator("#workbench").waitFor();
    assert.equal(await page.locator("tbody tr").count(), 93);
    assert.equal(await page.locator("tbody tr").first().locator("td").count(), 30);
    assert.match(await page.locator("#metrics").textContent(), /排除已查未見 MRE.*計入已查未見 MRE/);
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await page.getByRole("button", {name: "展開 15 種氧化物"}).click();
    assert.equal(await page.locator("tbody tr").first().locator("td").count(), 45);
    const project = doc.projects.find(p => p.mre_details.some(item => item.evidence.page && item.evidence.url));
    assert(project);
    await page.locator("#search").fill(project.project_id);
    assert.equal(await page.locator("tbody tr").count(), 1);
    await page.locator("tbody").getByRole("button", {name: /MRE 狀態/}).click();
    await page.locator("#drawer[open]").waitFor();
    assert.match(await page.locator("#drawer-content").textContent(), /資源估算詳情.*僅合計/);
    const pdfLink = await page.locator("#drawer-content a").first().getAttribute("href");
    assert.match(pdfLink, /#page=\d+$/);
    await page.keyboard.press("Escape");
    if (!candidate) {
      await page.locator("tbody").getByRole("button", {name: /120 ppm.*分級回算/}).click();
      assert.match(await page.locator("#drawer-content").textContent(), /歷史原報合計.*未列入正式選值/);
      await page.keyboard.press("Escape");
      await page.locator("tbody").getByRole("button", {name: /NdPr 0[.]25/}).click();
      const panel = await page.locator("#drawer-content").textContent();
      assert.match(panel, /候選展示計算值.*重礦物.*0.24–0.26 %.*Nd2O3 · 0.20 %.*Pr6O11 · 0.05 %/);
      assert.doesNotMatch(panel, /undefined/);
      await page.keyboard.press("Escape");
      const absence = page.locator('[data-status="NO_MRE_IN_REVIEWED_SOURCES"]');
      assert.equal(await absence.first().textContent(), "已查原件未見 MRE");
      await absence.first().click();
      assert.match(await page.locator("#drawer-content").textContent(), /估算複核.*其他礦種.*第 4 頁.*1 g\/t Au/);
      assert.match(await page.locator("#drawer-content").textContent(), new RegExp(hash));
      await page.keyboard.press("Escape");
    }
    if (doc.legacy_website_replacement) {
      const reviewed = doc.projects.find(p => p.cells.mre_date.status === "NO_MRE_IN_REVIEWED_SOURCES");
      assert(reviewed);
      await page.locator("#search").fill(reviewed.project_id);
      await page.locator("tbody").getByRole("button", {name: /MRE 狀態/}).click();
      await page.getByText("36 個月原件查閱範圍").click();
      assert.match(await page.locator("#drawer-content").textContent(), /未讀頁/);
      await page.keyboard.press("Escape");
      const historical = doc.projects.find(p => p.cells.listing.entries.some(e => e.context?.listing_status === "NOT_ASSERTED"));
      await page.locator("#search").fill(historical.project_id);
      await page.locator("tbody").getByRole("button", {name: /上市/}).click();
      assert.match(await page.locator("#drawer-content").textContent(), /現行上市狀態待確認/);
      await page.keyboard.press("Escape");
      await page.locator("tbody").getByRole("button", {name: /專案名稱/}).click();
      await page.getByText("舊版逐格遷移").click();
      assert.match(await page.locator("#drawer-content").textContent(), /country/);
      await page.keyboard.press("Escape");
    }
    const exception = doc.projects.find(p => p.legacy_review.some(row => row.missing_original_exception));
    if (exception) {
      await page.locator("#search").fill(exception.project_id);
      await page.locator("tbody").getByRole("button", {name: /專案名稱/}).click();
      await page.getByText("舊版逐格遷移").click();
      const witness = exception.legacy_review.find(row => row.missing_original_exception);
      const message = "已核准展示例外 · 缺原件 SHA-256 " + witness.missing_original_exception.source_sha256;
      assert(await page.getByText(message, {exact: true}).first().isVisible());
      await page.keyboard.press("Escape");
    }
    const download = page.waitForEvent("download");
    await page.getByRole("link", {name: "寬表 CSV"}).click();
    assert.equal((await download).suggestedFilename(), "census.csv");
    assert.match(await page.locator("#metrics").textContent(), /核心欄 19 格.*展開欄 47 格.*無法對應 0 筆/);
    const formalDownloaded = page.waitForEvent("download");
    await page.getByRole("link", {name: "正式值逐筆核對 CSV"}).click();
    const result = await formalDownloaded;
    assert.equal(result.suggestedFilename(), "formal_verification.csv");
    assert.equal(pin(await readFile(await result.path())), pin(files["formal_verification.csv"]));
    assert.deepEqual(problems, []);
  } finally {
    await browser.close();
  }
}
console.log(JSON.stringify({status: "PASS", corpus: candidate ? "ACTUAL_CANDIDATE" : "SYNTHETIC", chromium}));
