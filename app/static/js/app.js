document.addEventListener("DOMContentLoaded", () => {
  document.querySelectorAll("[data-theme-toggle]").forEach(b => b.onclick = () => { const r = document.documentElement, d = r.dataset.bsTheme === "dark" ? "light" : "dark"; r.dataset.bsTheme = d; try { localStorage.setItem("theme", d); } catch (e) {} });
  // Sidebar: a rail of icons on a computer (remembered), a drawer on a phone or tablet
  const root = document.documentElement, side = document.querySelector(".side"), bg = document.querySelector(".burger"), narrow = matchMedia("(max-width:900px)");
  if (bg && side) {
    const menu = side.querySelector(".menu"), isMini = () => root.dataset.side === "mini" && !narrow.matches, state = () => bg.setAttribute("aria-expanded", narrow.matches ? side.classList.contains("open") : !isMini());
    // Sections open and close; the choice is remembered. The section of the current page always starts open.
    side.querySelectorAll(".grp").forEach(b => b.onclick = () => {
      menu.classList.add("live"); const s = b.parentNode, shut = s.classList.toggle("shut"); b.setAttribute("aria-expanded", !shut);
      try { const c = new Set(JSON.parse(localStorage.getItem("nav-closed") || "[]")); c[shut ? "add" : "delete"](s.dataset.sec); localStorage.setItem("nav-closed", JSON.stringify([...c])); } catch (x) {}
    });
    // Names beside the icons while the sidebar is a rail
    const tip = document.createElement("div"); tip.className = "side-tip"; tip.hidden = true; tip.setAttribute("aria-hidden", "true"); document.body.append(tip);
    const hide = () => tip.hidden = true, name = e => { const a = e.target.closest("a.nav"); if (!a || !isMini()) return hide(); const r = a.getBoundingClientRect(), n = a.querySelector("b"); tip.textContent = a.querySelector("span").textContent + (n ? ` (${n.textContent})` : ""); tip.style.left = r.right + 14 + "px"; tip.style.top = r.top + r.height / 2 + "px"; tip.hidden = false; };
    side.addEventListener("mouseover", name); side.addEventListener("focusin", name); side.addEventListener("mouseleave", hide); side.addEventListener("focusout", hide);
    menu.addEventListener("scroll", () => { hide(); try { sessionStorage.setItem("nav-top", menu.scrollTop); } catch (x) {} }, { passive: true });
    const drawer = open => { side.classList.toggle("open", open); state(); };
    bg.onclick = e => {
      e.stopPropagation();
      if (narrow.matches) return drawer(!side.classList.contains("open"));
      const mini = root.dataset.side !== "mini"; root.dataset.side = mini ? "mini" : "full"; hide(); try { localStorage.setItem("side", root.dataset.side); } catch (x) {}
      state(); setTimeout(() => window.VEPCharts && VEPCharts.all(), 230);
    };
    document.addEventListener("click", e => { if (!side.contains(e.target)) drawer(false); }); document.addEventListener("keydown", e => { if (e.key === "Escape" && side.classList.contains("open")) { drawer(false); bg.focus(); } }); narrow.addEventListener("change", state); state();
    const on = side.querySelector(".on"); if (on) { const a = on.getBoundingClientRect(), m = menu.getBoundingClientRect(); if (a.top < m.top + 8 || a.bottom > m.bottom - 8) menu.scrollTo({ top: menu.scrollTop + a.top - m.top - m.height / 2, behavior: "instant" }); }
  }
  // Global search: menu pages come from the sidebar, records from /search.json
  const find = document.getElementById("find"), out = document.getElementById("found");
  if (find && out) {
    let timer, call, pick = -1; const mk = (t, c, x) => { const e = document.createElement(t); if (c) e.className = c; if (x != null) e.textContent = x; return e; };
    const icons = document.getElementById("find-icons").content, glyph = k => (icons.querySelector(`[data-k="${k}"]`) || icons.firstElementChild).firstElementChild.cloneNode(true);
    const items = () => [...out.querySelectorAll("a")], close = () => { out.hidden = true; pick = -1; find.setAttribute("aria-expanded", "false"); find.removeAttribute("aria-activedescendant"); };
    const add = (name, icon, rows) => { if (!rows.length) return; out.append(mk("div", "grp", name)); rows.forEach(r => { const a = mk("a"), i = glyph(icon), d = mk("div"); a.href = r.url; a.id = "hit" + out.querySelectorAll("a").length; a.setAttribute("role", "option"); d.append(mk("strong", "", r.title)); if (r.sub) d.append(mk("small", "", r.sub)); a.append(i, d); if (r.status) a.append(mk("em", "", r.status)); out.append(a); }); };
    const go = async () => {
      const q = find.value.trim(); if (call) call.abort(); if (q.length < 2) return close(); call = new AbortController();
      try {
        const r = await fetch("/search.json?q=" + encodeURIComponent(q), { signal: call.signal }); if (r.redirected) return location.reload(); if (!r.ok) throw 0; const groups = await r.json();
        out.replaceChildren(); pick = -1; find.removeAttribute("aria-activedescendant");
        add("Pages", "arrow-right", [...document.querySelectorAll(".side a.nav")].filter(a => a.querySelector("span").textContent.toLowerCase().includes(q.toLowerCase())).slice(0, 4).map(a => ({ title: a.querySelector("span").textContent, url: a.getAttribute("href") })));
        groups.forEach(g => add(g.name, g.icon, g.rows)); if (!items().length) out.append(mk("p", "muted", "No matching page or record."));
        add("More", "magnifying-glass", [{ title: "See all results", url: "/search?q=" + encodeURIComponent(q) }, { title: "Ask this as a question", url: "/ask?q=" + encodeURIComponent(q) }]);
      } catch (e) { if (e && e.name === "AbortError") return; out.replaceChildren(mk("p", "muted", "Search did not respond. Press Enter to try the full search page.")); }
      out.hidden = false; find.setAttribute("aria-expanded", "true");
    };
    find.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(go, 180); }); find.addEventListener("focus", () => { if (find.value.trim().length > 1 && out.hidden) go(); });
    find.addEventListener("keydown", e => { const a = items(); if (e.key === "Escape") close(); else if ((e.key === "ArrowDown" || e.key === "ArrowUp") && !out.hidden && a.length) { e.preventDefault(); pick = (pick + (e.key === "ArrowDown" ? 1 : pick < 0 ? 0 : -1) + a.length) % a.length; a.forEach((x, i) => x.classList.toggle("on", i === pick)); a[pick].scrollIntoView({ block: "nearest" }); find.setAttribute("aria-activedescendant", a[pick].id); } else if (e.key === "Enter" && pick >= 0) { e.preventDefault(); a[pick].click(); } });
    document.addEventListener("click", e => { if (!e.target.closest(".find")) close(); });
    document.addEventListener("keydown", e => { if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); find.focus(); find.select(); } });
  }
  document.querySelectorAll("form[data-confirm]").forEach(f => f.addEventListener("submit", e => { if (!confirm(f.dataset.confirm)) e.preventDefault(); }));
  document.querySelectorAll("form[method=post]").forEach(f => f.addEventListener("submit", e => { if (!e.defaultPrevented) setTimeout(() => f.querySelectorAll("button:not([type=button])").forEach(b => { b.disabled = true; setTimeout(() => b.disabled = false, 4000); }), 0); }));
  // What-if weights on the RFQ page
  const box = document.getElementById("whatif");
  if (box) {
    const rows = JSON.parse(box.dataset.rows), base = JSON.parse(box.dataset.weights), out = document.getElementById("whatif-out"), r = [...box.querySelectorAll("input[type=range]")];
    const go = () => {
      const w = {}; r.forEach(i => { w[i.name] = +i.value; box.querySelector(`output[for="${i.id}"]`).textContent = i.value; });
      const t = Object.values(w).reduce((a, b) => a + b, 0); out.replaceChildren();
      if (!t) { out.textContent = "Move at least one slider above zero."; return; }
      rows.filter(x => x.ok).map(x => ({ v: x.v, s: Object.keys(w).reduce((a, k) => a + w[k] * x.p[k], 0) / t })).sort((a, b) => b.s - a.s).forEach((x, i) => { const li = document.createElement("li"), n = document.createElement("strong"), s = document.createElement("span"); n.textContent = `${i + 1}. ${x.v}`; s.textContent = x.s.toFixed(1); s.className = "float-end n"; li.append(n, s); out.append(li); });
    };
    r.forEach(i => i.oninput = go); document.getElementById("whatif-reset").onclick = () => { r.forEach(i => i.value = base[i.name]); go(); }; go();
  }
  const role = document.getElementById("role"), vb = document.getElementById("vendor-box"); if (role && vb) { const f = () => vb.hidden = role.value !== "vendor"; role.onchange = f; f(); }
});
