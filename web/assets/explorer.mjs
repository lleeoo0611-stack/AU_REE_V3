// Local review snapshot. Nothing here opens SQLite, CAS, or a publisher endpoint.
const $ = selector => document.querySelector(selector);
const schema = "research-browser-v1";
const mode = "local-review-only";
const size = 24;
const state = {tab:"projects", page:0, columns:[], matched:[]};
const labels = {formal:"正式科學值", verified:"已核驗", candidate:"候選", conflict:"衝突", experimental:"試算", model:"模型"};
const tabs = {
  projects:["專案總覽","Project Explorer","點選專案查看歷次估算及所有觀測。數量包含候選資料。","M3 4h7v7H3zM14 4h7v7h-7zM3 15h7v6H3zM14 15h7v6h-7z"],
  resources:["資源比較","Resource Comparison","保留歷次估算。比較請先核對分類、範圍、截止品位與材料。","M3 3v18h18M7 17v-6m6 6V4m6 13V8"],
  minerals:["礦物與組成","Mineral Composition","依原報化學式列示。元素、氧化物和不同材料不能直接加總。","M3 9l5-6h8l5 6-9 12zM3 9h18M8 3l4 18 4-18"],
  flows:["物質流","Material Flow","依原報範圍檢查計算所需輸入。缺值不補零，試算不列為正式值。","M3 4h6v6H3zM15 14h6v6h-6zM9 7h9v4m-3-3 3 3 3-3M3 14h6v6H3z"],
  evidence:["原始證據","Evidence Explorer","選取觀測查看原件 SHA、頁碼、表格位置與來源血緣。快照不含原件。","M5 3h10l4 4v6m-4-10v5h4M5 3v18h5M8 9h4m-4 4h2M19 18a4 4 0 1 1-8 0 4 4 0 1 1 8 0m-1 3 3 2"],
  graph:["知識圖譜","Knowledge Graph","按關係檢視雙向連結與證據。引用不代表同一估算或科學可比。","M3 3h6v6H3zm12 0h6v6h-6zM9 16h6v6H9zM9 6h6M6 9l5 7m7-7-5 7"],
  gis:["空間分布","GIS","地圖只繪製可辨識為 WGS84 的澳洲點位。代表點不等於礦址。","M19 10c0 5-7 12-7 12S5 15 5 10a7 7 0 0 1 14 0Zm-4 0a3 3 0 1 1-6 0 3 3 0 0 1 6 0"],
  mcda:["決策分析","MCDA Results","排名僅適用於表列比較群組。點選專案查閱權重、敏感度及輸入來源。","M4 5h16M4 12h16M4 19h16M8 3v4m8 3v4m-6 3v4"],
  quality:["資料品質","Data Quality","列出證據衝突與研究指標資格。未確認的資料不等同於不適用。","M12 2 3 6v6q0 6 9 10 9-4 9-10V6zM7 12l3 3 6-6"]
};
let db, pointer, byId, names, projects, geometry, byProject, byGroup, byEdge;

function el(tag, text, cls) {
  const node = document.createElement(tag);
  if (text != null) node.textContent = String(text);
  if (cls) node.className = cls;
  return node;
}
function svg(tag, attrs) {
  const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [k,v] of Object.entries(attrs)) node.setAttribute(k,v);
  return node;
}
function icon(tab) {
  const img = svg("svg",{viewBox:"0 0 24 24","aria-hidden":"true"});
  img.append(svg("path",{d:tabs[tab][3]}));
  return img;
}
function button(label, fn) {
  const btn = el("button", label, "text");
  btn.onclick = fn;
  return btn;
}
function pill(status) { return el("span",labels[status] ?? status,"pill "+status); }
function groupBy(rows, field) {
  const map = new Map();
  for (const row of rows) {
    if (!map.has(row[field])) map.set(row[field],[]);
    map.get(row[field]).push(row);
  }
  return map;
}
const display = v => v == null || v === "" ? "—" : String(v);
const compact = v => v?.length > 32 ? v.slice(0,14)+"…" : display(v);
const name = id => names.get(id) || byId.get(id)?.quantity || compact(id);
const join = arr => [...new Set(arr.filter(Boolean))].join(" · ");
const statusOK = item => !$("#status").value || $("#status").value === item.status;
const projectFacts = id => byProject.get(id) || [];
const neighbours = id => byEdge.get(id) || [];

// Exact powers of ten only. Never reinterpret a chemical species or a denominator.
function reading(f) {
  const shift = new Map([["kt",[3,"t"]],["Mt",[6,"t"]],["%",[4,"ppm"]]]);
  const match = /^(-?)(\d+)(?:\.(\d+))?$/.exec(f.value);
  if ($("#units").value !== "base" || !match || !shift.has(f.unit)) return [f.value, f.unit];
  const [steps, unit] = shift.get(f.unit);
  const [,sign,whole,fraction=""] = match;
  const digits = (whole + fraction.padEnd(steps,"0"));
  const cut = whole.length + steps;
  return [sign + digits.slice(0,cut).replace(/^0+(?=\d)/,"") + (cut<digits.length?"."+digits.slice(cut):""),unit];
}

function details(title, pairs) {
  const box = $("#detail");
  $("#detail-title").textContent = title;
  const dl = el("dl");
  for (const [key,val] of Object.entries(pairs)) {
    const dd = el("dd");
    dd.append(val instanceof Node ? val : display(val));
    dl.append(el("dt",key),dd);
  }
  box.replaceChildren(dl);
  if (!$("#drawer").open) $("#drawer").showModal();
  $("#drawer").scrollTop = 0;
  return box;
}
function listFacts(box, heading, facts) {
  if (!facts.length) return;
  box.append(el("h3",heading));
  for (const f of facts) {
    const btn = button(join([f.quantity,reading(f).join(" "),f.effective_date]),()=>showFact(f));
    btn.prepend(pill(f.status));
    box.append(btn);
  }
}
function addEdges(box, id) {
  const links = neighbours(id);
  if (!links.length) return;
  box.append(el("h3","關聯 · "+links.length));
  for (const edge of links) {
    const text = id===edge.subject_id ? edge.relation+" → "+name(edge.object_id) : name(edge.subject_id)+" → "+edge.relation;
    const link = button(text,()=>showEdge(edge));
    link.prepend(pill(edge.status));
    box.append(link);
  }
}
function showNode(id) {
  if (byId.has(id)) return showFact(byId.get(id));
  if (projects.has(id)) return showProject(id);
  const box = details(name(id),{"節點":id});
  listFacts(box,"相關觀測",db.facts.filter(f=>f.statement_id===id || f.sha256===id || f.subject_id===id));
  addEdges(box,id);
}
function showEdge(e) {
  const box = details(e.relation,{"起點":button(name(e.subject_id),()=>showNode(e.subject_id)),
    "終點":button(name(e.object_id),()=>showNode(e.object_id)),"狀態":pill(e.status),"可用":e.eligible?"是":"否",
    "生效":e.valid_from,"失效":e.valid_to,"規則":e.rule,"版本":e.version,"SHA-256":e.sha256,"頁碼":e.page,"位置":e.locator});
  box.append(el("small","使用資格只適用此關係及規則。"));
}
function showProject(id) {
  const box = details(name(id),{"專案編號":id,"分群":join((byGroup.get(id)||[]).map(g=>g.dimension+" · "+g.label))});
  const all = projectFacts(id);
  const history = new Set(all.map(f=>f.statement_id).filter(Boolean));
  for (const edge of neighbours(id)) if (edge.subject_id===id && edge.relation==="HAS_ESTIMATE") history.add(edge.object_id);
  box.append(el("h3","估算與聲明 · "+history.size));
  for (const s of history) box.append(button(name(s),()=>showNode(s)));
  listFacts(box,"全部觀測 · "+all.length,all);
  addEdges(box,id);
}
function showFact(f) {
  const formula = db.formulas.filter(r=>r.fact_id===f.id);
  const op = formula[0];
  const box = details(f.quantity,{"專案":button(name(f.project_id),()=>showProject(f.project_id)),
    "資料資格":pill(f.status),"原始值":f.value,"原始單位":f.unit,"標準化":join([f.normalized_value,f.normalized_unit]),"來源類別":f.origin,"SHA-256":f.sha256,
    "原件頁碼":f.page,"表格或位置":f.locator,"公告日":f.published_at,"生效日":f.effective_date,
    "估算或聲明":f.statement_id,"範圍":f.scope,"資源分類":f.category,"截止品位":f.cutoff,
    "材料":f.material,"基準":f.basis,"化學物種":f.species,"原報精度":f.precision,"不確定性":f.uncertainty,
    "觀測編號":f.id,"血緣編號":f.lineage_id,"錨點":f.anchor_id,
    ...(op?{"公式":op.formula_id+" v"+op.version,"算式":op.expression,"下限":op.low,"上限":op.high}:{})});
  for (const v of db.checksByFact.filter(c=>c.fact_id===f.id)) {
    box.append(el("h3",v.purpose),el("p",join([v.rule,v.version,v.status,v.reason])));
  }
  for (const x of formula) if (byId.has(x.input_id)) listFacts(box,"輸入 · "+x.role,[byId.get(x.input_id)]);
  addEdges(box,f.id);
}
function showRank(row) {
  const relevant = item => item.panel===row.panel && item.scenario===row.scenario;
  const box = details(name(row.project_id),{"群組":row.panel,"情境":row.scenario,"方法":row.method,
    "名次":row.rank,"分數":row.score,"權重":join(db.weights.filter(relevant).map(w=>w.code+" "+w.weight+" ("+w.version+")"))});
  for (const item of db.matrix.filter(i=>i.project_id===row.project_id)) {
    box.append(el("p",join([item.code,item.state,item.value,item.unit,item.reason])));
    const inputs = db.inputs.filter(i=>i.project_id===item.project_id && i.code===item.code);
    listFacts(box,"輸入依據",inputs.map(i=>byId.get(i.fact_id)).filter(Boolean));
  }
  const tests = db.sensitivity.filter(t=>relevant(t) && (!t.project_id||t.project_id===row.project_id));
  box.append(el("h3","敏感度 · "+tests.length));
  for (const t of tests) box.append(el("p",join([t.change_type,t.removed,"名次 "+t.rank,"變動 "+t.rank_change])));
}

function record(pid, cells, open, status, extra="") {
  return {pid, cells, open, status, extra};
}
function observation(f) {
  const [value,unit] = reading(f);
  return record(f.project_id,{"專案":name(f.project_id),"觀測":f.quantity,"讀值":value,"單位":unit,
    "資料資格":labels[f.status],"資源分類":f.category,"材料":f.material,"基準":f.basis,
    "生效日":f.effective_date,"聲明":f.statement_id,"範圍":f.scope,"來源 SHA":f.sha256,"頁碼":f.page},
    ()=>showFact(f),f.status,f.id);
}
function projectRows() {
  return db.projects.flatMap(({id})=>{
    const matched = projectFacts(id).filter(statusOK);
    if ($("#status").value && !matched.length) return [];
    const total = status=>matched.filter(f=>f.status===status).length;
    const group = byGroup.get(id)||[];
    return [record(id,{"專案名稱":name(id),"觀測":matched.length,"正式科學值":total("formal"),
      "已核驗":total("verified"),"候選":total("candidate"),"衝突":total("conflict"),
      "分群":join(group.filter(g=>g.dimension===$("#dimension").value).map(g=>g.label))||join(group.slice(0,2).map(g=>g.label)),
      "試算":total("experimental"),"模型":total("model"),"編號":id},()=>showProject(id),null,join(matched.map(f=>f.quantity)))];
  });
}
function edgeRow(e) {
  const pid = [e.subject_id,e.object_id].map(id=>projects.has(id)?id:byId.get(id)?.project_id).find(Boolean);
  return {edge:e,...record(pid,{"起點":name(e.subject_id),"關係":e.relation,"終點":name(e.object_id),
    "資料資格":labels[e.status],"判定規則":e.rule,"版本":e.version,"可用":e.eligible?"是":"否",
    "生效日":e.valid_from,"來源 SHA":e.sha256},()=>showEdge(e),e.status,e.subject_id+" "+e.object_id)};
}
function pointRow(p) {
  const f = byId.get(p.fact_id);
  return {...record(p.project_id,{"專案":name(p.project_id),"點位用途":p.role,"緯度":p.latitude,"經度":p.longitude,
    "CRS":p.crs,"資料資格":labels[f?.status],"來源 SHA":p.sha256},()=>f?showFact(f):showProject(p.project_id),f?.status),point:p};
}
function flowRow(c) {
  const cells = {"專案":name(c.project_id),"公式":c.formula_id,"已取得":join(Object.keys(JSON.parse(c.available))),"缺少":join(JSON.parse(c.missing)),
    "試算結果":join(JSON.parse(c.outputs).map(o=>[o.species,o.value,o.unit].join(" "))),"衝突":join(JSON.parse(c.conflicts)),"聲明":c.statement_id};
  return record(c.project_id,cells,()=>{
    const box = details(name(c.project_id),cells);
    listFacts(box,"材料及輸入",projectFacts(c.project_id).filter(f=>f.statement_id===c.statement_id));
  });
}
function rows() {
  switch (state.tab) {
    case "projects": return projectRows();
    case "resources": return db.facts.filter(f=>/treo|ore_mt|tonnage|mre_|resource|estimate|reserve|cutoff|grade/i.test(f.quantity)).map(observation);
    case "minerals": return db.facts.filter(f=>f.species || /^el_|mineral|oxide|ndpr|dytb|magnet|hree|composition/i.test(f.quantity)).map(observation);
    case "evidence": return db.facts.map(observation);
    case "flows": return db.checks.map(flowRow);
    case "graph": return db.edges.map(edgeRow);
    case "gis": return db.points.map(pointRow);
    case "mcda": return db.ranks.map(r=>record(r.project_id,{"專案":name(r.project_id),"比較群組":r.panel,
      "權重情境":r.scenario,"方法":r.method,"名次":r.rank,"分數":r.score},()=>showRank(r)));
    case "quality": return [
      ...db.facts.filter(f=>f.status==="conflict").map(f=>record(f.project_id,{"專案":name(f.project_id),"指標或觀測":f.quantity,
        "判定":"衝突","原因":f.origin,"觀測編號":f.id},()=>showFact(f),"conflict")),
      ...db.edges.filter(e=>e.status==="conflict").map(e=>record(e.subject_id,{"專案":name(e.subject_id),"指標或觀測":e.relation,
        "判定":"衝突","原因":e.rule,"觀測編號":e.object_id},()=>showEdge(e),"conflict")),
      ...db.indicators.map(i=>record(i.project_id,{"專案":name(i.project_id),"指標或觀測":i.indicator,"判定":i.status,
        "原因":i.reason,"觀測編號":i.fact_id},()=>i.fact_id && byId.has(i.fact_id)?showFact(byId.get(i.fact_id)):showProject(i.project_id),byId.get(i.fact_id)?.status))
    ];
  }
}

function figure(viewBox,title) {
  const box = el("div",null,"figure");
  const img = svg("svg",{viewBox,role:"group","aria-label":title});
  const legend = el("section");
  legend.append(el("strong",title));
  box.append(img,legend);
  $("#visual").append(box);
  return {img,legend};
}
function mapPoints(rows) {
  const {img,legend} = figure("0 0 440 400","澳洲礦業點位");
  const xy = (x,y)=>[(x-111)*10,(-y-8)*11];
  for (const polygon of geometry.coordinates) {
    const d = polygon.map(ring=>"M"+ring.map(([x,y])=>xy(x,y).join(",")).join("L")+"Z").join("");
    img.append(svg("path",{d,class:"land","fill-rule":"evenodd"}));
  }
  const counts = new Map();
  for (const {point:p,pid,open,status} of rows) {
    if (!/^(WGS\s*84|EPSG\s*:?\s*4326|4326)$/i.test(p.crs)) continue;
    if (!(p.longitude>=111 && p.longitude<=155 && p.latitude<=-8 && p.latitude>=-44)) continue;
    const [cx,cy] = xy(p.longitude,p.latitude);
    const circle = svg("circle",{cx,cy,r:5,fill:status==="verified"?"#006a64":"#b15a28",
      "aria-label":name(pid)+" · "+p.role,tabindex:0,role:"button"});
    circle.onclick = open;
    circle.onkeydown = e=>{if (e.key==="Enter") open();};
    const title = svg("title",{});
    title.textContent = name(pid)+" · "+p.role;
    circle.append(title);
    img.append(circle);
    counts.set(p.role,(counts.get(p.role)||0)+1);
  }
  for (const [role,count] of counts) legend.append(el("p",role+" · "+count));
  legend.append(el("p","圖上 "+img.querySelectorAll("circle").length+" 筆。其餘保留原始座標系統，見下表。"),
    el("p","底圖 Natural Earth · 等距經緯示意"));
}
function network(rows) {
  const centre = rows[0].cells["起點"];
  const connected = rows.filter(r=>r.edge.subject_id===rows[0].edge.subject_id).slice(0,5);
  const {img,legend} = figure("0 0 440 "+(connected.length*55),"關聯預覽");
  const middle = connected.length*27.5;
  const label = (x,y,text) => {
    const txt = svg("text",{x,y,"font-size":"12",fill:"#17363d","font-weight":"500"});
    txt.textContent = text.length>17?text.slice(0,16)+"…":text;
    img.append(txt);
  };
  for (const [i,{cells,open,status}] of connected.entries()) {
    const y = 26+i*55;
    img.append(svg("path",{d:"M130 "+middle+" L284 "+y,stroke:"#76a7a2","stroke-width":2}));
    const dot = svg("circle",{cx:284,cy:y,r:6,fill:status==="verified"?"#006a64":"#b15a28",role:"button",tabindex:0,
      "aria-label":cells["關係"]+" → "+cells["終點"]});
    dot.onclick = open;
    dot.onkeydown = e=>{if (e.key==="Enter") open();};
    img.append(dot);
    label(297,y-4,cells["關係"]+" →");
    label(297,y+13,cells["終點"]);
  }
  label(1,middle+4,centre);
  const focus = svg("circle",{cx:130,cy:middle,r:8,fill:"#15464d",role:"button",tabindex:0,"aria-label":centre});
  focus.onclick = ()=>showNode(rows[0].edge.subject_id);
  focus.onkeydown = e=>{if (e.key==="Enter") focus.onclick();};
  img.append(focus);
  legend.append(el("p",centre),el("p","顯示本頁第一個節點的最多五條出向關係。點選節點查閱雙向關聯。"));
}
function renderTable() {
  const all = state.matched;
  const start = state.page*size;
  const slice = all.slice(start,start+size);
  const cols = state.columns;
  $("#result").textContent = all.length.toLocaleString()+" 筆結果";
  $("#notice").textContent = tabs[state.tab][2];
  $("#pages").textContent = all.length?(start+1)+" – "+(start+slice.length)+" / "+all.length:"沒有相符資料";
  $("#prev").disabled = state.page===0;
  $("#next").disabled = start+size>=all.length;
  $("#csv").disabled = !all.length;
  const head = el("tr");
  head.append(...cols.map(field=>el("th",field)));
  $("thead").replaceChildren(head);
  $("tbody").replaceChildren(...slice.map(row=>{
    const tr = el("tr");
    for (const [index,col] of cols.entries()) {
      const td = el("td");
      const value = display(row.cells[col]);
      if (!index) {
        td.append(button(value,row.open));
        if (state.tab==="projects") td.append(el("small",row.pid));
      } else if (col==="資料資格" && row.status) td.append(pill(row.status));
      else td.textContent = value;
      tr.append(td);
    }
    return tr;
  }));
  $(".scroll").scrollTop = 0;
  $("#visual").replaceChildren();
  if (state.tab==="gis") mapPoints(all);
  if (state.tab==="graph" && slice.length) network(slice);
}
function columns(choices) {
  state.columns = choices.slice(0,7);
  $("#fields div").replaceChildren(...choices.map((c,index)=>{
    const label = el("label");
    const input = el("input");
    input.type = "checkbox";
    input.value = c;
    input.checked = state.columns.includes(c);
    input.disabled = !index;
    input.onchange = ()=>{
      state.columns = [...document.querySelectorAll("#fields input:checked")].map(e=>e.value);
      renderTable();
    };
    label.append(input,c);
    return label;
  }));
}
function apply(reset=false) {
  const term = $("#search").value.trim().toLowerCase();
  const dim = $("#dimension").value, match = $("#group").value;
  const all = rows();
  if (reset) columns(Object.keys(all[0]?.cells||{}));
  state.page = 0;
  state.matched = all.filter(r=>{
    if (dim && !(byGroup.get(r.pid)||[]).some(g=>g.dimension===dim && (!match||match===g.label))) return false;
    if (state.tab!=="projects" && !statusOK(r)) return false;
    return !term || [r.pid,r.extra,...Object.values(r.cells)].join(" ").toLowerCase().includes(term);
  });
  renderTable();
}
function options(selector,values,title) {
  const target = $(selector);
  target.replaceChildren(new Option(title,""), ...[...new Set(values)].map(v=>new Option(v,v)));
  target.disabled = !values.length;
}
function selectTab(tab) {
  state.tab = tab;
  $("#fields").open = false;
  $("#title").textContent = tabs[tab][0];
  $("#kicker").textContent = tabs[tab][1].toUpperCase();
  for (const btn of document.querySelectorAll("nav button")) {
    if (btn.dataset.tab===tab) btn.setAttribute("aria-current","page");
    else btn.removeAttribute("aria-current");
  }
  $("#status").disabled = ["mcda","flows"].includes(tab);
  $("#units").disabled = !["resources","minerals","evidence"].includes(tab);
  $("#status").value = "";
  $("#search").value = "";
  apply(true);
}
function download(bytes,filename,type) {
  const a = el("a");
  a.href = URL.createObjectURL(new Blob([bytes],{type}));
  a.download = filename;
  a.click();
  setTimeout(()=>URL.revokeObjectURL(a.href),60000);
}
function csv() {
  const quote = val=>{
    const s = String(val??"");
    return '"'+(/^\s*[=+@-]/.test(s)?"'":"")+s.replaceAll('"','""')+'"';
  };
  const fields = state.columns;
  const table = [fields,...state.matched.map(r=>fields.map(f=>r.cells[f]))];
  download("\ufeff"+table.map(r=>r.map(quote).join(",")).join("\r\n"), state.tab+"-"+$("#pin").textContent+".csv","text/csv;charset=utf-8");
}
async function load(path) {
  const res = await fetch(path,{cache:"no-store",redirect:"error",credentials:"omit"});
  if (!res.ok) throw new Error("缺少快照或資產");
  return res;
}
async function verify(path,pin) {
  const bytes = await (await load("data/"+pointer.snapshot_sha256+"/"+path)).arrayBuffer();
  const digest = await crypto.subtle.digest("SHA-256",bytes);
  const hex = Array.from(new Uint8Array(digest),b=>b.toString(16).padStart(2,"0")).join("");
  if (hex!==pin) throw new Error("快照指紋不符");
  return bytes;
}
function stop() {
  $("#workspace").hidden = true;
  $("#alert").hidden = false;
  $("#alert").textContent = "無法核驗研究快照。請由 SQLite 重新建立本機預覽，使用 HTTPS 或 localhost 開啟。";
}
function controls() {
  $("#status").append(new Option("全部資格",""),...Object.entries(labels).map(([k,v])=>new Option(v,k)));
  options("#dimension",db.groups.map(g=>g.dimension),"全部分群");
  options("#group",[],"全部群組");
  $("#dimension").onchange = ()=>{
    options("#group",db.groups.filter(g=>g.dimension===$("#dimension").value).map(g=>g.label),"全部群組");
    apply();
  };
  for (const selector of ["#group","#status","#units"]) $(selector).onchange = ()=>apply();
  $("#search").oninput = ()=>apply();
  $("#reset").onclick = ()=>{
    $("#dimension").value = "";
    options("#group",[],"全部群組");
    $("#units").value = "raw";
    selectTab(state.tab);
  };
  $("#close").onclick = ()=>$("#drawer").close();
  $("#prev").onclick = ()=>{state.page--;renderTable();};
  $("#next").onclick = ()=>{state.page++;renderTable();};
  $("#csv").onclick = csv;
  $("#excel").onclick = async()=>{
    try {
      const bytes = await verify("observations.xlsx",pointer.workbook_sha256);
      download(bytes,"observations-"+$("#pin").textContent+".xlsx","application/vnd.openxmlformats-officedocument.spreadsheetml.sheet");
    } catch {stop();}
  };
  for (const [id,[text]] of Object.entries(tabs)) {
    const btn = el("button",text);
    btn.prepend(icon(id));
    btn.dataset.tab = id;
    btn.onclick = ()=>selectTab(id);
    $("nav").append(btn);
  }
}
async function init() {
  pointer = await (await load("data/snapshot.json")).json();
  if (pointer.schema!==schema || pointer.mode!==mode || !/^[a-f0-9]{64}$/.test(pointer.snapshot_sha256)) throw new Error("快照格式不符");
  db = JSON.parse(new TextDecoder().decode(await verify("research.json",pointer.snapshot_sha256)));
  if (db.schema!==schema || db.mode!==mode) throw new Error("快照資格不符");
  geometry = (await (await load("assets/australia.geojson")).json()).geometry;
  byId = new Map(db.facts.map(f=>[f.id,f]));
  names = new Map(db.nodes.map(n=>[n.id,n.name]));
  projects = new Set(db.projects.map(p=>p.id));
  byProject = groupBy(db.facts,"project_id");
  byGroup = groupBy(db.groups,"project_id");
  byEdge = groupBy(db.edges,"subject_id");
  for (const e of db.edges) {
    if (!byEdge.has(e.object_id)) byEdge.set(e.object_id,[]);
    if (e.subject_id!==e.object_id) byEdge.get(e.object_id).push(e);
  }
  $("#pin").textContent = pointer.snapshot_sha256.slice(0,12);
  $("#date").textContent = db.cutoff?"截日 "+db.cutoff:"未指定截日";
  for (const [tab,text,n] of [["projects","研究專案",projects.size],["evidence","文件版本",db.documents],
    ["resources","全部觀測",db.facts.length],["quality","正式科學值",db.facts.filter(f=>f.status==="formal").length]]) {
    const panel = el("div",text);
    panel.append(el("b",n.toLocaleString()),icon(tab));
    $("#metrics").append(panel);
  }
  controls();
  selectTab("projects");
  $("#workspace").hidden = false;
  $("#alert").hidden = true;
}
init().catch(error=>{console.error(error);stop();});
