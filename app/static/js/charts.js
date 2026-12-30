/* Small SVG chart library written for this project, so charts work with no internet.
   Usage: <div class="chart" data-chart='{"type":"line","labels":[],"series":[{"name":"","data":[]}]}'></div>
   Types: line, bar, gbar (grouped), hbar, contrib (negative/positive bars), scatter, donut.
   Options: "area" fills under a single line; "smooth" curves it without overshooting the data; a line takes "ref" {value, name} for a dashed reference line and "change" to compare with the month before in the tooltip; "rich" gives a tooltip with one row per series, "grad" shades the bars; hbar takes "max" and "target" (a marker per bar, named by "targetName"). */
(function () {
  const NS = "http://www.w3.org/2000/svg", COL = ["--s1", "--s2", "--s3", "--s4", "--s5"].map(v => `var(${v})`);
  const sym = document.documentElement.dataset.cur || "₹";
  function fmt(v, u, short) {
    if (v == null) return "no data";
    if (u === "money") {
      const a = Math.abs(v);
      if (short !== false && a >= 1e7) return sym + +(v / 1e7).toFixed(short ? 1 : 2) + " Cr";
      if (short !== false && a >= 1e5) return sym + +(v / 1e5).toFixed(short ? 1 : 2) + " L";
      return sym + Math.round(v).toLocaleString("en-IN");
    }
    return (Math.abs(v) >= 100 ? Math.round(v).toLocaleString("en-IN") : +(+v).toFixed(Math.abs(v) < 1 && u !== "%" ? 2 : 1)) + (u || "");
  }
  const el = (n, a, p, t) => { const e = document.createElementNS(NS, n); for (const k in a) e.setAttribute(k, a[k]); if (t != null) e.textContent = t; p && p.appendChild(e); return e; };
  function ticks(lo, hi) {
    if (lo === hi) hi = lo + 1;
    const raw = (hi - lo) / 4, p = Math.pow(10, Math.floor(Math.log10(raw))), s = [1, 2, 2.5, 5, 10].map(m => m * p).find(x => x >= raw), out = [];
    for (let v = Math.floor(lo / s) * s; v < hi + s * .999; v += s) out.push(+v.toFixed(8));
    return out;
  }
  function draw(box) {
    const c = JSON.parse(box.dataset.chart), S = c.series || [], L = c.labels || [], u = c.unit || "", open = box.querySelector("table") != null;
    box.replaceChildren();
    const vals = S.flatMap(s => s.data).filter(v => v != null);
    if (c.type !== "scatter" && !vals.length || c.type === "scatter" && !c.points.length) { box.innerHTML = '<div class="empty">No data for this selection.</div>'; return; }
    if (c.type === "donut") return donut(box, c, L, S[0].data);
    if (c.target) { const g = document.createElement("div"); g.className = "legend"; [[COL[0], S[0].name, ""], ["var(--ink)", c.targetName, "mark"]].forEach(([f, n, k]) => { const x = document.createElement("span"), m = document.createElement("i"); m.style.background = f; m.className = k; x.append(m, n); g.append(x); }); box.append(g); }
    if (S.length > 1) { const g = document.createElement("div"); g.className = "legend"; S.forEach((s, i) => { const x = document.createElement("span"), m = document.createElement("i"); m.style.background = c.colors ? `var(${c.colors[i]})` : COL[i]; x.append(m, s.name); g.append(x); }); box.append(g); }
    const W = Math.max(260, box.clientWidth), tip = document.createElement("div"); tip.className = "tip";
    const holder = document.createElement("div"); holder.style.position = "relative"; box.append(holder);
    const horiz = c.type === "hbar" || c.type === "contrib", H = horiz ? L.length * 32 + 8 : Math.min(c.height || 230, W < 520 ? 250 : 1e4);
    const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, height: H, role: "img", "aria-label": (S.map(s => s.name).join(", ") || "Scatter chart") + ". A table is available below." }, holder);
    const show = (x, y, t) => { tip.textContent = t; tip.style.left = Math.min(Math.max(x, 80), W - 80) + "px"; tip.style.top = Math.max(y, 30) + "px"; tip.style.opacity = 1; }, hide = () => tip.style.opacity = 0;
    holder.append(tip); svg.addEventListener("mouseleave", hide);
    if (horiz) {
      const lw = Math.min(W * .46, 235, Math.max(...L.map(l => l.length)) * 6.6 + 12), con = c.type === "contrib", mx = c.max || Math.max(...vals.map(Math.abs), ...(c.target || [])) || 1, pad = 66, room = W - lw - pad - (con ? pad : 0), zero = con ? lw + pad + room / 2 : lw + 8, k = (con ? room / 2 : room) / mx;
      L.forEach((t, i) => {
        const v = S[0].data[i], y = i * 32 + 4, w = Math.max(1.5, Math.abs(v) * k), x = v < 0 ? zero - w : zero, max = Math.floor(lw / 6.1);
        el("text", { x: lw - 2, y: y + 16, "text-anchor": "end", class: "val" }, svg, t.length > max ? t.slice(0, max - 1) + "…" : t);
        el("rect", { x, y: y + 2, width: w, height: 18, rx: 3, fill: con ? (v < 0 ? "var(--neg)" : "var(--pos)") : COL[0] }, svg);
        const goal = c.target && c.target[i], gx = goal ? zero + goal * k : 0;
        if (goal) el("rect", { x: gx - 1, y: y - 1, width: 2.5, height: 24, rx: 1, fill: "var(--ink)" }, svg);
        el("text", { x: c.target ? W - 2 : v < 0 ? x - 6 : x + w + 6, y: y + 16, "text-anchor": c.target || v < 0 ? "end" : "start", class: "val" }, svg, (con && v > 0 ? "+" : "") + fmt(v, u, true));
        const r = el("rect", { x: 0, y, width: W, height: 28, fill: "transparent" }, svg); r.addEventListener("mousemove", () => show(zero + (v < 0 ? -w : w) / 2, y, `${t}: ${con && v > 0 ? "+" : ""}${fmt(v, u, u === "money" ? false : undefined)}${goal ? `, ${c.targetName.toLowerCase()} ${fmt(goal, u, false)} (${Math.round(100 * v / goal)}% used)` : ""}`));
      });
      if (con) el("line", { x1: zero, x2: zero, y1: 0, y2: H, stroke: "var(--muted)" }, svg);
    } else {
      const isS = c.type === "scatter", all = isS ? c.points.map(p => p[1]) : vals.concat(c.band ? c.band.hi.filter(v => v != null) : []);
      let lo = c.min != null ? c.min : Math.min(0, ...all), hi = c.max != null ? c.max : Math.max(...all), T = ticks(lo, hi); if (c.max != null) T = T.filter(t => t <= c.max); lo = T[0]; hi = T[T.length - 1];
      const ml = Math.max(...T.map(t => fmt(t, u, true).length)) * 6.6 + 12, mr = 14, mt = 10, mb = isS ? 40 : 26, pw = W - ml - mr, ph = H - mt - mb, Y = v => mt + ph - (v - lo) / (hi - lo) * ph;
      T.forEach(t => { el("line", { x1: ml, x2: W - mr, y1: Y(t), y2: Y(t), stroke: t === 0 ? "var(--muted)" : "var(--grid)" }, svg); el("text", { x: ml - 8, y: Y(t) + 4, "text-anchor": "end" }, svg, fmt(t, u, true)); });
      if (isS) {
        const xs = c.points.map(p => p[0]), xt = ticks(Math.min(...xs), Math.max(...xs)), x0 = xt[0], x1 = xt[xt.length - 1], X = v => ml + (v - x0) / (x1 - x0) * pw;
        xt.forEach(t => el("text", { x: X(t), y: H - 20, "text-anchor": "middle" }, svg, t)); el("text", { x: ml + pw / 2, y: H - 3, "text-anchor": "middle" }, svg, `${c.xlabel} (days). Vertical: ${c.ylabel.toLowerCase()}`);
        const a = Math.max(x0, lo), b = Math.min(x1, hi); el("line", { x1: X(a), y1: Y(a), x2: X(b), y2: Y(b), stroke: "var(--muted)", "stroke-dasharray": "5 4" }, svg);
        c.points.forEach(p => { const d = el("circle", { cx: X(p[0]), cy: Y(p[1]), r: 4, fill: COL[0], "fill-opacity": .55, stroke: "var(--card)" }, svg); d.addEventListener("mousemove", () => show(X(p[0]), Y(p[1]), `Predicted ${p[0]}, actual ${p[1]} days`)); d.addEventListener("mouseleave", hide); });
      } else {
        const n = L.length, bw = pw / n, X = i => ml + bw * (i + .5), every = Math.ceil(n * (Math.max(...L.map(l => l.length)) * 6.4 + 12) / pw), nice = l => /^\d{4}-\d\d$/.test(l) ? new Date(l + "-01").toLocaleString("en", { month: "short" }) + " " + l.slice(2, 4) : l;
        L.forEach((l, i) => (n - 1 - i) % every === 0 && el("text", { x: X(i), y: H - 8, "text-anchor": "middle" }, svg, nice(l)));
        if (c.type === "line") {
          if (c.band) { const id = L.map((_, i) => i).filter(i => c.band.lo[i] != null); el("path", { d: "M" + id.map(i => `${X(i)},${Y(c.band.hi[i])}`).join("L") + "L" + id.reverse().map(i => `${X(i)},${Y(c.band.lo[i])}`).join("L") + "Z", fill: COL[1], "fill-opacity": .16 }, svg); }
          if (c.ref) { el("line", { x1: ml, x2: W - mr, y1: Y(c.ref.value), y2: Y(c.ref.value), stroke: "var(--muted)", "stroke-dasharray": "5 4" }, svg); }
          S.forEach((s, j) => {
            let d = "", up = false; s.data.forEach((v, i) => { if (v == null) up = false; else { d += (up ? "L" : "M") + X(i) + "," + Y(v); up = true; } });
            if (c.smooth && s.data.every(v => v != null)) d = curve(s.data.map((v, i) => [X(i), Y(v)]));
            const on = s.data.map((v, i) => v == null ? -1 : i).filter(i => i >= 0);
            if (c.area && S.length === 1 && on.length === n) el("path", { d: d + `L${X(n - 1)},${Y(Math.max(lo, 0))}L${X(0)},${Y(Math.max(lo, 0))}Z`, fill: c.smooth ? "url(#" + shade(svg) + ")" : COL[0], "fill-opacity": c.smooth ? 1 : .09 }, svg);
            el("path", { d, fill: "none", stroke: COL[j], "stroke-width": 2, "stroke-linejoin": "round", "stroke-dasharray": s.dash ? "6 4" : "none" }, svg);
            s.data.forEach((v, i) => v != null && (n <= 14 || s.data[i - 1] == null && s.data[i + 1] == null) && el("circle", { cx: X(i), cy: Y(v), r: 4, fill: COL[j], stroke: "var(--card)", "stroke-width": 2 }, svg));
          });
        } else {
          const m = S.length, w = Math.min(c.thin ? 34 : m > 1 ? 18 : 44, (bw * .72 - 2 * (m - 1)) / m);
          S.forEach((s, j) => s.data.forEach((v, i) => { if (v == null) return; const x = X(i) - (w * m + 2 * (m - 1)) / 2 + j * (w + 2), h = Math.max(1, Y(0) - Y(v)), r = Math.min(4, w / 2, h); el("path", { d: `M${x},${Y(0)}v${-(h - r)}q0,${-r} ${r},${-r}h${w - 2 * r}q${r},0 ${r},${r}v${h - r}z`, fill: c.grad && j === m - 1 ? shadeBar(svg) : c.colors ? `var(${c.colors[j]})` : COL[j] }, svg); }));
        }
        const band = c.rich && c.type !== "line" ? el("rect", { y: mt, width: bw, height: ph, rx: 4, fill: "var(--ink)", opacity: 0 }) : null; if (band) svg.prepend(band);
        const cross = el("line", { y1: mt, y2: mt + ph, stroke: "var(--muted)", opacity: 0 }, svg), hit = el("rect", { x: ml, y: 0, width: pw, height: H, fill: "transparent" }, svg);
        hit.addEventListener("mousemove", e => { const r = svg.getBoundingClientRect(), i = Math.max(0, Math.min(n - 1, Math.floor(((e.clientX - r.left) * W / r.width - ml) / bw))); if (c.type === "line") { cross.setAttribute("x1", X(i)); cross.setAttribute("x2", X(i)); cross.setAttribute("opacity", .5); } if (c.rich) return rich(i);
          const t = S.filter(s => s.data[i] != null).map(s => (S.length > 1 ? s.name + " " : "") + fmt(s.data[i], u, u === "money" ? false : undefined)).join(", "); const v = S[0].data[i], was = S[0].data[i - 1], more = c.change && v != null && was != null ? ` (${Math.round(v) === Math.round(was) ? "no change" : (v > was ? "up " : "down ") + Math.abs(Math.round(v) - Math.round(was)) + " pts"} from ${nice(L[i - 1])})` : ""; show(X(i), Math.min(...S.map(s => s.data[i] == null ? mt + ph : Y(s.data[i]))) - 6, `${nice(L[i])}: ${t || "no data"}${more}`); });
        svg.addEventListener("mouseleave", () => { cross.setAttribute("opacity", 0); if (band) band.setAttribute("opacity", 0); });
        function rich(i) {
          const mk = (t, x, k) => { const e = document.createElement(t); if (x != null) e.textContent = x; if (k) e.className = k; return e; }, line = (col, n, v) => { const r = mk("div"), s = mk("i"); s.style.background = col; r.append(s, mk("span", n), mk("b", v)); return r; };
          const money = u === "money", a = S[0].data[i], z = S[S.length - 1].data[i], prev = S.length > 1 ? a : S[0].data[i - 1], base = S.length > 1 ? "a year earlier" : i ? nice(L[i - 1]) : "";
          tip.className = "tip rich"; tip.replaceChildren(mk("strong", nice(L[i])), ...S.slice().reverse().map((s, j) => line(c.colors ? `var(${c.colors[S.length - 1 - j]})` : COL[S.length - 1 - j], s.name, s.data[i] == null ? "no data" : fmt(s.data[i], u))));
          if (c.ref) tip.append(line("var(--muted)", c.ref.name, fmt(c.ref.value, u)));
          if (z != null && prev != null && (!money || prev)) { const d = money ? 100 * (z - prev) / prev : Math.round(z) - Math.round(prev), n = Math.abs(Math.round(d)); tip.append(mk("em", n ? `${d > 0 ? "Up" : "Down"} ${n}${money ? "%" : " pts"} on ${base}` : `No change on ${base}`)); }
          if (band) { band.setAttribute("x", ml + bw * i); band.setAttribute("opacity", .05); }
          const right = X(i) + 18 + tip.offsetWidth > W; tip.style.left = (right ? X(i) - 14 - tip.offsetWidth : X(i) + 14) + "px"; tip.style.top = mt + "px"; tip.style.opacity = 1;
        }
      }
    }
    if (c.type === "scatter") return;
    const b = document.createElement("button"); b.type = "button"; b.textContent = "Show as table"; box.append(b);
    b.onclick = () => { const old = box.querySelector("table"); if (old) { old.remove(); b.textContent = "Show as table"; return; } b.textContent = "Hide table"; const t = document.createElement("table"), h = t.createTHead().insertRow(); ["", ...S.map(s => s.name)].forEach(x => { const th = document.createElement("th"); th.textContent = x; h.append(th); }); const y = t.createTBody(); L.forEach((l, i) => { const r = y.insertRow(); r.insertCell().textContent = l; S.forEach(s => { r.insertCell().textContent = s.data[i] == null ? "–" : fmt(s.data[i], u, u === "money" ? false : undefined); }); }); box.append(t); };
    if (open) b.click();
  }
  let seq = 0;
  function shadeBar(svg) { const old = svg.querySelector("[data-bar]"); if (old) return `url(#${old.id})`; const id = "bar" + seq++, g = el("linearGradient", { id, "data-bar": 1, x1: 0, y1: 0, x2: 0, y2: 1 }, el("defs", {}, svg)); el("stop", { offset: 0, "stop-color": "var(--bar-a, var(--s1))" }, g); el("stop", { offset: 1, "stop-color": "var(--bar-b, var(--s1))" }, g); return `url(#${id})`; }
  function shade(svg) { const id = "shade" + seq++, g = el("linearGradient", { id, x1: 0, y1: 0, x2: 0, y2: 1 }, el("defs", {}, svg)); el("stop", { offset: 0, "stop-color": COL[0], "stop-opacity": .5 }, g); el("stop", { offset: 1, "stop-color": COL[0], "stop-opacity": .04 }, g); return id; }
  // Monotone cubic curve: passes through every point and never rises above or falls below its neighbours
  function curve(p) {
    const n = p.length; if (n < 3) return "M" + p.join("L");
    const s = p.slice(1).map((q, i) => (q[1] - p[i][1]) / (q[0] - p[i][0])), t = p.map((_, i) => !i ? s[0] : i === n - 1 ? s[n - 2] : s[i - 1] * s[i] <= 0 ? 0 : 2 * s[i - 1] * s[i] / (s[i - 1] + s[i]));
    return "M" + p[0] + p.slice(1).map((q, i) => { const h = (q[0] - p[i][0]) / 3; return `C${p[i][0] + h},${p[i][1] + t[i] * h} ${q[0] - h},${q[1] - t[i + 1] * h} ${q}`; }).join("");
  }
  function donut(box, c, L, D) {
    const sum = D.reduce((a, b) => a + b, 0), colour = i => c.colors ? `var(${c.colors[i]})` : COL[i], wrap = document.createElement("div"), hold = document.createElement("div"), list = document.createElement("ul"), tip = document.createElement("div");
    wrap.className = "donut"; hold.className = "ring"; tip.className = "tip"; wrap.append(hold, list); box.append(wrap);
    const svg = el("svg", { viewBox: "0 0 200 200", role: "img", "aria-label": `${c.series[0].name}: ` + L.map((l, i) => `${l} ${D[i]}`).join(", ") }, hold); hold.append(tip);
    const pct = v => { return (100 * v / sum).toFixed(1) + "%"; }, R = 78, C = 2 * Math.PI * R, many = D.filter(v => v).length > 1; let at = 0;
    const big = el("text", { x: 100, y: 102, "text-anchor": "middle", class: "big" }, svg, sum.toLocaleString("en-IN")), small = el("text", { x: 100, y: 122, "text-anchor": "middle" }, svg, c.centre || "total");
    L.forEach((l, i) => {
      if (!D[i]) return;
      const len = C * D[i] / sum, arc = el("circle", { cx: 100, cy: 100, r: R, fill: "none", stroke: colour(i), "stroke-width": 24, "stroke-dasharray": `${Math.max(1, len - (many ? 2.5 : 0))} ${C}`, "stroke-dashoffset": -at, transform: "rotate(-90 100 100)" }, svg); at += len;
      const li = document.createElement("li"), dot = document.createElement("i"), n = document.createElement("span"), v = document.createElement("strong"), p = document.createElement("em"); dot.style.background = colour(i); n.textContent = l; v.textContent = D[i].toLocaleString("en-IN"); p.textContent = `(${pct(D[i])})`; li.append(dot, n, v, p); list.append(li);
      const on = () => { svg.classList.add("dim"); arc.classList.add("hot"); big.textContent = D[i].toLocaleString("en-IN"); small.textContent = l; }, off = () => { svg.classList.remove("dim"); arc.classList.remove("hot"); big.textContent = sum.toLocaleString("en-IN"); small.textContent = c.centre || "total"; };
      [arc, li].forEach(x => { x.addEventListener("mouseenter", on); x.addEventListener("mouseleave", off); });
    });
  }
  const all = () => document.querySelectorAll("[data-chart]").forEach(draw);
  window.VEPCharts = { draw, all };
  let w = 0, t; addEventListener("DOMContentLoaded", () => { all(); w = innerWidth; }); addEventListener("resize", () => { clearTimeout(t); t = setTimeout(() => { if (innerWidth !== w) { w = innerWidth; all(); } }, 150); });
})();
