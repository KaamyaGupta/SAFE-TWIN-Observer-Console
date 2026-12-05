/* ==========================================================================
   SAFE-TWIN | Observer Console — Interactive Simulation & Conformance UI
   All displayed counts, hashes, file trees, policy verdicts and reports come
   directly from the Python Observer backend (/api/simulation/*).
   ========================================================================== */

"use strict";

const $ = (id) => document.getElementById(id);

const STAGE_META = {
  ready: {
    simStatus: "Ready",
    simSub: "Step 1: Capture initial snapshot",
    simTone: "idle",
    snapStatus: "No snapshot",
    snapSub: "Baseline not captured",
    banner: "Temporary workspace ready — capture initial snapshot to begin.",
    bannerTone: "idle",
  },
  initial_captured: {
    simStatus: "Baseline Captured",
    simSub: "Step 2: Run simulated agent action",
    simTone: "active",
    snapStatus: "Initial captured",
    snapSub: "Awaiting post-action snapshot",
    banner: "Step 1/4 complete — Baseline snapshot captured.",
    bannerTone: "idle",
  },
  action_executed: {
    simStatus: "Action Executed",
    simSub: "Step 3: Capture final snapshot",
    simTone: "active",
    snapStatus: "Initial captured",
    snapSub: "Workspace modified; capture final snapshot",
    banner: "Step 2/4 complete — Simulated agent operations executed in temp workspace.",
    bannerTone: "idle",
  },
  final_captured: {
    simStatus: "Snapshots Ready",
    simSub: "Step 4: Compare filesystem states",
    simTone: "active",
    snapStatus: "Both captured",
    snapSub: "Initial & final snapshots verified",
    banner: "Step 3/4 complete — Final snapshot captured. Ready to compare states.",
    bannerTone: "idle",
  },
  compared: {
    simStatus: "Complete",
    simSub: "All 4 observation steps finished",
    simTone: "complete",
    snapStatus: "Compared",
    snapSub: "Before & after digests evaluated",
    banner: "Observation complete — Change detection & policy evaluation finished.",
    bannerTone: "complete",
  },
};

const STEP_CONFIG = [
  {
    key: "initial",
    btnId: "btn-step-initial",
    readyStage: "ready",
    endpoint: "/api/simulation/snapshot/initial",
    loadingMsg: "Scanning temporary workspace and hashing files for initial snapshot…",
    defaultTitle: "Initial snapshot captured",
    defaultDesc: "Record relative path, byte size and SHA-256 digest of baseline files",
  },
  {
    key: "action",
    btnId: "btn-step-action",
    readyStage: "initial_captured",
    endpoint: "/api/simulation/action",
    loadingMsg: "Executing simulated agent action inside temporary workspace…",
    defaultTitle: "Simulated agent action executed",
    defaultDesc: "Execute declared agent operations inside isolated temp sandbox",
  },
  {
    key: "final",
    btnId: "btn-step-final",
    readyStage: "action_executed",
    endpoint: "/api/simulation/snapshot/final",
    loadingMsg: "Scanning temporary workspace and hashing files for final snapshot…",
    defaultTitle: "Final snapshot captured",
    defaultDesc: "Record post-execution filesystem state and SHA-256 digests",
  },
  {
    key: "compare",
    btnId: "btn-step-compare",
    readyStage: "final_captured",
    endpoint: "/api/simulation/compare",
    loadingMsg: "Running Python Observer comparator and counterfactual policy check…",
    defaultTitle: "Filesystem states & policy compared",
    defaultDesc: "Classify changes and verify conformance against declared agent scope",
  },
];

const VERDICT_LABELS = {
  expected: "EXPECTED",
  unexpected: "UNEXPECTED",
  protected_violation: "PROTECTED BREACH",
};

let currentState = null;
let busyStepKey = null;

/* ---------- Formatting helpers ---------- */
function formatTime(isoString) {
  if (!isoString) return "--:--:--";
  const d = new Date(isoString);
  if (Number.isNaN(d.getTime())) return isoString;
  return d.toLocaleTimeString([], { hour12: false });
}

function formatBytes(bytes) {
  if (bytes === null || bytes === undefined) return "—";
  if (bytes < 1024) return `${bytes} B`;
  return `${(bytes / 1024).toFixed(1)} KiB`;
}

function shortHash(hex) {
  if (!hex) return "—";
  return `${hex.slice(0, 10)}…${hex.slice(-6)}`;
}

/* ---------- Header health ---------- */
async function checkHealth() {
  const pill = $("env-pill");
  const label = $("env-label");
  try {
    const res = await fetch("/api/health", { cache: "no-store" });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    pill.dataset.state = "online";
    label.textContent = `${String(data.environment).toUpperCase()} ENVIRONMENT`;
    if (data.version) $("app-version").textContent = `v${data.version}`;
  } catch (_err) {
    pill.dataset.state = "offline";
    label.textContent = "BACKEND UNREACHABLE";
  }
}

/* ---------- Status banner ---------- */
function setBanner(message, tone = "idle") {
  const banner = $("op-banner");
  banner.dataset.tone = tone;
  $("op-spinner").hidden = tone !== "loading";
  $("op-message").textContent = message;
}

/* ---------- Policy Strip ---------- */
function renderPolicyStrip(state) {
  const p = state.policy;
  if (!p) return;
  const parts = [];
  (p.expected_created || []).forEach((f) => parts.push(`+${f}`));
  (p.expected_modified || []).forEach((f) => parts.push(`~${f}`));
  (p.expected_deleted || []).forEach((f) => parts.push(`-${f}`));
  $("policy-expected").textContent = `Expected: ${parts.join(" · ") || "none"}`;
  $("policy-protected").textContent =
    `Protected (Immutable): ${(p.protected_paths || []).join(", ") || "none"}`;
}

/* ---------- Overview & Controls ---------- */
function renderOverview(state) {
  const meta = STAGE_META[state.stage] || STAGE_META.ready;

  const simEl = $("stat-sim-status");
  simEl.textContent = busyStepKey ? "Running…" : meta.simStatus;
  simEl.dataset.tone = busyStepKey ? "active" : meta.simTone;
  $("stat-sim-sub").textContent = meta.simSub;

  $("stat-snapshot").textContent = meta.snapStatus;
  $("stat-snapshot-sub").textContent = meta.snapSub;

  const tl = state.timeline;
  let observedFiles = 0;
  if (tl.final && tl.final.done) {
    observedFiles = tl.final.file_count;
  } else if (tl.initial && tl.initial.done) {
    observedFiles = tl.initial.file_count;
  }
  $("stat-files").textContent = String(observedFiles);
  $("stat-workspace-name").textContent = `temp/${state.workspace_name}`;

  const verdictEl = $("stat-last");
  if (state.conformance && tl.compare && tl.compare.done) {
    const conf = state.conformance;
    if (conf.is_conformant) {
      verdictEl.textContent = "CONFORMANT";
      verdictEl.dataset.tone = "complete";
      $("stat-last-time").textContent =
        `0 unexpected · ${tl.compare.observation_id}`;
    } else {
      verdictEl.textContent = `VIOLATION (${conf.unexpected_count})`;
      verdictEl.dataset.tone = "violation";
      $("stat-last-time").textContent =
        `${conf.protected_violation_count} protected breach · ${tl.compare.observation_id}`;
    }
  } else {
    verdictEl.textContent = "Awaiting run";
    verdictEl.dataset.tone = "idle";
    $("stat-last-time").textContent = "--:--:--";
  }
}

function renderControls(state) {
  const isBusy = busyStepKey !== null;

  STEP_CONFIG.forEach((cfg, index) => {
    const btn = $(cfg.btnId);
    const stepData = state.timeline[cfg.key];
    const isDone = Boolean(stepData && stepData.done);
    const isReady = state.stage === cfg.readyStage;
    const numEl = btn.querySelector(".step-num");

    if (busyStepKey === cfg.key) {
      btn.disabled = true;
      btn.dataset.stepState = "busy";
      numEl.textContent = "…";
    } else if (isDone) {
      btn.disabled = true;
      btn.dataset.stepState = "done";
      numEl.textContent = "✓";
    } else if (isReady && !isBusy) {
      btn.disabled = false;
      btn.dataset.stepState = "ready";
      numEl.textContent = String(index + 1);
    } else {
      btn.disabled = true;
      btn.dataset.stepState = "locked";
      numEl.textContent = String(index + 1);
    }
  });

  const scenarioSelect = $("scenario-select");
  if (state.scenario) {
    scenarioSelect.value = state.scenario;
  }
  const canSwitchScenario =
    !isBusy && (state.stage === "ready" || state.stage === "initial_captured");
  scenarioSelect.disabled = !canSwitchScenario;

  $("btn-reset").disabled = isBusy;
}

/* ---------- Workspace Explorer ---------- */
function renderTree(state) {
  const root = $("workspace-tree");
  root.innerHTML = "";

  $("explorer-workspace-label").textContent = `temp/${state.workspace_name}`;
  const fileWord = state.live_file_count === 1 ? "file" : "files";
  $("explorer-meta").textContent = `${state.live_file_count} ${fileWord} on disk`;

  const changeByPath = {};
  if (state.comparison && Array.isArray(state.comparison.changes)) {
    state.comparison.changes.forEach((c) => {
      changeByPath[c.path] = c.change_type;
    });
  }
  const protectedSet = new Set((state.policy && state.policy.protected_paths) || []);

  const nodes = state.tree || [];
  $("tree-empty").hidden = nodes.length > 0;
  nodes.forEach((n) => root.appendChild(buildTreeNode(n, changeByPath, protectedSet)));
}

function buildTreeNode(node, changeByPath, protectedSet) {
  const li = document.createElement("li");
  const isDir = node.type === "directory";

  const row = document.createElement("div");
  row.className = "tree-node" + (isDir ? " is-dir" : "");

  const left = document.createElement("span");
  left.className = "tree-left";
  left.textContent = isDir ? `${node.name}/` : node.name;
  row.appendChild(left);

  if (!isDir) {
    const right = document.createElement("span");
    right.className = "tree-right";

    if (protectedSet.has(node.path)) {
      const pTag = document.createElement("span");
      pTag.className = "protected-tag";
      pTag.textContent = "PROTECTED";
      right.appendChild(pTag);
    }

    const changeType = changeByPath[node.path];
    if (changeType && changeType !== "unchanged") {
      const pill = document.createElement("span");
      pill.className = "tree-pill";
      pill.dataset.type = changeType;
      pill.textContent = changeType.toUpperCase();
      right.appendChild(pill);
    }

    const sizeEl = document.createElement("span");
    sizeEl.className = "tree-size tabular";
    sizeEl.textContent = formatBytes(node.size_bytes);
    right.appendChild(sizeEl);

    row.appendChild(right);
  }

  li.appendChild(row);

  if (isDir && node.children && node.children.length) {
    const ul = document.createElement("ul");
    node.children.forEach((child) =>
      ul.appendChild(buildTreeNode(child, changeByPath, protectedSet))
    );
    li.appendChild(ul);
  }
  return li;
}

/* ---------- Observation Timeline ---------- */
function renderTimeline(state) {
  const list = $("timeline");
  list.innerHTML = "";
  let doneCount = 0;

  STEP_CONFIG.forEach((cfg) => {
    const stepInfo = state.timeline[cfg.key] || { done: false };
    let visualState = "pending";
    if (busyStepKey === cfg.key) {
      visualState = "loading";
    } else if (stepInfo.done) {
      visualState = "done";
      doneCount += 1;
    } else if (state.stage === cfg.readyStage) {
      visualState = "active";
    }

    let desc = cfg.defaultDesc;
    if (stepInfo.done) {
      if (cfg.key === "initial" || cfg.key === "final") {
        desc = `Recorded ${stepInfo.file_count} files (${formatBytes(stepInfo.total_bytes)})`;
      } else if (cfg.key === "action" && stepInfo.operations.length) {
        const profile = stepInfo.scenario === "drift" ? "[Drift Profile] " : "[Compliant Profile] ";
        desc = profile + stepInfo.operations.slice(0, 3).join(" · ");
      } else if (cfg.key === "compare" && state.comparison && state.conformance) {
        const s = state.comparison.summary;
        const c = state.conformance;
        desc =
          `Created: ${s.created} · Deleted: ${s.deleted} · Modified: ${s.modified} · ` +
          `Unchanged: ${s.unchanged} — Unexpected: ${c.unexpected_count}`;
      }
    }

    const li = document.createElement("li");
    li.className = "timeline-step";
    li.dataset.state = visualState;
    li.innerHTML = `
      <span class="timeline-marker" aria-hidden="true"></span>
      <div>
        <div class="timeline-title"></div>
        <div class="timeline-desc"></div>
      </div>
      <span class="timeline-time"></span>`;
    li.querySelector(".timeline-title").textContent = cfg.defaultTitle;
    li.querySelector(".timeline-desc").textContent = desc;
    li.querySelector(".timeline-time").textContent = formatTime(stepInfo.timestamp);
    list.appendChild(li);
  });

  $("timeline-progress").textContent = `${doneCount} / ${STEP_CONFIG.length} steps`;
}

/* ---------- Change Summary ---------- */
function renderSummary(state) {
  const summary = state.comparison ? state.comparison.summary : null;
  ["created", "deleted", "modified", "unchanged"].forEach((key) => {
    $(`count-${key}`).textContent = summary ? String(summary[key]) : "0";
  });

  if (summary && state.conformance) {
    const total = summary.created + summary.deleted + summary.modified + summary.unchanged;
    const unexp = state.conformance.unexpected_count;
    $("summary-meta").textContent =
      unexp === 0
        ? `${total} paths evaluated · All expected`
        : `${total} paths evaluated · ${unexp} unexpected`;
  } else {
    $("summary-meta").textContent = "Awaiting comparison";
  }
}

/* ---------- Observation Results ---------- */
function formatSizeEvidence(change) {
  if (change.change_type === "created" && change.after) {
    return `— → ${formatBytes(change.after.size_bytes)}`;
  }
  if (change.change_type === "deleted" && change.before) {
    return `${formatBytes(change.before.size_bytes)} → —`;
  }
  if (change.before && change.after) {
    const delta = change.size_delta;
    const sign = delta > 0 ? `+${delta} B` : delta < 0 ? `${delta} B` : "0 B";
    return `${formatBytes(change.before.size_bytes)} → ${formatBytes(change.after.size_bytes)} (${sign})`;
  }
  return "—";
}

function renderResults(state) {
  const body = $("results-body");
  const filterSelect = $("results-filter");
  body.innerHTML = "";

  if (!state.comparison) {
    filterSelect.disabled = true;
    filterSelect.value = "all";
    body.innerHTML =
      `<tr class="row-empty"><td colspan="5">` +
      `No observation results yet. Complete steps 1–4 to compare filesystem snapshots.` +
      `</td></tr>`;
    return;
  }

  filterSelect.disabled = false;
  const activeFilter = filterSelect.value || "all";

  const findingByPath = {};
  if (state.conformance && Array.isArray(state.conformance.findings)) {
    state.conformance.findings.forEach((f) => {
      findingByPath[f.path] = f;
    });
  }
  const protectedSet = new Set((state.policy && state.policy.protected_paths) || []);

  const allChanges = state.comparison.changes;
  const filtered = allChanges.filter((c) => {
    if (activeFilter === "all") return true;
    if (activeFilter === "unexpected") {
      const f = findingByPath[c.path];
      return Boolean(f && f.is_unexpected);
    }
    return c.change_type === activeFilter;
  });

  if (!filtered.length) {
    body.innerHTML =
      `<tr class="row-empty"><td colspan="5">` +
      `No files match the selected filter.` +
      `</td></tr>`;
    return;
  }

  filtered.forEach((change) => {
    const finding = findingByPath[change.path];
    const isUnexpected = Boolean(finding && finding.is_unexpected);

    const tr = document.createElement("tr");
    if (isUnexpected) tr.className = "row-violation";

    const tdPath = document.createElement("td");
    const pathWrap = document.createElement("div");
    pathWrap.className = "cell-path";
    const pathText = document.createElement("span");
    pathText.textContent = change.path;
    pathWrap.appendChild(pathText);
    if (protectedSet.has(change.path)) {
      const pTag = document.createElement("span");
      pTag.className = "protected-tag";
      pTag.textContent = "PROTECTED";
      pathWrap.appendChild(pTag);
    }
    tdPath.appendChild(pathWrap);

    const tdType = document.createElement("td");
    const badge = document.createElement("span");
    badge.className = "badge";
    badge.dataset.type = change.change_type;
    badge.textContent = change.change_type.toUpperCase();
    tdType.appendChild(badge);

    const tdVerdict = document.createElement("td");
    if (finding) {
      const vBadge = document.createElement("span");
      vBadge.className = "verdict-badge";
      vBadge.dataset.verdict = finding.verdict;
      vBadge.textContent = VERDICT_LABELS[finding.verdict] || finding.verdict.toUpperCase();
      tdVerdict.appendChild(vBadge);
    } else {
      tdVerdict.textContent = "—";
    }

    const tdSize = document.createElement("td");
    tdSize.className = "cell-size tabular";
    tdSize.textContent = formatSizeEvidence(change);

    const tdHash = document.createElement("td");
    tdHash.className = "cell-evidence";
    const beforeHex = change.before ? change.before.sha256 : null;
    const afterHex = change.after ? change.after.sha256 : null;
    if (change.change_type === "unchanged" && beforeHex) {
      const sameSpan = document.createElement("span");
      sameSpan.textContent = `${shortHash(beforeHex)} (identical)`;
      sameSpan.title = beforeHex;
      tdHash.appendChild(sameSpan);
    } else {
      const spanBefore = document.createElement("span");
      spanBefore.textContent = shortHash(beforeHex);
      if (beforeHex) spanBefore.title = `Before: ${beforeHex}`;

      const arrow = document.createElement("span");
      arrow.className = "hash-arrow";
      arrow.textContent = "→";

      const spanAfter = document.createElement("span");
      spanAfter.textContent = shortHash(afterHex);
      if (afterHex) spanAfter.title = `After: ${afterHex}`;

      tdHash.append(spanBefore, arrow, spanAfter);
    }

    if (finding && finding.reason) {
      const reasonEl = document.createElement("span");
      reasonEl.className = "reason-sub";
      reasonEl.textContent = finding.reason;
      tdHash.appendChild(reasonEl);
    }

    tr.append(tdPath, tdType, tdVerdict, tdSize, tdHash);
    body.appendChild(tr);
  });
}

/* ---------- Report Preview ---------- */
function renderReport(state) {
  const report = state.report || {};
  $("report-preview").innerHTML = highlightJson(JSON.stringify(report, null, 2));

  const hasComparison = Boolean(state.comparison);
  const isBusy = busyStepKey !== null;
  $("btn-save-report").disabled = !hasComparison || isBusy;
  $("btn-copy").disabled = !hasComparison;
  $("btn-download").disabled = !hasComparison;

  const obsId = report.observation_id;
  if (state.saved_report_file) {
    $("report-filename").textContent = `Saved: ${state.saved_report_file}`;
  } else {
    $("report-filename").textContent = obsId ? `${obsId}.json` : "observation_report.json";
  }
}

function highlightJson(json) {
  const escaped = json.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  return escaped.replace(
    /("(?:\\.|[^"\\])*")(\s*:)?|\b(true|false|null)\b|-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?/g,
    (match, str, colon, literal) => {
      if (str) {
        return colon
          ? `<span class="json-key">${str}</span>${colon}`
          : `<span class="json-string">${str}</span>`;
      }
      if (literal) return `<span class="json-literal">${literal}</span>`;
      return `<span class="json-number">${match}</span>`;
    }
  );
}

/* ---------- Render all ---------- */
function renderAll(state, customBanner = null) {
  currentState = state;
  renderPolicyStrip(state);
  renderOverview(state);
  renderControls(state);
  renderTree(state);
  renderTimeline(state);
  renderSummary(state);
  renderResults(state);
  renderReport(state);

  if (customBanner) {
    setBanner(customBanner.message, customBanner.tone);
  } else if (!busyStepKey) {
    const meta = STAGE_META[state.stage] || STAGE_META.ready;
    setBanner(meta.banner, meta.bannerTone);
  }
}

/* ---------- API calls ---------- */
async function invokeEndpoint(endpoint, stepKey, loadingMsg, customSuccessBuilder = null) {
  if (busyStepKey !== null) return;
  busyStepKey = stepKey;
  if (currentState) {
    renderOverview(currentState);
    renderControls(currentState);
    renderTimeline(currentState);
    renderReport(currentState);
  }
  setBanner(loadingMsg, "loading");

  try {
    const res = await fetch(endpoint, {
      method: "POST",
      headers: { "Accept": "application/json" },
    });
    const payload = await res.json();
    if (!res.ok) {
      throw new Error(payload.detail || `Request failed (HTTP ${res.status})`);
    }
    busyStepKey = null;
    const customBanner = customSuccessBuilder ? customSuccessBuilder(payload) : null;
    renderAll(payload, customBanner);
  } catch (err) {
    busyStepKey = null;
    if (currentState) {
      renderOverview(currentState);
      renderControls(currentState);
      renderTimeline(currentState);
      renderReport(currentState);
    }
    setBanner(`Error: ${err.message}`, "error");
  }
}

async function loadInitialState() {
  try {
    const res = await fetch("/api/simulation/state", { cache: "no-store" });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const state = await res.json();
    renderAll(state);
  } catch (err) {
    setBanner(`Failed to load simulation workspace: ${err.message}`, "error");
  }
}

/* ---------- Event wiring ---------- */
function bindEvents() {
  STEP_CONFIG.forEach((cfg) => {
    $(cfg.btnId).addEventListener("click", () => {
      invokeEndpoint(cfg.endpoint, cfg.key, cfg.loadingMsg, (state) => {
        if (cfg.key === "compare" && state.comparison && state.conformance) {
          const conf = state.conformance;
          if (conf.is_conformant) {
            return {
              message:
                `CONFORMANT — All observed changes match declared agent scope (0 unexpected).`,
              tone: "complete",
            };
          }
          return {
            message:
              `POLICY VIOLATION — ${conf.unexpected_count} unexpected change(s) detected ` +
              `(${conf.protected_violation_count} protected file breach).`,
            tone: "error",
          };
        }
        return null;
      });
    });
  });

  $("scenario-select").addEventListener("change", (ev) => {
    const chosen = ev.target.value;
    invokeEndpoint(
      `/api/simulation/scenario?scenario=${encodeURIComponent(chosen)}`,
      "scenario",
      "Updating agent simulation profile…",
      (state) => ({
        message:
          state.scenario === "drift"
            ? "Profile set to Side-Effect Drift — Step 2 will simulate unauthorized file tampering."
            : "Profile set to Compliant — Step 2 will stay strictly within declared scope.",
        tone: "idle",
      })
    );
  });

  $("btn-reset").addEventListener("click", () => {
    $("results-filter").value = "all";
    const chosen = $("scenario-select").value || "nominal";
    invokeEndpoint(
      `/api/simulation/reset?scenario=${encodeURIComponent(chosen)}`,
      "reset",
      "Discarding previous sandbox and seeding fresh temporary workspace…",
      (state) => ({
        message: `Workspace reset — Clean sandbox temp/${state.workspace_name} ready.`,
        tone: "idle",
      })
    );
  });

  $("results-filter").addEventListener("change", () => {
    if (currentState) renderResults(currentState);
  });

  $("btn-save-report").addEventListener("click", () => {
    invokeEndpoint(
      "/api/simulation/report/save",
      "save_report",
      "Writing structured JSON report to reports/ directory…",
      (state) => ({
        message: `Report saved to ${state.saved_report_file}`,
        tone: "complete",
      })
    );
  });

  $("btn-copy").addEventListener("click", async () => {
    if (!currentState || !currentState.report) return;
    const text = JSON.stringify(currentState.report, null, 2);
    try {
      await navigator.clipboard.writeText(text);
      const btn = $("btn-copy");
      const prev = btn.textContent;
      btn.textContent = "Copied";
      setTimeout(() => { btn.textContent = prev; }, 1400);
    } catch (_err) {
      setBanner("Clipboard access unavailable in this browser context.", "error");
    }
  });

  $("btn-download").addEventListener("click", () => {
    if (!currentState || !currentState.report) return;
    const text = JSON.stringify(currentState.report, null, 2);
    const blob = new Blob([text], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    const obsId = currentState.report.observation_id;
    a.download = obsId ? `${obsId}.json` : "observation_report.json";
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  });
}

document.addEventListener("DOMContentLoaded", () => {
  bindEvents();
  checkHealth();
  loadInitialState();
});
