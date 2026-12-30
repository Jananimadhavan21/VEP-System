/* Executive Admin ERP Dashboard: interactive Spend spline chart, On-time radial gauge,
   variable-thickness Procurement pipeline band, and 12-month PO mini bar chart.
   Works completely offline using inline SVG. */
(() => {
  const NS = "http://www.w3.org/2000/svg";
  const sym = document.documentElement.dataset.cur || "₹";
  const el = (tag, attrs, parent, text) => {
    const n = document.createElementNS(NS, tag);
    for (const k in attrs || {}) n.setAttribute(k, attrs[k]);
    if (text != null) n.textContent = text;
    if (parent) parent.appendChild(n);
    return n;
  };
  const moneyShort = v => {
    const a = Math.abs(v || 0);
    if (a >= 1e7) return sym + (v / 1e7).toFixed(2).replace(/\.00$/, "") + " Cr";
    if (a >= 1e5) return sym + (v / 1e5).toFixed(a >= 1e6 ? 1 : 2).replace(/\.00$/, "") + " L";
    return sym + Math.round(v || 0).toLocaleString("en-IN");
  };
  const moneyTick = v => {
    if (v === 0) return sym + "0";
    if (v >= 1e7) return sym + +(v / 1e7).toFixed(1) + " Cr";
    if (v >= 1e5) return sym + Math.round(v / 1e5) + " L";
    return sym + Math.round(v).toLocaleString("en-IN");
  };
  const niceMax = hi => {
    if (hi <= 0) return 100;
    const raw = hi / 4, p = Math.pow(10, Math.floor(Math.log10(raw)));
    const s = [1, 2, 2.5, 5, 10].map(m => m * p).find(x => x >= raw) || raw;
    return Math.ceil(hi / s) * s;
  };
  // Monotone cubic Hermite spline (smooth, zero overshoot)
  const spline = pts => {
    const n = pts.length;
    if (n < 2) return "";
    if (n === 2) return `M${pts[0][0]},${pts[0][1]} L${pts[1][0]},${pts[1][1]}`;
    const d = [], m = [];
    for (let i = 0; i < n - 1; i++) {
      d.push((pts[i + 1][1] - pts[i][1]) / ((pts[i + 1][0] - pts[i][0]) || 1));
    }
    m[0] = d[0];
    for (let i = 1; i < n - 1; i++) {
      m[i] = d[i - 1] * d[i] <= 0 ? 0 : (2 * d[i - 1] * d[i]) / (d[i - 1] + d[i]);
    }
    m[n - 1] = d[n - 2];
    let path = `M${pts[0][0].toFixed(1)},${pts[0][1].toFixed(1)}`;
    for (let i = 0; i < n - 1; i++) {
      const h = (pts[i + 1][0] - pts[i][0]) / 3;
      const c1x = pts[i][0] + h, c1y = pts[i][1] + m[i] * h;
      const c2x = pts[i + 1][0] - h, c2y = pts[i + 1][1] - m[i + 1] * h;
      path += ` C${c1x.toFixed(1)},${c1y.toFixed(1)} ${c2x.toFixed(1)},${c2y.toFixed(1)} ${pts[i + 1][0].toFixed(1)},${pts[i + 1][1].toFixed(1)}`;
    }
    return path;
  };

  /* ---- 1. Dark Emerald Spend Analytics Dual-Area Spline Chart ---- */
  function drawSpend(host, periodData) {
    if (!host || !periodData) return;
    host.replaceChildren();
    const cur = periodData.cur || [], prev = periodData.prev || [], labels = periodData.labels || [];
    if (!cur.length) { host.innerHTML = '<div class="erp-empty">No spending data yet.</div>'; return; }

    const W = Math.max(360, host.clientWidth || 720), H = Math.max(210, Math.min(255, host.clientHeight || 226));
    const ml = 50, mr = 16, mt = 14, mb = 28;
    const pw = W - ml - mr, ph = H - mt - mb;
    const all = cur.concat(prev);
    const maxV = niceMax(Math.max(...all, 1));
    const step = maxV / 4;
    const X = i => ml + (labels.length === 1 ? pw / 2 : (pw * i) / (labels.length - 1));
    const Y = v => mt + ph - (Math.max(0, v) / maxV) * ph;

    const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, class: "erp-spend-svg", role: "img", "aria-label": `Procurement spend over ${periodData.title}` }, host);
    const defs = el("defs", {}, svg);
    const gArea = el("linearGradient", { id: "erpSpendArea", x1: 0, y1: 0, x2: 0, y2: 1 }, defs);
    el("stop", { offset: "0%", "stop-color": "#5ae2a8", "stop-opacity": "0.42" }, gArea);
    el("stop", { offset: "65%", "stop-color": "#26a976", "stop-opacity": "0.14" }, gArea);
    el("stop", { offset: "100%", "stop-color": "#063b2c", "stop-opacity": "0" }, gArea);

    // Subtle horizontal gridlines + Y ticks
    for (let i = 0; i <= 4; i++) {
      const val = i * step, y = Y(val);
      el("line", { x1: ml, x2: W - mr, y1: y, y2: y, stroke: "rgba(255,255,255,0.09)", "stroke-width": 1 }, svg);
      el("text", { x: ml - 10, y: y + 4, "text-anchor": "end", fill: "rgba(204,237,223,0.68)", "font-size": 11 }, svg, moneyTick(val));
    }

    // X-axis labels
    const every = labels.length > 14 ? 2 : 1;
    labels.forEach((lbl, i) => {
      if ((labels.length - 1 - i) % every !== 0 && i !== 0) return;
      el("text", { x: X(i), y: H - 6, "text-anchor": "middle", fill: i === labels.length - 1 ? "#ffffff" : "rgba(204,237,223,0.7)", "font-size": 11, "font-weight": i === labels.length - 1 ? 650 : 450 }, svg, lbl);
    });

    // Previous year dashed curve
    if (prev.length === cur.length) {
      const pPts = prev.map((v, i) => [X(i), Y(v)]);
      el("path", { d: spline(pPts), fill: "none", stroke: "rgba(205,244,227,0.48)", "stroke-width": 1.6, "stroke-dasharray": "4 4", "stroke-linecap": "round" }, svg);
    }

    // Current period smooth area + curve
    const cPts = cur.map((v, i) => [X(i), Y(v)]);
    const cPath = spline(cPts);
    el("path", { d: `${cPath} L${X(cur.length - 1).toFixed(1)},${Y(0).toFixed(1)} L${X(0).toFixed(1)},${Y(0).toFixed(1)} Z`, fill: "url(#erpSpendArea)" }, svg);
    el("path", { d: cPath, fill: "none", stroke: "#75ebb7", "stroke-width": 2.4, "stroke-linecap": "round", "stroke-linejoin": "round" }, svg);

    // Highlight glow dot on latest month
    const lastPt = cPts[cPts.length - 1];
    el("circle", { cx: lastPt[0], cy: lastPt[1], r: 8, fill: "#75ebb7", "fill-opacity": "0.22" }, svg);
    el("circle", { cx: lastPt[0], cy: lastPt[1], r: 4, fill: "#75ebb7", stroke: "#053629", "stroke-width": 1.8 }, svg);

    // Interactive hover guide & tooltip
    const guide = el("line", { y1: mt, y2: mt + ph, stroke: "rgba(255,255,255,0.28)", "stroke-dasharray": "3 3", opacity: 0 }, svg);
    const dot = el("circle", { r: 4.5, fill: "#ffffff", stroke: "#0b6b4d", "stroke-width": 2, opacity: 0 }, svg);
    const tip = document.createElement("div");
    tip.className = "erp-tip";
    host.appendChild(tip);

    const hit = el("rect", { x: ml, y: mt, width: pw, height: ph, fill: "transparent" }, svg);
    hit.addEventListener("mousemove", e => {
      const r = svg.getBoundingClientRect();
      const px = ((e.clientX - r.left) * W) / r.width;
      const idx = Math.max(0, Math.min(labels.length - 1, Math.round(((px - ml) / pw) * (labels.length - 1))));
      const cx = X(idx), cy = Y(cur[idx]);
      guide.setAttribute("x1", cx); guide.setAttribute("x2", cx); guide.setAttribute("opacity", 1);
      dot.setAttribute("cx", cx); dot.setAttribute("cy", cy); dot.setAttribute("opacity", 1);
      const prevTxt = prev.length === cur.length ? `<span>Prior: ${moneyShort(prev[idx])}</span>` : "";
      tip.innerHTML = `<strong>${labels[idx]}</strong><span>This period: ${moneyShort(cur[idx])}</span>${prevTxt}`;
      tip.style.left = Math.min(Math.max(cx, 75), W - 75) + "px";
      tip.style.top = Math.max(cy - 10, 26) + "px";
      tip.classList.add("on");
    });
    hit.addEventListener("mouseleave", () => {
      guide.setAttribute("opacity", 0);
      dot.setAttribute("opacity", 0);
      tip.classList.remove("on");
    });
  }

  /* ---- 2. Semicircular Segmented Tick Radial Gauge ---- */
  function drawGauge(host) {
    if (!host) return;
    const raw = host.dataset.pct;
    const pct = raw === "" || raw == null ? null : Math.max(0, Math.min(100, parseFloat(raw)));
    const ticks = 44, cx = 120, cy = 114, r1 = 80, r2 = 100;
    const filled = pct == null ? 0 : Math.round((pct / 100) * ticks);
    const fillCol = pct == null ? "#dfe5e3" : pct >= 80 ? "#0f9f68" : pct >= 50 ? "#e29f3b" : "#d94545";

    host.replaceChildren();
    const svg = el("svg", { viewBox: "0 0 240 132", class: "erp-gauge-svg", role: "img", "aria-label": pct == null ? "No delivery data" : `${Math.round(pct)}% delivered on time` }, host);
    for (let i = 0; i < ticks; i++) {
      const ang = Math.PI + (Math.PI * i) / (ticks - 1);
      const x1 = cx + Math.cos(ang) * r1, y1 = cy + Math.sin(ang) * r1;
      const x2 = cx + Math.cos(ang) * r2, y2 = cy + Math.sin(ang) * r2;
      el("line", {
        x1: x1.toFixed(1), y1: y1.toFixed(1), x2: x2.toFixed(1), y2: y2.toFixed(1),
        stroke: i < filled ? fillCol : "var(--erp-tick-off, #e2e7e5)",
        "stroke-width": 3.4,
        "stroke-linecap": "round"
      }, svg);
    }
    el("text", { x: cx, y: cy - 10, "text-anchor": "middle", class: "erp-gauge-val" }, svg, pct == null ? "–" : `${Math.round(pct)}%`);
    el("text", { x: cx, y: cy + 12, "text-anchor": "middle", class: "erp-gauge-sub" }, svg, "delivered on time");
  }

  /* ---- 3. Organic Variable-Thickness Procurement Pipeline Ribbon ---- */
  function drawPipeline(host) {
    if (!host) return;
    const counts = JSON.parse(host.dataset.counts || "[]");
    if (!counts.length) return;
    const W = 1400, H = 76, mid = H / 2, n = counts.length;
    const maxC = Math.max(...counts, 1);
    // Subtle baseline thickness for empty/small stages so the ribbon is continuous and elegant
    const halfH = counts.map(c => Math.max(2.2, Math.min(34, 2.2 + Math.pow(c / maxC, 0.72) * 31.8)));
    const xs = counts.map((_, i) => ((i + 0.5) / n) * W);

    host.replaceChildren();
    const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, preserveAspectRatio: "none", class: "erp-band-svg", "aria-hidden": "true" }, host);
    const defs = el("defs", {}, svg);
    const grad = el("linearGradient", { id: "erpBandGrad", x1: "0%", y1: "0%", x2: "100%", y2: "0%" }, defs);
    el("stop", { offset: "0%", "stop-color": "#7be3b3" }, grad);
    el("stop", { offset: "50%", "stop-color": "#2ba979" }, grad);
    el("stop", { offset: "78%", "stop-color": "#168d64" }, grad);
    el("stop", { offset: "100%", "stop-color": "#05593f" }, grad);

    let top = `M0,${(mid - halfH[0]).toFixed(1)} L${xs[0].toFixed(1)},${(mid - halfH[0]).toFixed(1)}`;
    for (let i = 0; i < n - 1; i++) {
      const cx = (xs[i] + xs[i + 1]) / 2;
      top += ` C${cx.toFixed(1)},${(mid - halfH[i]).toFixed(1)} ${cx.toFixed(1)},${(mid - halfH[i + 1]).toFixed(1)} ${xs[i + 1].toFixed(1)},${(mid - halfH[i + 1]).toFixed(1)}`;
    }
    top += ` L${W},${(mid - halfH[n - 1]).toFixed(1)}`;

    let bot = ` L${W},${(mid + halfH[n - 1]).toFixed(1)} L${xs[n - 1].toFixed(1)},${(mid + halfH[n - 1]).toFixed(1)}`;
    for (let i = n - 1; i > 0; i--) {
      const cx = (xs[i] + xs[i - 1]) / 2;
      bot += ` C${cx.toFixed(1)},${(mid + halfH[i]).toFixed(1)} ${cx.toFixed(1)},${(mid + halfH[i - 1]).toFixed(1)} ${xs[i - 1].toFixed(1)},${(mid + halfH[i - 1]).toFixed(1)}`;
    }
    bot += ` L0,${(mid + halfH[0]).toFixed(1)} Z`;

    el("path", { d: top + bot, fill: "url(#erpBandGrad)" }, svg);
  }

  /* ---- 4. Mini 12-Month Rounded Bar Chart (Purchase Orders card) ---- */
  function drawPoBars(host) {
    if (!host) return;
    const labels = JSON.parse(host.dataset.labels || "[]");
    const counts = JSON.parse(host.dataset.counts || "[]");
    if (!counts.length) return;
    host.replaceChildren();
    const maxV = Math.max(...counts, 1);
    const wrap = document.createElement("div");
    wrap.className = "erp-po-bars-inner";
    counts.forEach((v, i) => {
      const bar = document.createElement("span");
      bar.className = "erp-po-bar" + (i === counts.length - 1 ? " cur" : "");
      bar.style.height = `${Math.max(10, Math.round((v / maxV) * 100))}%`;
      bar.title = `${labels[i]}: ${v.toLocaleString("en-IN")} POs`;
      wrap.appendChild(bar);
    });
    host.appendChild(wrap);
  }

  /* ---- 5. Concentric 3-Ring Vendor Risk Score Gauge (inside dark emerald strip) ---- */
  function drawVendorRings(host) {
    if (!host) return;
    const score = host.dataset.score || "–";
    const vals = [
      { pct: Math.max(0, Math.min(100, parseFloat(host.dataset.low) || 0)), r: 62, color: "#58d7a1", start: -90 },
      { pct: Math.max(0, Math.min(100, parseFloat(host.dataset.med) || 0)), r: 50, color: "#f0bb55", start: -100 },
      { pct: Math.max(0, Math.min(100, parseFloat(host.dataset.high) || 0)), r: 38, color: "#ea6d69", start: -80 },
    ];
    host.replaceChildren();
    const cx = 80, cy = 80;
    const svg = el("svg", { viewBox: "0 0 160 160", class: "erp-rings-svg", role: "img", "aria-label": score === "–" ? "No vendor score" : `Average vendor score ${score} out of 5` }, host);
    vals.forEach(v => {
      const C = 2 * Math.PI * v.r;
      const len = v.pct > 0 ? Math.max(C * 0.08, (C * v.pct) / 100) : 0;
      el("circle", { cx, cy, r: v.r, fill: "none", stroke: "rgba(255,255,255,0.09)", "stroke-width": 7 }, svg);
      if (len > 0) {
        el("circle", {
          cx, cy, r: v.r, fill: "none", stroke: v.color, "stroke-width": 7,
          "stroke-linecap": "round",
          "stroke-dasharray": `${len.toFixed(1)} ${C.toFixed(1)}`,
          transform: `rotate(${v.start} ${cx} ${cy})`
        }, svg);
      }
    });
    el("text", { x: cx, y: cy + 2, "text-anchor": "middle", class: "erp-ring-score" }, svg, score);
    el("text", { x: cx, y: cy + 19, "text-anchor": "middle", class: "erp-ring-sub" }, svg, "out of 5");
  }

  document.addEventListener("DOMContentLoaded", () => {
    const spendEl = document.getElementById("erp-spend-data");
    const spendHost = document.getElementById("erp-spend-chart");
    const spendVal = document.getElementById("erp-spend-val");
    const spendDelta = document.getElementById("erp-spend-delta");
    const spendNote = document.getElementById("erp-spend-note");
    const legendPrev = document.getElementById("erp-legend-prev");
    let currentPeriod = "12";
    const spendAll = spendEl ? JSON.parse(spendEl.textContent) : null;

    function updateSpend(key) {
      if (!spendAll || !spendAll.periods[key]) return;
      currentPeriod = key;
      const p = spendAll.periods[key];
      drawSpend(spendHost, p);
      if (key === "12") {
        if (spendVal) spendVal.textContent = moneyShort(spendAll.year);
        if (spendNote) spendNote.textContent = "vs. last year";
        setDelta(spendAll.delta);
      } else if (key === "6") {
        if (spendVal) spendVal.textContent = moneyShort(p.total);
        if (spendNote) spendNote.textContent = "vs. same 6 mo. last year";
        setDelta(p.prev_total ? (100 * (p.total - p.prev_total)) / p.prev_total : null);
      } else {
        if (spendVal) spendVal.textContent = moneyShort(p.total);
        if (spendNote) spendNote.textContent = "total over 24 months";
        setDelta(null);
      }
      if (legendPrev) legendPrev.hidden = !p.prev || !p.prev.length;
    }

    function setDelta(d) {
      if (!spendDelta) return;
      if (d == null) { spendDelta.hidden = true; return; }
      const r = Math.round(d);
      spendDelta.hidden = false;
      spendDelta.className = "erp-spend-pill" + (r < 0 ? " down" : "");
      spendDelta.textContent = r === 0 ? "No change" : `${r > 0 ? "↑" : "↓"} ${Math.abs(r)}%`;
    }

    document.querySelectorAll("[data-erp-period]").forEach(btn => {
      btn.addEventListener("click", () => {
        btn.parentElement.querySelectorAll("button").forEach(b => b.setAttribute("aria-pressed", b === btn));
        updateSpend(btn.dataset.erpPeriod);
      });
    });

    const renderAll = () => {
      if (spendAll) updateSpend(currentPeriod);
      drawGauge(document.getElementById("erp-delivery-gauge"));
      drawPipeline(document.getElementById("erp-pipeline-band"));
      drawPoBars(document.getElementById("erp-po-bars"));
      drawVendorRings(document.getElementById("erp-vendor-rings"));
    };
    renderAll();

    let resizeTimer, lastW = innerWidth;
    addEventListener("resize", () => {
      clearTimeout(resizeTimer);
      resizeTimer = setTimeout(() => {
        if (innerWidth !== lastW) {
          lastW = innerWidth;
          if (spendAll) drawSpend(spendHost, spendAll.periods[currentPeriod]);
        }
      }, 140);
    });
  });
})();
