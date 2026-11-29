// reqproof web UI — dependency-free. All dynamic text is inserted with textContent (no innerHTML).
"use strict";

const state = { spec: null, evidence: null, view: "overview" };
const $ = (sel) => document.querySelector(sel);
const TITLES = {
  overview: "Overview", analyze: "Analyze sources", requirements: "Requirements", findings: "Quality findings",
  criteria: "Stories & acceptance criteria", trace: "Traceability & evidence", runs: "Run history", rules: "Rules",
};

function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") node.className = v;
    else if (k === "style") node.style.cssText = v; // CSSOM is allowed by the strict CSP
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else node.setAttribute(k, v);
  }
  for (const c of children.flat()) {
    if (c === null || c === undefined || c === false) continue;
    node.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return node;
}
const badge = (value) => el("span", { class: `badge b-${value}` }, String(value).toUpperCase());

async function api(path, options) {
  const res = await fetch(path, options);
  if (!res.ok) {
    let detail = res.statusText;
    try { detail = (await res.json()).detail || detail; } catch (_) { /* keep status text */ }
    const err = new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
    err.status = res.status;
    throw err;
  }
  return res.json();
}

async function load() {
  try {
    const health = await api("/api/health");
    $("#version").textContent = `v${health.version}`;
    $("#workspace").textContent = `workspace: ${health.workspace}`;
  } catch (_) { /* server not reachable; views show errors */ }
  state.spec = await api("/api/spec").catch(() => null);
  state.evidence = await api("/api/evidence").catch(() => null);
  render();
}

function emptyState() { return $("#empty").content.cloneNode(true); }

function table(headers, rows) {
  return el("table", {}, el("thead", {}, el("tr", {}, headers.map((h) => el("th", {}, h)))),
    el("tbody", {}, rows.map((cells) => el("tr", {}, cells.map((c) => el("td", {}, c))))));
}

function kpi(label, value, sub) {
  return el("div", { class: "card kpi" }, el("div", { class: "label" }, label), el("div", { class: "value" }, value),
    sub ? el("div", { class: "sub" }, sub) : null);
}

// ---------------------------------------------------------------- views

function viewOverview() {
  const s = state.spec;
  if (!s) return emptyState();
  const q = s.quality || { verdict: "fail", score: 0, counts: {} };
  const ev = state.evidence;
  const must = s.requirements.filter((r) => r.priority === "must").length;
  const grid = el("div", { class: "grid" },
    kpi("Quality gate", badge(q.verdict), `score ${q.score}/100`),
    kpi("Requirements", s.requirements.length, `${must} mandatory`),
    kpi("Findings", (q.counts.error || 0) + (q.counts.warning || 0), `${q.counts.error || 0} errors · ${q.counts.warning || 0} warnings`),
    kpi("Acceptance criteria", s.acceptance_criteria.length, `${s.stories.length} user stories`),
    kpi("Evidence", ev ? badge(ev.verdict) : "—", ev ? `${ev.summary.requirements_verified}/${ev.summary.requirements} requirements verified` : "run reqproof verify"),
  );
  const pct = ev && ev.summary.requirements ? Math.round(100 * ev.summary.requirements_verified / ev.summary.requirements) : 0;
  const progress = el("div", { class: "card" }, el("h2", {}, "Verified by passing tests"),
    el("div", { class: "row" }, el("b", {}, `${pct}%`), el("span", { class: "muted" }, "of requirements have executed evidence")),
    el("div", { class: "bar" }, el("span", { style: `width:${pct}%` })));
  const sources = el("div", { class: "card" }, el("h2", {}, "Sources"),
    table(["File", "Format", "Lines", "SHA-256"], s.sources.map((x) => [el("code", {}, x.path), x.format, x.line_count, el("code", {}, x.sha256.slice(0, 16) + "…")])));
  const usage = s.usage && s.usage.length ? el("div", { class: "card" }, el("h2", {}, "LLM usage"),
    table(["Stage", "Provider", "Model", "Input tokens", "Output tokens", "Est. cost (USD)"],
      s.usage.map((u) => [u.stage, u.provider, u.model, u.input_tokens, u.output_tokens, u.estimated_cost_usd ?? "not configured"]))) : null;
  return el("div", {}, grid, progress, sources, usage);
}

function viewAnalyze() {
  const name = el("input", { type: "text", value: "notes.md", "aria-label": "Source name" });
  const text = el("textarea", { "aria-label": "Source text", placeholder: "Paste requirements, a brief, meeting notes or a transcript…" });
  const out = el("div");
  const run = async (save) => {
    out.replaceChildren(el("p", { class: "muted" }, "Analyzing…"));
    try {
      const res = await api("/api/analyze", { method: "POST", headers: { "content-type": "application/json" },
        body: JSON.stringify({ sources: [{ name: name.value || "notes.md", text: text.value }], save }) });
      const q = res.spec.quality;
      out.replaceChildren(el("div", { class: "card" },
        el("div", { class: "row" }, badge(q.verdict), el("b", {}, `score ${q.score}/100`),
          el("span", { class: "muted" }, `${res.spec.requirements.length} requirements · ${q.counts.error} errors · ${q.counts.warning} warnings`),
          save ? el("span", { class: "badge b-pass" }, "SAVED TO WORKSPACE") : el("span", { class: "note" }, "preview — not saved")),
        ...res.warnings.map((w) => el("div", { class: "note" }, w)),
        findingsList(q.findings.slice(0, 30))));
      if (save) { state.spec = res.spec; }
    } catch (e) { out.replaceChildren(el("div", { class: "error-box" }, e.message)); }
  };
  return el("div", {},
    el("div", { class: "card" }, el("h2", {}, "Analyze a source"),
      el("p", { class: "note" }, "Runs locally with the provider configured in reqproof.yaml (offline by default)."),
      el("div", { class: "toolbar" }, name), text,
      el("div", { class: "row", style: "margin-top:12px" },
        el("button", { type: "button", onclick: () => run(false) }, "Preview analysis"),
        el("button", { type: "button", class: "ghost", onclick: () => run(true) }, "Analyze & save to workspace"))),
    out);
}

function viewRequirements() {
  const s = state.spec;
  if (!s) return emptyState();
  const filter = el("input", { type: "text", placeholder: "Filter by ID, text, priority or category…", "aria-label": "Filter" });
  const body = el("div");
  const counts = {};
  for (const f of (s.quality?.findings || [])) for (const id of f.requirement_ids) counts[id] = (counts[id] || 0) + 1;
  const draw = () => {
    const term = filter.value.toLowerCase();
    const rows = s.requirements.filter((r) => !term || JSON.stringify(r).toLowerCase().includes(term));
    body.replaceChildren(table(["ID", "Priority", "Kind", "Requirement", "Source", "Findings"], rows.map((r) => [
      el("span", { class: "id" }, r.id), badge(r.priority), r.kind.replace("_", "-") + (r.category ? ` · ${r.category}` : ""),
      r.text, el("code", {}, `${r.source.file}:${r.source.line_start}`), counts[r.id] ? String(counts[r.id]) : "—"])));
  };
  filter.addEventListener("input", draw);
  draw();
  return el("div", { class: "card" }, el("div", { class: "toolbar" }, filter), body);
}

function findingsList(findings) {
  return el("div", {}, findings.map((f) => el("div", { class: `finding ${f.severity}` },
    el("div", { class: "row" }, badge(f.severity), el("code", {}, f.rule_id), el("b", {}, f.rule_name),
      el("span", { class: "muted" }, f.requirement_ids.join(", ") || "document"),
      el("span", { class: "note" }, `ISO 29148: ${f.characteristic}`)),
    el("div", {}, f.message),
    f.suggestion ? el("div", { class: "note" }, `Fix: ${f.suggestion}`) : null,
    f.question ? el("div", { class: "q" }, `Ask: ${f.question}`) : null)));
}

function viewFindings() {
  const s = state.spec;
  if (!s) return emptyState();
  const q = s.quality;
  return el("div", {},
    el("div", { class: "card" }, el("div", { class: "row" }, badge(q.verdict), el("b", {}, `Readiness score ${q.score}/100`),
      el("span", { class: "muted" }, q.missing_categories.length ? `Not addressed: ${q.missing_categories.join(", ")}` : "All checklist categories addressed"))),
    el("div", { class: "card" }, findingsList(q.findings)));
}

function gwt(ac) {
  const lines = [];
  for (const [kw, items] of [["Given", ac.given], ["When", ac.when], ["Then", ac.then]]) {
    items.forEach((item, i) => lines.push(el("div", {}, el("b", {}, i === 0 ? kw : "And"), " ", item)));
  }
  return el("div", { class: "gwt" }, lines);
}

function viewCriteria() {
  const s = state.spec;
  if (!s) return emptyState();
  const byStory = {};
  for (const ac of s.acceptance_criteria) (byStory[ac.story_id || "_"] ||= []).push(ac);
  const cards = s.stories.map((st) => el("div", { class: "card" },
    el("div", { class: "row" }, el("span", { class: "id" }, st.id), badge(st.priority), el("b", {}, st.title)),
    el("p", { class: "muted" }, `As a ${st.actor}, I want ${st.capability}${st.benefit ? `, so that ${st.benefit}` : ""}.`),
    table(["Criterion", "Scenario", "Status"], (byStory[st.id] || []).map((ac) => [
      el("span", { class: "id" }, ac.id), el("div", {}, el("b", {}, ac.title), gwt(ac)),
      ac.needs_review ? el("span", { class: "badge b-warn" }, "DRAFT") : el("span", { class: "badge b-pass" }, "REVIEWED")]))));
  if (byStory._) {
    cards.push(el("div", { class: "card" }, el("h2", {}, "Cross-cutting and quality criteria"),
      table(["Criterion", "Scenario", "Traces to"], byStory._.map((ac) => [el("span", { class: "id" }, ac.id),
        el("div", {}, el("b", {}, ac.title), gwt(ac)), ac.requirement_ids.join(", ")]))));
  }
  return el("div", {}, cards);
}

function viewTrace() {
  const ev = state.evidence;
  const upload = el("input", { type: "file", accept: ".xml", "aria-label": "JUnit XML file" });
  const msg = el("div");
  upload.addEventListener("change", async () => {
    const file = upload.files[0];
    if (!file) return;
    msg.replaceChildren(el("p", { class: "muted" }, "Importing results…"));
    try {
      state.evidence = await api("/api/verify", { method: "POST", headers: { "content-type": "application/json" },
        body: JSON.stringify({ junit_xml: await file.text() }) });
      render();
    } catch (e) { msg.replaceChildren(el("div", { class: "error-box" }, e.message)); }
  });
  const importCard = el("div", { class: "card" }, el("h2", {}, "Import test results"),
    el("p", { class: "note" }, "Upload JUnit XML produced by your test runner. The UI never executes commands; use `reqproof verify` to run tests locally."),
    upload, msg);
  if (!ev) return el("div", {}, el("div", { class: "card empty" }, el("h2", {}, "No evidence yet"),
    el("p", {}, "Run reqproof verify in the workspace, or import JUnit XML below.")), importCard);
  const mode = ev.execution.mode === "executed_by_reqproof" ? "executed by reqproof" : "imported results (not executed by reqproof)";
  const head = el("div", { class: "card" },
    el("div", { class: "row" }, badge(ev.verdict), el("b", {}, `${ev.summary.passed}/${ev.summary.tests} tests passed`),
      el("span", { class: "muted" }, `${ev.summary.criteria_verified}/${ev.summary.criteria} criteria verified · ${mode}`)),
    el("div", { class: "note" }, `commit ${ev.git_commit || "n/a"} · spec ${ev.spec_sha256.slice(0, 12)}… · results ${String(ev.results_sha256).slice(0, 12)}… · ${ev.created_at}`),
    el("ul", {}, ev.reasons.slice(0, 12).map((r) => el("li", {}, r))));
  const rows = ev.trace.map((r) => [el("span", { class: "id" }, r.id), r.kind.replace("_", " "), r.priority ? badge(r.priority) : "",
    badge(r.status), r.tests.length ? r.tests.join(", ") : (r.children.length ? `via ${r.children.join(", ")}` : "—")]);
  return el("div", {}, head, el("div", { class: "card" }, table(["ID", "Type", "Priority", "Status", "Evidence"], rows)), importCard);
}

async function viewRuns() {
  const runs = await api("/api/runs").catch(() => []);
  if (!runs.length) return el("div", { class: "card empty" }, el("h2", {}, "No runs yet"));
  return el("div", { class: "card" }, table(["Run", "Kind", "Verdict"], runs.map((r) => [el("code", {}, r.id), r.kind, r.verdict ? badge(r.verdict) : "—"])));
}

async function viewRules() {
  const rules = await api("/api/rules").catch(() => []);
  return el("div", { class: "card" }, table(["Rule", "Name", "Severity", "ISO 29148 characteristic", "Description"],
    rules.map((r) => [el("code", {}, r.id), r.name, badge(r.severity), r.characteristic, r.description])));
}

const VIEWS = { overview: viewOverview, analyze: viewAnalyze, requirements: viewRequirements, findings: viewFindings,
  criteria: viewCriteria, trace: viewTrace, runs: viewRuns, rules: viewRules };

async function render() {
  $("#title").textContent = TITLES[state.view];
  for (const a of document.querySelectorAll("#nav a")) a.classList.toggle("active", a.dataset.view === state.view);
  const content = await VIEWS[state.view]();
  $("#view").replaceChildren(content);
}

document.addEventListener("DOMContentLoaded", () => {
  for (const a of document.querySelectorAll("#nav a")) {
    a.addEventListener("click", () => { state.view = a.dataset.view; render(); });
  }
  $("#refresh").addEventListener("click", load);
  load();
});
