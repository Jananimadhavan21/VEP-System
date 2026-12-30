/* Inspector Dashboard interactive inline SVG charts (no internet required):
   1. Circular radial tick pass-rate gauge
   2. Dual-tone monthly rejection rate area chart (mint within limit, coral above limit)
   3. Concentric open arcs for defects by type
   4. Broken-axis log-scale scatter chart for rejection rate by order size */
(() => {
  const NS = "http://www.w3.org/2000/svg";
  const el = (tag, attrs, parent, text) => {
    const n = document.createElementNS(NS, tag);
    for (const k in attrs || {}) n.setAttribute(k, attrs[k]);
    if (text != null) n.textContent = text;
    if (parent) parent.appendChild(n);
    return n;
  };

  /* ---- 1. Circular radial tick pass-rate gauge ---- */
  function drawPassRing(host) {
    if (!host) return;
    const raw = host.dataset.pct;
    const pct = raw === "" || raw == null ? null : Math.max(0, Math.min(100, parseFloat(raw)));
    const total = 44, cx = 100, cy = 100, r1 = 64, r2 = 84;
    const failCount = pct == null ? 0 : Math.round(((100 - pct) / 100) * total);
    host.replaceChildren();
    const svg = el("svg", { viewBox: "0 0 200 200", class: "insp-ring-svg", role: "img", "aria-label": pct == null ? "No inspection data" : `${Math.round(pct)}% passed in the last 30 days` }, host);

    for (let i = 0; i < total; i++) {
      // Sweep counter-clockwise from 12 o'clock so coral fail ticks sit cleanly at upper-left
      const ang = (-90 - (360 * i) / total) * (Math.PI / 180);
      const x1 = cx + Math.cos(ang) * r1, y1 = cy + Math.sin(ang) * r1;
      const x2 = cx + Math.cos(ang) * r2, y2 = cy + Math.sin(ang) * r2;
      const isFail = pct != null && i < failCount;
      el("line", {
        x1: x1.toFixed(1), y1: y1.toFixed(1), x2: x2.toFixed(1), y2: y2.toFixed(1),
        stroke: pct == null ? "rgba(255,255,255,0.2)" : (isFail ? "#e86a62" : "#6ee2b0"),
        "stroke-width": 4.2,
        "stroke-linecap": "round"
      }, svg);
    }
    el("text", { x: cx, y: cy + 5, "text-anchor": "middle", class: "insp-ring-val" }, svg, pct == null ? "–" : `${Math.round(pct)}%`);
    el("text", { x: cx, y: cy + 25, "text-anchor": "middle", class: "insp-ring-sub" }, svg, "passed, last 30 days");
  }

  /* ---- 2. Dual-color threshold monthly rejection area chart ---- */
  function drawRejChart(host) {
    if (!host) return;
    const data = JSON.parse(host.dataset.monthly || "[]");
    const limit = parseFloat(host.dataset.limit) || 5;
    host.replaceChildren();
    const valid = data.filter(d => d.val != null);
    if (!valid.length) { host.innerHTML = '<div class="insp-empty">No monthly rejection data yet.</div>'; return; }

    const W = Math.max(360, host.clientWidth || 620), H = 205;
    const ml = 38, mr = 14, mt = 18, mb = 26;
    const pw = W - ml - mr, ph = H - mt - mb;
    const maxRaw = Math.max(limit * 2, ...valid.map(d => d.val));
    const maxV = Math.ceil(maxRaw / 2.5) * 2.5;
    const n = data.length;
    const X = i => ml + (n === 1 ? pw / 2 : (pw * i) / (n - 1));
    const Y = v => mt + ph - (Math.max(0, v) / maxV) * ph;
    const yLim = Y(limit);

    const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, class: "insp-rej-svg", role: "img", "aria-label": "Rejected quantity by month" }, host);
    const defs = el("defs", {}, svg);

    // Clip paths above and below the limit line
    const cpAbove = el("clipPath", { id: "inspAbove" }, defs);
    el("rect", { x: 0, y: 0, width: W, height: yLim }, cpAbove);
    const cpBelow = el("clipPath", { id: "inspBelow" }, defs);
    el("rect", { x: 0, y: yLim, width: W, height: H - yLim }, cpBelow);

    const gOk = el("linearGradient", { id: "inspAreaOk", x1: 0, y1: 0, x2: 0, y2: 1 }, defs);
    el("stop", { offset: "0%", "stop-color": "#5be0a5", "stop-opacity": "0.34" }, gOk);
    el("stop", { offset: "100%", "stop-color": "#063b2c", "stop-opacity": "0.02" }, gOk);

    const gBad = el("linearGradient", { id: "inspAreaBad", x1: 0, y1: 0, x2: 0, y2: 1 }, defs);
    el("stop", { offset: "0%", "stop-color": "#f06a62", "stop-opacity": "0.62" }, gBad);
    el("stop", { offset: "100%", "stop-color": "#f06a62", "stop-opacity": "0.14" }, gBad);

    // Y gridlines (0%, 2.5%, 5%, 7.5%, 10%...)
    const step = maxV <= 12.5 ? 2.5 : Math.ceil(maxV / 4);
    for (let v = 0; v <= maxV + 0.01; v += step) {
      const y = Y(v);
      const isLim = Math.abs(v - limit) < 0.05;
      el("line", {
        x1: ml, x2: W - mr, y1: y, y2: y,
        stroke: isLim ? "rgba(235,140,120,0.65)" : "rgba(255,255,255,0.08)",
        "stroke-dasharray": isLim ? "4 4" : "none",
        "stroke-width": isLim ? 1.2 : 1
      }, svg);
      el("text", { x: ml - 8, y: y + 4, "text-anchor": "end", fill: "rgba(204,237,223,0.68)", "font-size": 10.5 }, svg, `${+v.toFixed(1)}%`);
    }
    // Always draw dashed Limit line if not hit exactly by tick loop
    el("line", { x1: ml, x2: W - mr, y1: yLim, y2: yLim, stroke: "rgba(238,142,126,0.7)", "stroke-dasharray": "4 4", "stroke-width": 1.2 }, svg);
    el("text", { x: ml + 4, y: yLim - 6, fill: "#e6b8ad", "font-size": 10.5, "font-weight": 600 }, svg, `Limit ${+limit.toFixed(0)}%`);

    // X-axis month labels
    data.forEach((d, i) => {
      el("text", { x: X(i), y: H - 5, "text-anchor": "middle", fill: "rgba(204,237,223,0.7)", "font-size": 10.5 }, svg, d.label);
    });

    // Build polyline path for non-null points
    const pts = data.map((d, i) => d.val != null ? [X(i), Y(d.val), d] : null).filter(Boolean);
    if (pts.length > 1) {
      const lineD = "M" + pts.map(p => `${p[0].toFixed(1)},${p[1].toFixed(1)}`).join(" L");
      const areaD = `${lineD} L${pts[pts.length - 1][0].toFixed(1)},${Y(0).toFixed(1)} L${pts[0][0].toFixed(1)},${Y(0).toFixed(1)} Z`;

      // Green portion (below limit)
      el("path", { d: areaD, fill: "url(#inspAreaOk)", "clip-path": "url(#inspBelow)" }, svg);
      el("path", { d: lineD, fill: "none", stroke: "#69e3ae", "stroke-width": 2.2, "stroke-linejoin": "round", "clip-path": "url(#inspBelow)" }, svg);

      // Coral portion (above limit)
      el("path", { d: areaD, fill: "url(#inspAreaBad)", "clip-path": "url(#inspAbove)" }, svg);
      el("path", { d: lineD, fill: "none", stroke: "#f07268", "stroke-width": 2.4, "stroke-linejoin": "round", "clip-path": "url(#inspAbove)" }, svg);
    }

    // Points
    let peak = pts[0];
    pts.forEach(p => {
      if (p[2].val > (peak ? peak[2].val : -1)) peak = p;
      const over = p[2].val > limit;
      if (over) el("circle", { cx: p[0], cy: p[1], r: 7, fill: "#f07268", "fill-opacity": 0.25 }, svg);
      el("circle", { cx: p[0], cy: p[1], r: over ? 4 : 3.2, fill: over ? "#f07268" : "#6ee2b0", stroke: "#053629", "stroke-width": 1.6 }, svg);
    });

    // Interactive white tooltip card (defaults gently hidden until hover)
    const tip = document.createElement("div");
    tip.className = "insp-tip";
    host.appendChild(tip);
    const guide = el("line", { y1: mt, y2: mt + ph, stroke: "rgba(255,255,255,0.28)", "stroke-dasharray": "3 3", opacity: 0 }, svg);

    const showTip = p => {
      const over = p[2].val > limit;
      guide.setAttribute("x1", p[0]); guide.setAttribute("x2", p[0]); guide.setAttribute("opacity", 1);
      tip.innerHTML = `<span class="m">${p[2].full}</span><strong>${p[2].val.toFixed(1)}%</strong><span class="${over ? 'over' : 'ok'}">${over ? `Over the ${+limit.toFixed(0)}% limit` : `Within ${+limit.toFixed(0)}% limit`}</span>`;
      tip.style.left = Math.min(Math.max(p[0] + 12, 8), W - 135) + "px";
      tip.style.top = Math.max(p[1] - 32, 6) + "px";
      tip.classList.add("on");
    };

    const hit = el("rect", { x: ml, y: mt, width: pw, height: ph, fill: "transparent" }, svg);
    hit.addEventListener("mousemove", e => {
      const r = svg.getBoundingClientRect();
      const px = ((e.clientX - r.left) * W) / r.width;
      let best = pts[0], bd = 1e9;
      pts.forEach(p => { const d = Math.abs(p[0] - px); if (d < bd) { bd = d; best = p; } });
      if (best) showTip(best);
    });
    hit.addEventListener("mouseleave", () => { guide.setAttribute("opacity", 0); tip.classList.remove("on"); });
  }

  /* ---- 3. Concentric Open Arcs (Defects by type) ---- */
  function drawDefectsArcs(host) {
    if (!host) return;
    const rows = JSON.parse(host.dataset.rows || "[]");
    host.replaceChildren();
    if (!rows.length) { host.innerHTML = '<div class="empty py-4">No defects recorded.</div>'; return; }

    const cx = 110, cy = 112, radii = [88, 74, 60, 46, 32];
    const svg = el("svg", { viewBox: "0 0 220 218", class: "insp-arcs-svg", role: "img", "aria-label": "Defects by type" }, host);

    rows.slice(0, 5).forEach((d, idx) => {
      const r = radii[idx];
      const C = 2 * Math.PI * r;
      // Map top defect cleanly around ~76% sweep matching the crisp open radial look
      const sweepPct = Math.max(24, Math.min(78, 36 + (d.arc / 100) * 40));
      const len = (C * sweepPct) / 100;
      el("circle", {
        cx, cy, r, fill: "none", stroke: d.color, "stroke-width": 8.5,
        "stroke-linecap": "round",
        "stroke-dasharray": `${len.toFixed(1)} ${C.toFixed(1)}`,
        transform: `rotate(-90 ${cx} ${cy})`
      }, svg);
      el("text", { x: cx - 10, y: cy - r + 3.5, "text-anchor": "end", class: "insp-arc-lbl" }, svg, String(d.n));
    });
  }

  /* ---- 4. Broken-Axis Log-Scale Scatter Plot (Rejection rate by order size) ---- */
  function drawScatter(host) {
    if (!host) return;
    const rows = JSON.parse(host.dataset.rows || "[]");
    const limit = parseFloat(host.dataset.limit) || 5;
    host.replaceChildren();
    if (!rows.length) { host.innerHTML = '<div class="empty py-4">No inspections yet.</div>'; return; }

    const W = Math.max(320, host.clientWidth || 480), H = 248;
    const ml = 38, mr = 18, mt = 14, mb = 36;
    const pw = W - ml - mr, ph = H - mt - mb;
    const maxRate = Math.max(...rows.map(r => r.rate));
    const hasBreak = maxRate > limit + 3;
    const yMaxLow = limit + 0.6;
    const yHigh = Math.ceil(Math.max(maxRate, 50) / 10) * 10;

    // Split Y: top band [mt .. mt+36] for high outliers, cut line at [mt+48], lower band [mt+54 .. mt+ph] for 0%..5%
    const Y = v => {
      if (!hasBreak) return mt + ph - (Math.max(0, v) / (limit + 2)) * ph;
      if (v <= yMaxLow) return mt + 56 + (ph - 56) * (1 - Math.max(0, v) / yMaxLow);
      return mt + 14 + 26 * (1 - Math.min(1, (v - 10) / Math.max(yHigh - 10, 1)));
    };
    const minQ = Math.min(2, ...rows.map(r => Math.max(1, r.qty)));
    const maxQ = Math.max(1500, ...rows.map(r => r.qty * 1.35));
    const X = q => ml + ((Math.log10(Math.max(1, q)) - Math.log10(minQ)) / (Math.log10(maxQ) - Math.log10(minQ))) * pw;

    const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, class: "insp-scat-svg", role: "img", "aria-label": "Rejection rate by order size" }, host);

    if (hasBreak) {
      el("rect", { x: ml, y: mt, width: pw, height: Y(limit) - mt, fill: "#fbeaea", opacity: 0.65 }, svg);
      el("line", { x1: ml, x2: W - mr, y1: mt + 44, y2: mt + 44, stroke: "#d9b4b4", "stroke-width": 1 }, svg);
      el("text", { x: ml - 6, y: Y(yHigh) + 4, "text-anchor": "end", fill: "#60706b", "font-size": 10.5 }, svg, `${yHigh}%`);
    }
    el("rect", { x: ml, y: Y(limit), width: pw, height: Y(0) - Y(limit), fill: "#eff8f3", opacity: 0.7 }, svg);

    for (let v = 0; v <= limit; v++) {
      const y = Y(v);
      el("line", {
        x1: ml, x2: W - mr, y1: y, y2: y,
        stroke: v === limit ? "#cf4545" : "#dfe7e3",
        "stroke-dasharray": v === limit ? "4 3" : "none",
        "stroke-width": v === limit ? 1.2 : 1
      }, svg);
      el("text", { x: ml - 6, y: y + 4, "text-anchor": "end", fill: "#60706b", "font-size": 10.5 }, svg, `${v}%`);
    }
    el("text", { x: W - mr - 2, y: Y(limit) - 5, "text-anchor": "end", fill: "#c62c32", "font-size": 10.5, "font-weight": 650 }, svg, `Limit ${+limit.toFixed(0)}%`);

    [2, 10, 100, 1000].filter(t => t >= minQ && t <= maxQ).forEach(t => {
      el("text", { x: X(t), y: H - 16, "text-anchor": "middle", fill: "#60706b", "font-size": 10.5 }, svg, t.toLocaleString("en-IN"));
    });
    el("text", { x: ml + pw / 2, y: H - 2, "text-anchor": "middle", fill: "#60706b", "font-size": 10.5 }, svg, "Quantity inspected");

    const tip = document.createElement("div");
    tip.className = "insp-scat-tip";
    host.appendChild(tip);

    // Draw all dots first so no label is ever covered by a dot
    const pts = rows.map(r => ({
      r, cx: X(r.qty), cy: Y(r.rate),
      isFail: r.result === "Fail" || r.rate > limit
    }));
    pts.forEach(p => {
      el("circle", { cx: p.cx, cy: p.cy, r: 8, fill: p.isFail ? "#d93d3f" : "#15855c", "fill-opacity": 0.16 }, svg);
      const dot = el("circle", { cx: p.cx, cy: p.cy, r: 4.6, fill: p.isFail ? "#d93d3f" : "#15855c", stroke: "#ffffff", "stroke-width": 1.6 }, svg);
      dot.addEventListener("mousemove", () => {
        tip.innerHTML = `<strong>${p.r.item}</strong> (${p.r.code})<br>${p.r.rate.toFixed(1)}% rejected · ${p.r.qty.toLocaleString("en-IN")} inspected`;
        tip.style.left = Math.min(Math.max(p.cx, 80), W - 80) + "px";
        tip.style.top = Math.max(p.cy - 12, 16) + "px";
        tip.classList.add("on");
      });
      dot.addEventListener("mouseleave", () => tip.classList.remove("on"));
    });

    // Place non-overlapping labels with subtle leader ticks for shifted ones
    const placed = [];
    const hitBox = (x0, x1, y) => placed.some(u => !(x1 < u[0] - 4 || x0 > u[1] + 4) && Math.abs(u[2] - y) < 12.5)
      || pts.some(o => Math.abs(o.cy - (y - 3)) < 9 && x0 < o.cx + 8 && x1 > o.cx - 8);
    // Process left-most & highest first for predictable neat placement
    [...pts].sort((a, b) => a.cy - b.cy || a.cx - b.cx).forEach(p => {
      const text = p.r.item.length > 18 ? p.r.item.slice(0, 17) + "…" : p.r.item;
      const tw = text.length * 5.6 + 6;
      const cands = [
        { x: p.cx + 10, y: p.cy + 3, a: "start" },
        { x: p.cx - 10, y: p.cy + 3, a: "end" },
        { x: p.cx, y: p.cy - 12, a: "middle" },
        { x: p.cx, y: p.cy + 17, a: "middle" },
        { x: p.cx - 10, y: p.cy - 12, a: "end" },
        { x: p.cx - 10, y: p.cy + 17, a: "end" },
        { x: p.cx + 10, y: p.cy - 12, a: "start" },
        { x: p.cx + 10, y: p.cy + 17, a: "start" },
        { x: p.cx - 14, y: p.cy - 24, a: "end" },
        { x: p.cx - 14, y: p.cy + 28, a: "end" },
      ];
      let chosen = null;
      for (const c of cands) {
        const x0 = c.a === "start" ? c.x : c.a === "end" ? c.x - tw : c.x - tw / 2;
        const x1 = x0 + tw;
        if (x0 < ml + 2 || x1 > W - mr - 2 || c.y < mt + 9 || c.y > mt + ph - 2) continue;
        if (!hitBox(x0, x1, c.y)) { chosen = { ...c, x0, x1 }; break; }
      }
      if (!chosen) return; // Hover tooltip still shows exact details cleanly
      placed.push([chosen.x0, chosen.x1, chosen.y]);
      el("text", {
        x: chosen.x, y: chosen.y, "text-anchor": chosen.a,
        fill: "#182823", "font-size": 9.8, "font-weight": 600,
        stroke: p.isFail ? "#fbeaea" : "#eff8f3", "stroke-width": 2.8, "paint-order": "stroke"
      }, svg, text);
    });
  }

  document.addEventListener("DOMContentLoaded", () => {
    const drawAll = () => {
      drawPassRing(document.getElementById("insp-pass-ring"));
      drawRejChart(document.getElementById("insp-rej-chart"));
      drawDefectsArcs(document.getElementById("insp-defects-arcs"));
      drawScatter(document.getElementById("insp-scatter-chart"));
    };
    drawAll();
    let timer, lastW = innerWidth;
    addEventListener("resize", () => {
      clearTimeout(timer);
      timer = setTimeout(() => {
        if (innerWidth !== lastW) {
          lastW = innerWidth;
          drawRejChart(document.getElementById("insp-rej-chart"));
          drawScatter(document.getElementById("insp-scatter-chart"));
        }
      }, 150);
    });
  });
})();
