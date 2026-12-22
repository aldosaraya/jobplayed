/* RadarJobs — shared UI helpers: escaping, formatting, home feed preview.
 * No accounts, no sessions: read-only REST against the public job feed.
 */
const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

export const esc = (s) =>
  String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

/** A feed URL is untrusted input: never let javascript:/data: become an href. */
export const safeUrl = (url) => (/^https?:\/\//i.test(String(url ?? "")) ? String(url) : "#");

const REGION_LABEL = { worldwide: "Worldwide", "us-canada": "US/Canada", "europe-uk": "Europe/UK", latam: "LatAm", oceania: "Oceania", other: "Other / unspecified", america: "US/Canada", eu: "Europe/UK" };

export function money(min, max) {
  const a = String(min ?? "").replace(/[^0-9]/g, "");
  if (!a) return null;
  const b = String(max ?? "").replace(/[^0-9]/g, "");
  const fmt = (v) => "$" + Number(v).toLocaleString("en-US");
  return b && b !== a ? `${fmt(a)} – ${fmt(b)}` : fmt(a);
}

export function ago(iso) {
  if (!iso) return "";
  const t = new Date(iso).getTime();
  if (Number.isNaN(t)) return "";
  const mins = Math.floor((Date.now() - t) / 60000);
  if (mins < 1) return "just now";
  if (mins < 60) return `${mins} min ago`;
  const h = Math.floor(mins / 60);
  if (h < 24) return `${h} h ago`;
  const d = Math.floor(h / 24);
  return `${d} d ago`;
}

/* ------------------------------------------------------ live previews */
const SUPA_URL = "https://juijmkcfbjthohjpgflr.supabase.co";
const SUPA_ANON = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6Imp1aWpta2NmYmp0aG9oanBnZmxyIiwicm9sZSI6ImFub24iLCJpYXQiOjE3OTI1NzQ3MDEsImV4cCI6MjEwODE1MDcwMX0.nXQcCeRno_SXhQziizZ4sM4vQZxLKqgO6uv1tWcmAAU";

const rowHTML = (job) => {
  const salary = money(job.salary_min, job.salary_max);
  const tags = (job.tags || []).slice(0, 3)
    .map((t) => `<span class="font-label-sm text-label-sm px-2 py-1 rounded-DEFAULT bg-surface-container text-on-surface-variant">${esc(t)}</span>`)
    .join("");
  return `<a class="block p-5 rounded-xl bg-surface-container-low hover:bg-surface-container transition-colors" href="${esc(safeUrl(job.url))}" target="_blank" rel="noopener noreferrer">
    <div class="flex flex-wrap items-center gap-2 mb-1">
      <span class="font-headline-sm text-headline-sm text-on-surface font-semibold">${esc(job.title)}</span>
      <span class="font-mono-data text-label-sm px-2 py-0.5 rounded-DEFAULT bg-surface-container-high text-secondary">${esc(job.source || "ats")}</span>
    </div>
    <div class="flex flex-wrap items-center gap-2 font-body-sm text-body-sm text-on-surface-variant">
      <span class="text-on-surface font-medium">${esc(job.company)}</span>
      <span aria-hidden="true">·</span>
      <span>${esc(REGION_LABEL[job.region] || "Worldwide")}</span>
      ${salary ? `<span aria-hidden="true">·</span><span class="font-mono-data text-primary">${esc(salary)}</span>` : ""}
      ${job.posted_at ? `<span aria-hidden="true">·</span><span class="font-mono-data">${esc(ago(job.posted_at))}</span>` : ""}
    </div>
    ${tags ? `<div class="flex flex-wrap gap-1.5 mt-3">${tags}</div>` : ""}
  </a>`;
};

const skeletonRows = (n) =>
  Array.from({ length: n }, () => '<div class="skeleton" style="height:88px"></div>').join("");

async function initHomeFeed() {
  const box = $("#home-feed");
  if (!box) return;
  box.innerHTML = skeletonRows(3);
  try {
    const url = SUPA_URL + "/rest/v1/jobs?select=title,company,salary_min,salary_max,url,source,tags,posted_at,region"
      + "&ghost=eq.false&order=posted_at.desc.nullslast&limit=3";
    const res = await fetch(url, { headers: { apikey: SUPA_ANON, Authorization: "Bearer " + SUPA_ANON }, cache: "no-cache" });
    if (!res.ok) throw new Error("HTTP " + res.status);
    const data = await res.json();
    if (!data || !data.length) throw new Error("empty");
    box.innerHTML = data.map(rowHTML).join("");
  } catch {
    box.innerHTML = '<p class="font-body-sm text-body-sm text-on-surface-variant p-4">Live feed unavailable right now — open <a class="text-primary hover:underline" href="jobs.html">all openings</a>.</p>';
  }
}

/* ------------------------------------------------------ hover zoom (one at a time) */
function initZoom() {
  $$("[data-zoom-group]").forEach((group) => {
    const items = $$("[data-zoom]", group);
    let active = null;
    const activate = (item) => {
      if (active === item) return;
      if (active) active.classList.remove("is-zoom");
      active = item;
      if (item) item.classList.add("is-zoom");
    };
    items.forEach((item) => {
      item.addEventListener("mouseenter", () => activate(item));
      item.addEventListener("focusin", () => activate(item));
    });
    group.addEventListener("mouseleave", () => activate(null));
  });
}

function stampYear() {
  const y = String(new Date().getFullYear());
  document.querySelectorAll("[data-year]").forEach((el) => { el.textContent = y; });
}

function boot() {
  stampYear();
  initZoom();
  initHomeFeed();
}

if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", boot);
else boot();

export { initZoom };
