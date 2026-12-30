/* Vendor Portal interactive radar chart and instant table filter tabs. Works completely offline. */
(() => {
  const NS = "http://www.w3.org/2000/svg";
  const el = (tag, attrs, parent, text) => {
    const n = document.createElementNS(NS, tag);
    for (const k in attrs || {}) n.setAttribute(k, attrs[k]);
    if (text != null) n.textContent = text;
    if (parent) parent.appendChild(n);
    return n;
  };

  function drawRadar(host) {
    if (!host) return;
    const data = JSON.parse(host.dataset.radar || "[]");
    host.replaceChildren();
    if (data.length < 3) return;

    const W = 310, H = 266, cx = 155, cy = 136, R = 88, n = data.length;
    const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, class: "vp-radar-svg", role: "img", "aria-label": "Vendor performance breakdown across five criteria" }, host);
    const defs = el("defs", {}, svg);
    const grad = el("radialGradient", { id: "vpRadarFill", cx: "50%", cy: "50%", r: "65%" }, defs);
    el("stop", { offset: "0%", "stop-color": "#7ef0bd", "stop-opacity": "0.42" }, grad);
    el("stop", { offset: "100%", "stop-color": "#28ad7b", "stop-opacity": "0.18" }, grad);

    const glow = el("filter", { id: "vpGlow", x: "-30%", y: "-30%", width: "160%", height: "160%" }, defs);
    el("feGaussianBlur", { stdDeviation: "4", result: "blur" }, glow);
    const merge = el("feMerge", {}, glow);
    el("feMergeNode", { in: "blur" }, merge);
    el("feMergeNode", { in: "SourceGraphic" }, merge);

    const pt = (i, frac) => {
      const ang = (-90 + (360 * i) / n) * (Math.PI / 180);
      return [cx + Math.cos(ang) * R * frac, cy + Math.sin(ang) * R * frac];
    };

    // Concentric pentagon grid rings
    [0.25, 0.5, 0.75, 1].forEach(lvl => {
      const pts = data.map((_, i) => pt(i, lvl).map(v => v.toFixed(1)).join(",")).join(" ");
      el("polygon", {
        points: pts, fill: "none",
        stroke: lvl === 1 ? "rgba(255,255,255,0.2)" : "rgba(255,255,255,0.1)",
        "stroke-width": lvl === 1 ? 1.2 : 1
      }, svg);
    });

    // Axis spokes
    data.forEach((_, i) => {
      const [x, y] = pt(i, 1);
      el("line", { x1: cx, y1: cy, x2: x.toFixed(1), y2: y.toFixed(1), stroke: "rgba(255,255,255,0.12)", "stroke-width": 1 }, svg);
    });

    // Data polygon
    const dPts = data.map((d, i) => pt(i, Math.max(0.06, Math.min(1, d.value / 100))));
    const polyStr = dPts.map(p => `${p[0].toFixed(1)},${p[1].toFixed(1)}`).join(" ");
    el("polygon", { points: polyStr, fill: "url(#vpRadarFill)", stroke: "#75ebb7", "stroke-width": 2.2, "stroke-linejoin": "round", filter: "url(#vpGlow)" }, svg);

    // Vertex dots + labels
    const labelCfg = [
      { dx: 0, dy: -22, anchor: "middle" },   // Price (top)
      { dx: 26, dy: -2, anchor: "start" },    // Quality (top-right)
      { dx: 18, dy: 24, anchor: "start" },    // Delivery (bottom-right)
      { dx: -18, dy: 24, anchor: "end" },     // Fulfilment (bottom-left)
      { dx: -26, dy: -2, anchor: "end" },     // Reliability (top-left)
    ];

    data.forEach((d, i) => {
      const [px, py] = dPts[i];
      const dotCol = d.low ? "#f0ba54" : "#80f0be";
      el("circle", { cx: px.toFixed(1), cy: py.toFixed(1), r: 7.5, fill: dotCol, "fill-opacity": 0.25 }, svg);
      el("circle", { cx: px.toFixed(1), cy: py.toFixed(1), r: 4, fill: "#053629", stroke: dotCol, "stroke-width": 2.2 }, svg);

      const [ax, ay] = pt(i, 1);
      const cfg = labelCfg[i] || { dx: 0, dy: 0, anchor: "middle" };
      const tx = ax + cfg.dx, ty = ay + cfg.dy;
      el("text", { x: tx.toFixed(1), y: ty.toFixed(1), "text-anchor": cfg.anchor, class: "vp-radar-lbl" + (d.low ? " low" : "") }, svg, d.label);
      el("text", { x: tx.toFixed(1), y: (ty + 16).toFixed(1), "text-anchor": cfg.anchor, class: "vp-radar-val" + (d.low ? " low" : "") }, svg, d.raw == null ? "–" : String(d.value));
    });
  }

  // Instant client-side filter pills for Requests for quotation & Orders tables
  function initFilters() {
    document.querySelectorAll("[data-vp-filter-group]").forEach(group => {
      const targetId = group.dataset.vpFilterGroup;
      const tbody = document.getElementById(targetId);
      if (!tbody) return;
      const rows = [...tbody.querySelectorAll("tr[data-state]")];
      group.querySelectorAll("button[data-filter]").forEach(btn => {
        btn.addEventListener("click", () => {
          group.querySelectorAll("button").forEach(b => b.setAttribute("aria-pressed", b === btn));
          const mode = btn.dataset.filter;
          rows.forEach(r => {
            r.hidden = mode !== "all" && r.dataset.state !== mode;
          });
        });
      });
    });
  }

  document.addEventListener("DOMContentLoaded", () => {
    drawRadar(document.getElementById("vp-radar"));
    initFilters();
  });
})();
