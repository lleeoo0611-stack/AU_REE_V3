import {publicSourceURL, verified} from "./release.mjs";
import {reasonLabel} from "./views.mjs";

const states = {
  PRESENT: "有值", NOT_REPORTED: "原件未報", NOT_APPLICABLE: "不適用",
  NEEDS_VERIFICATION: "待查證", NO_SOURCE: "缺原件",
  NO_MRE_IN_REVIEWED_SOURCES: "已查原件未見 MRE",
};
const groups = {A: "專案身分", B: "開發與地質", C: "資源估算", D: "組成摘要", F: "生產計畫", G: "說明", E: "氧化物"};
const badges = {VERIFIED: "正式核驗", CALCULATED: "計算值", MULTI_STATEMENT: "多個聲明",
  TOTAL_ONLY: "僅合計", LOCATION_METHOD: "位置方法", JORC_UNCLASSIFIED: "類別未判定",
  OCR_UNCHECKED: "OCR 待獨立核對"};
const hex = /^[a-f0-9]{64}$/;
const get = id => document.getElementById(id);
const element = (tag, text, parent) => {
  const node = document.createElement(tag);
  if (text !== null) node.textContent = text;
  parent?.append(node);
  return node;
};

const decode = bytes => JSON.parse(new TextDecoder().decode(bytes));
const valueLabel = item => [[item.value === "NOT_DISCLOSED" ? "原件未載明" : item.value, item.unit].filter(Boolean).join(" "), item.context?.product_label,
  item.evidence?.metadata?.phase_heading?.text,
  item.context?.historical_mix,
  item.geometry_role === "REPRESENTATIVE_POINT_TENEMENT" && (item.evidence?.metadata?.historical_interval
    ? "歷史礦權代表點 " + item.evidence.metadata.historical_interval.join("–") : "礦權代表點"),
  item.context?.historical_estimate_month && `${item.context.historical_estimate_month} 歷史 MRE`]
  .filter(Boolean).join(" · ");
const dateLabels = {
  REPORTED_ESTIMATE_MONTH_ABBREVIATED: "原報估算年月（年份縮寫）",
  REPORTED_ESTIMATE_MONTH: "原報估算年月",
  REPORTED_ESTIMATE_YEAR: "原報估算年份",
  EXPLORATION_ACTIVITY_DATE: "原報探勘活動時間",
  SOURCE_REPORTED_DATE: "文件原報日期",
  PUBLICATION_UPPER_BOUND: "以公告日為時間上界",
  UPPER_BOUND_BY_PUBLICATION: "原件未載估算日，已證實不晚於公告",
  DISCLOSED: "原件揭露估算日",
  ARCHIVED_CAPTURE_UPPER_BOUND: "以最早已核驗的公開擷取日為上界",
};
const oxideLeadLabels = {
  EXPLORATION_ASSAY: "探勘取樣或鑽孔化驗",
  OXIDE_DEFINITION: "氧化物組合定義",
  OXIDE_CONVERSION_FACTOR: "元素轉氧化物係數",
  PROCESS_COMPOSITE: "冶金試驗混合樣品",
  ESTIMATE_CUTOFF: "資源估算報告門檻",
  ESTIMATION_TOP_CUT: "估算模型的截尾上限",
  COMBINED_GRADE: "合併品位欄",
};

function researcherRuleEvidence(card, rules) {
  const labels = rules["R-EVID-LABEL-IMAGE"];
  const restatement = rules["R-SRC-RESTATEMENT"];
  const scope = rules["R-SCOPE-PROJECT-TOTAL"];
  const dates = rules["R-DATE-UPPER-BOUND"];
  const cutoff = rules["R-CUTOFF-AS-REPORTED"];
  if (labels) element("p", [
    labels.read_method.join(" / "), labels.label_text_as_read.row, labels.label_text_as_read.column.join(" → "),
  ].join(" · "), card);
  if (restatement) {
    const role = restatement.primary_source_role === "ORIGINAL" ? "原始公告 · 重述佐證" : "發行人重述";
    element("p", `${role} · SHA-256 ${restatement.restating_document_sha}`, card);
    element("blockquote", restatement.restatement_witness.quote, card);
  }
  if (scope) element("p", scope.scope_basis === "PROJECT_TOTAL" ? "發行人原報專案合計" : "單一礦床", card);
  if (dates) element("p", `${dateLabels[dates.date_basis]} · ${dates.publication_date
    ? `公告 ${dates.publication_date}` : `同版最遲於 ${dates.published_at_upper_bound} 已公開`}`, card);
  if (cutoff) element("p", `邊界品位依據 · ${cutoff.cutoff_basis === "NOT_STATED" ? "原件未另註" : cutoff.cutoff_basis}`, card);
}

function evidenceItem(parent, item) {
  const card = element("article", null, parent);
  element("strong", valueLabel(item), card);
  if (item.badges.length) element("p", item.badges.map(badge =>
    badge === "VERIFIED" && !item.formal_key ? "展示核對，未列入正式選值" :
    badge === "CALCULATED" && item.origin === "DISPLAY_DERIVATION" ? "候選展示計算值" : badges[badge]).join(" · "), card);
  const dateBasis = dateLabels[item.date_basis] ?? item.date_basis;
  const metadata = [item.category, item.basis, item.material, item.scope, item.statement_date, dateBasis,
    item.geometry_role, item.context?.period].filter(Boolean).join(" · ");
  if (metadata) element("p", metadata, card);
  if (item.origin === "ENGINEERING_PLAN") element("p", "工程計畫 · 依來源當時的情境", card);
  if (item.origin === "FORECAST") element("p", "工程預測 · 依來源當時的情境", card);
  if (item.context?.listing_status === "NOT_ASSERTED") element("p", "登錄代碼 · 現行上市狀態待確認", card);
  for (const value of new Set(item.legacy_snapshot_values ?? [])) element("p", `舊版展示 ${value}`, card);
  if (item.raw_value && item.raw_value !== item.value) element("p", `原報 ${item.raw_value} ${item.raw_unit}`, card);
  const proof = item.evidence;
  const reported = proof.metadata?.indicated_class;
  if (reported?.selected_cutoff) {
    const cutoff = reported.selected_cutoff.metadata.cutoff;
    element("p", `Indicated 原礦量 · 截值 ${cutoff.amount}${cutoff.unit} ${cutoff.analyte}`, card);
  }
  if (reported?.total_reconciled === false) {
    element("p", "分級加總與原報總量不符。僅列原報分項，不用於合計。", card);
  }
  if (proof.metadata?.published_at_upper_bound && !proof.metadata?.researcher_rules?.["R-DATE-UPPER-BOUND"]) {
    element("p", `同版最遲於 ${proof.metadata.published_at_upper_bound} 已公開`, card);
  }
  if (proof.metadata?.availability_basis === "GOV_LAYER_REQUERY") {
    const {represented_cutoff, capture_at, old_sha256} = proof.metadata;
    element("p", `政府圖層同查詢重取 · 代表截日 ${represented_cutoff} · 實際取得 ${capture_at}`, card);
    element("p", `原件 SHA-256 ${old_sha256}`, card);
  }
  if (item.evidence_grade === "OCR_UNCHECKED") {
    const {ocr_confidence, crop_sha256, region} = proof.metadata;
    element("p", `OCR 信心值 ${ocr_confidence} · 原件區域 ${region.bbox.join(", ")}`, card);
    element("p", `裁切圖 SHA-256 ${crop_sha256}`, card);
  }
  if (proof.metadata?.researcher_rules) researcherRuleEvidence(card, proof.metadata.researcher_rules);
  if (proof.metadata?.appendix_publication) {
    const {historical_release_day, published_at} = proof.metadata.appendix_publication;
    element("p", `歷史公告 ${historical_release_day} · 附件公開 ${published_at}`, card);
  }
  if (proof.metadata?.rule === "census-native-staged-product-rate-v1") {
    element("p", `乾基平均年產 · ${item.context.scenario}`, card);
    element("blockquote", proof.metadata.table_caption.quote, card);
  }
  if (proof.metadata?.rule === "census-issuer-title-register-v1") {
    const title = proof.metadata.role === "HISTORICAL_ISSUER_REPORTED_TENEMENT" ? "發行人歷史礦權紀錄" : "發行人季報持有紀錄";
    element("p", [title, proof.metadata.schedule_date, proof.metadata.reported_status].filter(Boolean).join(" · "), card);
  }
  if (proof.metadata?.role === "OFFICIAL_ANNOUNCEMENT_INDEX_METADATA") element("p", "官方公告目錄 · 日期與標題", card);
  if (proof.metadata?.rule === "census-filed-exploration-sampling-v1") {
    element("p", `歷史探勘 · 同版最遲於 ${proof.metadata.exact_public_by} 已公開`, card);
    element("blockquote", proof.metadata.title_cover.quote, card);
  }
  if (proof.metadata?.rule === "census-scoped-reported-mineral-sands-v1") {
    element("p", `原報礦床類型 · 同版最遲於 ${proof.metadata.exact_public_by} 已公開`, card);
  }
  if (proof.metadata?.role === "REVIEWED_INDIVIDUAL_OXIDE_COUNT") element("p", "僅計此資源估算表分列的氧化物欄位。", card);
  if (proof.metadata?.material?.denominator === "REPORTED_HEAVY_MINERAL_COMPONENT") element("p", "品位分母 · 原報總重礦物", card);
  const summary = proof.metadata?.reported_resource_summary;
  if (summary) {
    element("p", `估值表原報含量 · ${summary.attribution.quote}`, card);
    element("blockquote", summary.caption.quote, card);
  }
  if (proof.metadata?.heavy_mineral_conversion) {
    const reading = proof.metadata.heavy_mineral_conversion;
    element("p", `全物料 TREO · 原報重礦物 TREO ${reading.grade_token}${reading.grade_unit} × 重礦物比例 ${reading.heavy_mineral_percent}% ÷ 100`, card);
  }
  if (item.geometry_role === "REPRESENTATIVE_POINT_TENEMENT") {
    const details = ["礦權邊界的代表點", proof.metadata?.dataset_version_date, proof.metadata?.native_id];
    element("p", details.filter(Boolean).join(" · "), card);
  }
  if (proof.metadata?.source_context?.scope_role === "EIS_REPORTED_MINE_SITE") {
    const {native_crs, crs, temporal_decision} = proof.metadata;
    element("p", `環評原報礦址 · ${native_crs} → ${crs} · 位置精度未聲明`, card);
    element("p", `同版最遲於 ${temporal_decision.earliest_proven_public_date} 已公開`, card);
  }
  if (proof.quote) element("blockquote", proof.quote, card);
  if (proof.metadata?.reported_context_witness) {
    element("blockquote", proof.metadata.reported_context_witness.quote, card);
    if (proof.metadata.reported_cutoff_witness) {
      element("blockquote", proof.metadata.reported_cutoff_witness.quote, card);
    }
  }
  if (proof.metadata?.classification_group) {
    element("p", `原報分類小計 · ${proof.metadata.classification_group.classification.text}`, card);
  }
  const cutoffTable = proof.metadata?.cutoff ? proof.metadata.table_reference : null;
  if (cutoffTable) {
    element("p", `資源表 · ${cutoffTable.quote}`, card);
    const tableURL = publicSourceURL(cutoffTable.url ?? proof.url, cutoffTable.page);
    if (tableURL) {
      const link = element("a", `資源表第 ${cutoffTable.page} 頁`, card);
      link.href = tableURL;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
    }
  }
  const originalRelease = proof.metadata?.original_resource_release;
  if (originalRelease) {
    element("p", `後續報告表頭 · ${proof.metadata.table_caption}`, card);
    element("blockquote", proof.metadata.table_reference.quote, card);
    element("p", `原始公告 · ${originalRelease.published_at} · SHA-256 ${originalRelease.sha256}`, card);
    const originalURL = publicSourceURL(originalRelease.url, originalRelease.page);
    if (originalURL) {
      const link = element("a", `原始公告第 ${originalRelease.page} 頁`, card);
      link.href = originalURL;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
    }
  }
  const groupDefinition = proof.metadata?.group_definition;
  const issuerCitation = proof.metadata?.issuer_citation;
  if (issuerCitation?.metadata?.date?.quote) {
    const citedDate = issuerCitation.metadata.date;
    const url = publicSourceURL(issuerCitation.url, citedDate.page);
    if (url) {
      const link = element("a", `發行人引用原公告 · ${citedDate.quote}`, card);
      link.href = url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
    }
  }
  if (groupDefinition?.quote && groupDefinition.locator) {
    element("p", `原報氧化物組成定義 · ${groupDefinition.locator}`, card);
    element("blockquote", groupDefinition.quote, card);
  }
  const matchingTotal = proof.metadata?.matching_parent_total;
  if (matchingTotal?.quote && matchingTotal.locator) {
    element("p", `同一資源估算的原報總量列 · ${matchingTotal.locator}`, card);
    element("blockquote", matchingTotal.quote, card);
  }
  const confirmedPublicDay = proof.metadata?.replayed_temporal_decision?.earliest_proven_public_date;
  if (confirmedPublicDay) element("p", `同版取得收據證明最遲已於 ${confirmedPublicDay} 公開`, card);
  const classHeader = proof.metadata?.classification_header;
  if (classHeader?.text && classHeader.locator) {
    element("p", `JORC 分類表頭 · ${classHeader.locator}`, card);
    element("blockquote", classHeader.text, card);
  }
  const projectBasis = proof.metadata?.whole_project_basis;
  if (projectBasis?.quote && projectBasis.locator) {
    element("p", `全專案範圍 · ${projectBasis.locator}`, card);
    element("blockquote", projectBasis.quote, card);
  }
  const partition = proof.metadata?.measured_indicated_subtotal ?? proof.metadata?.indicated_partition;
  if (partition?.rows?.length) {
    element("p", "原報資源分類與噸數", card);
    for (const row of partition.rows) element("p", `${row.category} · ${row.text} ${partition.unit} · ${row.locator}`, card);
  }
  const subtotal = proof.metadata?.classified_subtotal;
  if (subtotal?.reviewed_total_row?.locator) {
    element("p", `同一資源估算的原報分類小計 · ${subtotal.reviewed_total_row.locator}`, card);
    for (const row of subtotal.parts) element("blockquote", row.text, card);
  }
  const materialReview = proof.metadata?.reviewed_material_witness;
  if (materialReview?.row_anchor?.locator) {
    element("p", `全礦石基準 · 經核驗的同一資源列 · ${materialReview.row_anchor.locator}`, card);
  }
  const confidence = proof.metadata?.oxide_estimate_confidence;
  if (confidence?.quote) {
    element("p", `原報的組成估算信心 · ${confidence.locator}`, card);
    element("blockquote", confidence.quote, card);
  }
  if (proof.sha256) element("p", `SHA-256 ${proof.sha256}`, card);
  if (proof.reviewed_sha256) element("p", proof.reviewed_sha256.join(" · "), card);
  const url = publicSourceURL(proof.url, proof.page);
  if (url) {
    const link = element("a", proof.page ? `原件第 ${proof.page} 頁` : "原件", card);
    link.href = url;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
  }
  if (proof.locator) element("p", proof.locator, card);
  const restatement = proof.metadata?.restatement;
  if (restatement?.headline_cutoff?.quote) {
    const linkText = `同一估算的後續報告第 ${restatement.page} 頁`;
    element("p", [restatement.published_at, restatement.locator, `SHA-256 ${restatement.sha256}`].join(" · "), card);
    element("blockquote", restatement.headline_cutoff.quote, card);
    element("blockquote", restatement.quote, card);
    const restatementURL = publicSourceURL(restatement.url, restatement.page);
    if (restatementURL) {
      const link = element("a", linkText, card);
      link.href = restatementURL;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
    }
  }
  const studyScope = proof.metadata?.study_scope_witness;
  const scopeURL = publicSourceURL(proof.url, studyScope?.page);
  if (studyScope?.quote && scopeURL) {
    element("p", `研究範圍 · ${studyScope.locator}`, card);
    element("blockquote", studyScope.quote, card);
    const scopeLink = element("a", `範圍原件第 ${studyScope.page} 頁`, card);
    scopeLink.href = scopeURL;
    scopeLink.target = "_blank";
    scopeLink.rel = "noopener noreferrer";
  }
  const historicalAlias = proof.metadata?.historical_scope_alias;
  const aliasURL = publicSourceURL(historicalAlias?.url, historicalAlias?.page);
  if (aliasURL) {
    element("blockquote", historicalAlias.quote, card);
    element("p", `SHA-256 ${historicalAlias.sha256}`, card);
    const link = element("a", `歷史名稱證據第 ${historicalAlias.page} 頁`, card);
    link.href = aliasURL;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
  }
  if (proof.metadata?.formula) element("p", proof.metadata.formula, card);
  if (item.origin === "DISPLAY_DERIVATION" && proof.metadata?.material?.basis === "HEAVY_MINERAL") {
    element("p", "百分比分母為重礦物（HM／THM），不可當作全礦石品位。", card);
  }
  if (proof.metadata?.reported_tonnes) {
    element("p", "採用原報含量。以捨入後的礦石量及品位計算為 " + proof.metadata.calculated_kt + " kt，僅供核對。", card);
  }
  if (item.origin === "DISPLAY_DERIVATION") {
    const bounds = proof.metadata?.rounding_interval;
    if (bounds?.length === 2) element("p", `原報捨入區間 ${bounds[0]}–${bounds[1]} ${item.unit}`, card);
  }
  for (const operand of proof.metadata?.operands ?? []) {
    const source = operand.evidence;
    const line = element("p", `${operand.chemical_basis ?? operand.species ?? "輸入值"} · ${valueLabel(operand)} · ${source.locator}`, card);
    if (source.quote) element("blockquote", source.quote, card);
    const operandURL = publicSourceURL(source.url, source.page);
    if (operandURL) {
      const link = element("a", "輸入原件", line);
      link.href = operandURL;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
    }
  }
  if (item.input_observation_ids?.length) element("p", item.input_observation_ids.join(" · "), card);
}

function disclosureDetails(panel, rows) {
  if (!rows?.length) return;
  const more = element("details", null, panel);
  more.dataset.section = "disclosures";
  element("summary", "原件摘錄與產品組成 · " + rows.length + " 筆", more);
  element("p", "摘錄可能提及其他礦床、儲量或試驗。僅供核對原文，不計入格數、資源估算或排名。", more);
  for (const item of rows) {
    evidenceItem(more, item);
    const meta = item.evidence.metadata;
    if (!meta?.oxide_rows) continue;
    const table = element("table", null, more);
    const caption = meta.material === "concentrate"
      ? meta.product_caption + " · 精礦 TREO（含 Y）" + meta.total_in_concentrate
      : "混合碳酸稀土產品 · TREO " + meta.total_in_mrec;
    element("caption", caption + " wt% · 非原礦品位", table);
    const head = element("tr", null, element("thead", null, table));
    for (const label of ["氧化物", ...meta.columns]) element("th", label, head).scope = "col";
    const body = element("tbody", null, table);
    for (const [species, values] of Object.entries(meta.oxide_rows)) {
      const row = element("tr", null, body);
      element("th", species, row).scope = "row";
      for (const value of values) element("td", value, row);
    }
  }
}

function calculationReview(panel, check) {
  if (!check?.display_only) return;
  const box = element("section", null, panel);
  box.dataset.section = "calculation-review";
  element("h4", "原報與重算核對 · 保留原報", box);
  element("p", `原報 ${check.reported} ${check.unit}　重算 ${check.calculated} ${check.unit}`, box);
  element("p", `原報區間 ${check.reported_interval.join(" – ")}　重算區間 ${check.calculated_interval.join(" – ")} ${check.unit}`, box);
  element("p", check.overlaps ? "兩個區間相交，點值差異可由原報精度解釋。" : "區間未相交，差異待查。", box);
  element("p", "重算僅供核對，不作正式選值或排名輸入。", box);
  element("code", check.formula, box);
  element("p", "公式 SHA-256 " + check.formula_sha256, box);
  element("p", "聲明 " + check.statement_id, box);
  for (const [field, id] of Object.entries(check.inputs)) element("p", field + " · " + id, box);
}

function showEvidence(project, column) {
  get("drawer-title").textContent = `${project.name} · ${column.label_zh}`;
  const panel = get("drawer-content");
  const cell = project.cells[column.id];
  panel.replaceChildren();
  element("p", project.project_id, panel);
  element("p", states[cell.status], panel);
  if (cell.status_reason) element("p", reasonLabel(cell.status_reason, "zh-Hant"), panel);
  if (cell.applicability_evidence?.decision_detail === "INFERRED_ONLY_MRE") {
    const proof = cell.applicability_evidence;
    element("p", `同範圍資源估算僅有 Inferred 類別 · ${proof.rule_id}`, panel);
    element("blockquote", proof.quote, panel);
    element("p", `${proof.locator} · SHA-256 ${proof.sha256}`, panel);
    const url = publicSourceURL(proof.url, proof.page);
    if (url) {
      const link = element("a", `原件第 ${proof.page} 頁`, panel);
      link.href = url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
    }
  }

  const classReview = column.id.startsWith("mi_") ? project.inferred_class_review : null;
  const oxideReview = column.id.startsWith("el_") ? project.oxide_table_review : null;
  const disclosure = classReview ?? oxideReview;
  const groupOnly = oxideReview?.combined_only_fields?.includes(column.id) && cell.status_reason === "EVIDENCE_UNBOUND";
  if (disclosure && (cell.status_reason === "SOURCE_NOT_DISCLOSED" || groupOnly)) {
    const explanation = classReview ? "此資源估算僅公布 Inferred" :
      groupOnly ? "此資源估算表只列組合品位，個別氧化物待查證" : "此資源估算表未列本欄的個別氧化物";
    element("p", `${explanation} · ${disclosure.scope}`, panel);
    element("blockquote", disclosure.quote, panel);
    element("p", `SHA-256 ${disclosure.sha256} · ${disclosure.locator}`, panel);
    const url = publicSourceURL(disclosure.url, disclosure.page);
    if (url) {
      const link = element("a", `原件第 ${disclosure.page} 頁`, panel);
      link.href = url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
    }
  }
  if (cell.status === "NO_MRE_IN_REVIEWED_SOURCES" && cell.mre_review) {
    const {sample, measurement_count: count} = cell.mre_review;
    element("p", "估算複核 · 已查原件中沒有可選的同範圍估算。這不代表專案沒有資源。", panel);
    if (count) element("p", `排除 ${count} 筆數字命中（含重複定位）`, panel);
    if (sample.sha256) {
      const labels = {OTHER_PROJECT: "其他專案或礦床", OTHER_COMMODITY: "其他礦種",
        NOT_A_VALUE: "未提供可用的估算值"};
      element("p", `排除範例 · ${labels[sample.exclusion]} · 第 ${sample.page} 頁`, panel);
      element("blockquote", sample.context_quote || sample.quote, panel);
      element("p", `SHA-256 ${sample.sha256}`, panel);
    }
  }
  for (const sha of cell.reviewed_sha256) element("p", sha, panel);
  const oxideLead = project.oxide_label_reviews?.[column.id];
  if (oxideLead && oxideLeadLabels[oxideLead.role]) {
    element("p", `線索原件角色 · ${oxideLeadLabels[oxideLead.role]}`, panel);
    if (oxideLead.role === "ESTIMATION_TOP_CUT") element("p", oxideLead.role_witness, panel);
    element("blockquote", oxideLead.quote, panel);
    element("p", `SHA-256 ${oxideLead.sha256} · ${oxideLead.locator}`, panel);
    const url = publicSourceURL(oxideLead.url, oxideLead.page);
    if (url) {
      const link = element("a", `線索原件第 ${oxideLead.page} 頁`, panel);
      link.href = url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
    }
  }
  cell.entries.forEach(item => evidenceItem(panel, item));
  calculationReview(panel, project.calculation_review?.[column.id]);
  if (cell.ocr_candidate) {
    const item = cell.ocr_candidate;
    const proof = item.evidence;
    const card = element("article", null, panel);
    card.dataset.status = "OCR_UNCHECKED";
    element("strong", "OCR_UNCHECKED · OCR 待獨立核對", card);
    element("p", [item.value, item.unit, item.scope, item.classification].filter(Boolean).join(" · "), card);
    element("blockquote", proof.raw_ocr_text, card);
    element("p", `SHA-256 ${proof.sha256} · ${proof.locator}`, card);
    element("p", `原件區域 ${proof.region.bbox.join(", ")} · ${proof.region.space}`, card);
    const url = publicSourceURL(proof.url, proof.page);
    if (url) {
      const link = element("a", `原件第 ${proof.page} 頁`, card);
      link.href = url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
    }
  }
  if (["mre_status", "notes", "product"].includes(column.id)) disclosureDetails(panel, project.disclosure_details);
  const extra = column.id === "mre_status" ? project.mre_details : column.id === "notes" ? project.review : [];
  if (extra.length) {
    const more = element("details", null, panel);
    more.open = true;
    element("summary", column.id === "mre_status" ? "資源估算詳情" : "舊欄位審查", more);
    extra.forEach(item => evidenceItem(more, item));
  }
  if (column.id === "mre_status" && project.mre_window_review) {
    const audit = element("details", null, panel);
    element("summary", "36 個月原件查閱範圍", audit);
    const result = project.mre_window_review;
    element("p", `${result.since} 至 ${result.cutoff}`, audit);
    for (const row of result.reviewed) {
      const skipped = row.excluded_pages?.length ? `，未讀頁 ${row.excluded_pages.join("、")}` : "";
      element("p", `${row.source_sha256} · 核對 ${row.pages.length} 頁${skipped}`, audit);
      const bounds = row.date_window_evidence;
      if (bounds) {
        element("p", `文件成文下界 ${bounds.authored_lower_bound} · 同版最遲於 ${bounds.exact_public_by} 已公開`, audit);
        element("blockquote", bounds.report_date_quote, audit);
        const url = publicSourceURL(bounds.url, 1);
        if (url) {
          const link = element("a", "館藏報告封面", audit);
          link.href = url;
          link.target = "_blank";
          link.rel = "noopener noreferrer";
        }
      }
    }
    for (const row of result.excluded) {
      const why = row.outside_window ? "在 36 個月窗口以外" : reasonLabel(row.reason, "zh-Hant");
      const pages = row.pages?.length ? ` · 未讀頁 ${row.pages.join("、")}` : "";
      element("p", `${row.source_sha256} · ${why}${pages}`, audit);
    }
    for (const row of result.other_project_mentions ?? []) {
      for (const page of row.pages) {
        const url = publicSourceURL(row.url, page.physical_page);
        if (url) {
          const link = element("a", `他案引用 · 原件第 ${page.physical_page} 頁`, audit);
          link.href = url;
          link.target = "_blank";
          link.rel = "noopener noreferrer";
        }
        for (const binding of page.bindings) {
          const subject = binding.subject_project_id ?? [binding.subject_scope, binding.subject_tenement].filter(Boolean).join(" · ");
          element("p", `${subject} · ${binding.locator}`, audit);
          element("blockquote", binding.display_quote ?? binding.quote, audit);
        }
      }
    }
    if (result.no_mre_in_reviewed_sources) {
      for (const row of result.non_estimate_mentions ?? []) {
        for (const page of row.page_quotes) {
          element("p", `非估算文字 · ${row.source_sha256} · 第 ${page.physical_page} 頁`, audit);
          for (const quote of page.quotes) element("blockquote", quote, audit);
        }
      }
    }
  }
  const legacy = project.legacy_review.filter(item => item.target === column.id ||
    (["notes", "project_name"].includes(column.id) && item.view === "WEBSITE" && ["REVIEW", "SOURCE", "RETIRED", "NEEDS_VERIFICATION"].includes(item.outcome)));
  if (legacy.length) {
    const review = element("details", null, panel);
    element("summary", "舊版逐格遷移", review);
    for (const item of legacy) {
      element("p", [item.view, item.legacy_id, item.value, reasonLabel(item.reason, "zh-Hant")].filter(Boolean).join(" · "), review);
      if (item.missing_original_exception) {
        element("p", `已核准展示例外 · 缺原件 SHA-256 ${item.missing_original_exception.source_sha256}`, review);
      }
    }
  }
  get("drawer").showModal();
}

function renderTable(doc, options) {
  const table = get("grid");
  const [head, body] = [table.tHead, table.tBodies[0]];
  head.replaceChildren();
  body.replaceChildren();
  const columns = doc.columns.filter(c => options.expanded || !c.expanded);
  const heading = element("tr", null, head);
  const first = element("th", columns[0].label_zh, heading);
  first.className = "pin";
  first.rowSpan = 2;
  for (const [group, label] of Object.entries(groups)) {
    const count = columns.slice(1).filter(c => c.group === group).length;
    if (count) {
      const th = element("th", label, heading);
      th.colSpan = count;
      th.scope = "colgroup";
    }
  }
  const fields = element("tr", null, head);
  for (const column of columns.slice(1)) {
    const th = element("th", null, fields);
    th.scope = "col";
    const sort = element("button", column.label_zh, th);
    if (options.sort === column.id) th.setAttribute("aria-sort", options.descending ? "descending" : "ascending");
    sort.addEventListener("click", () => {
      options.descending = options.sort === column.id && !options.descending;
      options.sort = column.id;
      renderTable(doc, options);
      Array.from(head.querySelectorAll("button")).find(b => b.textContent === column.label_zh)?.focus();
    });
    if (column.id === "elements_reported") {
      const expand = element("button", options.expanded ? "收合" : "展開", th);
      expand.addEventListener("click", () => get("expand").click());
    }
  }
  const term = get("search").value.trim().toLowerCase(), state = get("state").value;
  const rows = doc.projects.filter(project => `${project.name} ${project.project_id}`.toLowerCase().includes(term)
    && (!state || project.cells.state.entries[0]?.value === state));
  const readValue = row => row.cells[options.sort ?? "project_name"].entries[0]?.value ?? "";
  rows.sort((a, b) => (options.descending ? -1 : 1) * readValue(a).localeCompare(readValue(b), "zh-Hant", {numeric: true}));
  for (const project of rows) {
    const tr = element("tr", null, body);
    for (const column of columns) {
      const value = project.cells[column.id];
      const td = element("td", null, tr);
      if (column.id === "project_name") td.className = "pin";
      const label = value.entries.length ? valueLabel(value.entries[0]) :
        value.ocr_candidate ? `${value.ocr_candidate.value} · OCR 待核` : states[value.status];
      const button = element("button", label, td);
      button.type = "button";
      button.dataset.status = value.status;
      button.setAttribute("aria-label", `${project.name} ${column.label_zh} ${button.textContent}`);
      button.addEventListener("click", () => showEvidence(project, column));
    }
  }
}

function setMetrics(doc) {
  const labels = {core_present: "核心有值率", core_determined: "核心已判定率",
    expanded_present: "含展開有值率", full_grid_present: "全分母有值率"};
  const metrics = get("metrics");
  for (const [label, data] of Object.entries(doc.coverage)) {
    const card = element("article", null, metrics);
    card.className = "metric";
    element("strong", label.startsWith("exclude") ? "排除已查未見 MRE" : "計入已查未見 MRE", card);
    for (const [key, name] of Object.entries(labels)) {
      const [n, d] = data[key];
      element("div", `${name} ${n} / ${d}`, card);
    }
    const details = element("details", null, card);
    element("summary", "逐欄及逐案覆蓋", details);
    for (const col of doc.columns) element("div", `${col.label_zh} ${data.by_column[col.id].join(" / ")}`, details);
    for (const p of doc.projects) element("div", `${p.name} ${data.by_project[p.project_id].join(" / ")}`, details);
  }
  const card = element("article", null, metrics);
  card.className = "metric";
  element("strong", "正式核驗", card);
  if (Number.isInteger(doc.verified_core_cells)) {
    element("div", `核心欄 ${doc.verified_core_cells} 格 · 展開欄 ${doc.verified_expanded_cells} 格`, card);
    element("div", `無法對應 ${doc.formal_verification_counts.NOT_FOUND} 筆`, card);
  } else {
    element("div", `核心與展開欄 ${doc.verified_grid_cells} 格`, card);
  }
  element("div", `含詳情及審查 ${doc.verified_formal_entries} 筆`, card);
}

async function load() {
  const query = new URLSearchParams(location.search);
  const id = query.get("candidate");
  if (!hex.test(id ?? "")) throw new Error("請使用含候選 ID 及指紋的預覽連結");
  const base = new URL(`data/census-standard/${id}/`, location.href);
  const manifest = decode(await verified(new URL("manifest.json", base), query.get("sha256")));
  if (manifest.status !== "RESEARCH_CANDIDATE" || manifest.candidate_id !== id) throw new Error("候選版本不符");
  const doc = decode(await verified(new URL("census.json", base), manifest.artifacts["census.json"]));
  if (doc.schema_version !== "census-display-standard-v1" || doc.candidate_id !== id ||
      doc.columns.length !== 45 || doc.projects.length !== 93) throw new Error("展示契約不符");
  get("candidate").textContent = `研究候選 · 截日 ${doc.cutoff} · ${id}`;
  setMetrics(doc);
  const options = {expanded: false};
  const allStates = new Set(doc.projects.map(p => p.cells.state.entries[0]?.value).filter(Boolean));
  for (const state of Array.from(allStates).sort()) element("option", state, get("state")).value = state;
  get("search").addEventListener("input", () => renderTable(doc, options));
  get("state").addEventListener("change", () => renderTable(doc, options));
  get("expand").addEventListener("click", () => {
    options.expanded = !options.expanded;
    get("expand").setAttribute("aria-pressed", options.expanded);
    get("expand").textContent = options.expanded ? "收合 15 種氧化物" : "展開 15 種氧化物";
    renderTable(doc, options);
  });
  for (const [link, path] of [["wide", "census.csv"], ["long", "census_long.csv"], ["formal", "formal_verification.csv"]]) {
    const control = get(link);
    if (!manifest.artifacts[path]) continue;
    control.hidden = false;
    control.href = new URL(path, base);
    control.addEventListener("click", async event => {
      event.preventDefault();
      try {
        const bytes = await verified(new URL(path, base), manifest.artifacts[path]);
        const url = URL.createObjectURL(new Blob([bytes], {type: "text/csv;charset=utf-8"}));
        const download = element("a", null);
        download.href = url;
        download.download = path;
        download.click();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
      } catch (error) {
        get("candidate").textContent = error.message;
      }
    });
  }
  renderTable(doc, options);
  get("workbench").hidden = false;
}

load().catch(error => {
  get("candidate").textContent = error.message;
});
