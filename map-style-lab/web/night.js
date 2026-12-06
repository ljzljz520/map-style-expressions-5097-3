/* Night Voyage migration cartography editor.
 * Talks to the same Node bridge / Python engine as the style workbench,
 * but every decision is persisted under projects/night-voyage-map and
 * can be rebuilt from operations.jsonl.
 */
"use strict";

const $ = (id) => document.getElementById(id);

const state = {
  view: null,
  mode: "canvas", // "canvas" | "paper"
  selected: null, // {kind:"port"|"link", id:string}
};

const CANVAS_W = 1000;
const CANVAS_H = 660;
const OX = 70;
const OY = 34;
const S = 7.0;

const api = async (op, args = {}, method = "GET") => {
  const url = `/api/${op}`;
  let fetchUrl = url;
  const init =
    method === "POST"
      ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(args) }
      : { method: "GET" };
  if (method === "GET") {
    const qs = new URLSearchParams(
      Object.entries(args).filter(([, v]) => v !== undefined && v !== null)
    );
    if (qs.toString()) fetchUrl = `${url}?${qs}`;
  }
  const response = await fetch(fetchUrl, init);
  const payload = await response.json();
  if (!payload.ok) throw new Error(payload.error || "engine error");
  return payload.data;
};

const setStatus = (text, isError = false) => {
  $("night-status").textContent = text;
  $("night-status").style.color = isError ? "var(--danger)" : "var(--muted)";
};

function escapeHtml(text) {
  return String(text == null ? "" : text).replace(/[&<>"]/g, (ch) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[ch])
  );
}

function project([x, y]) {
  return [OX + x * S, OY + (100 - y) * S];
}

function unproject(px, py) {
  return [(px - OX) / S, 100 - (py - OY) / S];
}

function quadPoint(p0, c, p1, t) {
  const mt = 1 - t;
  return [
    mt * mt * p0[0] + 2 * mt * t * c[0] + t * t * p1[0],
    mt * mt * p0[1] + 2 * mt * t * c[1] + t * t * p1[1],
  ];
}

function linkControlData(link) {
  const a = link.geometry.from;
  const b = link.geometry.to;
  const mx = (a[0] + b[0]) / 2;
  const my = (a[1] + b[1]) / 2;
  const dx = b[0] - a[0];
  const dy = b[1] - a[1];
  const len = Math.hypot(dx, dy) || 1e-9;
  const bend = link.geometry.bend || 0;
  return { a, c: [mx - (dy / len) * bend, my + (dx / len) * bend], b };
}

function linkScreenPoints(link, n = 30) {
  const { a, c, b } = linkControlData(link);
  return Array.from({ length: n + 1 }, (_, i) => project(quadPoint(a, c, b, i / n)));
}

function distToSegment(p, a, b) {
  const dx = b[0] - a[0];
  const dy = b[1] - a[1];
  const len2 = dx * dx + dy * dy || 1e-9;
  let t = ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / len2;
  t = Math.max(0, Math.min(1, t));
  const qx = a[0] + t * dx;
  const qy = a[1] + t * dy;
  return Math.hypot(p[0] - qx, p[1] - qy);
}

// ------------------------------------------------------------------ drawing
function draw() {
  const canvas = $("night-map");
  const ctx = canvas.getContext("2d");
  ctx.clearRect(0, 0, CANVAS_W, CANVAS_H);
  const view = state.view;
  if (!view) return;
  const paper = state.mode === "paper";

  if (paper) drawPaperSheets(ctx, view);
  drawRiver(ctx, view, paper);
  if (paper) drawSeams(ctx, view);
  for (const link of view.links) drawLink(ctx, link, view, paper);
  for (const port of view.ports) drawPort(ctx, port, paper);
  if (state.selected && state.selected.kind === "port") {
    const port = view.ports.find((p) => p.id === state.selected.id);
    if (port) drawSelectionRing(ctx, project(port.geometry), paper ? "#b3541e" : "#4aa3ff");
  }
  if (state.selected && state.selected.kind === "link") {
    const link = view.links.find((l) => l.id === state.selected.id);
    if (link) {
      const pts = linkScreenPoints(link);
      const mid = pts[Math.floor(pts.length / 2)];
      drawSelectionRing(ctx, mid, paper ? "#b3541e" : "#4aa3ff", 16);
    }
  }
  drawCanvasCaption(ctx, view, paper);
  $("paper-caption").classList.toggle("hidden", !paper);
  if (paper) {
    const L = view.layout;
    const moved = L.seams.filter((s) => Math.abs(s.offset) > 0.01).length;
    $("paper-caption").textContent =
      `纸图样张 ${L.cols}×${L.rows} · 接缝段 ${L.seams.length} 条 · 已错位 ${moved} 段（错开相邻图幅接缝复核）`;
  }
}

function drawPaperSheets(ctx, view) {
  ctx.save();
  ctx.fillStyle = "#ece2c8";
  ctx.fillRect(0, 0, CANVAS_W, CANVAS_H);
  for (const sheet of view.layout.sheets) {
    const [x0, y0, x1, y1] = sheet.rect;
    const tl = project([x0, y1]);
    const br = project([x1, y0]);
    ctx.fillStyle = (sheet.row + sheet.col) % 2 === 0 ? "rgba(255,252,242,0.55)" : "rgba(120,96,48,0.05)";
    ctx.fillRect(tl[0], tl[1], br[0] - tl[0], br[1] - tl[1]);
    ctx.strokeStyle = "#b3a172";
    ctx.lineWidth = 1.4;
    ctx.strokeRect(tl[0] + 0.5, tl[1] + 0.5, br[0] - tl[0] - 1, br[1] - tl[1] - 1);
    ctx.fillStyle = "#7c6a41";
    ctx.font = "bold 13px sans-serif";
    ctx.fillText(sheet.label, tl[0] + 8, tl[1] + 20);
  }
  ctx.restore();
}

function drawRiver(ctx, view, paper) {
  const pts = view.survey.river.map(project);
  ctx.save();
  ctx.lineJoin = "round";
  ctx.lineCap = "round";
  ctx.beginPath();
  pts.forEach((p, i) => (i === 0 ? ctx.moveTo(p[0], p[1]) : ctx.lineTo(p[0], p[1])));
  ctx.strokeStyle = paper ? "rgba(46,110,160,0.16)" : "rgba(74,163,255,0.10)";
  ctx.lineWidth = 44;
  ctx.stroke();
  ctx.beginPath();
  pts.forEach((p, i) => (i === 0 ? ctx.moveTo(p[0], p[1]) : ctx.lineTo(p[0], p[1])));
  ctx.strokeStyle = paper ? "rgba(46,110,160,0.26)" : "rgba(74,163,255,0.16)";
  ctx.lineWidth = 16;
  ctx.stroke();
  ctx.restore();
}

function drawSeams(ctx, view) {
  ctx.save();
  ctx.lineCap = "round";
  for (const jog of view.layout.jogs) {
    for (const key of ["vertical_jog", "horizontal_jog"]) {
      const pts = jog[key].map(project);
      ctx.beginPath();
      pts.forEach((p, i) => (i === 0 ? ctx.moveTo(p[0], p[1]) : ctx.lineTo(p[0], p[1])));
      ctx.strokeStyle = "rgba(179,84,30,0.75)";
      ctx.lineWidth = 1.6;
      ctx.stroke();
    }
  }
  for (const seam of view.layout.seams) {
    const pts = seam.points.map(project);
    const moved = Math.abs(seam.offset) > 0.01;
    ctx.beginPath();
    pts.forEach((p, i) => (i === 0 ? ctx.moveTo(p[0], p[1]) : ctx.lineTo(p[0], p[1])));
    ctx.setLineDash(moved ? [10, 4] : [7, 5]);
    ctx.strokeStyle = moved ? "#b3541e" : "#8a6d3b";
    ctx.lineWidth = moved ? 2.4 : 1.6;
    ctx.stroke();
    ctx.setLineDash([]);
    const mid = [(pts[0][0] + pts[1][0]) / 2, (pts[0][1] + pts[1][1]) / 2];
    ctx.font = "10px monospace";
    const label = seam.label;
    const w = ctx.measureText(label).width;
    ctx.fillStyle = "rgba(236,226,200,0.92)";
    ctx.fillRect(mid[0] - w / 2 - 4, mid[1] - 20, w + 8, 14);
    ctx.fillStyle = moved ? "#9c4315" : "#6f5c31";
    ctx.fillText(label, mid[0] - w / 2, mid[1] - 9);
  }
  ctx.restore();
}

function lineDash(kind) {
  switch (kind) {
    case "dashed": return [11, 6];
    case "dotted": return [2, 7];
    case "red-dash": return [5, 5];
    case "barrier": return [12, 5];
    default: return [];
  }
}

function drawLink(ctx, link, view, paper) {
  const pts = linkScreenPoints(link);
  const color = paper ? link.colors.paper : link.colors.dark;
  const impacted = view.impact.changed_link_ids.includes(link.id);
  const selected = state.selected && state.selected.kind === "link" && state.selected.id === link.id;

  ctx.save();
  ctx.lineJoin = "round";
  ctx.lineCap = "round";

  if (selected || impacted) {
    ctx.beginPath();
    pts.forEach((p, i) => (i === 0 ? ctx.moveTo(p[0], p[1]) : ctx.lineTo(p[0], p[1])));
    ctx.strokeStyle = impacted ? "rgba(240,180,41,0.35)" : "rgba(74,163,255,0.30)";
    ctx.lineWidth = 12;
    ctx.stroke();
  }

  ctx.beginPath();
  pts.forEach((p, i) => (i === 0 ? ctx.moveTo(p[0], p[1]) : ctx.lineTo(p[0], p[1])));
  ctx.setLineDash(lineDash(link.line));
  ctx.strokeStyle = color;
  ctx.lineWidth = link.walkable ? (paper ? 4.2 : 4.6) : 2.6;
  ctx.stroke();
  ctx.setLineDash([]);

  drawLampGlyphs(ctx, link, pts, paper);

  // 连线编号标签（带底色描边，保证纸面/深色两种底都可读）。
  const mid = pts[Math.floor(pts.length / 2)];
  const label = link.id;
  ctx.font = "bold 12px ui-monospace, Menlo, monospace";
  const w = ctx.measureText(label).width;
  const halo = paper ? "rgba(236,226,200,0.9)" : "rgba(13,20,29,0.85)";
  ctx.lineWidth = 4;
  ctx.strokeStyle = halo;
  ctx.strokeText(label, mid[0] - w / 2, mid[1] - 8);
  ctx.fillStyle = color;
  ctx.fillText(label, mid[0] - w / 2, mid[1] - 8);

  if (link.credibility === "port-stopped" && link.stopped_endpoints.length) {
    const pid = link.stopped_endpoints[0];
    const port = view.ports.find((p) => p.id === pid);
    if (port) drawBarrier(ctx, project(port.geometry), paper);
  }
  ctx.restore();
}

function drawLampGlyphs(ctx, link, pts, paper) {
  const lamps = link.trips.filter((t) => ["green", "white", "red"].includes(t.light));
  if (!lamps.length) return;
  const positions = [0.3, 0.5, 0.7];
  lamps.slice(0, 3).forEach((trip, i) => {
    const t = positions[i] ?? 0.5;
    const p = project(quadPoint(linkControlData(link).a, linkControlData(link).c,
      linkControlData(link).b, t));
    const fill = trip.light === "green" ? (paper ? "#0e7a5f" : "#35e0a0")
      : trip.light === "red" ? (paper ? "#b3362c" : "#ff6b6b")
      : (paper ? "#f7f3e6" : "#e8f1ff");
    const stroke = trip.light === "white" ? "#5b6b7c" : fill;
    ctx.save();
    ctx.beginPath();
    ctx.arc(p[0], p[1], 7, 0, Math.PI * 2);
    ctx.fillStyle = trip.light === "white" && !paper ? "rgba(232,241,255,0.25)" : hexA(fill, 0.25);
    ctx.fill();
    ctx.beginPath();
    ctx.arc(p[0], p[1], 3.4, 0, Math.PI * 2);
    ctx.fillStyle = fill;
    ctx.fill();
    ctx.lineWidth = 1.2;
    ctx.strokeStyle = stroke;
    ctx.stroke();
    ctx.restore();
  });
}

function hexA(hex, alpha) {
  const m = /^#([0-9a-f]{6})$/i.exec(hex);
  if (!m) return hex;
  const n = parseInt(m[1], 16);
  return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${alpha})`;
}

function drawBarrier(ctx, [cx, cy], paper) {
  ctx.save();
  ctx.strokeStyle = paper ? "#8c2f26" : "#ff5d5d";
  ctx.lineWidth = 3;
  ctx.beginPath();
  ctx.arc(cx, cy - 16, 8, 0, Math.PI * 2);
  ctx.stroke();
  ctx.beginPath();
  ctx.moveTo(cx - 5, cy - 21);
  ctx.lineTo(cx + 5, cy - 11);
  ctx.moveTo(cx + 5, cy - 21);
  ctx.lineTo(cx - 5, cy - 11);
  ctx.stroke();
  ctx.restore();
}

function drawPort(ctx, port, paper) {
  const [cx, cy] = project(port.geometry);
  const stopped = port.night_stopped;
  ctx.save();
  if (stopped) {
    ctx.beginPath();
    ctx.arc(cx, cy, 13, 0, Math.PI * 2);
    ctx.strokeStyle = paper ? "rgba(140,47,38,0.55)" : "rgba(255,93,93,0.55)";
    ctx.setLineDash([4, 4]);
    ctx.lineWidth = 1.5;
    ctx.stroke();
    ctx.setLineDash([]);
  }
  ctx.beginPath();
  ctx.arc(cx, cy, 9, 0, Math.PI * 2);
  ctx.fillStyle = stopped ? (paper ? "#f3d9d4" : "#3a1f1c") : (paper ? "#fbf7ea" : "#16233a");
  ctx.fill();
  ctx.lineWidth = 2.5;
  ctx.strokeStyle = stopped ? (paper ? "#8c2f26" : "#ff5d5d") : (paper ? "#2f4a6b" : "#cfe0f2");
  ctx.stroke();

  if (stopped) {
    ctx.strokeStyle = paper ? "#8c2f26" : "#ff5d5d";
    ctx.lineWidth = 2.4;
    ctx.beginPath();
    ctx.moveTo(cx - 4, cy - 4);
    ctx.lineTo(cx + 4, cy + 4);
    ctx.moveTo(cx + 4, cy - 4);
    ctx.lineTo(cx - 4, cy + 4);
    ctx.stroke();
  } else if (port.has_lamp) {
    ctx.fillStyle = paper ? "#0e7a5f" : "#35e0a0";
    ctx.beginPath();
    ctx.arc(cx, cy, 3, 0, Math.PI * 2);
    ctx.fill();
  } else {
    ctx.fillStyle = paper ? "#2f4a6b" : "#cfe0f2";
    ctx.beginPath();
    ctx.arc(cx, cy, 2.6, 0, Math.PI * 2);
    ctx.fill();
  }

  const nameColor = paper ? "#2b2618" : "#e6edf5";
  const subColor = paper ? "#6f6244" : "#8fa3b8";
  ctx.font = "bold 12px sans-serif";
  ctx.lineWidth = 3.5;
  ctx.strokeStyle = paper ? "rgba(236,226,200,0.9)" : "rgba(13,20,29,0.9)";
  const title = `${port.id} ${port.name}`;
  ctx.strokeText(title, cx + 14, cy - 4);
  ctx.fillStyle = nameColor;
  ctx.fillText(title, cx + 14, cy - 4);
  ctx.font = "11px sans-serif";
  ctx.strokeText(port.bank, cx + 14, cy + 11);
  ctx.fillStyle = subColor;
  ctx.fillText(port.bank, cx + 14, cy + 11);
  if (stopped) {
    ctx.font = "bold 11px sans-serif";
    const tag = "渡口已停夜班";
    const w = ctx.measureText(tag).width;
    ctx.fillStyle = paper ? "#8c2f26" : "#ff5d5d";
    ctx.fillRect(cx + 14, cy + 16, w + 10, 16);
    ctx.fillStyle = "#fff";
    ctx.fillText(tag, cx + 19, cy + 28);
  }
  ctx.restore();
}

function drawSelectionRing(ctx, [cx, cy], color, radius = 14) {
  ctx.save();
  ctx.beginPath();
  ctx.arc(cx, cy, radius, 0, Math.PI * 2);
  ctx.strokeStyle = color;
  ctx.lineWidth = 2;
  ctx.setLineDash([5, 4]);
  ctx.stroke();
  ctx.restore();
}

function drawCanvasCaption(ctx, view, paper) {
  ctx.save();
  ctx.font = "12px sans-serif";
  ctx.fillStyle = paper ? "#5d4f2e" : "#9fb6cf";
  ctx.fillText(
    `夜航地图主题包迁入 · ${paper ? "纸图样张视图" : "制图画布视图"} · 工程 ${view.project.project_id}`,
    14, 20
  );
  const gate = view.delivery.gate;
  ctx.fillStyle = gate === "pass" ? (paper ? "#0e7a5f" : "#34d399") : (paper ? "#b3362c" : "#ff6b6b");
  ctx.font = "bold 12px sans-serif";
  ctx.fillText(`交付闸门：${gate === "pass" ? "PASS（夜图有走通线）" : "FAIL（必需返程受阻）"}`, 14, 38);
  ctx.restore();
}

// ------------------------------------------------------------------ picking
function pickAt(px, py) {
  const view = state.view;
  let bestPort = null;
  for (const port of view.ports) {
    const [cx, cy] = project(port.geometry);
    const d = Math.hypot(px - cx, py - cy);
    if (d < 17 && (!bestPort || d < bestPort.d)) bestPort = { kind: "port", id: port.id, d };
  }
  if (bestPort) return bestPort;
  let bestLink = null;
  for (const link of view.links) {
    const pts = linkScreenPoints(link);
    let min = Infinity;
    for (let i = 0; i < pts.length - 1; i++) {
      min = Math.min(min, distToSegment([px, py], pts[i], pts[i + 1]));
    }
    if (min < 10 && (!bestLink || min < bestLink.d)) bestLink = { kind: "link", id: link.id, d: min };
  }
  return bestLink;
}

function eventCanvasPoint(event) {
  const canvas = $("night-map");
  const rect = canvas.getBoundingClientRect();
  return [
    (event.clientX - rect.left) * (canvas.width / rect.width),
    (event.clientY - rect.top) * (canvas.height / rect.height),
  ];
}

// ------------------------------------------------------------------ panels
const POLICY_OPTIONS = [
  ["undecided", "未裁定（保守不计走通）"],
  ["light-only", "只认灯号"],
  ["carry-legacy", "沿用旧连线"],
  ["hold", "暂缓出图"],
];

function policySelectHtml(linkId, current) {
  return `<select class="policy-select" data-link="${linkId}">` +
    POLICY_OPTIONS.map(([ value, label ]) =>
      `<option value="${value}" ${current === value ? "selected" : ""}>${label}</option>`
    ).join("") + `</select>`;
}

function renderLegend() {
  const el = $("night-legend");
  const paper = state.mode === "paper";
  const tiers = [
    ["lamp-confirmed", "灯号证实可信（走通）"],
    ["legacy-carried", "旧连线沿用·推断可信（走通）"],
    ["lamp-red-stop", "红色灯号示停"],
    ["port-stopped", "渡口已停夜班"],
    ["unverified", "夜灯缺记·未沿用（待核）"],
    ["held", "暂缓出图"],
  ];
  el.innerHTML = tiers.map(([tier, label]) => {
    const link = state.view.links.find((l) => l.credibility === tier) ||
      state.view.links.map((l) => ({ colors: l.colors }))[0];
    const color = paper ? colorFor(tier, "paper") : colorFor(tier, "dark");
    const dash = tier === "legacy-carried" ? "repeating-linear-gradient(90deg," + color + " 0 8px,transparent 8px 13px)"
      : tier === "unverified" || tier === "held" ? "repeating-linear-gradient(90deg," + color + " 0 2px,transparent 2px 8px)"
      : tier === "port-stopped" || tier === "lamp-red-stop" ? "repeating-linear-gradient(90deg," + color + " 0 5px,transparent 5px 10px)"
      : color;
    return `<span class="legend-chip"><span class="legend-line" style="background:${dash}"></span>${label}</span>`;
  }).join("");
}

function colorFor(tier, mode) {
  const found = state.view.links.find((l) => l.credibility === tier);
  if (found) return mode === "paper" ? found.colors.paper : found.colors.dark;
  return mode === "paper" ? "#8a8372" : "#7d8a99";
}

function renderArtifacts() {
  const view = state.view;
  $("project-root").textContent = view.project.root;
  $("banner-root").textContent = view.project.root;
  $("sealed-state").innerHTML = view.project.sealed
    ? `<span class="status-pill st-fresh">表达式已封存关编辑</span>${view.project.sealed_at ? `<div class="small hint">${escapeHtml(view.project.sealed_at)}</div>` : ""}`
    : `<span class="status-pill st-unwritten">样式编辑未封存</span>`;
  const statusLabel = {
    fresh: "与落盘判定一致", stale: "已被牵连·落后", unwritten: "尚未落盘",
    missing: "缺失", "evidence-ok": "源件哈希核验通过", "evidence-changed": "源件已变化",
  };
  $("artifact-list").innerHTML = view.files.map((f) => `
    <div class="artifact-row">
      <div class="art-main">
        <span class="art-role">${escapeHtml(f.role)}</span>
        <code class="small">${escapeHtml(f.path)}</code>
      </div>
      <div class="art-meta">
        <span class="sha">${f.sha256 ? f.sha256.slice(0, 10) : "—"}</span>
        <span class="status-pill st-${f.status}">${statusLabel[f.status] || f.status}</span>
        <button class="mini-btn" data-art="${escapeHtml(f.path)}">回读</button>
      </div>
    </div>`).join("");
  document.querySelectorAll("[data-art]").forEach((btn) => {
    btn.onclick = () => showArtifact(btn.dataset.art);
  });
  $("seal-banner").classList.toggle("hidden", !view.project.sealed);
}

function renderMissing() {
  const m = state.view.missing_light;
  const s = m.summary;
  $("missing-summary").innerHTML =
    `共 ${s.links_total} 条连线、${s.trips_total} 个班次；` +
    `<strong>${s.links_without_any_lamp}</strong> 条连线全程无灯号、` +
    `<strong>${s.trips_missing_light}</strong> 个班次灯号缺记。` +
    `<div class="reading-note">${escapeHtml(m.reading_note)}</div>`;
  $("missing-table").innerHTML = `<table><thead><tr>
      <th>缺记连线</th><th>旧颜色暗示</th><th>缺灯班次</th><th>迁入裁定</th>
    </tr></thead><tbody>` +
    m.missing_links.map((row) => {
      const current = state.view.editor_state.decisions[row.link_id] || "undecided";
      const implies = row.legacy_implies_night === true
        ? `<span class="imp imp-yes">绿·暗示夜航</span>`
        : row.legacy_implies_night === false
          ? `<span class="imp imp-no">红·暗示停航</span>`
          : `<span class="imp imp-unk">蓝回退·无暗示</span>`;
      return `<tr>
        <td><strong>${row.link_id}</strong><br><span class="small">${escapeHtml(row.from_port)}—${escapeHtml(row.to_port)}</span></td>
        <td><span class="swatch" style="background:${row.legacy_color || "#888"}"></span>${implies}<br><code class="small">${escapeHtml(row.legacy_rule || "—")}</code></td>
        <td>${row.missing_trip_ids.length}<div class="small hint">${escapeHtml(row.missing_trip_ids.join(", "))}</div></td>
        <td>${policySelectHtml(row.link_id, current)}</td>
      </tr>`;
    }).join("") + `</tbody></table>`;
  document.querySelectorAll(".policy-select").forEach((sel) => {
    sel.onchange = () => applyDecision(sel.dataset.link, sel.value);
  });
}

function renderPick() {
  const panel = $("pick-panel");
  const sel = state.selected;
  if (!sel) {
    panel.classList.add("empty");
    panel.textContent = "点击画布上的渡口或连线，查看灯号、旧样式证据与当前判定。";
    return;
  }
  panel.classList.remove("empty");
  if (sel.kind === "port") {
    const port = state.view.ports.find((p) => p.id === sel.id);
    if (!port) return;
    const links = state.view.links.filter((l) => port.incident_links.includes(l.id));
    panel.innerHTML = `
      <div class="row"><span class="k">渡口</span><span class="v">${port.id} · ${escapeHtml(port.name)}（${escapeHtml(port.bank)}）</span></div>
      <div class="row"><span class="k">画布条件</span><span class="v">
        <span class="status-pill st-${port.night_stopped ? "stale" : "fresh"}">${port.night_stopped ? "渡口已停夜班" : "在夜（未标记停班）"}</span></span></div>
      <div class="row"><span class="k">说明</span><span class="v small">${escapeHtml(port.note || "")}</span></div>
      <div class="row"><span class="k">关联连线</span><span class="v small">${links.map((l) => `${l.id}·${l.credibility_label}`).join("<br>")}</span></div>
      <button id="btn-toggle-stop" class="accent block-btn">${port.night_stopped ? `恢复「${port.name}」夜班（撤销停夜班操作）` : `在画布标记「${port.name}」已停夜班`}</button>
      <div class="hint small">该操作追加到 operations.jsonl，可由「回放画布操作」再现；条件变化后请在下方核实成件牵连。</div>`;
    $("btn-toggle-stop").onclick = () => togglePort(port.id);
  } else {
    const link = state.view.links.find((l) => l.id === sel.id);
    if (!link) return;
    const current = link.policy;
    panel.innerHTML = `
      <div class="row"><span class="k">连线</span><span class="v">${link.id} · ${escapeHtml(link.name)}</span></div>
      <div class="row"><span class="k">纸面判定</span><span class="v">
        <span class="rule-badge" style="border-color:${state.mode === "paper" ? link.colors.paper : link.colors.dark}">${link.credibility_label}</span>
        ${link.walkable ? '<span class="ok-text">· 计入夜图走通线</span>' : '<span class="bad-text">· 不计走通</span>'}</span></div>
      <div class="evidence-list">${link.reasons.map((r) => `<div class="evidence-step">${escapeHtml(r)}</div>`).join("")}</div>
      <div class="row"><span class="k">新资料灯号</span><span class="v small">${link.trips.map((t) =>
        `<span class="lamp-chip lamp-${t.light || "none"}">${escapeHtml(t.trip_id)} ${escapeHtml(t.time)} ${t.light ? t.light : "缺记"}</span>`).join(" ")}</span></div>
      <div class="row"><span class="k">旧样式求值</span><span class="v small">
        <span class="swatch" style="background:${link.legacy.color || "#888"}"></span>${escapeHtml(link.legacy.rule_id || "—")}<br>${escapeHtml(link.legacy.label || "")}</span></div>
      <div class="edit-form">
        <label>迁移裁定（影响旅客实际可选返程）${policySelectHtml(link.id, current)}</label>
        <div class="policy-buttons">
          <button data-policy="carry-legacy" class="${current === "carry-legacy" ? "active" : ""}">沿用旧连线</button>
          <button data-policy="light-only" class="${current === "light-only" ? "active" : ""}">只认灯号</button>
          <button data-policy="hold" class="${current === "hold" ? "active" : ""}">暂缓</button>
          <button data-policy="undecided">撤销裁定</button>
        </div>
      </div>`;
    panel.querySelectorAll(".policy-select").forEach((sel) => {
      sel.onchange = () => applyDecision(link.id, sel.value);
    });
    panel.querySelectorAll("[data-policy]").forEach((btn) => {
      btn.onclick = () => applyDecision(link.id, btn.dataset.policy);
    });
  }
}

function renderImpact() {
  const impact = state.view.impact;
  const rows = impact.artifacts.map((a) => `
    <div class="impact-artifact ${a.implicated ? "implicated" : ""}">
      <div class="ia-head"><code class="small">${escapeHtml(a.path)}</code>
        <span class="status-pill st-${a.status}">${a.status}</span></div>
      <div class="small hint">${escapeHtml(a.note)}${a.sha256 ? ` · ${a.sha256.slice(0, 10)}` : ""}</div>
    </div>`).join("");
  const changed = impact.changed_link_ids.length
    ? `<div class="changed-links">牵连连线：${impact.changed_link_ids.map((id) => `<span class="link-chip changed">${id}</span>`).join("")}</div>`
    : `<div class="ok-text small">${impact.has_baseline ? "无连线判定差异。" : "尚无落盘基线。"}</div>`;
  $("impact-panel").innerHTML = `<p class="impact-summary">${escapeHtml(impact.summary)}</p>${changed}<div class="impact-artifacts">${rows}</div>`;
}

function renderDelivery() {
  const r = state.view.delivery;
  $("delivery-panel").innerHTML = `
    <div class="gate gate-${r.gate}">交付闸门：${r.gate === "pass" ? "PASS" : "FAIL"}　·　夜图能走通 ${r.walkable_count} 条线</div>
    <div class="walk-lines">${r.walkable_links.map((id) => `<span class="link-chip walk">${id}</span>`).join("") || '<span class="bad-text">无走通线</span>'}</div>
    <table><thead><tr><th>返程点（自 ${r.return_check.origin_name}）</th><th>是否可达</th><th>最短路径</th></tr></thead>
    <tbody>${r.return_options.map((o) => `<tr class="${o.required && !o.reachable ? "diff" : ""}">
      <td>${o.port_id} ${escapeHtml(o.port_name)}${o.required ? ' <span class="req-tag">必需</span>' : ""}</td>
      <td>${o.reachable ? `<span class="ok-text">可达 · ${o.hops} 跳</span>` : '<span class="bad-text">不可达</span>'}</td>
      <td class="small mono">${o.path.join(" → ") || "—"}</td></tr>`).join("")}</tbody></table>
    <ul class="check-list">${r.checks.map((c) => `<li class="${c.ok ? "ok-text" : "bad-text"}">${c.ok ? "✓" : "✗"} <strong>${escapeHtml(c.desc)}</strong>：${escapeHtml(c.detail)}</li>`).join("")}</ul>
    ${r.warnings.map((w) => `<div class="warning-line">⚠ ${escapeHtml(w)}</div>`).join("")}`;
}

function renderSheetCheck() {
  $("sheet-check-panel").innerHTML = `<table><thead><tr><th>早先决定/连线</th><th>纸面判定</th><th>跨图幅</th></tr></thead>
    <tbody>${state.view.sheet_check.map((c) => `<tr>
      <td><strong>${c.link_id}</strong> <span class="small">${escapeHtml(c.name)}</span><br><span class="small hint">政策：${escapeHtml(c.policy)}</span></td>
      <td><span class="status-pill">${escapeHtml(c.credibility_label)}</span><br>${c.walkable ? '<span class="ok-text">走通</span>' : '<span class="bad-text">不走通</span>'}</td>
      <td>${c.sheets.map((s) => `<span class="sheet-chip">${s}</span>`).join(" ") || "—"}</td>
    </tr>`).join("")}</tbody></table>
    <div class="hint small">切换到「纸图样张」并拖动错开量，可检查接缝错位后连线跨幅与早先裁定是否仍对得上。</div>`;
}

function renderLog() {
  const ops = state.view.operations.slice(-12).reverse();
  $("log-panel").innerHTML = ops.map((op) => {
    const args = op.args || {};
    const detail = args.port_id ? `渡口 ${args.port_id} = ${args.stopped ? "停夜班" : "恢复"}`
      : args.link_id ? `连线 ${args.link_id} → ${args.policy}`
      : args.cols ? `分幅 ${args.cols}×${args.rows}，错开量 ${args.stagger_amplitude || 0}`
      : op.op;
    return `<div class="log-row"><span class="log-seq">#${op.seq}</span>
      <span class="log-op">${escapeHtml(op.op)}</span>
      <span class="log-detail small">${escapeHtml(detail)}</span>
      <span class="log-ts small">${(op.ts || "").slice(11, 19)}</span></div>`;
  }).join("");
}

function syncSeamControls() {
  const L = state.view.layout;
  $("sheet-cols").value = String(L.cols);
  $("sheet-rows").value = String(L.rows);
  $("seam-amplitude").value = String(Math.round(L.stagger_amplitude || 0));
  $("seam-amp-val").textContent = String(Math.round(L.stagger_amplitude || 0));
}

function renderAll() {
  draw();
  renderLegend();
  renderArtifacts();
  renderMissing();
  renderPick();
  renderImpact();
  renderDelivery();
  renderSheetCheck();
  renderLog();
  syncSeamControls();
  const engine = $("night-engine");
  engine.textContent = `工程源件：${state.view.project.root} · 操作 ${state.view.operations.length} 条`;
}

function applyView(view, message) {
  state.view = view;
  renderAll();
  if (message) setStatus(message);
}

async function refresh(message) {
  const view = await api("night_state");
  applyView(view, message);
}

// ------------------------------------------------------------------ actions
async function togglePort(portId) {
  try {
    const result = await api("night_toggle_port", { port_id: portId }, "POST");
    state.selected = { kind: "port", id: portId };
    applyView(result.view, `画布操作已落盘：${result.record.op} #${result.record.seq}（${portId} 停夜班条件已变更）`);
  } catch (err) {
    setStatus(`操作失败：${err.message}`, true);
  }
}

async function applyDecision(linkId, policy) {
  try {
    const result = await api("night_decision", { link_id: linkId, policy }, "POST");
    state.selected = { kind: "link", id: linkId };
    applyView(result.view, `裁定已写入操作日志：${linkId} → ${policy}；夜图走通线与返程可达已重算`);
  } catch (err) {
    setStatus(`裁定失败：${err.message}`, true);
    await refresh();
  }
}

async function applySeams(extra = {}) {
  try {
    const args = {
      cols: Number($("sheet-cols").value),
      rows: Number($("sheet-rows").value),
      ...extra,
    };
    const result = await api("night_set_seams", args, "POST");
    applyView(result.view, `相邻图幅接缝已错开并落盘：${args.cols}×${args.rows}`);
  } catch (err) {
    setStatus(`接缝设置失败：${err.message}`, true);
  }
}

async function showArtifact(name) {
  try {
    const art = await api("night_artifact", { name });
    $("night-modal-title").textContent = `成件回读 · ${art.path}`;
    const body = $("night-modal-body");
    if (art.data && art.data.records) {
      body.innerHTML = `<p class="hint">${art.path} · ${art.records.length} 条操作记录</p>
        <pre class="json-pre">${escapeHtml(JSON.stringify(art.data.records, null, 2))}</pre>`;
    } else {
      body.innerHTML = `<p class="hint">${art.path} · ${art.bytes} bytes · sha256=${art.sha256 || "—"}</p>
        <pre class="json-pre">${escapeHtml(JSON.stringify(art.data, null, 2))}</pre>`;
    }
    $("night-modal").classList.remove("hidden");
  } catch (err) {
    setStatus(`回读失败：${err.message}`, true);
  }
}

async function showReplay() {
  try {
    const result = await api("night_replay", {}, "POST");
    $("night-modal-title").textContent = "从 operations.jsonl 回放画布操作（再现当时的决定）";
    $("night-modal-body").innerHTML =
      `<p class="hint">共 ${result.trace.length} 步；状态由落盘日志重新计算。</p>` +
      `<table><thead><tr><th>#</th><th>操作</th><th>参数</th><th>状态变化</th><th>备注</th></tr></thead><tbody>` +
      result.trace.map((t) => `<tr class="${t.changed ? "" : "diff"}">
        <td>${t.seq}</td><td><code>${escapeHtml(t.op)}</code></td>
        <td class="small mono">${escapeHtml(JSON.stringify(t.args))}</td>
        <td>${t.changed ? '<span class="ok-text">改变状态</span>' : '<span class="hint">无变化（初始声明）</span>'}</td>
        <td class="small">${escapeHtml(t.note || "")}</td></tr>`).join("") +
      `</tbody></table>`;
    $("night-modal").classList.remove("hidden");
    applyView(result.view, `已按落盘日志回放 ${result.trace.length} 步画布操作`);
  } catch (err) {
    setStatus(`回放失败：${err.message}`, true);
  }
}

async function verifyImpact() {
  try {
    const impact = await api("night_impact");
    renderImpactOnly(impact);
    setStatus(impact.summary);
    document.querySelector(".impact-panel").scrollIntoView({ behavior: "smooth", block: "nearest" });
  } catch (err) {
    setStatus(`牵连核实失败：${err.message}`, true);
  }
}

function renderImpactOnly(impact) {
  const saved = state.view.impact;
  state.view.impact = impact;
  renderImpact();
  state.view.impact = saved; // 画布高亮仍以完整 state 为准；面板已用最新数据渲染
}

async function persistOutputs() {
  try {
    const result = await api("night_persist", {}, "POST");
    applyView(result.view, "主题包表达式与判定快照已重新落盘；牵连状态已清零");
  } catch (err) {
    setStatus(`落盘失败：${err.message}`, true);
  }
}

async function runDelivery() {
  try {
    const result = await api("night_delivery", {}, "POST");
    applyView(result.view,
      `交付检查完成：闸门 ${result.report.gate}；夜图能走通 ${result.report.walkable_count} 条线，报告已落盘`);
    $("delivery-panel").scrollIntoView({ behavior: "smooth", block: "nearest" });
  } catch (err) {
    setStatus(`交付检查失败：${err.message}`, true);
  }
}

async function sealStyle() {
  try {
    const result = await api("night_seal", {}, "POST");
    applyView(result.view, "地图样式表达式已封存为迁移前原样，制图编辑改为从落盘源件继续");
  } catch (err) {
    setStatus(`封存失败：${err.message}`, true);
  }
}

async function resetProject() {
  if (!window.confirm("将清空当前夜航工程的操作与成件，恢复为初始种子工程（旧样式原样与缺记成件会重新生成）。继续？")) return;
  try {
    const view = await api("night_reset", {}, "POST");
    state.selected = null;
    applyView(view, "样例夜航工程已重置为落盘种子状态");
  } catch (err) {
    setStatus(`重置失败：${err.message}`, true);
  }
}

// ------------------------------------------------------------------ events
function bindEvents() {
  $("mode-canvas").onclick = () => setMode("canvas");
  $("mode-paper").onclick = () => setMode("paper");
  $("btn-reload").onclick = () => refresh("已从已落盘源件重新打开夜航工程");
  $("btn-replay").onclick = showReplay;
  $("btn-replay-log").onclick = showReplay;
  $("btn-reset").onclick = resetProject;
  $("btn-preserve").onclick = async () => {
    try {
      const info = await api("night_preserve_legacy");
      setStatus(`旧样式原样核验：${info.legacy.rule_count} 条规则，verbatim=${info.legacy.verbatim_match}，sha=${info.legacy.sha256.slice(0, 12)}`);
      showArtifact("source/legacy-map-style.expression.json");
    } catch (err) {
      setStatus(`核验失败：${err.message}`, true);
    }
  };
  $("btn-seal").onclick = sealStyle;
  $("btn-verify-impact").onclick = verifyImpact;
  $("btn-persist").onclick = persistOutputs;
  $("btn-delivery").onclick = runDelivery;
  $("btn-seam-apply").onclick = () => applySeams();
  $("btn-seam-stagger").onclick = () => {
    $("seam-amplitude").value = "7";
    $("seam-amp-val").textContent = "7";
    applySeams({ amplitude: 7 });
  };
  $("seam-amplitude").addEventListener("input", (e) => {
    $("seam-amp-val").textContent = e.target.value;
  });
  $("seam-amplitude").addEventListener("change", (e) => {
    if (Number(e.target.value) > 0) applySeams({ amplitude: Number(e.target.value) });
    else applySeams({ amplitude: 0 });
  });
  $("sheet-cols").onchange = () => applySeams();
  $("sheet-rows").onchange = () => applySeams();

  const canvas = $("night-map");
  canvas.addEventListener("click", async (event) => {
    const [px, py] = eventCanvasPoint(event);
    const hit = pickAt(px, py);
    state.selected = hit;
    renderPick();
    draw();
    if (hit) {
      if (hit.kind === "port") {
        const port = state.view.ports.find((p) => p.id === hit.id);
        setStatus(`拾取渡口 ${hit.id} ${port.name}：${port.night_stopped ? "已停夜班" : "在夜"}，可在拾取卡执行停班操作`);
      } else {
        const link = state.view.links.find((l) => l.id === hit.id);
        setStatus(`拾取连线 ${hit.id}：${link.credibility_label}（${link.walkable ? "走通" : "不计走通"}）`);
      }
    }
  });
  canvas.addEventListener("dblclick", (event) => {
    const [px, py] = eventCanvasPoint(event);
    const hit = pickAt(px, py);
    if (hit && hit.kind === "port") togglePort(hit.id);
  });
  canvas.addEventListener("mousemove", (event) => {
    const tip = $("night-tip");
    if (!state.view) return;
    const [px, py] = eventCanvasPoint(event);
    const hit = pickAt(px, py);
    const wrapRect = canvas.parentElement.getBoundingClientRect();
    if (hit) {
      tip.classList.remove("hidden");
      tip.style.left = `${event.clientX - wrapRect.left + 14}px`;
      tip.style.top = `${event.clientY - wrapRect.top + 14}px`;
      if (hit.kind === "port") {
        const p = state.view.ports.find((x) => x.id === hit.id);
        tip.innerHTML = `<strong>${p.id} ${escapeHtml(p.name)}</strong><br>${escapeHtml(p.bank)} · ${p.night_stopped ? "渡口已停夜班" : "在夜"}<br><span class="hint">双击切换停夜班</span>`;
      } else {
        const l = state.view.links.find((x) => x.id === hit.id);
        tip.innerHTML = `<strong>${l.id} ${escapeHtml(l.name)}</strong><br>${escapeHtml(l.credibility_label)} · ${l.walkable ? "夜图走通" : "不走通"}`;
      }
    } else {
      tip.classList.add("hidden");
    }
  });

  $("night-modal-close").onclick = () => $("night-modal").classList.add("hidden");
  $("night-modal").addEventListener("click", (event) => {
    if (event.target.id === "night-modal") $("night-modal").classList.add("hidden");
  });
}

function setMode(mode) {
  state.mode = mode;
  $("mode-canvas").classList.toggle("active", mode === "canvas");
  $("mode-paper").classList.toggle("active", mode === "paper");
  $("seam-controls").classList.toggle("paper-active", mode === "paper");
  draw();
  renderLegend();
  setStatus(mode === "paper"
    ? "纸图样张视图：调整错开量可错开相邻图幅接缝，核对跨幅早先决定"
    : "制图画布视图：点击渡口/连线进行迁入裁定");
}

(async function init() {
  bindEvents();
  try {
    await refresh("已从 projects/night-voyage-map 的落盘源件打开夜航迁移工程");
    const params = new URLSearchParams(location.search);
    if (params.get("seal") === "1" && !state.view.project.sealed) {
      await sealStyle();
    }
  } catch (err) {
    setStatus(`打开失败：${err.message}（请确认 node server.js 正在运行）`, true);
  }
})();
