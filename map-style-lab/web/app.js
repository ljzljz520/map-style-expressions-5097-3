/* Map Style Lab front-end: canvas drawing, picking, traces, comparisons. */
"use strict";

const $ = (id) => document.getElementById(id);
const state = {
  render: null,
  reference: null,
  pickMode: false,
  hiddenLayers: new Set(),
  lastPick: null,
  snapshots: [],
};

const api = async (op, args = {}, method = "GET") => {
  const url = `/api/${op}`;
  const init =
    method === "POST"
      ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(args) }
      : { method: "GET" };
  if (method === "GET") {
    const qs = new URLSearchParams(Object.entries(args).filter(([, v]) => v !== undefined));
    if (qs.toString()) init.url = `${url}?${qs}`;
  }
  const response = await fetch(method === "GET" && init.url ? init.url : url, init);
  const payload = await response.json();
  if (!payload.ok) throw new Error(payload.error);
  return payload.data;
};

const setStatus = (text, isError = false) => {
  $("status").textContent = text;
  $("status").style.color = isError ? "var(--danger)" : "var(--muted)";
};

// ---------------------------------------------------------------- rendering
const SCALE = 8.2;
const ORIGIN_X = 35;
const ORIGIN_Y = 25;

function project([x, y]) {
  return [ORIGIN_X + x * SCALE, ORIGIN_Y + (100 - y) * SCALE];
}

function draw(ctx) {
  const canvas = $("map");
  ctx.clearRect(0, 0, canvas.width, canvas.height);
  if (!state.render) return;

  drawThresholdGrid(ctx, state.render);
  const placeholders = Object.fromEntries(
    state.render.placeholders.map((p) => [p.feature_id, p])
  );

  for (const feature of state.render.features) {
    if (state.hiddenLayers.has(feature.layer_id)) continue;
    const placeholder = placeholders[feature.feature_id];
    drawPlaceholder(ctx, placeholder);
    if (!feature.visible) {
      drawSuppressedMarker(ctx, feature);
      continue;
    }
    drawFeature(ctx, feature);
  }
  drawLegend(ctx);
}

function drawThresholdGrid(ctx, render) {
  ctx.save();
  ctx.font = "11px monospace";
  ctx.fillStyle = "#5b7490";
  const thresholds = render.thresholds;
  ctx.fillText(`当前桶 ${render.bucket}（阈值 ${thresholds.join(" / ")}）`, 12, 18);
  ctx.fillText(`策略：${render.strategy} · 优先级：${render.profile}`, 12, 34);
  ctx.restore();
}

function drawPlaceholder(ctx, placeholder) {
  if (!placeholder) return;
  const [cx, cy] = project([placeholder.x, placeholder.y]);
  ctx.save();
  ctx.beginPath();
  ctx.arc(cx, cy, placeholder.radius * SCALE * 0.55, 0, Math.PI * 2);
  ctx.strokeStyle = placeholder.kept
    ? placeholder.occupant_fallback
      ? "rgba(240,180,41,0.55)"
      : "rgba(74,163,255,0.45)"
    : "rgba(255,107,107,0.55)";
  ctx.setLineDash([4, 4]);
  ctx.lineWidth = 1;
  ctx.stroke();
  ctx.restore();
}

function drawSuppressedMarker(ctx, feature) {
  const [cx, cy] = project(feature.geometry);
  ctx.save();
  ctx.strokeStyle = "rgba(255,107,107,0.8)";
  ctx.lineWidth = 2;
  ctx.beginPath();
  ctx.moveTo(cx - 7, cy - 7);
  ctx.lineTo(cx + 7, cy + 7);
  ctx.moveTo(cx + 7, cy - 7);
  ctx.lineTo(cx - 7, cy + 7);
  ctx.stroke();
  ctx.fillStyle = "rgba(255,107,107,0.9)";
  ctx.font = "10px sans-serif";
  ctx.fillText("碰撞隐藏", cx + 10, cy + 4);
  ctx.restore();
}

function drawFeature(ctx, feature) {
  const [cx, cy] = project(feature.geometry);
  const style = activeStyle(feature);
  const color = style.color;
  const width = Number(style.width || 2);
  ctx.save();
  ctx.lineWidth = Math.max(1.5, width * 0.9);
  ctx.strokeStyle = color;
  ctx.fillStyle = color;

  const symbol = style.symbol || "circle";
  if (symbol === "half-circle") drawFerry(ctx, cx, cy, feature, color);
  else if (symbol === "ring") {
    ctx.beginPath();
    ctx.arc(cx, cy, 11, 0, Math.PI * 2);
    ctx.stroke();
  } else if (symbol === "diamond") {
    ctx.beginPath();
    ctx.moveTo(cx, cy - 11);
    ctx.lineTo(cx + 11, cy);
    ctx.lineTo(cx, cy + 11);
    ctx.lineTo(cx - 11, cy);
    ctx.closePath();
    ctx.stroke();
  } else if (symbol === "cross") {
    ctx.beginPath();
    ctx.moveTo(cx - 9, cy - 9);
    ctx.lineTo(cx + 9, cy + 9);
    ctx.moveTo(cx + 9, cy - 9);
    ctx.lineTo(cx - 9, cy + 9);
    ctx.stroke();
  } else {
    ctx.beginPath();
    ctx.arc(cx, cy, 7 + width * 0.8, 0, Math.PI * 2);
    ctx.globalAlpha = 0.25;
    ctx.fill();
    ctx.globalAlpha = 1;
    ctx.stroke();
  }

  ctx.fillStyle = "#cfe0f2";
  ctx.font = "11px sans-serif";
  ctx.fillText(feature.feature_id, cx + 12, cy - 8);
  ctx.fillStyle = "#8fa3b8";
  ctx.fillText(feature.label, cx + 12, cy + 6);
  if (feature.passable === null) {
    ctx.fillStyle = "#f0b429";
    ctx.fillText("通行未知", cx + 12, cy + 20);
  } else if (feature.passable === false) {
    ctx.fillStyle = "#ff6b6b";
    ctx.fillText("禁行", cx + 12, cy + 20);
  } else if (feature.passable === true) {
    ctx.fillStyle = "#34d399";
    ctx.fillText("可通航", cx + 12, cy + 20);
  }
  ctx.restore();
}

function drawFerry(ctx, cx, cy, feature, color) {
  // Two-layer ferries share the drawing recipe; the layer offset keeps both
  // visible where coordinates overlap.
  const offset = feature.layer_id === "ferry-unknown" ? -4 : 4;
  ctx.beginPath();
  ctx.arc(cx + offset, cy, 12, Math.PI, 2 * Math.PI);
  ctx.stroke();
  ctx.beginPath();
  ctx.moveTo(cx + offset - 12, cy);
  ctx.lineTo(cx + offset + 12, cy);
  ctx.stroke();
  ctx.fillStyle = color;
  ctx.beginPath();
  ctx.arc(cx + offset, cy, 3, 0, Math.PI * 2);
  ctx.fill();
}

function drawLegend(ctx) {
  const items = [
    ["#8e44ad", "真零"],
    ["#bdc3c7", "空值"],
    ["#7f8c8d", "缺失"],
    ["#e74c3c", "失败/禁行"],
    ["#16a085", "正常值"],
    ["#2e86c1", "回退默认色"],
  ];
  ctx.save();
  ctx.font = "11px sans-serif";
  let x = 600;
  for (const [color, label] of items) {
    ctx.fillStyle = color;
    ctx.beginPath();
    ctx.arc(x, 600, 6, 0, Math.PI * 2);
    ctx.fill();
    ctx.fillStyle = "#8fa3b8";
    ctx.fillText(label, x + 9, 604);
    x += ctx.measureText(label).width + 38;
  }
  ctx.restore();
}

function activeStyle(feature) {
  return state.render.strategy === "compiled" ? feature.compiled.style : feature.sequential.style;
}

function activeHit(feature) {
  return state.render.strategy === "compiled" ? feature.compiled : feature.sequential;
}

// -------------------------------------------------------------------- panels
function renderLayerBar() {
  const bar = $("layer-bar");
  bar.innerHTML = "";
  const seen = new Map();
  for (const feature of state.render.features) {
    if (!seen.has(feature.layer_id)) seen.set(feature.layer_id, activeStyle(feature).color);
  }
  for (const [layerId, color] of seen) {
    const chip = document.createElement("button");
    chip.className = "layer-chip" + (state.hiddenLayers.has(layerId) ? " off" : "");
    chip.innerHTML = `<span class="dot" style="background:${color}"></span>${layerId}`;
    chip.onclick = () => {
      state.hiddenLayers.has(layerId)
        ? state.hiddenLayers.delete(layerId)
        : state.hiddenLayers.add(layerId);
      redraw();
      setStatus(`图层 ${layerId} 已${state.hiddenLayers.has(layerId) ? "关闭" : "开启"}`);
    };
    bar.appendChild(chip);
  }
}

function renderCollisionPanel() {
  const panel = $("collision-panel");
  panel.innerHTML = "";
  for (const p of state.render.placeholders) {
    const row = document.createElement("div");
    row.className = "placeholder-row" + (p.kept ? "" : " suppressed");
    row.innerHTML = `
      <div><strong>${p.feature_id}</strong> · ${p.layer_id}
        <span class="state-pill state-${Object.values(p.state_map)[0] || "value"}">${
      Object.values(p.state_map)[0] || "value"
    }</span></div>
      <div>占位规则：${p.occupant_rule || "无"}${p.occupant_fallback ? "（回退）" : ""} · r=${p.radius.toFixed(1)}</div>
      ${p.kept ? "" : `<div class="reason">${p.reason}；被 ${p.suppressed_by} 挤出</div>`}
    `;
    panel.appendChild(row);
  }
}

function showPick(result) {
  if (!result || !result.feature) {
    setStatus("该位置没有可拾取的地物");
    return;
  }
  state.lastPick = result;
  const feature = result.feature;
  const hit = feature[state.render.strategy];
  const panel = $("pick-panel");
  panel.classList.remove("empty");
  const states = Object.entries(feature.states)
    .map(([k, v]) => `<span class="state-pill state-${v}">${k}: ${v}</span>`)
    .join(" ");
  panel.innerHTML = `
    <div class="row"><span class="k">地物</span><span class="v">${feature.feature_id}（${feature.layer_id}）</span></div>
    <div class="row"><span class="k">属性状态</span><span class="v">${states}</span></div>
    <div class="row"><span class="k">实际命中规则</span>
      <span class="v"><span class="rule-badge ${hit.fallback ? "fallback" : ""}">${
        hit.rule_id || "无规则"
      }</span></span></div>
    <div class="row"><span class="k">规则来源</span><span class="v">${result.active_rule_source.note}</span></div>
    <div class="row"><span class="k">桶 / 策略</span><span class="v">${hit.bucket} · ${hit.strategy}</span></div>
    <div class="row"><span class="k">样式</span><span class="v"><span class="swatch" style="background:${hit.style.color}"></span>${
      hit.style.color
    } / 宽 ${hit.style.width}</span></div>
    <div class="row"><span class="k">逐条 vs 编译表</span><span class="v ${
      feature.strategies_agree ? "ok-text" : "bad-text"
    }">${feature.strategies_agree ? "两策略命中一致" : "不一致！"}</span></div>
    <div class="row"><span class="k">嵌套字典层级</span><span class="v">${(feature.nested._levels || []).join(" → ")}</span></div>
    <div class="row"><span class="k">路线提示</span><span class="v">${result.route_hint}</span></div>
  `;

  const trace = $("trace-panel");
  trace.classList.remove("empty");
  trace.innerHTML = hit.trace
    .map((step) => {
      const cls = step.state === "failure" ? "failure" : step.note.includes("fallback") ? "fallback" : "";
      return `<div class="trace-step ${cls}">
        <div class="trace-expr">${escapeHtml(step.expr)}</div>
        <div class="trace-meta">=> ${escapeHtml(String(step.result))} <span class="state-pill state-${step.state}">${step.state}</span></div>
        ${step.note ? `<div class="trace-note">${escapeHtml(step.note)}</div>` : ""}
      </div>`;
    })
    .join("");
  setStatus(`拾取 ${feature.feature_id}：命中 ${hit.rule_id}（${hit.strategy}）`);
}

function escapeHtml(text) {
  return String(text).replace(/[&<>"]/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[ch]));
}

// -------------------------------------------------------------------- modals
function openModal(title, html) {
  $("modal-title").textContent = title;
  $("modal-body").innerHTML = html;
  $("modal").classList.remove("hidden");
}

async function showReference() {
  const reference = await api("reference", { zoom: state.render.zoom });
  const byId = Object.fromEntries(reference.hits.map((row) => [row.feature_id, row]));
  const rows = state.render.features.map((feature) => {
    const ref = byId[feature.feature_id];
    const actual = activeHit(feature).rule_id;
    const match = actual === ref.expected_rule;
    return `<tr class="${match ? "" : "diff"}">
      <td>${feature.feature_id}</td>
      <td>${feature.layer_id}</td>
      <td><span class="state-pill state-${ref.state}">${ref.state}</span></td>
      <td>${ref.expected_rule}</td>
      <td>${actual}</td>
      <td class="${match ? "ok-text" : "bad-text"}">${match ? "一致" : "偏差"}</td>
      <td>${ref.expected_passable === null ? "未知（不得当允许）" : String(ref.expected_passable)}</td>
    </tr>`;
  });
  openModal(
    "独立参照值（由 reference.py 不依赖引擎独立推导）",
    `<p class="hint">参照桶：${reference.bucket}</p>
     <table><thead><tr><th>地物</th><th>图层</th><th>状态</th><th>参照规则</th><th>实际命中</th><th>核对</th><th>通行参照</th></tr></thead>
     <tbody>${rows.join("")}</tbody></table>`
  );
}

async function showPriorityReport() {
  const report = await api("priority_report");
  const rows = report.rows.map(
    (row) => `<tr class="${row.agree ? "" : "diff"}">
      <td>${row.feature_id}</td><td>${row.layer_id}</td><td>${row.bucket}</td>
      <td>${JSON.stringify(row.states)}</td>
      <td>${row.sequential_rule}</td><td>${row.compiled_rule}</td>
      <td class="${row.agree ? "ok-text" : "bad-text"}">${row.agree ? "一致" : "不一致"}</td></tr>`
  );
  openModal(
    `编译匹配表 vs 逐条求值（优先级：${report.profile}）`,
    `<table><thead><tr><th>地物</th><th>图层</th><th>桶</th><th>状态组合</th><th>逐条求值</th><th>编译表</th><th>结果</th></tr></thead>
     <tbody>${rows.join("")}</tbody></table>`
  );
}

async function showMatchTable() {
  const table = await api("match_table");
  const sections = Object.entries(table.layers).map(([layerId, info]) => {
    const rows = Object.entries(info.table).map(
      ([bucket, combos]) => `<tr><td>${bucket}</td><td>${Object.entries(combos)
        .map(([combo, rule]) => `${combo} → <strong>${rule || "无"}</strong>`)
        .join("<br>")}</td></tr>`
    );
    return `<h3>${layerId}（键：${info.keys.join(", ")}；profile=${table.profile}）</h3>
      <table><thead><tr><th>桶</th><th>状态组合 → 预编译命中规则</th></tr></thead><tbody>${rows.join("")}</tbody></table>`;
  });
  openModal("编译匹配表（运行时仅做字典查找）", sections.join(""));
}

async function takeSnapshot() {
  const label = `快照 ${state.snapshots.length + 1} @z${state.render.zoom}`;
  const result = await api("snapshot", { label }, "POST");
  state.snapshots.push({ label, render: result.render });
  setStatus(`已保存 ${label}，共 ${state.snapshots.length} 份快照`);
}

function compareSnapshots() {
  if (state.snapshots.length === 0) {
    setStatus("还没有快照，先点“存当前快照”", true);
    return;
  }
  const baseline = state.snapshots[state.snapshots.length - 1].render;
  const current = state.render;
  const rows = current.features.map((feature) => {
    const old = baseline.features.find((f) => f.feature_id === feature.feature_id);
    const oldRule = old ? old.sequential.rule_id : "—";
    const newRule = feature.sequential.rule_id;
    const changed = oldRule !== newRule;
    return `<tr class="${changed ? "diff" : ""}">
      <td>${feature.feature_id}</td>
      <td>${old ? JSON.stringify(old.properties) : "—"}</td>
      <td>${JSON.stringify(feature.properties)}</td>
      <td>${oldRule}</td><td>${newRule}</td>
      <td>${changed ? "命中变化" : "相同"}</td></tr>`;
  });
  openModal(
    "逐步重做对照：上一快照 vs 当前（只改一处输入也能看出规则差异）",
    `<table><thead><tr><th>地物</th><th>旧属性</th><th>现属性</th><th>旧命中</th><th>现命中</th><th>差异</th></tr></thead>
     <tbody>${rows.join("")}</tbody></table>`
  );
}

// -------------------------------------------------------------------- events
async function refresh(zoom) {
  const args = { zoom: zoom ?? $("zoom").value };
  state.render = await api("render", args);
  $("bucket-label").textContent = `桶：${state.render.bucket}`;
  $("zoom").value = state.render.zoom;
  $("zoom-slider").value = state.render.zoom;
  $("th0").value = state.render.thresholds[0];
  $("th1").value = state.render.thresholds[1];
  redraw();
  renderLayerBar();
  renderCollisionPanel();
  populateFeatureSelect();
  const engineState = await api("state");
  $("engine-state").textContent =
    `undo=${engineState.undo_depth} redo=${engineState.redo_depth} · ${engineState.profile}/${engineState.strategy}`;
}

function redraw() {
  const ctx = $("map").getContext("2d");
  draw(ctx);
  renderLayerBar();
}

function populateFeatureSelect() {
  const select = $("edit-feature");
  const current = select.value;
  select.innerHTML = state.render.features
    .map((f) => `<option value="${f.feature_id}">${f.feature_id} · ${f.layer_id}</option>`)
    .join("");
  if (current) select.value = current;
}

function bindEvents() {
  $("zoom").onchange = () => refresh();
  $("zoom-slider").oninput = () => refresh(Number($("zoom-slider").value));
  $("strategy").onchange = async () => {
    await api("render", { strategy: $("strategy").value });
    refresh();
  };
  $("profile").onchange = async () => {
    await api("render", { profile: $("profile").value });
    refresh();
    setStatus(`已切换规则优先级：${$("profile").value}，可打开“编译匹配表”对照`);
  };

  $("btn-reference").onclick = showReference;
  $("btn-snapshot").onclick = takeSnapshot;
  $("btn-compare").onclick = compareSnapshots;
  $("btn-pick").onclick = () => {
    state.pickMode = !state.pickMode;
    $("btn-pick").classList.toggle("active", state.pickMode);
    setStatus(state.pickMode ? "拾取工具已开启：点击符号查看命中规则与路线提示" : "拾取工具已关闭");
  };
  $("btn-undo").onclick = async () => {
    const result = await api("undo", {}, "POST");
    await refresh();
    setStatus(result.moved ? "已撤销一步表达式输入" : "没有可撤销的步骤");
  };
  $("btn-redo").onclick = async () => {
    const result = await api("redo", {}, "POST");
    await refresh();
    setStatus(result.moved ? "已重做一步" : "没有可重做的步骤");
  };
  $("btn-restore").onclick = async () => {
    await api("restore_original", {}, "POST");
    await refresh();
    setStatus("已切回样例原始状态，可逐步重做地图样式表达式");
  };
  $("btn-apply-threshold").onclick = async () => {
    await api("set_threshold", { index: 0, value: Number($("th0").value) }, "POST");
    await api("set_threshold", { index: 1, value: Number($("th1").value) }, "POST");
    await refresh();
    setStatus(`阈值已改为 ${$("th0").value} / ${$("th1").value}，观察实际命中规则与桶变化`);
  };
  $("btn-apply-edit").onclick = applySingleEdit;

  const canvas = $("map");
  canvas.addEventListener("click", async (event) => {
    const rect = canvas.getBoundingClientRect();
    const scaleX = canvas.width / rect.width;
    const scaleY = canvas.height / rect.height;
    const px = (event.clientX - rect.left) * scaleX;
    const py = (event.clientY - rect.top) * scaleY;
    const docX = (px - ORIGIN_X) / SCALE;
    const docY = 100 - (py - ORIGIN_Y) / SCALE;
    const result = await api("pick", { x: docX, y: docY });
    showPick(result);
  });
  canvas.addEventListener("mousemove", (event) => {
    const tip = $("hover-tip");
    if (!state.render) return;
    const rect = canvas.getBoundingClientRect();
    const px = event.clientX - rect.left;
    const py = event.clientY - rect.top;
    const hit = state.render.features.find((f) => {
      const [cx, cy] = project(f.geometry);
      const sx = (cx / canvas.width) * rect.width;
      const sy = (cy / canvas.height) * rect.height;
      return Math.hypot(px - sx, py - sy) < 20;
    });
    if (hit) {
      tip.classList.remove("hidden");
      tip.style.left = `${px + 14}px`;
      tip.style.top = `${py + 14}px`;
      tip.innerHTML = `<strong>${hit.feature_id}</strong><br>${hit.label}<br>命中：${
        activeHit(hit).rule_id
      }`;
    } else {
      tip.classList.add("hidden");
    }
  });

  $("modal-close").onclick = () => $("modal").classList.add("hidden");
  $("modal").onclick = (event) => {
    if (event.target.id === "modal") $("modal").classList.add("hidden");
  };

  document.addEventListener("keydown", (event) => {
    if (event.target.tagName === "INPUT") return;
    if (event.key === "ArrowUp") refresh(Number($("zoom").value) + 1);
    if (event.key === "ArrowDown") refresh(Number($("zoom").value) - 1);
  });
}

async function applySingleEdit() {
  const featureId = $("edit-feature").value;
  const key = $("edit-key").value.trim();
  const raw = $("edit-value").value.trim();
  if (!featureId || !key) return setStatus("需要选择地物并填写属性键", true);
  let value;
  if (raw === "DELETE") value = "__DELETE__";
  else if (raw === '""' || raw === "''") value = "";
  else if (raw === "null") value = null;
  else if (raw === "true") value = true;
  else if (raw === "false") value = false;
  else if (raw !== "" && !Number.isNaN(Number(raw))) value = Number(raw);
  else value = raw;
  await api("update_property", { feature_id: featureId, key, value }, "POST");
  await refresh();
  setStatus(`只修改了 ${featureId}.${key} = ${raw}，请用“并排对照”核对实际命中规则`);
}

// Extra toolbar buttons injected dynamically to keep HTML lean.
function injectExtraButtons() {
  const bar = document.querySelector(".toolbar-actions");
  const tableBtn = document.createElement("button");
  tableBtn.textContent = "编译匹配表";
  tableBtn.onclick = showMatchTable;
  bar.appendChild(tableBtn);
  const priorityBtn = document.createElement("button");
  priorityBtn.textContent = "策略对照报告";
  priorityBtn.onclick = showPriorityReport;
  bar.appendChild(priorityBtn);
}

(async function init() {
  bindEvents();
  injectExtraButtons();
  await refresh(10);
  setStatus("就绪：含空属性的站点图已自动加载，点击任意符号查看命中规则");
})();
