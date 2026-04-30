// ── Language management ──

const LANG_KEY = "vcc_lang";
let currentLang = localStorage.getItem(LANG_KEY) || "en";

function applyLang(lang, syncServer = false) {
  currentLang = lang;
  localStorage.setItem(LANG_KEY, lang);
  document.documentElement.setAttribute("data-lang", lang);

  const btn = document.getElementById("lang-toggle");
  btn.textContent = lang === "zh" ? "EN" : "中文";

  document.querySelectorAll(".zh").forEach(el => {
    el.style.display = lang === "zh" ? "" : "none";
  });
  document.querySelectorAll(".en").forEach(el => {
    el.style.display = lang === "en" ? "" : "none";
  });

  applyHistoryLabels();

  if (syncServer) {
    fetch("/api/lang", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ lang }),
    }).catch(() => {});
  }
}

document.getElementById("lang-toggle").addEventListener("click", () => {
  applyLang(currentLang === "zh" ? "en" : "zh", true);  // sync to server
});

// Apply on load from localStorage only (no server sync)
applyLang(currentLang, false);


// ── Ring geometry (main rings) ──

const MAIN_RINGS = [
  { id: "tokens", svgId: "ring-tokens", overId: "ring-tokens-over", tipId: "ring-tokens-tip", r: 120, color: "#FF375F" },
  { id: "focus",  svgId: "ring-focus",  overId: "ring-focus-over",  tipId: "ring-focus-tip",  r: 90,  color: "#30D158" },
  { id: "tools",  svgId: "ring-tools",  overId: "ring-tools-over",  tipId: "ring-tools-tip",  r: 60,  color: "#0A84FF" },
];

MAIN_RINGS.forEach(ring => {
  ring.circ = 2 * Math.PI * ring.r;
  const el = document.getElementById(ring.svgId);
  el.style.strokeDasharray = ring.circ;
  el.style.strokeDashoffset = ring.circ;
  const overEl = document.getElementById(ring.overId);
  overEl.style.transition = "none";           // prevent dashoffset from animating from HTML attr
  overEl.style.strokeDasharray = ring.circ;
  overEl.style.strokeDashoffset = ring.circ;
  requestAnimationFrame(() => {
    overEl.style.visibility = "visible";      // reveal only after dasharray/offset are set
    overEl.style.transition = "";             // restore class transitions
  });
});

// Mini ring sizes (for history)
const MINI = { r: [28, 21, 14], stroke: 7, size: 72 };
MINI.circs = MINI.r.map(r => 2 * Math.PI * r);


// ── Tooltip ──

const tooltip = document.getElementById("tooltip");
let tooltipHideTimer = null;

function showTooltip(html, x, y) {
  clearTimeout(tooltipHideTimer);
  tooltip.innerHTML = html;
  tooltip.classList.add("visible");
  positionTooltip(x, y);
}

function hideTooltip() {
  tooltipHideTimer = setTimeout(() => tooltip.classList.remove("visible"), 80);
}

function positionTooltip(x, y) {
  const tw = tooltip.offsetWidth + 16;
  const th = tooltip.offsetHeight + 16;
  let left = x + 14;
  let top  = y - 10;
  if (left + tw > window.innerWidth)  left = x - tw + 14;
  if (top  + th > window.innerHeight) top  = y - th;
  tooltip.style.left = left + "px";
  tooltip.style.top  = top  + "px";
}

function buildTooltipHtml(day, goals, lang) {
  const zh = lang === "zh";
  const pct = v => Math.round(v * 100) + "%";
  const date = new Date(day.date + "T12:00:00").toLocaleDateString(
    zh ? "zh-CN" : "en-US", { month: "short", day: "numeric" }
  );
  return `
    <div class="tooltip-date">${date}</div>
    <div class="tooltip-row">
      <span style="color:#FF375F">${zh ? "消耗" : "Consume"}</span>
      <span class="t-val">${fmtTokens(day.tokens)} <span style="color:var(--text-muted)">${pct(day.token_pct)}</span></span>
    </div>
    <div class="tooltip-row">
      <span style="color:#30D158">${zh ? "专注" : "Focus"}</span>
      <span class="t-val">${Math.round(day.focus_min)}min <span style="color:var(--text-muted)">${pct(day.focus_pct)}</span></span>
    </div>
    <div class="tooltip-row">
      <span style="color:#0A84FF">${zh ? "行动" : "Action"}</span>
      <span class="t-val">${day.tool_calls} <span style="color:var(--text-muted)">${pct(day.tool_pct)}</span></span>
    </div>`;
}


// ── Helpers ──

function fmtTokens(n) {
  if (n >= 1_000_000) return (n / 1_000_000).toFixed(1) + "M";
  if (n >= 1_000)     return (n / 1_000).toFixed(0) + "K";
  return String(n);
}

function fmtGoalTokens(n) {
  if (n >= 1_000_000) return (n / 1_000_000 % 1 === 0 ? (n / 1_000_000).toFixed(0) : (n / 1_000_000).toFixed(1)) + "M";
  if (n >= 1_000)     return (n / 1_000).toFixed(0) + "K";
  return String(n);
}

function fmtPct(pct) {
  return Math.round(pct * 100) + "%";
}

function dayAbbr(dateStr, lang) {
  const d = new Date(dateStr + "T12:00:00");
  if (lang === "zh") {
    const map = ["日","一","二","三","四","五","六"];
    return "周" + map[d.getDay()];
  }
  return d.toLocaleDateString("en-US", { weekday: "short" }).toUpperCase();
}

function isToday(dateStr) {
  return dateStr === new Date().toLocaleDateString('en-CA');
}

function updateSliderTrack(el) {
  const min = parseFloat(el.min);
  const max = parseFloat(el.max);
  const pct = ((parseFloat(el.value) - min) / (max - min)) * 100;
  el.style.setProperty("--pct", Math.max(2, pct) + "%");
}


// ── Main ring animation ──

function setRing(ring, pct) {
  const el     = document.getElementById(ring.svgId);
  const overEl = document.getElementById(ring.overId);
  const tipEl  = document.getElementById(ring.tipId);

  const mainPct = Math.min(pct, 1.0);
  const overPct = pct > 1.0 ? Math.min(pct - 1.0, 1.0) : 0;

  requestAnimationFrame(() => {
    el.style.strokeDashoffset    = ring.circ * (1 - mainPct);
    overEl.style.strokeDashoffset = ring.circ * (1 - overPct);
  });

  // Tip tracks the leading edge: overflow arc when lapping, main arc otherwise
  const tipPct = pct > 1.0 ? overPct : mainPct;
  const angle  = 2 * Math.PI * tipPct;
  tipEl.setAttribute("cx", (140 + ring.r * Math.cos(angle)).toFixed(2));
  tipEl.setAttribute("cy", (140 + ring.r * Math.sin(angle)).toFixed(2));
  tipEl.style.opacity = mainPct > 0.02 ? "1" : "0";

  if (pct >= 1.0) {
    el.classList.add("ring-glow");
    el.style.color = ring.color;
    overEl.classList.add("ring-glow");
    overEl.style.color = ring.color;
  } else {
    el.classList.remove("ring-glow");
    overEl.classList.remove("ring-glow");
  }
}


// ── Today update ──

let _todayData = null;

function updateToday(data) {
  _todayData = data;
  const { metrics, streak, goals } = data;

  // Date
  const d = new Date(metrics.date + "T12:00:00");
  document.getElementById("date-month").textContent =
    d.toLocaleDateString("en-US", { month: "short" }).toUpperCase();
  document.getElementById("date-day").textContent = d.getDate();

  // Streak
  document.getElementById("streak-count").textContent = streak;

  // Tokens
  setRing(MAIN_RINGS[0], metrics.token_pct);
  document.getElementById("tokens-val").textContent = fmtTokens(metrics.tokens);
  document.getElementById("tokens-goal-str").textContent = ` / ${fmtGoalTokens(goals.tokens)} tokens`;
  document.getElementById("tokens-pct").textContent = fmtPct(metrics.token_pct);

  // Focus
  setRing(MAIN_RINGS[1], metrics.focus_pct);
  document.getElementById("focus-val").textContent = Math.round(metrics.focus_min) + " min";
  document.getElementById("focus-goal-str").textContent = ` / ${goals.focus_min} min`;
  document.getElementById("focus-pct").textContent = fmtPct(metrics.focus_pct);

  // Tools
  setRing(MAIN_RINGS[2], metrics.tool_pct);
  document.getElementById("tools-val").textContent = metrics.tool_calls + " calls";
  document.getElementById("tools-goal-str").textContent = ` / ${goals.tool_calls} calls`;
  document.getElementById("tools-pct").textContent = fmtPct(metrics.tool_pct);

  // Sync goal inputs
  syncGoalInputs(goals);
}

// ── Main ring hover tooltips ──

MAIN_RINGS.forEach(ring => {
  const el = document.getElementById(ring.svgId);
  el.addEventListener("mousemove", e => {
    if (!_todayData) return;
    showTooltip(buildTooltipHtml(_todayData.metrics, _todayData.goals, currentLang), e.clientX, e.clientY);
  });
  el.addEventListener("mouseleave", hideTooltip);
});

// Also on ring-stat rows
document.querySelectorAll(".ring-stat").forEach(row => {
  row.addEventListener("mousemove", e => {
    if (!_todayData) return;
    showTooltip(buildTooltipHtml(_todayData.metrics, _todayData.goals, currentLang), e.clientX, e.clientY);
  });
  row.addEventListener("mouseleave", hideTooltip);
});


// ── History mini rings ──

let _historyData = [];

function buildMiniSVG(day) {
  const pcts = [day.token_pct, day.focus_pct, day.tool_pct];
  const colors = ["#FF375F", "#30D158", "#0A84FF"];
  const cx = MINI.size / 2;
  const cy = MINI.size / 2;

  let tracks = "";
  let arcs   = "";

  MINI.r.forEach((r, i) => {
    const circ = MINI.circs[i];
    const offset = circ * (1 - Math.min(pcts[i], 1.0));
    const glow = pcts[i] >= 1.0 ? `filter: drop-shadow(0 0 5px ${colors[i]});` : "";

    tracks += `<circle class="mini-ring-track" cx="${cx}" cy="${cy}" r="${r}"
      stroke="${colors[i]}" stroke-opacity="0.15" stroke-width="${MINI.stroke}" />`;

    arcs += `<circle class="mini-ring-progress" cx="${cx}" cy="${cy}" r="${r}"
      stroke="${colors[i]}" stroke-width="${MINI.stroke}"
      stroke-dasharray="${circ}" stroke-dashoffset="${circ}"
      data-offset="${offset}" style="${glow}" />`;
  });

  return `<svg class="history-day-svg" width="${MINI.size}" height="${MINI.size}"
    viewBox="0 0 ${MINI.size} ${MINI.size}">${tracks}${arcs}</svg>`;
}

function updateHistory(days) {
  _historyData = days;
  const container = document.getElementById("history-rings");
  container.innerHTML = "";

  days.forEach(day => {
    const today = isToday(day.date);
    const col = document.createElement("div");
    col.className = "history-day";

    col.innerHTML = buildMiniSVG(day);

    const label = document.createElement("div");
    label.className = "history-day-label" + (today ? " today-label" : "");
    label.setAttribute("data-date", day.date);
    // Labels set by applyHistoryLabels()
    col.appendChild(label);

    // Click → date detail page
    col.addEventListener("click", () => { hideTooltip(); showDateDetailPage(day.date); });

    // Hover tooltip
    col.addEventListener("mousemove", e => {
      showTooltip(buildTooltipHtml(day, null, currentLang), e.clientX, e.clientY);
    });
    col.addEventListener("mouseleave", hideTooltip);

    container.appendChild(col);

    // Animate arcs after DOM insertion
    requestAnimationFrame(() => {
      requestAnimationFrame(() => {
        col.querySelectorAll(".mini-ring-progress").forEach(arc => {
          arc.style.strokeDashoffset = arc.dataset.offset;
        });
      });
    });
  });

  applyHistoryLabels();
}

function applyHistoryLabels() {
  document.querySelectorAll(".history-day-label[data-date]").forEach(el => {
    const dateStr = el.dataset.date;
    if (isToday(dateStr)) {
      el.textContent = currentLang === "zh" ? "今天" : "Today";
    } else {
      el.textContent = dayAbbr(dateStr, currentLang);
    }
  });
}


// ── Goals: slider + number input sync ──

// scale = factor between the number input's display unit and raw value
// tokens: display in M (scale=1e6), others: raw (scale=1)
const GOAL_CONFIGS = [
  { slider: "goal-tokens", num: "goal-tokens-num", scale: 1_000_000, min: 100_000, sliderMax: 50_000_000 },
  { slider: "goal-focus",  num: "goal-focus-num",  scale: 1,         min: 15,      sliderMax: 1440       },
  { slider: "goal-tools",  num: "goal-tools-num",  scale: 1,         min: 1,       sliderMax: 500        },
];

// raw → display string for number input
function _numDisplay(rawVal, scale) {
  if (scale === 1) return String(rawVal);
  const v = rawVal / scale;
  return Number.isInteger(v) ? String(v) : v.toFixed(1);
}

// display string → raw value
function _numParse(displayStr, scale) {
  return Math.round(parseFloat(displayStr) * scale) || 0;
}

async function doPostGoals() {
  const tokens    = _numParse(document.getElementById("goal-tokens-num").value, 1_000_000);
  const focus_min = parseInt(document.getElementById("goal-focus-num").value);
  const tool_calls = parseInt(document.getElementById("goal-tools-num").value);
  try {
    await fetch("/api/goals", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ tokens, focus_min, tool_calls }),
    });
    await refresh();
  } catch (e) {
    console.error("Failed to save goals", e);
  }
}

function syncGoalInputs(goals) {
  const rawVals = [goals.tokens, goals.focus_min, goals.tool_calls];
  GOAL_CONFIGS.forEach((cfg, i) => {
    const slider = document.getElementById(cfg.slider);
    const numEl  = document.getElementById(cfg.num);
    const raw = rawVals[i];
    slider.value = Math.min(raw, cfg.sliderMax);
    numEl.value  = _numDisplay(raw, cfg.scale);
    updateSliderTrack(slider);
  });
}

GOAL_CONFIGS.forEach(cfg => {
  const slider = document.getElementById(cfg.slider);
  const numEl  = document.getElementById(cfg.num);

  // Slider moves → update number display
  slider.addEventListener("input", () => {
    numEl.value = _numDisplay(parseFloat(slider.value), cfg.scale);
    updateSliderTrack(slider);
  });
  slider.addEventListener("change", doPostGoals);

  // Typing in number box → update slider position (visual only)
  numEl.addEventListener("input", () => {
    const raw = _numParse(numEl.value, cfg.scale);
    if (raw >= cfg.min) {
      slider.value = Math.min(raw, cfg.sliderMax);
      updateSliderTrack(slider);
    }
  });

  // Enter key → confirm immediately
  numEl.addEventListener("keydown", e => {
    if (e.key !== "Enter") return;
    e.preventDefault();
    const raw = _numParse(numEl.value, cfg.scale);
    if (raw >= cfg.min) doPostGoals();
    else numEl.value = _numDisplay(parseFloat(slider.value), cfg.scale); // revert
  });
});


// ── Agent chips ──────────────────────────────────────────────────────────────

const AGENT_COLORS = {
  claude_code: "#FF375F",
  codex:       "#10A37F",
  gemini:      "#4285F4",
  opencode:    "#8B5CF6",
};

let _agentsData = [];

function _hexToRgba(hex, alpha) {
  const r = parseInt(hex.slice(1, 3), 16);
  const g = parseInt(hex.slice(3, 5), 16);
  const b = parseInt(hex.slice(5, 7), 16);
  return `rgba(${r},${g},${b},${alpha})`;
}

function renderAgentChips() {
  const container = document.getElementById("agent-chips");
  container.innerHTML = "";
  _agentsData.forEach(agent => {
    const color = AGENT_COLORS[agent.id] || "#8E8E93";
    const chip = document.createElement("button");

    if (!agent.available) {
      chip.className = "agent-chip unavailable";
      chip.disabled = true;
      chip.title = `${agent.label} not installed (${agent.dir})`;
    } else if (agent.enabled) {
      chip.className = "agent-chip enabled";
      chip.style.borderColor  = color;
      chip.style.color        = color;
      chip.style.background   = _hexToRgba(color, 0.12);
    } else {
      chip.className = "agent-chip disabled";
    }

    chip.innerHTML = `<span class="agent-chip-dot"></span>${agent.label}`;

    if (agent.available) {
      chip.addEventListener("click", async () => {
        const currentEnabled = _agentsData.filter(a => a.enabled).map(a => a.id);
        const newEnabled = agent.enabled
          ? currentEnabled.filter(id => id !== agent.id)
          : [...currentEnabled, agent.id];
        if (newEnabled.length === 0) return;   // must keep at least one
        try {
          await fetch("/api/agents", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ enabled: newEnabled }),
          });
          await loadAgents();
          await refresh();
        } catch (e) {
          console.error("Failed to toggle agent", e);
        }
      });
    }
    container.appendChild(chip);
  });
}

async function loadAgents() {
  try {
    _agentsData = await fetch("/api/agents").then(r => r.json());
    renderAgentChips();
  } catch (e) {
    console.error("Failed to load agents", e);
  }
}


// ── Main refresh ──

async function refresh() {
  try {
    const [todayData, historyData] = await Promise.all([
      fetch("/api/today").then(r => r.json()),
      fetch("/api/history").then(r => r.json()),
    ]);
    updateToday(todayData);
    updateHistory(historyData);
    applyHistoryLabels();
    document.getElementById("last-updated").textContent =
      new Date().toLocaleTimeString();
  } catch (e) {
    console.error("Refresh failed", e);
  }
}

// Initial load
setTimeout(() => { loadAgents(); refresh(); }, 100);

// Auto-refresh every 60 seconds
setInterval(refresh, 60_000);


// ═══════════════════════════════════════════════════
// ── Detail page ──
// ═══════════════════════════════════════════════════

const METRIC_META = {
  tokens: {
    zhName: "消耗",
    enName: "Consume",
    color: "#FF375F",
    fmtVal:  v => fmtTokens(v),
    fmtGoal: v => fmtGoalTokens(v) + " tokens",
  },
  focus: {
    zhName: "专注",
    enName: "Focus",
    color: "#30D158",
    fmtVal:  v => Math.round(v) + " min",
    fmtGoal: v => v + " min",
  },
  tools: {
    zhName: "行动",
    enName: "Action",
    color: "#0A84FF",
    fmtVal:  v => v + " calls",
    fmtGoal: v => v + " calls",
  },
};

let _currentDetailMetric = null;

function showDetailPage(metric) {
  _currentDetailMetric = metric;
  const meta = METRIC_META[metric];
  const page = document.getElementById("page-detail");

  // Color theme
  const miniRing = document.getElementById("detail-mini-ring");
  const arc = document.getElementById("detail-ring-arc");
  miniRing.style.color = meta.color;
  arc.style.stroke = meta.color;
  arc.style.strokeDashoffset = "144.51"; // reset

  document.getElementById("detail-title").textContent =
    currentLang === "zh" ? meta.zhName : meta.enName;
  document.getElementById("detail-title").style.color = meta.color;

  // Show page
  page.classList.add("visible");
  page.setAttribute("aria-hidden", "false");
  document.body.style.overflow = "hidden";

  // Apply lang on detail page elements
  page.querySelectorAll(".zh").forEach(el => {
    el.style.display = currentLang === "zh" ? "" : "none";
  });
  page.querySelectorAll(".en").forEach(el => {
    el.style.display = currentLang === "en" ? "" : "none";
  });

  // Fetch and render
  const today = new Date().toLocaleDateString('en-CA');
  fetch(`/api/hourly?metric=${metric}&d=${today}`)
    .then(r => r.json())
    .then(data => renderDetail(data, meta))
    .catch(e => console.error("Detail fetch failed", e));
}

function hideDetailPage() {
  const page = document.getElementById("page-detail");
  page.classList.remove("visible");
  page.setAttribute("aria-hidden", "true");
  document.body.style.overflow = "";
  _currentDetailMetric = null;
}

function renderDetail(data, meta) {
  const { hourly, total, goal } = data;
  const pct = goal > 0 ? total / goal : 0;
  const CIRC = 144.51;

  // Mini ring
  const arc = document.getElementById("detail-ring-arc");
  requestAnimationFrame(() => {
    arc.style.transition = "stroke-dashoffset 1s cubic-bezier(0.4,0,0.2,1)";
    arc.style.strokeDashoffset = CIRC * (1 - Math.min(pct, 1));
    if (pct >= 1) arc.style.filter = `drop-shadow(0 0 8px ${meta.color})`;
  });
  document.getElementById("detail-mini-pct").textContent = fmtPct(pct);

  // Values header
  document.getElementById("detail-val-current").textContent = meta.fmtVal(total);
  document.getElementById("detail-val-goal").textContent = meta.fmtGoal(goal);
  document.getElementById("detail-summary-val").textContent = meta.fmtVal(total);

  renderHourlyChart(document.getElementById("detail-chart"), hourly, meta.color, meta.fmtVal);
}

function renderHourlyChart(svgEl, hourly, color, fmtVal, gradId = "hbargrad") {
  svgEl.innerHTML = "";
  const svg = svgEl;

  // Layout
  const cx0 = 28, cxEnd = 472, cy0 = 14, cyAxis = 148;
  const cw = cxEnd - cx0;
  const ch = cyAxis - cy0;
  const slotW = cw / 24;
  const barW = Math.max(slotW * 0.58, 5);

  const maxVal = Math.max(...hourly, 1);

  const NS = "http://www.w3.org/2000/svg";
  const FONT = "-apple-system,BlinkMacSystemFont,sans-serif";
  const mk = (tag, attrs, text) => {
    const e = document.createElementNS(NS, tag);
    Object.entries(attrs).forEach(([k, v]) => e.setAttribute(k, v));
    if (text !== undefined) e.textContent = text;
    return e;
  };

  // ── Gradient ──────────────────────────────────────────────────────────────
  const defs = mk("defs", {});
  const gradHovId = gradId + "-hov";
  const grad = mk("linearGradient", { id: gradId, x1: "0", y1: "1", x2: "0", y2: "0" });
  grad.appendChild(mk("stop", { offset: "0%",   "stop-color": color, "stop-opacity": "0.18" }));
  grad.appendChild(mk("stop", { offset: "100%", "stop-color": color, "stop-opacity": "1.0"  }));
  defs.appendChild(grad);
  // Hover highlight gradient (brighter)
  const gradHov = mk("linearGradient", { id: gradHovId, x1: "0", y1: "1", x2: "0", y2: "0" });
  gradHov.appendChild(mk("stop", { offset: "0%",   "stop-color": color, "stop-opacity": "0.4" }));
  gradHov.appendChild(mk("stop", { offset: "100%", "stop-color": "#FFFFFF", "stop-opacity": "1.0" }));
  defs.appendChild(gradHov);
  svg.appendChild(defs);


  // ── Bars ─────────────────────────────────────────────────────────────────
  const bars = [];
  hourly.forEach((val, i) => {
    const x = cx0 + i * slotW + (slotW - barW) / 2;
    const barH = (val / maxVal) * ch;
    const bar = mk("rect", {
      x, y: cyAxis - barH,
      width: barW, height: barH,
      rx: Math.min(3, barW / 2),
      fill: val > 0 ? `url(#${gradId})` : "none",
      opacity: "0",
      style: "cursor: default;",
    });
    bar._val = val;
    bars.push(bar);
    svg.appendChild(bar);
  });

  // ── Axis line ─────────────────────────────────────────────────────────────
  svg.appendChild(mk("line", {
    x1: cx0, y1: cyAxis, x2: cxEnd, y2: cyAxis,
    stroke: "#3A3A3C", "stroke-width": "1",
  }));

  // ── X-axis labels ─────────────────────────────────────────────────────────
  [0, 6, 12, 18, 23].forEach(h => {
    const x = cx0 + (h + 0.5) * slotW;
    svg.appendChild(mk("text", {
      x, y: cyAxis + 14, "text-anchor": "middle",
      fill: "#8E8E93", "font-size": "10", "font-family": FONT,
    }, `${String(h).padStart(2, "0")}:00`));
  });

  // ── Invisible hit areas + hover tooltip ──────────────────────────────────
  hourly.forEach((val, i) => {
    const hitX = cx0 + i * slotW;
    const hit = mk("rect", {
      x: hitX, y: cy0,
      width: slotW, height: cyAxis - cy0 + 10,
      fill: "transparent",
      style: "cursor: crosshair;",
    });

    const bar = bars[i];

    hit.addEventListener("mouseenter", () => {
      if (val > 0) {
        bar.setAttribute("fill", `url(#${gradHovId})`);
        const hourLabel = `${String(i).padStart(2, "0")}:00 – ${String(i + 1).padStart(2, "0")}:00`;
        showTooltip(
          `<div class="tooltip-date">${hourLabel}</div>` +
          `<div class="tooltip-row"><span style="color:${color}">${fmtVal(val)}</span></div>`,
          0, 0   // repositioned in mousemove
        );
      }
    });

    hit.addEventListener("mousemove", e => {
      if (val > 0) positionTooltip(e.clientX, e.clientY);
    });

    hit.addEventListener("mouseleave", () => {
      if (val > 0) bar.setAttribute("fill", `url(#${gradId})`);
      hideTooltip();
    });

    svg.appendChild(hit);
  });

  // ── Fade bars in (staggered) ─────────────────────────────────────────────
  requestAnimationFrame(() => requestAnimationFrame(() => {
    bars.forEach((bar, i) => {
      if (bar._val <= 0) return;
      bar.style.transition = `opacity 0.5s ease ${i * 12}ms`;
      bar.setAttribute("opacity", "1");
    });
  }));
}

// ═══════════════════════════════════════════════════
// ── Date detail page (history click) ──
// ═══════════════════════════════════════════════════

let _currentDateDetail = null;

async function showDateDetailPage(dateStr) {
  _currentDateDetail = dateStr;
  const page = document.getElementById("page-date-detail");

  // Date title
  const d = new Date(dateStr + "T12:00:00");
  document.getElementById("date-detail-title").textContent =
    currentLang === "zh"
      ? d.toLocaleDateString("zh-CN", { month: "long", day: "numeric", weekday: "long" })
      : d.toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric" });

  // Show page
  page.classList.add("visible");
  page.setAttribute("aria-hidden", "false");
  document.body.style.overflow = "hidden";
  page.querySelectorAll(".zh").forEach(el => { el.style.display = currentLang === "zh" ? "" : "none"; });
  page.querySelectorAll(".en").forEach(el => { el.style.display = currentLang === "en" ? "" : "none"; });

  // Placeholder while loading
  const sections = document.getElementById("date-detail-sections");
  sections.innerHTML = '<div class="dds-loading">…</div>';

  try {
    const [tokData, focData, toolData] = await Promise.all([
      fetch(`/api/hourly?metric=tokens&d=${dateStr}`).then(r => r.json()),
      fetch(`/api/hourly?metric=focus&d=${dateStr}`).then(r => r.json()),
      fetch(`/api/hourly?metric=tools&d=${dateStr}`).then(r => r.json()),
    ]);
    renderDateDetailSections(sections, [
      { data: tokData,  meta: METRIC_META.tokens },
      { data: focData,  meta: METRIC_META.focus  },
      { data: toolData, meta: METRIC_META.tools  },
    ]);
  } catch (e) {
    sections.innerHTML = '<div class="dds-loading">Failed to load</div>';
    console.error("Date detail fetch failed", e);
  }
}

function renderDateDetailSections(container, items) {
  container.innerHTML = "";
  items.forEach(({ data, meta }, idx) => {
    const pct = data.goal > 0 ? data.total / data.goal : 0;

    const section = document.createElement("div");
    section.className = "dds-section";

    // Header row
    const header = document.createElement("div");
    header.className = "dds-header";
    header.innerHTML =
      `<span class="dds-dot" style="background:${meta.color}"></span>` +
      `<span class="dds-name" style="color:${meta.color}">` +
        `<span class="zh">${meta.zhName}</span>` +
        `<span class="en">${meta.enName}</span>` +
      `</span>` +
      `<span class="dds-values">${meta.fmtVal(data.total)} / ${meta.fmtGoal(data.goal)}</span>` +
      `<span class="dds-pct" style="color:${meta.color}">${fmtPct(pct)}</span>`;
    // Apply lang
    header.querySelectorAll(".zh").forEach(el => { el.style.display = currentLang === "zh" ? "" : "none"; });
    header.querySelectorAll(".en").forEach(el => { el.style.display = currentLang === "en" ? "" : "none"; });

    // Chart
    const chartWrap = document.createElement("div");
    chartWrap.className = "dds-chart-wrap";
    const svgEl = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svgEl.setAttribute("viewBox", "0 0 510 185");
    svgEl.setAttribute("preserveAspectRatio", "xMidYMid meet");
    svgEl.style.cssText = "width:100%;height:auto;display:block;";
    chartWrap.appendChild(svgEl);

    section.appendChild(header);
    section.appendChild(chartWrap);
    container.appendChild(section);

    renderHourlyChart(svgEl, data.hourly, meta.color, meta.fmtVal, `hbargrad-dd${idx}`);
  });
}

function hideDateDetailPage() {
  const page = document.getElementById("page-date-detail");
  page.classList.remove("visible");
  page.setAttribute("aria-hidden", "true");
  document.body.style.overflow = "";
  _currentDateDetail = null;
}

document.getElementById("date-detail-back").addEventListener("click", hideDateDetailPage);


// Click handlers: ring-stat rows open detail page
document.querySelectorAll(".ring-stat[data-ring]").forEach(row => {
  row.addEventListener("click", () => showDetailPage(row.dataset.ring));
});

// Back button
document.getElementById("detail-back").addEventListener("click", hideDetailPage);

// ESC to close
document.addEventListener("keydown", e => {
  if (e.key !== "Escape") return;
  if (_currentDetailMetric) hideDetailPage();
  else if (_currentDateDetail) hideDateDetailPage();
});

// ── Hash-based deep-link navigation ──────────────────────────────────────────
// menubar.py opens "http://localhost:8765/#detail=tokens" to navigate directly
// to the hourly detail page for a specific metric.

function handleHashNav() {
  const hash = window.location.hash;
  if (!hash.startsWith("#detail=")) return;
  const metric = hash.slice(8);   // "tokens" | "focus" | "tools"
  if (!METRIC_META[metric]) return;
  // Clear the hash so Back navigation doesn't re-trigger
  window.history.replaceState(null, "", window.location.pathname);
  if (_todayData) {
    showDetailPage(metric);
  } else {
    // Data not loaded yet — wait for the first refresh then open
    const tid = setInterval(() => {
      if (_todayData) {
        clearInterval(tid);
        showDetailPage(metric);
      }
    }, 100);
  }
}

window.addEventListener("hashchange", handleHashNav);
// Also check on initial page load (in case the URL already has a hash)
window.addEventListener("load", handleHashNav);


// ════════════════════════════════════════════════════════════════════════
// v1.3.0 Living Wrapped — capsule overlay, shelf, anniversary, CTA banner
// (Implements R6 file plan + DR1-DR7 design decisions + CEO cherry-picks)
// ════════════════════════════════════════════════════════════════════════

const I18N = {
  generate_cta: { zh: m => `生成 ${m} 月份胶囊`, en: m => `Your ${m} capsule is ready to lock` },
  generate_btn: { zh: "生成", en: "Generate" },
  retry_btn:    { zh: "重试", en: "Retry" },
  generated:    { zh: "已生成 ✓", en: "Generated ✓" },
  generate_fail:{ zh: "保存失败", en: "Couldn't save" },
  anniv_open:   { zh: "打开胶囊", en: "Open" },
  active_days:  { zh: "活跃天数", en: "Active days" },
  perfect_days: { zh: "完美天数", en: "Perfect days" },
  longest_streak: { zh: "最长连续", en: "Longest streak" },
  best_token_day: { zh: "最佳 tokens 日", en: "Best token day" },
  highlights:   { zh: "亮点", en: "Highlights" },
  records:      { zh: "个人历史", en: "Personal records" },
  lifetime_tokens: { zh: "累计 tokens", en: "Lifetime tokens" },
  lifetime_focus: { zh: "累计专注", en: "Lifetime focus" },
  lifetime_calls: { zh: "累计行动", en: "Lifetime calls" },
  best_ever:    { zh: "历史最佳日", en: "Best day ever" },
  longest_ever: { zh: "最长历史连续", en: "Longest streak ever" },
  by_agent:     { zh: "记录于", en: "Recorded with" },
  shelf_empty:  { zh: "你的第一个胶囊会在下个月初出现。", en: "Your first capsule will appear here on the 1st of next month." },
  open_folder:  { zh: "打开胶囊文件夹", en: "Open Capsule Folder" },
  saved_to:     { zh: "保存于", en: "Saved to" },
  baseline_month: { zh: "基线月份 — 下个月开始有对比", en: "Your baseline month — comparisons start next month" },
  weekdays_short: {
    zh: ["一", "二", "三", "四", "五", "六", "日"],
    en: ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"],
  },
  partial_coverage: { zh: "部分数据 — 一些日期缺失", en: "Partial coverage — some days missing" },
};

function t(key, ...args) {
  const entry = I18N[key];
  if (!entry) return key;
  const v = entry[currentLang] ?? entry.en;
  return typeof v === "function" ? v(...args) : v;
}

function fmtFocusMin(min) {
  if (min < 60) return Math.round(min) + "m";
  const h = Math.floor(min / 60);
  const m = Math.round(min % 60);
  return m > 0 ? `${h}h ${m}m` : `${h}h`;
}

const _MONTH_LABELS = {
  en: ["January","February","March","April","May","June","July","August","September","October","November","December"],
  zh: ["一月","二月","三月","四月","五月","六月","七月","八月","九月","十月","十一月","十二月"],
};

function fmtPeriodLabel(periodId, lang) {
  const parts = periodId.split("-");
  const y = parseInt(parts[0], 10);
  const m = parseInt(parts[1], 10);
  if (!y || !m || m < 1 || m > 12) return periodId;
  const arr = _MONTH_LABELS[lang === "zh" ? "zh" : "en"];
  return `${arr[m - 1]} ${y}`;
}

// ── Hash routing ────────────────────────────────────────────────────────────

function _parseHash() {
  const h = (location.hash || "").replace(/^#/, "");
  if (h === "shelf") return { route: "shelf" };
  if (h.startsWith("capsule=")) {
    const pid = h.slice("capsule=".length);
    return { route: "capsule", periodId: pid };
  }
  return { route: "dashboard" };
}

function _hideAllOverlays() {
  ["page-detail", "page-date-detail", "page-capsule", "page-shelf"].forEach(id => {
    const el = document.getElementById(id);
    if (!el) return;
    el.classList.remove("visible");
    el.setAttribute("aria-hidden", "true");
  });
  document.body.style.overflow = "";
}

let _livePollTimer = null;

function _showCapsuleOverlay(periodId) {
  const page = document.getElementById("page-capsule");
  page.classList.add("visible");
  page.setAttribute("aria-hidden", "false");
  document.body.style.overflow = "hidden";
  page.querySelectorAll(".zh").forEach(el => el.style.display = currentLang === "zh" ? "" : "none");
  page.querySelectorAll(".en").forEach(el => el.style.display = currentLang === "en" ? "" : "none");
  loadCapsuleView(periodId);
}

function _showShelfOverlay() {
  const page = document.getElementById("page-shelf");
  page.classList.add("visible");
  page.setAttribute("aria-hidden", "false");
  document.body.style.overflow = "hidden";
  page.querySelectorAll(".zh").forEach(el => el.style.display = currentLang === "zh" ? "" : "none");
  page.querySelectorAll(".en").forEach(el => el.style.display = currentLang === "en" ? "" : "none");
  loadShelf();
}

function _stopLivePoll() {
  if (_livePollTimer) {
    clearInterval(_livePollTimer);
    _livePollTimer = null;
  }
}

function _startLivePoll(periodId) {
  _stopLivePoll();
  _livePollTimer = setInterval(() => {
    if (document.visibilityState === "visible" &&
        location.hash === "#capsule=current") {
      loadCapsuleView(periodId, { silent: true });
    }
  }, 60_000);
}

function handleHashChange() {
  const { route, periodId } = _parseHash();
  if (route === "capsule") {
    _hideAllOverlays();
    _showCapsuleOverlay(periodId);
    if (periodId === "current") _startLivePoll("current");
    else _stopLivePoll();
  } else if (route === "shelf") {
    _stopLivePoll();
    _hideAllOverlays();
    _showShelfOverlay();
  } else {
    _stopLivePoll();
    _hideAllOverlays();
  }
}

window.addEventListener("hashchange", handleHashChange);

// ESC key closes overlay (DR7 a11y)
document.addEventListener("keydown", e => {
  if (e.key !== "Escape") return;
  const onOverlay = location.hash.startsWith("#capsule=") || location.hash === "#shelf";
  if (onOverlay) {
    location.hash = "";
  }
});

document.getElementById("capsule-back").addEventListener("click", () => {
  location.hash = "";
});
document.getElementById("shelf-back").addEventListener("click", () => {
  location.hash = "";
});

// Page Visibility — pause poll when tab hidden
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible" &&
      location.hash === "#capsule=current") {
    loadCapsuleView("current", { silent: true });
  }
});


// ── Capsule rendering ──────────────────────────────────────────────────────

function _formatDelta(value, kind, lang) {
  if (value === null || value === undefined) return null;
  const sign = value > 0 ? "up" : value < 0 ? "down" : "zero";
  const abs = Math.abs(value);
  const label = `${(abs * 100).toFixed(0)}%`;
  return { sign, label };
}

function renderDeltaStrip(view) {
  const container = document.getElementById("capsule-delta-strip");
  container.innerHTML = "";

  const delta = view.delta_prev || {};
  const tokens = _formatDelta(delta.tokens);
  const focus = _formatDelta(delta.focus_min);
  const tools = _formatDelta(delta.tool_calls);

  // First-month suppression (Q7): if all three are null AND this isn't current,
  // show baseline message instead
  const allNull = tokens === null && focus === null && tools === null;
  if (allNull) {
    const msg = document.createElement("div");
    msg.className = "capsule-delta-baseline";
    msg.textContent = t("baseline_month");
    container.appendChild(msg);
    return;
  }

  const COLORS = { tokens: "var(--red)", focus: "var(--green)", tool_calls: "var(--blue)" };

  [["tokens", tokens], ["focus_min", focus], ["tool_calls", tools]].forEach(([key, d]) => {
    if (d === null) return;
    const chip = document.createElement("span");
    chip.className = `delta-chip ${d.sign}`;
    chip.style.color = COLORS[key === "focus_min" ? "focus" : key];
    chip.textContent = d.label;
    container.appendChild(chip);
  });
}

function renderHighlights(view) {
  const container = document.getElementById("capsule-highlights");
  const h = view.highlights || {};
  container.innerHTML = "";

  const title = document.createElement("div");
  title.className = "capsule-section-title";
  title.textContent = t("highlights");
  container.appendChild(title);

  const rows = [
    [t("active_days"), `${h.active_days ?? 0} / ${view.daily?.length ?? 0}`],
    [t("perfect_days"), String(h.perfect_days ?? 0)],
    [t("longest_streak"), String(h.longest_streak ?? 0)],
  ];
  rows.forEach(([label, val]) => {
    const row = document.createElement("div");
    row.className = "highlights-row";
    row.innerHTML = `<span class="highlights-label">${label}</span>
                     <span class="highlights-value">${val}</span>`;
    container.appendChild(row);
  });

  if (h.best_token_day) {
    const best = document.createElement("div");
    best.className = "highlights-best-day";
    best.innerHTML = `<span class="highlights-best-day-label">${t("best_token_day")}</span>
                      <span class="highlights-best-day-text">${h.best_token_day.date} — ${fmtTokens(h.best_token_day.value)}</span>`;
    container.appendChild(best);
  }
}

function renderPersonalRecords(view) {
  const container = document.getElementById("capsule-records");
  const r = view.personal_records || {};
  container.innerHTML = "";

  const title = document.createElement("div");
  title.className = "capsule-section-title";
  title.textContent = t("records");
  container.appendChild(title);

  const lines = [
    [t("lifetime_tokens"), fmtTokens(r.lifetime_tokens || 0)],
    [t("lifetime_focus"), fmtFocusMin(r.lifetime_focus_min || 0)],
    [t("lifetime_calls"), String(r.lifetime_tool_calls || 0)],
  ];
  lines.forEach(([label, val]) => {
    const row = document.createElement("div");
    row.className = "records-line";
    row.innerHTML = `<span class="records-label">${label}</span>
                     <span class="records-value">${val}</span>`;
    container.appendChild(row);
  });

  if (r.best_token_day_ever) {
    const best = document.createElement("div");
    best.className = "records-best-line";
    best.innerHTML = `<strong>${t("best_ever")}:</strong> ${r.best_token_day_ever.date} — ${fmtTokens(r.best_token_day_ever.value)}`;
    container.appendChild(best);
  }
  const ls = r.longest_streak_ever;
  if (ls && ls.value > 0) {
    const streak = document.createElement("div");
    streak.className = "records-best-line";
    streak.innerHTML = `<strong>${t("longest_ever")}:</strong> ${ls.value} ${currentLang === "zh" ? "天" : "days"}${ls.ended_on ? ` (→ ${ls.ended_on})` : ""}`;
    container.appendChild(streak);
  }
}

function renderByAgent(view) {
  const container = document.getElementById("capsule-by-agent");
  const list = view.by_agent || [];
  container.innerHTML = "";
  if (list.length === 0) return;

  const title = document.createElement("div");
  title.className = "capsule-section-title";
  title.textContent = t("by_agent");
  container.appendChild(title);

  const labels = { claude_code: "Claude Code", codex: "Codex", gemini: "Gemini CLI", opencode: "OpenCode" };
  list.forEach(a => {
    const row = document.createElement("div");
    row.className = "by-agent-row";
    const color = AGENT_COLORS[a.id] || "#8E8E93";
    row.innerHTML = `<span class="agent-chip-dot" style="background:${color}"></span>
                     <span class="by-agent-name">${labels[a.id] || a.id}</span>
                     <span class="by-agent-num" style="color:var(--red)">${fmtTokens(a.tokens)}</span>
                     <span class="by-agent-num" style="color:var(--green)">${fmtFocusMin(a.focus_min)}</span>
                     <span class="by-agent-num" style="color:var(--blue)">${a.tool_calls}</span>`;
    container.appendChild(row);
  });
}

// Calendar grid (DR6) — 7 cols x N rows, weekday headers (Mon-first per locale convention)
function renderCalendarGrid(view) {
  const container = document.getElementById("capsule-calendar");
  container.innerHTML = "";

  const periodStart = new Date(view.period.start + "T12:00:00");
  const periodEnd = new Date(view.period.end + "T12:00:00");
  const goals = view.period.goals_at_lock || {};
  const dayMap = new Map();
  (view.daily || []).forEach(d => dayMap.set(d.date, d));

  // Weekday headers (Mon-first)
  const wdays = t("weekdays_short");
  wdays.forEach(label => {
    const h = document.createElement("div");
    h.className = "calendar-weekday";
    h.textContent = label;
    container.appendChild(h);
  });

  // Compute leading empty cells (Mon=0 .. Sun=6)
  const dowMon = (d) => (d.getDay() + 6) % 7;
  const lead = dowMon(periodStart);
  for (let i = 0; i < lead; i++) {
    const empty = document.createElement("div");
    empty.className = "calendar-cell empty";
    container.appendChild(empty);
  }

  const todayIso = new Date().toLocaleDateString("en-CA");
  for (let d = new Date(periodStart); d <= periodEnd; d.setDate(d.getDate() + 1)) {
    const iso = d.toLocaleDateString("en-CA");
    const data = dayMap.get(iso);
    const isWeekend = d.getDay() === 0 || d.getDay() === 6;
    const isTodayCell = iso === todayIso;

    const cell = document.createElement("div");
    cell.className = "calendar-cell"
                   + (isWeekend ? " weekend" : "")
                   + (isTodayCell ? " today" : "");
    cell.setAttribute("aria-label",
      `${iso}, ${data ? fmtTokens(data.tokens) + " tokens, " + Math.round(data.focus_min) + "m focus, " + data.tool_calls + " calls" : "no activity"}`);

    const svg = _buildMiniRingSVG(data, goals);
    cell.innerHTML = svg + `<span class="calendar-day-num">${d.getDate()}</span>`;
    container.appendChild(cell);
  }
}

function _buildMiniRingSVG(day, goals) {
  const SIZE = 32, STROKE = 4;
  const radii = [12, 8, 4];
  const colors = ["#FF375F", "#30D158", "#0A84FF"];
  if (!day) {
    // Empty placeholder ring
    return `<svg class="calendar-cell-svg" width="${SIZE}" height="${SIZE}"><circle cx="${SIZE/2}" cy="${SIZE/2}" r="12" stroke="${colors[0]}" stroke-opacity="0.1" stroke-width="${STROKE}" fill="none"/></svg>`;
  }
  const pcts = [
    goals.tokens ? day.tokens / goals.tokens : 0,
    goals.focus_min ? day.focus_min / goals.focus_min : 0,
    goals.tool_calls ? day.tool_calls / goals.tool_calls : 0,
  ];
  let arcs = "";
  radii.forEach((r, i) => {
    const c = 2 * Math.PI * r;
    const offset = c * (1 - Math.min(pcts[i], 1));
    arcs += `<circle cx="${SIZE/2}" cy="${SIZE/2}" r="${r}" stroke="${colors[i]}" stroke-opacity="0.15" stroke-width="${STROKE}" fill="none"/>`;
    arcs += `<circle cx="${SIZE/2}" cy="${SIZE/2}" r="${r}" stroke="${colors[i]}" stroke-width="${STROKE}" fill="none" stroke-linecap="round" stroke-dasharray="${c}" stroke-dashoffset="${offset}" transform="rotate(-90 ${SIZE/2} ${SIZE/2})"/>`;
  });
  return `<svg class="calendar-cell-svg" width="${SIZE}" height="${SIZE}">${arcs}</svg>`;
}

// Capsule note editor (CEO #3) — debounced PATCH on locked snapshots only
let _noteSaveTimer = null;
let _currentCapsulePid = null;
function _setupNoteEditor(view) {
  const ta = document.getElementById("capsule-note");
  const status = document.getElementById("capsule-note-status");
  const note = view.user_note || {};
  ta.value = note.text || "";
  ta.disabled = !view.period.is_locked;  // Live view: read-only until locked
  status.textContent = note.edited_at ? `${currentLang === "zh" ? "上次编辑" : "Last edited"}: ${note.edited_at}` : "";

  if (!view.period.is_locked) return;

  ta.oninput = () => {
    clearTimeout(_noteSaveTimer);
    status.textContent = currentLang === "zh" ? "编辑中…" : "Editing…";
    _noteSaveTimer = setTimeout(async () => {
      try {
        const r = await fetch(`/api/capsule/${view.period.id}/note`, {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ text: ta.value }),
        });
        if (r.ok) {
          const updated = await r.json();
          status.textContent = `${currentLang === "zh" ? "已保存" : "Saved"} ${updated.user_note.edited_at}`;
        } else {
          status.textContent = currentLang === "zh" ? "保存失败" : "Save failed";
        }
      } catch (e) {
        status.textContent = currentLang === "zh" ? "保存失败" : "Save failed";
      }
    }, 800);
  };
}

function _setupCapsuleFooter(view) {
  const footer = document.getElementById("capsule-footer");
  const path = "~/Library/Application Support/VibeCodingRings/capsules/";
  footer.innerHTML = `<span>${t("saved_to")}: <code>${path}</code></span>`;
  const btn = document.createElement("button");
  btn.className = "capsule-folder-button";
  btn.textContent = t("open_folder");
  btn.onclick = () => {
    // Best-effort: file:// URL opens the user-data folder. macOS browsers
    // honor file:// for users who navigate to a file directly.
    window.open(`file://${path.replace("~", "")}`, "_blank");
  };
  footer.appendChild(btn);
}

async function loadCapsuleView(periodId, { silent = false } = {}) {
  try {
    const r = await fetch(`/api/capsule/${encodeURIComponent(periodId)}`);
    if (r.status === 404) {
      const detail = (await r.json()).detail || {};
      _renderCapsuleNotFound(periodId, detail);
      return;
    }
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    const view = await r.json();
    _renderCapsuleView(view);
    _currentCapsulePid = view.period.id;
  } catch (e) {
    if (!silent) console.error("capsule load failed", e);
  }
}

function _renderCapsuleView(view) {
  document.getElementById("capsule-period-label").textContent = view.period.label || view.period.id;
  document.getElementById("capsule-tokens").textContent = fmtTokens(view.totals?.tokens || 0);
  document.getElementById("capsule-focus").textContent = fmtFocusMin(view.totals?.focus_min || 0);
  document.getElementById("capsule-tools").textContent = String(view.totals?.tool_calls || 0);

  const lockedFlag = document.getElementById("capsule-locked-flag");
  lockedFlag.hidden = !view.period.is_locked;

  renderDeltaStrip(view);
  renderHighlights(view);
  renderPersonalRecords(view);
  renderByAgent(view);
  renderCalendarGrid(view);
  _setupNoteEditor(view);
  _setupCapsuleFooter(view);
}

function _renderCapsuleNotFound(periodId, detail) {
  // Capsule page shows a stub with a generate prompt
  document.getElementById("capsule-period-label").textContent = periodId;
  document.getElementById("capsule-tokens").textContent = "—";
  document.getElementById("capsule-focus").textContent = "—";
  document.getElementById("capsule-tools").textContent = "—";

  const calendar = document.getElementById("capsule-calendar");
  calendar.innerHTML = `<div class="shelf-empty" style="grid-column: 1 / -1;">
    ${t("generate_cta", periodId)}
    <br><br>
    <button class="banner-action" onclick="(async () => {
      const r = await fetch('/api/capsule/${periodId}', { method: 'POST' });
      if (r.ok) location.reload();
    })()">${t("generate_btn")}</button>
  </div>`;

  document.getElementById("capsule-delta-strip").innerHTML = "";
  document.getElementById("capsule-highlights").innerHTML = "";
  document.getElementById("capsule-records").innerHTML = "";
  document.getElementById("capsule-by-agent").innerHTML = "";
  document.getElementById("capsule-footer").innerHTML = "";
}


// ── Shelf ──────────────────────────────────────────────────────────────────

async function loadShelf() {
  const list = document.getElementById("shelf-list");
  list.innerHTML = "";
  try {
    const r = await fetch("/api/capsules");
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    const { current, snapshots } = await r.json();
    _renderShelf(current, snapshots);
  } catch (e) {
    console.error("shelf load failed", e);
    list.innerHTML = `<div class="shelf-empty">${t("shelf_empty")}</div>`;
  }
}

function _renderShelf(currentPid, snapshots) {
  const list = document.getElementById("shelf-list");
  list.innerHTML = "";

  // Always show "current" first
  const currentRow = document.createElement("a");
  currentRow.href = "#capsule=current";
  currentRow.className = "shelf-spine current";
  currentRow.innerHTML = `<span class="shelf-period-label">${currentPid}</span>
                          <span class="shelf-summary">${currentLang === "zh" ? "本月（实时）" : "This month (live)"}</span>
                          <span class="shelf-arrow">›</span>`;
  list.appendChild(currentRow);

  if (!snapshots || snapshots.length === 0) {
    const empty = document.createElement("div");
    empty.className = "shelf-empty";
    empty.textContent = t("shelf_empty");
    list.appendChild(empty);
    return;
  }

  snapshots.forEach(pid => {
    const row = document.createElement("a");
    row.href = `#capsule=${pid}`;
    row.className = "shelf-spine";
    row.innerHTML = `<span class="shelf-period-label">${pid}</span>
                     <span class="shelf-summary">${currentLang === "zh" ? "已封存" : "Locked"}</span>
                     <span class="shelf-arrow">›</span>`;
    list.appendChild(row);
  });
}


// ── Anniversary banner ────────────────────────────────────────────────────

async function loadAnniversaries() {
  const banner = document.getElementById("anniversary-banner");
  try {
    const r = await fetch("/api/anniversaries");
    if (!r.ok) throw new Error();
    const { matches } = await r.json();
    if (!matches || matches.length === 0) {
      banner.hidden = true;
      return;
    }
    // Show the most-resonant one (longest months_ago)
    matches.sort((a, b) => b.months_ago - a.months_ago);
    const m = matches[0];
    banner.hidden = false;
    banner.innerHTML = `<span class="banner-msg">${currentLang === "zh" ? "你" : "You were here"} ${m.anniversary_label} — ${m.label}</span>
      <a class="banner-action" href="#capsule=${m.period_id}">${t("anniv_open")}</a>`;
  } catch (e) {
    banner.hidden = true;
  }
}


// ── Generate Last Month CTA — DR2 state machine ─────────────────────────────

async function checkLastMonthCta() {
  const banner = document.getElementById("cta-banner");
  try {
    const r = await fetch("/api/capsules");
    if (!r.ok) throw new Error();
    const { current, snapshots } = await r.json();
    // Compute previous month period_id
    const [y, m] = current.split("-").map(Number);
    const prevYear = m === 1 ? y - 1 : y;
    const prevMonth = m === 1 ? 12 : m - 1;
    const prevPid = `${String(prevYear).padStart(4, "0")}-${String(prevMonth).padStart(2, "0")}`;

    if (snapshots.includes(prevPid)) {
      banner.hidden = true;
      return;
    }

    banner.hidden = false;
    banner.dataset.state = "idle";
    const niceLabel = fmtPeriodLabel(prevPid, currentLang);
    // Use safe DOM construction (textContent only) to keep banner XSS-safe.
    while (banner.firstChild) banner.removeChild(banner.firstChild);
    const msg = document.createElement("span");
    msg.className = "banner-msg";
    msg.textContent = t("generate_cta", niceLabel);
    const btn = document.createElement("button");
    btn.className = "banner-action";
    btn.id = "cta-generate-btn";
    btn.textContent = t("generate_btn");
    btn.onclick = () => _generateLastMonth(prevPid);
    banner.appendChild(msg);
    banner.appendChild(btn);
  } catch (e) {
    banner.hidden = true;
  }
}

async function _generateLastMonth(prevPid) {
  const banner = document.getElementById("cta-banner");
  banner.dataset.state = "loading";
  try {
    const r = await fetch(`/api/capsule/${prevPid}`, { method: "POST" });
    if (!r.ok) {
      const err = await r.json().catch(() => ({}));
      throw new Error(err.detail || `HTTP ${r.status}`);
    }
    banner.dataset.state = "success";
    banner.innerHTML = `<span class="banner-msg">${t("generated")}</span>
      <a class="banner-action" href="#shelf">${currentLang === "zh" ? "查看" : "View"}</a>`;
    setTimeout(() => { banner.hidden = true; }, 6000);
  } catch (e) {
    banner.dataset.state = "fail";
    banner.innerHTML = `<span class="banner-msg">${t("generate_fail")}: ${e.message || ""}</span>
      <button class="banner-action" id="cta-retry-btn">${t("retry_btn")}</button>`;
    document.getElementById("cta-retry-btn").onclick = () => _generateLastMonth(prevPid);
  }
}


// ── Update history-card "this month" link ──────────────────────────────────

async function updateThisMonthLink() {
  try {
    const r = await fetch("/api/capsule/current");
    if (!r.ok) return;
    const v = await r.json();
    document.getElementById("this-month-label").textContent = v.period?.label || "—";
    const t = v.totals || {};
    document.getElementById("this-month-summary").textContent =
      `${fmtTokens(t.tokens || 0)} · ${fmtFocusMin(t.focus_min || 0)} · ${t.tool_calls || 0}`;
  } catch (e) {
    // Silent — dashboard still works without this
  }
}


// ── Initial wiring ──────────────────────────────────────────────────────────

setTimeout(() => {
  updateThisMonthLink();
  checkLastMonthCta();
  loadAnniversaries();
  handleHashChange();  // Apply initial hash if present
}, 200);

// Refresh this-month link periodically along with main refresh
setInterval(() => {
  updateThisMonthLink();
}, 60_000);
