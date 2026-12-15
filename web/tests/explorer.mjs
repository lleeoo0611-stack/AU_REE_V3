// Browser checks use an isolated HTTPS origin. Pass a path to a real private build for integration.
import assert from "node:assert/strict";
import {createHash} from "node:crypto";
import {readFile} from "node:fs/promises";
import {extname,resolve} from "node:path";
import {fileURLToPath} from "node:url";

const {chromium} = await import(process.env.AU_REE_PLAYWRIGHT || "playwright");
const real = process.argv[2];
const root = resolve(real||fileURLToPath(new URL("../",import.meta.url)));
const origin = "https://local-review.test/";
const sha = bytes => createHash("sha256").update(bytes).digest("hex");
const buf = data=>Buffer.from(JSON.stringify(data));
const mime = {".html":"text/html; charset=utf-8",".css":"text/css",".mjs":"text/javascript",".json":"application/json",".geojson":"application/geo+json"};
function sample() {
  const projects = [{id:"A",name:"Example"}, {id:"B",name:"=1+2"}];
  const f = {project_id:"A",quantity:"ore_mt",value:"10.50",unit:"Mt",id:"fact",status:"formal",sha256:"b".repeat(64),page:2,locator:"table 3",statement_id:"s"};
  const edge = {subject_id:"A",object_id:"s",relation:"HAS_ESTIMATE",status:"candidate",eligible:false,version:"1"};
  const r = {project_id:"A",panel:"R1+S1",scenario:"base",method:"saw",score:.6,rank:1};
  const schema = "research-browser-v1", mode = "local-review-only";
  const data = buf({schema,mode,projects,nodes:[...projects,{id:"s",name:"First estimate"}],documents:1,
    facts:[f,{...f,id:"f2",quantity:"el_test",status:"candidate",value:"<script>bad()</script>"}],
    checksByFact:[],checks:[{available:"{}",outputs:"[]",conflicts:"[]",project_id:"A",statement_id:"s",formula_id:"X",missing:'["grade"]'}],
    groups:[{project_id:"A",dimension:"test",label:"example"}],edges:[edge],ranks:[r],
    formulas:[],sensitivity:[],inputs:[{project_id:"A",code:"R1",fact_id:"fact"}],
    matrix:[{project_id:"A",code:"R1",state:"COMPARABLE"}],weights:[],
    points:[{project_id:"A",fact_id:"fact",latitude:-30,longitude:120,role:"DEPOSIT",crs:"EPSG:4326"}],
    indicators:[{project_id:"B",indicator:"test",status:"unknown"}]});
  const workbook = Buffer.from("XLSX fixture");
  return new Map([["data/snapshot.json",buf({schema,mode,snapshot_sha256:sha(data),workbook_sha256:sha(workbook)})],
    ["data/"+sha(data)+"/research.json",data],["data/"+sha(data)+"/observations.xlsx",workbook]]);
}
const files = real ? new Map():sample();
const load = p=>files.get(p)??readFile(resolve(root,p));
const index = JSON.parse(await load("data/snapshot.json"));
const data = JSON.parse(await load("data/"+index.snapshot_sha256+"/research.json"));
const browser = await chromium.launch({executablePath:process.env.AU_REE_CHROMIUM, headless:true});
const report = {source:real?"sqlite":"fixture",browser:browser.version(),snapshot:index.snapshot_sha256,viewports:[]};
async function run(width,height) {
  const page = await browser.newPage({viewport:{width,height},isMobile:width<500,hasTouch:width<500});
  const errors = [];
  let tamper = false;
  page.setDefaultTimeout(6000);
  page.on("pageerror",e=>errors.push(e.message));
  page.on("console",m=>{if (m.type()==="error" && !tamper) errors.push(m.text());});
  await page.route("**/*",async route=>{
    const url = route.request().url(), p = url.slice(origin.length)||"index.html";
    if (!url.startsWith(origin) || !/^(index\.html|assets\/(explorer\.(mjs|css)|australia\.geojson)|data\/(snapshot\.json|[a-f0-9]{64}\/(research\.json|observations\.xlsx)))$/.test(p)) {
      errors.push("Unexpected dependency "+url);
      return route.abort();
    }
    return route.fulfill({body:tamper&&p.endsWith("research.json")?buf({}):await load(p),contentType:mime[extname(p)]||"application/octet-stream"});
  });
  const loc = selector=>page.locator(selector);
  const text = selector=>loc(selector).innerText();
  const mayScroll = async()=>assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth),false);
  const tab = async name=>{await loc('[data-tab="'+name+'"]').click();await mayScroll();};
  const inspect = async()=>{await loc("tbody button").first().click();return text("#detail");};
  const close = async()=>loc("#close").click();
  await page.goto(origin);
  await loc("#workspace").waitFor();
  assert.equal(await loc("nav button").count(),9);
  assert.ok(await loc("nav button").evaluateAll(buttons=>buttons.every(b=>b.scrollWidth<=b.clientWidth+1)));
  assert.equal(await loc("#metrics b").first().innerText(),String(data.projects.length));
  await mayScroll();
  if (process.env.AU_REE_BROWSER_SCREENSHOTS)
    await page.screenshot({path:resolve(process.env.AU_REE_BROWSER_SCREENSHOTS,"explorer-"+width+".png")});
  await loc("#search").fill(data.projects[0].id);
  assert.equal(await loc("tbody tr").count(),1);
  assert.ok((await inspect()).includes(data.projects[0].id));
  await close();
  await loc("#reset").click();
  const group = data.groups.find(g=>g.dimension && g.label);
  await loc("#dimension").selectOption(group.dimension);
  await loc("#group").selectOption(group.label);
  const n = new Set(data.groups.filter(g=>g.dimension===group.dimension && g.label===group.label).map(g=>g.project_id)).size;
  assert.equal(await loc("tbody tr").count(),Math.min(n,24));
  await loc("#reset").click();
  await loc("#fields summary").click();
  const count = await loc("th").count();
  await loc("#fields input").nth(1).uncheck();
  assert.equal(await loc("th").count(),count-1);
  await loc("#fields summary").click();
  const download = async id=>{
    const [file] = await Promise.all([page.waitForEvent("download"),loc(id).click()]);
    return readFile(await file.path());
  };
  const csv = (await download("#csv")).toString();
  assert.ok(csv.includes(data.projects[0].name));
  if (!real) assert.ok(csv.includes("'=1+2"));
  assert.equal(sha(await download("#excel")),index.workbook_sha256);
  await tab("resources");
  assert.ok(await loc("tbody tr").count());
  await loc("#units").selectOption("base");
  if (!real) assert.ok((await text("tbody")).includes("10500000"));
  await tab("minerals");
  assert.ok(await loc("tbody tr").count());
  await tab("evidence");
  const target = data.facts.find(f=>f.sha256 && f.page && f.status==="candidate");
  await loc("#status").selectOption("candidate");
  await loc("#search").fill(target.id);
  const proof = await inspect();
  assert.ok(proof.includes(target.sha256) && proof.includes("候選") && proof.includes("原件頁碼"));
  await close();
  await loc("#search").fill("");
  await loc("#status").selectOption("formal");
  assert.ok((await text("tbody")).includes("正式科學值"));
  for (const section of ["flows","graph","gis","mcda","quality"]) {
    await tab(section);
    assert.ok(await loc("tbody tr").count(),section+" rows");
    if (section==="gis") {
      assert.ok(await loc(".land").count());
      assert.ok(await loc("#visual circle").count());
      assert.ok((await text("tbody")).includes(data.points[0].role));
    }
    if (section==="mcda") {
      for (const method of new Set(data.ranks.map(r=>r.method))) {
        await loc("#search").fill(method);
        assert.ok((await text("tbody")).includes(method));
      }
    }
    const dialog = await inspect();
    if (section==="mcda") assert.ok(dialog.includes("敏感度") && dialog.includes("R1"));
    if (section==="graph") assert.ok(dialog.includes("規則"));
    await close();
  }
  assert.deepEqual(errors,[]);
  tamper = true;
  await page.reload();
  await page.getByText(/無法核驗研究快照/).waitFor();
  assert.ok(await loc("#workspace").isHidden());
  await page.close();
  report.viewports.push({width,height,tabs:9,project_count:data.projects.length,point_count:data.points.length,rank_count:data.ranks.length,
    candidate_anchor_page:target.page,interactions:"PASS",csv:"PASS",excel:"PASS",tamper:"rejected"});
}
try {
  await run(1440,950);
  await run(390,844);
  console.log(JSON.stringify(report));
} finally {await browser.close();}
