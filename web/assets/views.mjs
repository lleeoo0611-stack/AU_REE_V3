import {publicSourceURL} from "./release.mjs";
import {r1FlagLabels} from "./labels.mjs";
import reasonCatalog from "./reason_codes_v2.json" with {type: "json"};
import legacyReasons from "./reason_code_legacy_crosswalk_v1.json" with {type: "json"};

export function node(tag, text, className) {
  const element = document.createElement(tag);
  if (text !== undefined && text !== null) element.textContent = String(text);
  if (className) element.className = className;
  return element;
}

export function options(select, items, selected) {
  select.replaceChildren(...items.map(([value, label]) => {
    const item = node("option", label);
    item.value = value;
    return item;
  }));
  if (items.some(([value]) => value === selected)) select.value = selected;
}

export function tableRows(table, labels, rows) {
  const heading = node("tr");
  for (const label of labels) {
    const cell = node("th", label);
    cell.scope = "col";
    heading.append(cell);
  }
  const body = rows.map(row => {
    const tr = node("tr");
    for (const value of row) {
      const cell = node("td");
      if (value instanceof Node) cell.append(value);
      else cell.textContent = value === null || value === undefined ? "—" : String(value);
      tr.append(cell);
    }
    return tr;
  });
  table.tHead.replaceChildren(heading);
  table.tBodies[0].replaceChildren(...body);
}

function makeTable(labels, rows) {
  const wrapper = node("div", null, "table-scroll");
  wrapper.tabIndex = 0;
  const table = node("table");
  table.createTHead();
  table.createTBody();
  tableRows(table, labels, rows);
  wrapper.append(table);
  return wrapper;
}

function nativeValue(entry) {
  return [entry.raw_value, entry.raw_unit].filter(value => value !== null && value !== undefined).join(" ");
}

function asText(value) {
  if (Array.isArray(value)) return value.map(asText).join(" · ");
  if (value && typeof value === "object") return Object.entries(value).map(([key, entry]) => `${key} = ${asText(entry)}`).join(" · ");
  return String(value);
}

export function reasonLabel(code, language) {
  const canonical = Object.hasOwn(legacyReasons.codes, code) ? legacyReasons.codes[code] : code;
  const entry = Object.hasOwn(reasonCatalog.codes, canonical) ? reasonCatalog.codes[canonical] : null;
  return entry ? `${entry[language === "en" ? "en" : "zh-Hant"]} (${canonical})` : code;
}

export function evidenceDetails(entry, cell, t, status) {
  const details = node("dl", null, "evidence-list");
  const append = (term, value, code = false) => {
    if (value === undefined || value === null || value === "") return;
    const item = node("dd", null, code ? "code" : "");
    if (value instanceof Node) item.append(value);
    else item.textContent = asText(value);
    details.append(node("dt", t(term)), item);
  };
  append("value", cell.value ?? status);
  append("provenance", cell.origin);
  append("evidenceState", entry.evidence_state);
  const language = document.documentElement.lang;
  append("reason", reasonLabel(entry.final_reason ?? entry.reason, language));
  append("blockingGate", reasonLabel(entry.blocking_gate, language));
  append("blockingReason", reasonLabel(entry.blocking_reason, language));
  const appendSource = (term, raw, page) => {
    const url = publicSourceURL(raw, page);
    if (!url) return;
    const anchor = node("a", t("showSource"));
    anchor.href = url;
    anchor.target = "_blank";
    anchor.rel = "noopener noreferrer";
    append(term, anchor);
  };
  appendSource("sourceUrl", entry.source_url, entry.physical_page);
  append("sourceSha", entry.source_sha256, true);
  append("page", entry.physical_page);
  append("locator", entry.locator);
  append(entry.geometry_role === "REPRESENTATIVE_POINT_TENEMENT" ? "projectedCentroid" : "raw", nativeValue(entry));
  append("sourceQuote", entry.quote);
  append("scope", entry.scope ?? entry.scope_id);
  append("effective", entry.effective_date);
  append("cutoff", entry.metadata?.research_cutoff);
  const announcement = entry.metadata;
  if (Number.isInteger(announcement?.announcement_age_months)) {
    append("issuerWindow", t("announcementAge").replace("{months}", announcement.announcement_age_months));
  }
  const directory = announcement?.issuer_asx_directory_edition_date;
  if (directory) {
    append("exchangeDirectory", [announcement.issuer_asx_directory_legal_name, directory].filter(Boolean).join(" · "));
    appendSource("sourceUrl", announcement.issuer_asx_directory_source_url);
    append("sourceSha", announcement.issuer_asx_directory_source_sha256, true);
  }
  const estimateBound = entry.metadata?.estimate_date_evidence;
  if (estimateBound) {
    append("estimateDateUpperBound", [estimateBound.date, estimateBound.locator, estimateBound.quote].join(" · "));
  }
  const methodFlags = [...new Set([...(entry.metadata?.research_flags ?? []),
    entry.metadata?.research_method_flag])].filter(flag => Object.hasOwn(r1FlagLabels, flag));
  if (methodFlags.length) append("r1Policy", methodFlags.map(flag => t(r1FlagLabels[flag])).join(" · "));
  append("completionDateUpperBound", entry.metadata?.completion_date_upper_bound);
  append("chemical", entry.chemical_basis);
  append("material", entry.material_basis);
  append("denominator", entry.denominator_basis);
  append("formula", entry.formula ?? entry.derivation);
  const operandLocator = entry.metadata?.formula_operand_locator;
  append("locator", operandLocator);
  const operandPage = /^physical PDF page ([1-9]\d*);/.exec(operandLocator ?? "");
  if (operandPage) appendSource("formulaOperandSource", entry.source_url, Number(operandPage[1]));
  append("sourceQuote", entry.metadata?.formula_operand_quote);
  append("precision", cell.precision);
  append("sourcePrecisionReview", entry.metadata?.precision_review);
  const archivedBound = entry.metadata?.archived_publication_upper_bound ?? entry.context?.archived_publication_upper_bound;
  const archivedFlag = entry.metadata?.temporal_evidence_flag ?? entry.context?.temporal_evidence_flag;
  if (archivedBound) append("archivePublicBound", archivedFlag ? `${archivedBound} · ${t(archivedFlag)}` : archivedBound);
  for (const source of entry.metadata?.archived_publication_sources ?? []) {
    append("archivePublicBound", `${source.archived_publication_upper_bound} · ${t("V2_ARCHIVED_PRECUTOFF_CAPTURE")}`);
    append("sourceSha", source.source_sha256, true);
    append("archiveProofSha", source.reference_sha256, true);
    appendSource("sourceUrl", source.source_url);
  }
  const printed = entry.metadata?.printed_precision_reconciliation;
  if (printed) {
    if (printed.flag) append("printedPrecisionEvidence", t(printed.flag));
    for (const [index, position] of printed.positions.entries()) {
      const interval = `${position.normalized_rounding_interval.join(" – ")} ${printed.comparison_unit}`;
      const marker = index === printed.selected_reading ? "✓ " : "";
      append("printedPrecisionEvidence", `${marker}${position.token} ${position.raw_unit} · ${position.locator} · ${interval} · ${position.quote}`);
    }
  }
  if (entry.context?.printed_precision_flag) {
    append("printedPrecisionEvidence", t(entry.context.printed_precision_flag));
    append("printedPrecisionEvidence", entry.context.printed_precision_readings);
  }
  if (entry.metadata?.resource_confidence === "INFERRED_ONLY") {
    append("resourceConfidence", t("inferredOnly"));
  }
  const cutoffProof = entry.metadata?.reported_cutoff_evidence;
  if (cutoffProof) {
    append("cutoffReported", [cutoffProof.reported, ...cutoffProof.witnesses.map(witness => witness.locator)].join(" · "));
  } else if (entry.metadata?.cutoff_grade) {
    append("cutoffReported", [entry.metadata.cutoff_grade, entry.metadata.cutoff_unit, entry.metadata.cutoff_analyte].join(" "));
  }
  const conversion = entry.metadata?.chemical_reconciliation;
  if (conversion) {
    append("convertedCerium", [conversion.factor, ...conversion.definition.map(witness => witness.locator)].join(" · "));
  }
  const excludingYttria = entry.metadata?.resource_chemistry_evidence;
  if (excludingYttria) {
    append("treoWithoutYttria", excludingYttria.reported_treo_members.join(" + "));
    for (const witness of excludingYttria.witnesses) append("sourceStatement", `${witness.locator} · ${witness.quote}`);
  }
  const heavyMineral = entry.metadata?.heavy_mineral_conversion;
  if (heavyMineral) {
    append("convertedHeavyMineral", [heavyMineral.formula, `${heavyMineral.normalized_decimal} ${heavyMineral.grade_unit}`].join(" · "));
    for (const span of [heavyMineral.grade_value, heavyMineral.hm_value]) append("sourceStatement", `${span.locator} · ${span.text}`);
  }
  const reaffirmation = entry.metadata?.reaffirmed_estimate_evidence;
  if (reaffirmation) {
    append("reaffirmedEstimate", [reaffirmation.effective_date, reaffirmation.restatement.locator].join(" · "));
    append("sourceSha", reaffirmation.original_source_sha256, true);
    appendSource("sourceUrl", reaffirmation.original_source_url);
  }
  const primaryCutoff = entry.metadata?.reported_base_cutoff_evidence;
  if (primaryCutoff) {
    append("reportedBaseCutoff", primaryCutoff.witness.quote);
  }
  if (["GOVERNMENT_SITE_POINT", "REPRESENTATIVE_POINT_TENEMENT"].includes(entry.metadata?.evidence_type)) {
    append("datasetVersion", [entry.metadata.dataset, entry.metadata.dataset_version_date].join(" · "));
    append("nativeCrs", entry.metadata.native_crs);
    append("nativeFeature", entry.metadata.native_id);
  }
  if (entry.metadata?.evidence_type === "REPRESENTATIVE_POINT_TENEMENT") {
    append("representativeTenement", t("representativeTenementContext"));
    append("coordinateMethod", t(entry.metadata.coordinate_method));
    append("calculationCrs", entry.metadata.calculation_crs);
    for (const title of entry.metadata.tenements) {
      appendSource("tenementScopeSource", title.source_url);
      append("tenementScopeEvidence", [title.licence, title.licence_status, title.locator, title.quote]);
      append("scopeReferenceSha", title.source_sha256, true);
    }
  }
  append("inputs", entry.input_observation_ids ?? entry.observation_ids);
  append("observationId", entry.observation_id, true);
  append("temporal", entry.temporal_decision_id, true);
  append("registry", entry.registry_sha256, true);
  append("projection", entry.projection_policy_sha256 ?? entry.policy_sha256, true);
  append("reportingRole", entry.reporting_role && t(entry.reporting_role));
  append("publicationDate", entry.publication_date);
  append("captureSha", entry.source_capture_sha256, true);
  append("displayContract", entry.display_contract, true);
  append("fieldVersion", entry.field_version);
  append("displayContext", entry.context && Object.keys(entry.context).length ? entry.context : null);
  append("sourceQuote", entry.metadata?.source_attribution_quote);
  if (entry.evidence_state === "VALIDATED_DESCRIPTIVE") {
    append("attributeRole", entry.metadata?.attribute_role);
    append("sourceStatement", entry.metadata?.native_value);
    if (!entry.publication_date) append("publicationDate", entry.metadata?.publication_date);
    append("eventDate", entry.metadata?.event_date_token);
    append("attributePolicy", entry.metadata?.policy_sha256, true);
    appendSource("scopeReferenceSource", entry.metadata?.scope_reference_url);
    append("scopeReferenceSha", entry.metadata?.scope_reference_sha256, true);
    append("scopeReferenceLocator", entry.metadata?.scope_reference_locator);
    appendSource("issuerIndex", entry.metadata?.issuer_index_url);
    append("issuerIndexSha", entry.metadata?.issuer_index_sha256, true);
    append("issuerIndexDocument", entry.metadata?.issuer_index_document_key);
  }
  if (entry.metadata?.evidence_type === "RESOURCE_APPLICABILITY_DECISION_16") {
    append("sourceQuote", entry.metadata.applicability_quote);
    append("publicationDate", entry.metadata.applicability_public_on);
    appendSource("issuerIndex", entry.metadata.issuer_index_url);
    append("issuerIndexSha", entry.metadata.issuer_index_sha256, true);
  }
  return details;
}

export function displayEvidence(records, cell, column, t, status, contractSha) {
  const container = node("div", null, "display-evidence");
  for (const fact of records) {
    const pages = [...fact.locator.matchAll(/\b(?:physical (?:pdf )?|pdf )?page\s+([1-9]\d*)\b/gi)];
    const page = pages.length === 1 ? Number(pages[0][1]) : null;
    const entry = {
      ...fact, raw_value: fact.raw_token, physical_page: page, evidence_state: fact.state ? t(fact.state) : t("SOURCE_REPORTED_DISPLAY"),
      reporting_role: fact.data_role, display_contract: contractSha, field_version: column.definition?.version,
      publication_date: fact.publication_date || t("missing"),
    };
    container.append(evidenceDetails(entry, {...cell, value: fact.value ?? cell.value}, t, status));
  }
  if (!records.length) container.append(node("p", status));
  return container;
}

function coordinates([x, y], canvas) {
  return [41 + (x - 108) * (canvas.width - 82) / 49, 36 + (-9 - y) * (canvas.height - 72) / 37];
}

export function renderMap(canvas, outline, geographic, coverage, side, names, t, openPoint, totalPoints) {
  const ctx = canvas.getContext("2d");
  if (ctx) {
    ctx.fillStyle = "#e8f2ef";
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.strokeStyle = "#ccded7";
    ctx.lineWidth = 1;
    for (let X = 60; X < canvas.width; X += 90) {
      ctx.beginPath(); ctx.moveTo(X, 22); ctx.lineTo(X, canvas.height - 22); ctx.stroke();
    }
    for (let Y = 40; Y < canvas.height; Y += 64) {
      ctx.beginPath(); ctx.moveTo(26, Y); ctx.lineTo(canvas.width - 26, Y); ctx.stroke();
    }
    ctx.fillStyle = "#b6d1c1";
    ctx.strokeStyle = "#6f9a86";
    ctx.lineWidth = 1.25;
    for (const polygon of outline?.geometry?.coordinates ?? []) {
      ctx.beginPath();
      for (const ring of polygon) {
        for (const [i, point] of ring.entries()) {
          const [x, y] = coordinates(point, canvas);
          if (i === 0) ctx.moveTo(x, y);
          else ctx.lineTo(x, y);
        }
        ctx.closePath();
      }
      ctx.fill("evenodd"); ctx.stroke();
    }
    for (const point of geographic.features) {
      const [x, y] = coordinates(point.geometry.coordinates, canvas);
      const representative = point.properties.geometry_role === "REPRESENTATIVE_POINT_TENEMENT";
      ctx.beginPath();
      if (representative) {
        ctx.moveTo(x, y - 7); ctx.lineTo(x + 7, y); ctx.lineTo(x, y + 7); ctx.lineTo(x - 7, y); ctx.closePath();
      } else ctx.arc(x, y, 6, 0, 2 * Math.PI);
      ctx.fillStyle = representative ? "#9c6011" : "#134c40"; ctx.fill();
      ctx.strokeStyle = "#fff"; ctx.lineWidth = 2; ctx.stroke();
    }
  }

  const projects = new Set(geographic.features.map(feature => feature.properties.project_id)).size;
  canvas.setAttribute("aria-label", `${t("mapPoints")} ${projects} / ${coverage.projects}`);
  side.replaceChildren(
    node("h3", projects ? t("mapPoints") : t(totalPoints ? "noFilteredPoints" : "noPoints")),
    node("p", `${projects} / ${coverage.projects} · ${t("mapPoints")}`),
    node("p", t("mapLimits")),
    node("p", t("baseMap")),
  );
  if (projects) {
    const list = node("ul");
    for (const point of geographic.features) {
      const id = point.properties.project_id;
      const representative = point.properties.geometry_role === "REPRESENTATIVE_POINT_TENEMENT";
      const button = node("button", names(id), "button secondary");
      button.type = "button";
      if (representative) button.append(node("span", t("representativeTenement"), "reported-census-badge"));
      button.addEventListener("click", () => openPoint(id));
      const item = node("li");
      item.append(button);
      list.append(item);
    }
    side.insertBefore(list, side.children[2]);
  }
}

function pointRanks(panel, names) {
  const rows = [];
  for (const [scenario, methods] of Object.entries(panel.point_rankings ?? {})) {
    for (const [method, projects] of Object.entries(methods)) {
      for (const [id, result] of Object.entries(projects).sort((a, b) => a[1].rank - b[1].rank)) {
        rows.push([scenario, method, result.rank, names(id), result.score]);
      }
    }
  }
  return rows;
}

function sensitivityRows(panel, names) {
  const rows = [];
  for (const [scenario, variants] of Object.entries(panel.leave_one_out ?? {})) {
    for (const variant of variants) {
      for (const [id, result] of Object.entries(variant.projects ?? {})) {
        rows.push([scenario, variant.removed, names(id), result.rank, result.rank_change]);
      }
    }
  }
  return rows;
}

function decisionAnnex(annex, panel, t) {
  const panelPrefix = `/panels/${panel.id}/`;
  const entries = annex.rows.filter(row => row.metric.startsWith(panelPrefix) || !row.metric.startsWith("/panels/"));
  const columns = annex.columns.map(column => {
    const label = t(`r1_${column.id}`);
    return label === `r1_${column.id}` ? column.excludes.join(" + ") || column.id : label;
  });
  const rows = entries.map(row => [
    row.metric.startsWith(panelPrefix) ? row.metric.slice(panelPrefix.length) : row.metric.slice(1),
    ...row.values.map(value => value ?? "—"),
  ]);
  const details = node("details");
  details.id = "r1-annex";
  details.append(node("summary", t("r1Annex")), makeTable([t("r1Metric"), ...columns], rows));
  return details;
}

export function renderDecision(detail, panel, names, t, annex) {
  detail.replaceChildren();
  if (!panel) return;
  detail.append(node("h3", `${t("cohort")} ${panel.eligible_count} · ${t("minimum")} ${panel.minimum_cohort}`));
  if (panel.status !== "PASS") {
    detail.append(node("p", `${t("insufficient")} · ${panel.status}`));
  } else {
    const rankings = pointRanks(panel, names);
    if (rankings.length) detail.append(makeTable(
      ["scenario", "method", "rank", "project", "score"].map(t), rankings,
    ));
    const weights = Object.entries(panel.scenario_weights ?? {}).map(([scenario, codes]) => [
      scenario, Object.entries(codes).map(([criterion, weight]) => `${criterion} = ${weight}`).join(" · "),
    ]);
    if (weights.length) detail.append(node("h3", t("weights")), makeTable(["scenario", "weights"].map(t), weights));
    const sensitive = sensitivityRows(panel, names);
    detail.append(node("h3", t("sensitivity")));
    detail.append(sensitive.length ? makeTable(
      ["scenario", "removed", "project", "rank", "rankChange"].map(t), sensitive,
    ) : node("p", t("noSensitivity")));
  }
  if (annex) detail.append(decisionAnnex(annex, panel, t));
  detail.append(node("p", t("legacyT1")), node("p", t("shadowT1")));
}
