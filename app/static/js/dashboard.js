// Administrator dashboard: chart views, and the records table (tabs, search, filter, pages)
document.addEventListener("DOMContentLoaded", () => {
  document.querySelectorAll("[data-view]").forEach(b => b.onclick = () => {
    b.parentNode.querySelectorAll("button").forEach(x => x.setAttribute("aria-pressed", x === b));
    const box = document.getElementById(b.dataset.view); box.dataset.chart = b.dataset.src; VEPCharts.draw(box);
  });
  document.querySelectorAll("[data-show]").forEach(b => b.onclick = () => {
    b.parentNode.querySelectorAll("button").forEach(x => { x.setAttribute("aria-pressed", x === b); document.getElementById(x.dataset.show).hidden = x !== b; });
  });
  document.querySelectorAll("[data-chart-pick]").forEach(p => { p.selectedIndex = 0; p.onchange = () => { const box = document.getElementById(p.dataset.chartPick); box.dataset.chart = p.value; VEPCharts.draw(box); }; });

  const root = document.getElementById("records"), out = document.getElementById("records-out"), form = root.querySelector("form"), tabs = [...root.querySelectorAll("[data-table]")];
  const FULL = { orders: "/orders", approvals: "/approvals", vendors: "/vendors", deliveries: "/orders", alerts: "/alerts" };
  let name = "orders", call, timer;

  async function load(page = 1) {
    clearTimeout(timer); if (call) call.abort(); const mine = call = new AbortController(); out.setAttribute("aria-busy", "true");
    try {
      const r = await fetch(`/dashboard/admin/table/${name}?` + new URLSearchParams({ q: form.q.value, f: form.f.value, page }), { signal: mine.signal });
      if (r.redirected) return location.reload();                      // signed out in the meantime
      if (!r.ok) throw new Error(r.status);
      const html = await r.text(); if (mine === call) out.innerHTML = html;
    } catch (e) {
      if (e.name === "AbortError") return;
      const p = document.createElement("p"), b = document.createElement("button"); p.className = "empty m-0"; p.textContent = "The table could not be loaded. "; b.type = "button"; b.className = "btn btn-sm btn-line"; b.textContent = "Try again"; b.onclick = () => load(page); p.append(b); out.replaceChildren(p);
    }
    if (mine === call) out.removeAttribute("aria-busy");
  }
  function open(tab) {
    name = tab.dataset.table; tabs.forEach(t => { t.setAttribute("aria-selected", t === tab); t.tabIndex = t === tab ? 0 : -1; });
    form.q.value = ""; form.q.placeholder = tab.dataset.hint; form.f.replaceChildren(new Option("All", ""), ...JSON.parse(tab.dataset.filters).map(x => new Option(x)));
    form.querySelector("[data-full]").href = FULL[name]; out.setAttribute("aria-labelledby", tab.id); tab.scrollIntoView({ block: "nearest", inline: "nearest" }); load();
  }
  tabs.forEach((t, i) => { t.onclick = () => open(t); t.onkeydown = e => { const d = { ArrowRight: 1, ArrowLeft: -1 }[e.key]; if (d) { const n = tabs[(i + d + tabs.length) % tabs.length]; n.focus(); open(n); } }; });
  form.addEventListener("submit", e => { e.preventDefault(); load(); });
  form.q.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(load, 250); });
  form.f.addEventListener("change", () => load());
  out.addEventListener("click", e => { const b = e.target.closest("[data-page]"); if (b && !b.disabled) load(+b.dataset.page); });
});
