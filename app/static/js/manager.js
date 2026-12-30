// Manager dashboard: period buttons of the spend chart
document.addEventListener("DOMContentLoaded", () => document.querySelectorAll("[data-view]").forEach(b => b.onclick = () => {
  b.parentNode.querySelectorAll("button").forEach(x => x.setAttribute("aria-pressed", x === b));
  const box = document.getElementById(b.dataset.view); box.dataset.chart = b.dataset.src; VEPCharts.draw(box);
}));
