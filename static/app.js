"use strict";

const $ = (selector) => document.querySelector(selector);
const viewNames = ["screen", "sources", "registry", "evaluation"];
const dateText = (value) => new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" }).format(new Date(value));
const chronology = {
  before_date: "Source published before supplied priority date",
  on_or_after_date: "Source published on or after supplied priority date",
  date_unknown: "Source publication date unavailable",
  no_claim_date: "No claim priority date supplied",
};

function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function action(text, callback) {
  const button = element("button", "quiet-button", text);
  button.type = "button";
  button.addEventListener("click", callback);
  return button;
}

function link(text, href) {
  const url = new URL(href, location.origin);
  if (!["https:", "http:"].includes(url.protocol)) return element("span", "", text);
  const anchor = element("a", "", text);
  anchor.href = url.href;
  anchor.target = "_blank";
  anchor.rel = "noopener noreferrer";
  return anchor;
}

function details(title, content) {
  const node = element("details");
  node.append(element("summary", "", title), content);
  return node;
}

function setError(node, message = "") {
  node.textContent = message;
  node.hidden = !message;
}

async function api(path, data) {
  const response = await fetch(path, data === undefined ? {} : {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data),
  });
  const payload = await response.json();
  if (!response.ok) {
    const messages = Array.isArray(payload.detail) ? payload.detail.map(({ loc, msg }) => `${loc.at(-1).replaceAll("_", " ")} · ${msg}`) : [payload.detail];
    throw new Error(messages.filter(Boolean).join(". ") || `Request failed (${response.status}).`);
  }
  return payload;
}

function download(name, data) {
  const anchor = element("a");
  const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }));
  anchor.href = url;
  anchor.download = name;
  anchor.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function showView() {
  const hash = location.hash.slice(1);
  const view = viewNames.includes(hash) ? hash : "screen";
  for (const name of viewNames) {
    $(`#${name}`).hidden = name !== view;
    const tab = $(`[data-view="${name}"]`);
    if (name === view) tab.setAttribute("aria-current", "page");
    else tab.removeAttribute("aria-current");
  }
  if (view === "sources") loadCollection("source");
  if (view === "registry") loadCollection("finding");
}

function clearSelection() {
  $("#selected-case").hidden = true;
  document.querySelectorAll(".case-button").forEach((button) => button.setAttribute("aria-pressed", "false"));
}

function loadExample(example, button) {
  clearSelection();
  $("#claim").value = example.claim;
  $("#patent-id").value = example.patent_id;
  $("#priority-date").value = example.priority_date || "";
  button.setAttribute("aria-pressed", "true");
  const note = $("#selected-case");
  note.replaceChildren(document.createTextNode(example.note));
  if (example.patent_url) note.append(link(example.claim_locator, example.patent_url));
  if (example.context_url) note.append(link("Case record", example.context_url));
  note.hidden = false;
  setError($("#screen-error"));
}

function renderExamples(examples) {
  const list = $("#case-list");
  list.replaceChildren();
  const more = element("div");
  for (const [i, example] of examples.entries()) {
    const button = element("button", "case-button");
    button.type = "button";
    button.setAttribute("aria-pressed", "false");
    const arrow = element("span", "", "↗");
    arrow.setAttribute("aria-hidden", "true");
    button.append(element("strong", "", example.title), element("small", "", example.patent_id || "Teaching example"), arrow);
    button.addEventListener("click", () => loadExample(example, button));
    (i < 4 ? list : more).append(button);
  }
  if (more.childElementCount) {
    const extra = details("More sample claims", more);
    extra.className = "more-cases";
    list.append(extra);
  }
}

function quote(label, text) {
  const box = element("blockquote");
  box.append(element("strong", "", label), document.createTextNode(text));
  return box;
}

function renderFinding({ finding, reason, evidence }) {
  const { source, chronology: time } = evidence;
  const card = element("article", "finding");
  const heading = element("div", "card-heading");
  const title = element("div");
  title.append(element("h3", "", source.title), element("p", "muted", `${source.publisher} · ${source.locator}`));
  heading.append(title, element("span", "token", finding.strength === "strong" ? "Strong overlap" : "Partial overlap"));
  const quotes = element("div", "quotes");
  const evidenceLabel = { summary: "Catalog summary", excerpt: "Source excerpt", contributed: "Contributed passage" };
  quotes.append(quote("Claim passage", finding.claim_quote), quote(evidenceLabel[source.passage_type], finding.source_quote));
  card.append(heading, quotes, element("p", "", finding.explanation));
  if (finding.missing_elements.length) {
    const gaps = element("ul");
    finding.missing_elements.forEach((item) => gaps.append(element("li", "", item)));
    card.append(details("Claim elements needing more evidence", gaps));
  }
  card.append(element("p", "muted", `${chronology[time]}. ${source.historical_context}`),
              element("p", "muted", `Verification · ${reason}`), link("Open source record ↗", source.url));
  return card;
}

function renderReport(report) {
  const target = $("#result");
  const card = element("article", "card result-card");
  const heading = element("div", "card-heading");
  const title = element("div");
  const count = report.findings.length;
  title.append(element("h2", "", "Evidence report"), element("p", "", `${report.model || "Offline demo"} · ${report.strategy}`));
  heading.append(title, element("span", "token", count ? `${count} overlap${count === 1 ? "" : "s"} for review` : "No verified overlap"));
  card.append(heading);
  if (!count) card.append(element("p", "muted", "No overlap passed verification in the available corpus."));
  else card.append(element("p", "muted", "Review these findings against the underlying records before drawing a patentability conclusion."));
  for (const message of report.warnings) card.append(element("p", "warning", message));
  report.findings.forEach((finding) => card.append(renderFinding(finding)));
  const actions = element("div", "actions");
  actions.append(action("Download JSON", () => download(`iks-report-${report.run_id}.json`, report)));
  if (report.registry) {
    actions.append(action(`Saved version ${report.registry.version}`, () => openHistory("finding", report.registry.record_id)));
  }
  card.append(actions);

  const audit = element("article", "card result-card");
  audit.append(element("h2", "", "Screening trail"));
  const list = element("ol", "trace");
  report.trace.forEach(({ agent, message }) => {
    const row = element("li");
    row.append(element("strong", "", agent), document.createTextNode(` · ${message}`));
    list.append(row);
  });
  const structured = element("div");
  if (report.extraction.english_summary) structured.append(element("p", "", report.extraction.english_summary));
  for (const [key, label] of [["subjects", "Subjects"], ["uses", "Uses"], ["limitations", "Limitations"], ["search_terms", "Search terms"]]) {
    if (report.extraction[key].length) structured.append(element("p", "muted", `${label} · ${report.extraction[key].join(", ")}`));
  }
  if (!structured.childElementCount) structured.append(element("p", "muted", "No catalog concepts were extracted."));
  audit.append(details("Agent activity", list), details("Structured claim", structured));
  const candidates = element("ul");
  report.candidates.forEach(({ source, chronology: time }) => {
    const row = element("li");
    row.append(link(source.title, source.url), document.createTextNode(` · ${chronology[time]}`));
    candidates.append(row);
  });
  if (report.candidates.length) audit.append(details(`Retrieved sources (${report.candidates.length})`, candidates));
  if (report.rejected.length) {
    const rejected = element("ul");
    report.rejected.forEach(({ finding, reason }) => rejected.append(element("li", "", `${finding.source_id} · ${reason}`)));
    audit.append(details(`Rejected citations (${report.rejected.length})`, rejected));
  }
  if (report.patents.length) {
    const patents = element("ul");
    report.patents.forEach((item) => {
      const row = element("li");
      row.append(link(`${item.patent_id} · ${item.title}`, item.url));
      if (item.publication_date) row.append(document.createTextNode(` · ${item.publication_date}`));
      patents.append(row);
    });
    audit.append(details(`Related patent records (${report.patents.length})`, patents));
  }
  target.replaceChildren(card, audit);
}

$("#analyze-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = $("#run");
  const output = $("#result");
  button.disabled = true;
  button.textContent = "Screening…";
  output.setAttribute("aria-busy", "true");
  setError($("#screen-error"));
  try {
    const report = await api("/api/analyze", {
      claim: $("#claim").value, patent_id: $("#patent-id").value, priority_date: $("#priority-date").value || null,
      mode: $("#mode").value, save: $("#save").checked, search_patents: $("#search-patents").checked,
    });
    renderReport(report);
    output.scrollIntoView({ block: "nearest" });
  } catch (error) {
    setError($("#screen-error"), error.message);
  } finally {
    button.disabled = false;
    const arrow = element("span", "", "↗");
    arrow.setAttribute("aria-hidden", "true");
    button.replaceChildren(document.createTextNode("Run screening"), arrow);
    output.setAttribute("aria-busy", "false");
  }
});

$("#clear-claim").addEventListener("click", () => {
  for (const id of ["claim", "patent-id", "priority-date"]) $(`#${id}`).value = "";
  clearSelection();
  setError($("#screen-error"));
  $("#claim").focus();
});
["claim", "patent-id", "priority-date"].forEach((id) => $(`#${id}`).addEventListener("input", clearSelection));
$("#mode").addEventListener("change", () => { $("#groq-note").hidden = $("#mode").value !== "groq"; });

async function openHistory(kind, id) {
  const dialog = $("#history-dialog");
  const content = $("#history-content");
  content.replaceChildren(element("p", "muted", "Loading history…"));
  dialog.showModal();
  try {
    const data = await api(`/api/registry/${kind}/${encodeURIComponent(id)}`);
    content.replaceChildren(element("p", data.integrity_ok ? "token" : "error", data.integrity_ok ? "Hash chain verified" : "Hash chain mismatch"));
    for (const record of data.versions) {
      const version = element("article", "version");
      version.append(element("h3", "", `Version ${record.version}`), element("p", "muted", dateText(record.created_at)),
                     element("code", "", record.hash));
      if (kind === "source") version.append(element("p", "", record.payload.passage));
      else record.payload.findings.forEach((finding) => version.append(renderFinding(finding)));
      version.append(action("Export version", () => download(`${id}-v${record.version}.json`, record)));
      content.append(version);
    }
  } catch (error) {
    content.replaceChildren(element("p", "error", error.message));
  }
}

let collectionRequest = { source: 0, finding: 0 };
async function loadCollection(kind) {
  const source = kind === "source";
  const target = $(source ? "#source-list" : "#registry-list");
  const query = $(source ? "#source-search" : "#registry-search").value;
  const request = ++collectionRequest[kind];
  target.setAttribute("aria-busy", "true");
  try {
    const records = await api(`/api/registry/${kind}?q=${encodeURIComponent(query)}`);
    if (request !== collectionRequest[kind]) return;
    const cards = records.map((record) => {
      const data = record.payload;
      const card = element("article", "card source-card");
      const title = source ? data.title : data.patent_id || `Claim ${record.record_id.slice(-8)}`;
      const context = source ? `${data.publisher} · ${data.passage_type} · ${data.language}` : `${data.findings.length} verified · ${data.model || "Offline demo"}`;
      card.append(element("h2", "", title), element("small", "", `${context} · Version ${record.version}`),
                  element("p", "", source ? data.passage : data.claim));
      const actions = element("div", "actions");
      if (source) actions.append(link("Source record ↗", data.url));
      actions.append(action("Version history", () => openHistory(kind, record.record_id)));
      card.append(actions);
      return card;
    });
    const empty = query ? "No records match this search." : "Run screening with saving enabled to add a verified finding.";
    target.replaceChildren(...(cards.length ? cards : [element("p", "muted", empty)]));
  } catch (error) {
    if (request === collectionRequest[kind]) target.replaceChildren(element("p", "error", error.message));
  } finally {
    if (request === collectionRequest[kind]) target.setAttribute("aria-busy", "false");
  }
}

for (const [selector, kind] of [["#source-search", "source"], ["#registry-search", "finding"]]) {
  let timer;
  $(selector).addEventListener("input", () => {
    clearTimeout(timer);
    timer = setTimeout(() => loadCollection(kind), 170);
  });
}
$("#open-add").addEventListener("click", () => $("#add-dialog").showModal());
$("#close-add").addEventListener("click", () => $("#add-dialog").close());
$("#close-history").addEventListener("click", () => $("#history-dialog").close());
$("#source-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const values = Object.fromEntries(new FormData(form));
  const { enrich, ...source } = values;
  source.published_on ||= null;
  $("#save-source").disabled = true;
  setError($("#source-error"));
  try {
    await api(`/api/sources?use_groq=${Boolean(enrich)}`, source);
    form.reset();
    $("#add-dialog").close();
    $("#source-search").value = "";
    loadCollection("source");
  } catch (error) {
    setError($("#source-error"), error.message);
  } finally {
    $("#save-source").disabled = false;
  }
});

function metricTable(headers, rows) {
  const wrap = element("div", "table-wrap");
  const table = element("table");
  const head = table.createTHead().insertRow();
  for (const title of headers) {
    const cell = element("th", "", title);
    cell.scope = "col";
    head.append(cell);
  }
  const body = table.createTBody();
  rows.forEach((values) => {
    const row = body.insertRow();
    values.forEach((value) => { row.insertCell().textContent = value; });
  });
  wrap.append(table);
  return wrap;
}

$("#evaluate").addEventListener("click", async (event) => {
  const button = event.currentTarget;
  const output = $("#eval-output");
  button.disabled = true;
  output.replaceChildren(element("p", "muted", "Running benchmark…"));
  try {
    const data = await api("/api/evaluation");
    const percent = (value) => value === null ? "—" : `${(value * 100).toFixed(1)}%`;
    const values = data.methods.map((method) => [method.label, percent(method.precision), percent(method.recall),
      percent(method.citation_accuracy), method.true_positives, method.false_positives, method.false_negatives]);
    output.replaceChildren(element("p", "muted", `${data.case_count} cases · Offline teaching benchmark`),
      metricTable(["Method", "Precision", "Recall", "Citation accuracy", "TP", "FP", "FN"], values),
      element("p", "muted", "Citation accuracy counts correct expected source IDs with matching claim and source passages. The offline single-pass baseline uses a heuristic. The CLI can run the Groq benchmark."),
      action("Download benchmark JSON", () => download("iks-benchmark.json", data)));
  } catch (error) {
    output.replaceChildren(element("p", "error", error.message));
  } finally {
    button.disabled = false;
  }
});

window.addEventListener("hashchange", showView);
showView();
api("/api/config").then((config) => {
  $("#connection").textContent = config.groq_configured ? "Groq configured" : "Offline demo";
  const option = $("#mode option[value='groq']");
  if (config.groq_configured) {
    option.disabled = false;
    option.textContent = `Groq · ${config.model}`;
    $("#mode").value = "groq";
    $("#groq-note").hidden = false;
    $("#enrich-option").hidden = false;
  }
  $("#epo-option").hidden = !config.epo_configured;
}).catch(() => { $("#connection").textContent = "Server unavailable"; });
api("/api/examples").then(renderExamples).catch((error) => {
  $("#case-list").replaceChildren(element("p", "error", error.message));
});
