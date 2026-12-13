"use strict";
/* ClipMaker — dashboard (SPA sans dépendance) */

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const nf = new Intl.NumberFormat("fr-FR");
const num = n => n == null ? '<span class="dash">—</span>' : nf.format(n);
const compact = n => n == null ? "—" : new Intl.NumberFormat("fr-FR", {notation: n >= 10000 ? "compact" : "standard", maximumFractionDigits: 1}).format(n);
const dur = s => { s = Math.round(s); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`; };

/* Avancement d'un traitement : pourcentage + temps restant estimé.
   On mémorise le premier relevé de chaque étape (heure, %) : vitesse moyenne = % gagnés / temps écoulé. */
function progInfo(r) {
  const p = Math.max(0, Math.min(1, r.progress || 0));
  const stage = r.stage || "";
  if (r.status === "queued") return {p, text: "En attente"};
  const key = r.id + "|" + stage.replace(/\s*\d+\/\d+\s*$/, "");  // « Rendu du clip 3/8 » = une seule étape
  let m = {};
  try { m = JSON.parse(localStorage.getItem("cm-eta") || "{}"); } catch {}
  const now = Date.now() / 1000;
  if (!m[key] || m[key].p0 > p) m[key] = {t0: now, p0: p};
  for (const k in m) if (now - m[k].t0 > 172800) delete m[k];
  try { localStorage.setItem("cm-eta", JSON.stringify(m)); } catch {}
  const pct = `${Math.floor(p * 100)} %`;
  if (/^(Analyse|Choix)/.test(stage)) return {p, text: "environ 1 min"};
  const el = now - m[key].t0, dp = p - m[key].p0;
  if (el < 12 || dp < 0.004) return {p, text: p > 0 ? `${pct} · estimation en cours…` : "démarrage…"};
  const left = (1 - p) * el / dp;
  const t = left < 60 ? "moins d'une minute" : left < 3600 ? `environ ${Math.round(left / 60)} min`
    : `environ ${Math.floor(left / 3600)} h ${String(Math.round(left % 3600 / 60)).padStart(2, "0")}`;
  return {p, text: `${pct} · ${t} restante${left < 60 ? "" : "s"}`};
}
const progBar = r => { const i = progInfo(r);
  return `<div class="prog-meta"><span>${esc(r.stage || "")}</span><b>${esc(i.text)}</b></div><div class="progress"><i style="width:${(i.p * 100).toFixed(1)}%"></i></div>`; };

async function api(path, opts = {}) {
  const o = {...opts};
  if (o.json !== undefined) { o.body = JSON.stringify(o.json); o.headers = {"Content-Type": "application/json"}; delete o.json; }
  const r = await fetch(path, o);
  if (!r.ok) {
    let msg = r.statusText;
    try { const j = await r.json(); msg = j.detail || msg; } catch {}
    throw new Error(msg);
  }
  return r.json();
}

/* ---------- icônes (trait 1.8, une seule famille) ---------- */
const P = {
  home: '<path d="M3 10.5 12 3l9 7.5"/><path d="M5 9.5V21h14V9.5"/><path d="M10 21v-6h4v6"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  trend: '<path d="M3 17l6-6 4 4 8-8"/><path d="M15 7h6v6"/>',
  calendar: '<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M3 10h18M8 3v4M16 3v4"/>',
  film: '<rect x="3" y="3" width="18" height="18" rx="2"/><path d="M7 3v18M17 3v18M3 7.5h4M3 12h18M3 16.5h4M17 7.5h4M17 16.5h4"/>',
  send: '<path d="M22 2 11 13"/><path d="M22 2 15 22l-4-9-9-4z"/>',
  chart: '<path d="M3 3v18h18"/><path d="M8 16v-5M12.5 16V8M17 16v-3"/>',
  users: '<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20c.6-3.3 3.3-5.5 6.5-5.5s5.9 2.2 6.5 5.5"/><path d="M16 4.6a3.5 3.5 0 0 1 0 6.8M18 14.8c1.8.8 3.1 2.6 3.5 5.2"/>',
  gear: '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z"/>',
  upload: '<path d="M12 16V4M7 9l5-5 5 5"/><path d="M4 16v3a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-3"/>',
  download: '<path d="M12 4v12M7 11l5 5 5-5"/><path d="M4 18v1a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-1"/>',
  x: '<path d="M18 6 6 18M6 6l12 12"/>',
  refresh: '<path d="M21 12a9 9 0 0 1-15.5 6.2L3 16"/><path d="M3 12A9 9 0 0 1 18.5 5.8L21 8"/><path d="M21 3v5h-5M3 21v-5h5"/>',
  trash: '<path d="M3 6h18M8 6V4h8v2M6 6l1 15h10l1-15"/>',
  ext: '<path d="M14 4h6v6M20 4l-9 9"/><path d="M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5"/>',
  copy: '<rect x="9" y="9" width="12" height="12" rx="2"/><path d="M5 15V5a2 2 0 0 1 2-2h10"/>',
  link: '<path d="M10 14a5 5 0 0 0 7 0l3-3a5 5 0 0 0-7-7l-1 1"/><path d="M14 10a5 5 0 0 0-7 0l-3 3a5 5 0 0 0 7 7l1-1"/>',
  news: '<path d="M4 5h13v14H6a2 2 0 0 1-2-2z"/><path d="M17 9h3v8a2 2 0 0 1-2 2"/><path d="M7 9h7M7 12h7M7 15h4"/>',
};
const ic = (n, cls = "") => `<svg class="i ${cls}" viewBox="0 0 24 24" aria-hidden="true">${P[n]}</svg>`;
const LOGO = {
  instagram: '<svg class="logo-ig" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 2.2c3.2 0 3.6 0 4.8.1 3.3.1 4.8 1.7 4.9 4.9.1 1.3.1 1.6.1 4.8s0 3.6-.1 4.8c-.1 3.2-1.7 4.8-4.9 4.9-1.3.1-1.6.1-4.8.1s-3.6 0-4.8-.1c-3.3-.1-4.8-1.7-4.9-4.9C2.2 15.6 2.2 15.2 2.2 12s0-3.6.1-4.8C2.4 3.9 3.9 2.4 7.2 2.3 8.4 2.2 8.8 2.2 12 2.2zM12 0C8.7 0 8.3 0 7.1.1 2.7.3.3 2.7.1 7.1 0 8.3 0 8.7 0 12s0 3.7.1 4.9c.2 4.4 2.6 6.8 7 7 1.2.1 1.6.1 4.9.1s3.7 0 4.9-.1c4.4-.2 6.8-2.6 7-7 .1-1.2.1-1.6.1-4.9s0-3.7-.1-4.9c-.2-4.4-2.6-6.8-7-7C15.7 0 15.3 0 12 0zm0 5.8a6.2 6.2 0 1 0 0 12.4 6.2 6.2 0 0 0 0-12.4zM12 16a4 4 0 1 1 0-8 4 4 0 0 1 0 8zm6.4-11.8a1.4 1.4 0 1 0 0 2.9 1.4 1.4 0 0 0 0-2.9z"/></svg>',
  facebook: '<svg class="logo-fb" viewBox="0 0 24 24" aria-hidden="true"><path d="M24 12.1C24 5.4 18.6 0 12 0S0 5.4 0 12.1c0 6 4.4 11 10.1 11.9v-8.4H7.1v-3.5h3V9.4c0-3 1.8-4.7 4.5-4.7 1.3 0 2.7.2 2.7.2v3h-1.5c-1.5 0-2 .9-2 1.9v2.3h3.4l-.5 3.5h-2.9V24C19.6 23.1 24 18.1 24 12.1z"/></svg>',
  youtube: '<svg class="logo-yt" viewBox="0 0 24 24" aria-hidden="true"><path d="M23.5 6.2a3 3 0 0 0-2.1-2.1C19.5 3.5 12 3.5 12 3.5s-7.5 0-9.4.6A3 3 0 0 0 .5 6.2C0 8.1 0 12 0 12s0 3.9.5 5.8a3 3 0 0 0 2.1 2.1c1.9.6 9.4.6 9.4.6s7.5 0 9.4-.6a3 3 0 0 0 2.1-2.1c.5-1.9.5-5.8.5-5.8s0-3.9-.5-5.8zM9.5 15.6V8.4l6.3 3.6-6.3 3.6z"/></svg>',
  tiktok: '<svg class="logo-tt" viewBox="0 0 24 24" aria-hidden="true"><path d="M12.5 0h3.9c.1 1.5.6 3.1 1.8 4.2 1.1 1.1 2.7 1.6 4.2 1.8v4c-1.4-.1-2.9-.4-4.2-1-.6-.3-1.1-.6-1.6-.9v8.7c-.1 1.4-.5 2.8-1.4 3.9a6.9 6.9 0 0 1-5.9 3.2 7 7 0 0 1-4.1-1 7 7 0 0 1-3.6-5.7v-1.5a7 7 0 0 1 2.6-5 6.9 6.9 0 0 1 6.1-1.7v4.4a3.2 3.2 0 0 0-4.4 2.1c-.2.5-.1 1.1-.1 1.6.2 1.6 1.8 3 3.5 2.9 1.1 0 2.2-.7 2.8-1.6.2-.3.4-.7.4-1.1.1-1.8.1-3.6.1-5.4V0z"/></svg>',
};
const PLAT = {youtube: "YouTube Shorts", tiktok: "TikTok", instagram: "Instagram Reels", facebook: "Facebook Reels"};
const platLabel = p => `<span class="plat-dot">${LOGO[p] || ""}${PLAT[p] || p}</span>`;

/* ---------- état global ---------- */
const S = {state: null, accounts: [], route: "", params: new URLSearchParams()};
const ROUTES = [
  ["", "Tableau de bord", "home"], ["creer", "Créer", "plus"], ["bibliotheque", "Bibliothèque", "film"],
  ["tendances", "Tendances", "trend"], ["publications", "Publications", "send"], ["stats", "Statistiques", "chart"], ["comptes", "Comptes", "users"],
  ["reglages", "Réglages", "gear"],
];

function clog(msg, data) {  // journal envoyé au serveur (jobs/client_log.txt)
  try { fetch("/api/client-log", {method: "POST", body: msg + " " + JSON.stringify(data ?? "")}).catch(() => {}); } catch {}
}
window.addEventListener("error", e => clog("erreur JS", `${e.message} @${e.filename}:${e.lineno}`));
window.addEventListener("unhandledrejection", e => clog("promesse rejetée", String(e.reason?.message || e.reason)));

function toast(msg, err = false) {
  const t = $("#toast");
  t.textContent = msg; t.className = "toast on" + (err ? " err" : "");
  clearTimeout(t._h); t._h = setTimeout(() => t.className = "toast" + (err ? " err" : ""), err ? 6000 : 3000);
}

async function loadState() {
  [S.state, S.studio] = await Promise.all([api("/api/state"), api("/api/studio/targets").catch(() => [])]);
  S.accounts = S.state.accounts;
  renderRail();
  return S.state;
}

function renderRail() {
  const running = S.state?.running?.length || 0;
  $("#nav").innerHTML = ROUTES.map(([r, label, icon]) => `
    <a href="#/${r}" ${S.route === r ? 'aria-current="page"' : ""} title="${label}">${ic(icon)}<span class="lbl">${label}</span>
    ${r === "creer" && running ? `<span class="badge">${running}</span>` : ""}</a>`).join("");
  const accs = S.accounts;
  $("#rail-accounts").innerHTML = `<h4>Comptes</h4>` + (accs.length ? accs.map(a =>
    `<a class="acc-chip" href="#/stats?account=${a.id}" title="${esc(a.name)}">${LOGO[a.platform]}<span>${esc(a.name)}</span></a>`).join("")
    : `<a class="acc-chip" href="#/comptes">${ic("plus")}<span>Connecter un compte</span></a>`);
}

function accountOptions(sel, withNone = "Aucun") {
  return (withNone ? `<option value="">${withNone}</option>` : "") + S.accounts.map(a =>
    `<option value="${a.id}" ${String(sel) === String(a.id) ? "selected" : ""}>${esc(a.name)} · ${PLAT[a.platform]}</option>`).join("");
}
const accById = id => S.accounts.find(a => a.id === id);

// à venir : programmée dans ClipMaker, en cours d'envoi, ou programmée chez YouTube
// YouTube et Facebook programmés chez eux (youtube_at / fb_at) : statut « published » côté ClipMaker dès l'envoi
const atPlatform = p => ["youtube_at", "fb_at"].includes(p.mode) && p.status === "published" && p.scheduled_at > Date.now() / 1000;
const isUpcoming = p => ["scheduled", "uploading"].includes(p.status) || atPlatform(p);
function pubStatus(p) {
  const m = {
    published: ["live", "En ligne"], scheduled: ["scheduled", "Programmé"], uploading: ["sending", "Envoi…"],
    draft_sent: ["inbox", "Brouillon TikTok"], failed: ["failed", "Échec"],
  }[p.status] || ["draft", p.status];
  if (p.mode === "studio" && p.status === "draft_sent") m.splice(0, 2, "scheduled", "Via TikTok Studio");
  // YouTube publie lui-même à l'heure prévue : « Programmé » jusque-là, puis « En ligne »
  if (atPlatform(p)) m.splice(0, 2, "scheduled", p.mode === "fb_at" ? "Programmé sur Facebook" : "Programmé sur YouTube");
  return `<span class="status ${m[0]}">${m[1]}</span>`;
}
function clipStatus(c) {
  const ps = c.publications || [];
  if (c.rendering) return `<span class="status sending">Rendu…</span>`;
  for (const k of ["published", "uploading", "scheduled", "draft_sent", "failed"]) {
    const p = ps.find(x => x.status === k);
    if (p) return pubStatus(p);
  }
  return `<span class="status draft">Brouillon</span>`;
}
const ruler = c => {
  const d = c.end - c.start, w = Math.min(100, Math.max(4, (d - 0) / 60 * 100));
  return `<span class="ruler-wrap"><span class="ruler" title="Durée ${dur(d)} sur 60 s" style="--min:25%"><i style="width:${w}%"></i></span>${dur(d)}</span>`;
};
const fmtWhen = ts => {
  if (!ts) return "—";
  const d = new Date(ts * 1000), today = new Date();
  const same = d.toDateString() === today.toDateString();
  const t = d.toLocaleTimeString("fr-FR", {hour: "2-digit", minute: "2-digit"});
  return same ? `Aujourd'hui ${t}` : d.toLocaleDateString("fr-FR", {weekday: "short", day: "numeric", month: "short"}) + " " + t;
};
const ago = ts => {
  if (!ts) return "jamais";
  const s = (Date.now() / 1000 - ts) | 0;
  if (s < 60) return "à l'instant";
  if (s < 3600) return `il y a ${(s / 60) | 0} min`;
  if (s < 86400) return `il y a ${(s / 3600) | 0} h`;
  return `il y a ${(s / 86400) | 0} j`;
};

/* ---------- routeur ---------- */
let pollTimer = null, routeGen = 0;
/* Rafraîchit la page courante toutes les `ms` tant qu'on reste dessus.
   Un seul minuteur à la fois (avant : un nouveau à chaque rafraîchissement, jamais arrêtés,
   qui re-dessinaient l'ancienne page et remontaient l'écran en haut), position de défilement gardée. */
function poll(fn, ms = 4000) {  // un seul passage : la page rappelle poll() si elle doit encore se rafraîchir
  clearTimeout(pollTimer);
  const gen = routeGen;
  pollTimer = setTimeout(async () => {
    if (gen !== routeGen) return;
    // pas pendant une fiche ou une fenêtre ouverte : on réessaie plus tard
    if ($("#sheet").classList.contains("open") || document.querySelector("dialog[open]")) { poll(fn, ms); return; }
    const se = document.scrollingElement, view = $("#view"), y = se.scrollTop, vy = view.scrollTop;
    try { await fn(); } catch {}
    if (gen === routeGen) { se.scrollTop = y; view.scrollTop = vy; }
  }, ms);
}
async function route() {
  const [path, qs] = location.hash.replace(/^#\/?/, "").split("?");
  S.route = path || ""; S.params = new URLSearchParams(qs || "");
  routeGen++;
  clog("page", location.hash);
  clearTimeout(pollTimer);
  closeSheet();
  // état général : attendu seulement au premier chargement, ensuite rafraîchi en parallèle (pages plus rapides à distance)
  const st = loadState().catch(() => {});
  if (!S.state) await st;
  // nouvelle zone de page à chaque navigation : une page encore en chargement (clic rapide sur une autre)
  // écrit dans l'ancienne zone, détachée, au lieu de se mélanger avec la nouvelle page
  const old = $("#view"), view = old.cloneNode(false);
  view.innerHTML = `<div class="skel" style="height:44px;max-width:320px;margin-bottom:18px"></div><div class="skel" style="height:220px"></div>`;
  old.replaceWith(view);
  window.scrollTo(0, 0);
  const fn = VIEWS[S.route] || VIEWS[""];
  document.title = (ROUTES.find(r => r[0] === S.route)?.[1] || "Tableau de bord") + " · ClipMaker";
  try { await fn(view); } catch (e) { if (view.isConnected) view.innerHTML = `<div class="empty"><h3>Impossible de charger la page</h3><p>${esc(e.message)}</p></div>`; }
  if (view.isConnected) view.focus({preventScroll: true});
}
window.addEventListener("hashchange", route);

/* ================= Tableau de bord ================= */
function marquee(pubs) {
  const now = Date.now() / 1000;
  const upcoming = pubs.filter(p => isUpcoming(p)).sort((a, b) => (a.scheduled_at || 0) - (b.scheduled_at || 0));
  const live = pubs.filter(p => p.status === "published" && !atPlatform(p)).sort((a, b) => (b.published_at || 0) - (a.published_at || 0));
  const rows = [...live.slice(0, upcoming.length ? 1 : 2), ...upcoming].slice(0, 4);
  const body = rows.length ? rows.map(p => {
    let when = fmtWhen(p.scheduled_at), cls = "";
    if (p.status === "published" && !atPlatform(p)) { when = (now - p.published_at < 86400) ? "En ligne" : "À l'affiche"; cls = "live"; }
    if (p.status === "uploading") { when = "Envoi…"; cls = "sending"; }
    return `<div class="m-row"><span class="when ${cls}">${esc(when)}</span><span class="acc">${esc(p.account)}</span>
      <span>${esc(p.title)}</span><span class="plat">${({youtube: "Shorts", tiktok: "TikTok", instagram: "Instagram", facebook: "Facebook"})[p.platform] || p.platform}</span></div>`;
  }).join("") : `<div class="m-empty">Aucune séance programmée<small>Programme un clip depuis la <a href="#/bibliotheque">bibliothèque</a> : il s'affichera ici avec son heure de sortie.</small></div>`;
  return `<section class="marquee" aria-label="Prochaines publications"><div class="marquee-head"><h2>À L'AFFICHE</h2><a href="#/publications">Tout le planning</a></div>${body}</section>`;
}

function barChart(daily) {
  const max = Math.max(1, ...daily.map(d => d.views));
  return `<div class="chart" role="img" aria-label="Vues gagnées par jour">${daily.map(d => `
    <div class="bar ${d.known ? "" : "unknown"}" data-tip="${esc(new Date(d.day).toLocaleDateString("fr-FR", {weekday: "short", day: "numeric", month: "short"}))}|${d.known ? nf.format(d.views) + " vues" : "pas encore de relevé"}">
      <i style="height:${Math.max(1, d.views / max * 100)}%"></i></div>`).join("")}</div>
    <div class="chart-axis"><span>${new Date(daily[0]?.day).toLocaleDateString("fr-FR", {day: "numeric", month: "short"})}</span><span>Aujourd'hui</span></div>`;
}
document.addEventListener("pointermove", e => {
  const b = e.target.closest?.("[data-tip]"), tip = $("#tip");
  if (!b) { tip.hidden = true; return; }
  const [a, v] = b.dataset.tip.split("|");
  tip.innerHTML = `${esc(a)} · <b>${esc(v)}</b>`; tip.hidden = false;
  tip.style.left = e.clientX + "px"; tip.style.top = e.clientY + "px";
});

VIEWS = {};
VIEWS[""] = async view => {
  const [pubs, clips, st] = await Promise.all([api("/api/publications"), api("/api/clips"), api("/api/stats?days=14")]);
  const s = S.state;
  const onboarding = !S.accounts.length || !clips.length;
  view.innerHTML = `
    <div class="page-head"><div><h1>Tableau de bord</h1><p>${S.accounts.length ? `Stats actualisées ${ago(s.last_sync)}` : "Aucun compte connecté"}</p></div>
      <div class="head-actions"><a class="btn primary" href="#/creer">${ic("plus")}Nouvelle vidéo</a></div></div>
    ${marquee(pubs)}
    ${s.running.length ? `<div class="panel" style="margin-bottom:24px">${s.running.map(r => `
      <div class="job"><span><b>${esc(r.filename)}</b></span><a class="btn sm ghost" href="#/creer">Suivre</a>
      ${progBar({...r, status: "running"})}</div>`).join("")}</div>` : ""}
    ${onboarding ? `<div class="empty" style="margin-bottom:24px"><h3>${!clips.length ? "Crée tes premiers clips" : "Connecte tes comptes pour publier et suivre les vues"}</h3>
      <p>${!clips.length ? "Dépose une vidéo longue (podcast, live, interview) : ClipMaker repère les meilleurs moments, ajoute le titre en haut et les sous-titres mot par mot." : "Relie tes chaînes YouTube et comptes TikTok (les tiens et ceux de tes clients) : tu programmes les publications ici et les vues remontent toutes seules."}</p>
      <a class="btn primary" href="#/${!clips.length ? "creer" : "comptes"}">${!clips.length ? ic("upload") + "Déposer une vidéo" : ic("users") + "Connecter un compte"}</a></div>` : ""}
    <div class="grid-2">
      <div class="panel"><div class="panel-head"><h3>Derniers clips</h3><a href="#/bibliotheque">Bibliothèque</a></div>
        ${clips.length ? `<div class="table-wrap"><table class="t compact"><thead><tr><th>Clip</th><th>Compte</th><th>Durée</th><th>Statut</th><th class="num">Vues</th><th class="num">Likes</th></tr></thead><tbody>
        ${clips.slice(0, 8).map(c => `<tr><td><a class="row-link title-cell" href="#/bibliotheque?clip=${c.id}">${c.thumb_url ? `<img src="${c.thumb_url}" alt="" loading="lazy">` : ""}<span>${esc(c.title)}</span></a></td>
          <td>${c.account_id && accById(c.account_id) ? esc(accById(c.account_id).name) : '<span class="dash">—</span>'}</td><td>${ruler(c)}</td><td>${clipStatus(c)}</td>
          <td class="num">${num(c.stats?.views)}</td><td class="num">${num(c.stats?.likes)}</td></tr>`).join("")}</tbody></table></div>`
        : `<p class="muted">Tes clips apparaîtront ici dès le premier rendu.</p>`}
      </div>
      <div class="panel"><div class="panel-head"><h3>Vues gagnées · 14 jours</h3><a href="#/stats">Détails</a></div>
        ${st.has_data ? `<div class="chart-total">${nf.format(st.daily.reduce((a, d) => a + d.views, 0))}<small>vues</small></div>${barChart(st.daily)}`
          : `<p class="muted" style="margin-bottom:10px">Les vues apparaîtront après la première publication et le premier relevé (toutes les 30 min).</p>`}
        ${st.accounts.length ? `<table class="t" style="margin-top:14px"><tbody>${st.accounts.map(a => `<tr><td>${LOGO[a.platform]} ${esc(a.account)}</td><td class="num">${num(a.views)} vues</td></tr>`).join("")}</tbody></table>` : ""}
      </div>
    </div>`;
  if (s.running.length || pubs.some(p => p.status === "uploading")) poll(() => VIEWS[""](view));
};

/* ================= Créer ================= */
VIEWS.creer = async view => {
  const s = S.state;
  view.innerHTML = `
    <div class="page-head"><div><h1>Créer des clips</h1><p>Dépose une vidéo longue : transcription locale, choix des moments ${s.configured.gemini ? "par Gemini" : "automatique"}, rendu 9:16.</p></div></div>
    <div class="seg src-tabs" role="group" aria-label="Source de la vidéo"><button data-src="file" aria-pressed="true">${ic("upload")}Fichier</button><button data-src="link" aria-pressed="false">${ic("link")}Lien (YouTube, Twitch…)</button></div>
    <label class="drop" id="drop" tabindex="0">${ic("upload")}<strong id="fname">Glisse une vidéo ici ou clique pour choisir</strong><span>MP4, MOV, MKV · la vidéo reste sur ton PC</span>
      <input id="file" type="file" accept="video/*" hidden></label>
    <div class="link-box" id="link-box" hidden>
      <div class="row"><input class="input" id="url" type="url" inputmode="url" placeholder="https://www.youtube.com/watch?v=…" aria-label="Lien de la vidéo" style="flex:1;min-width:220px">
        <button class="btn" id="probe">Vérifier le lien</button></div>
      <div id="probe-out"></div>
      <p class="note">ClipMaker télécharge la vidéo (1080p max) puis la traite comme un fichier. Le titre, la chaîne et la miniature officielle sont repris. Utilise des vidéos dont tu as les droits : les tiennes, celles de tes clients, ou de créateurs qui autorisent le clipping.</p>
    </div>
    <div class="opts">
      <label class="field">Nombre de clips<input class="input" id="n" type="number" value="3" min="1" max="20"></label>
      <label class="field">Durée min (s)<input class="input" id="dmin" type="number" value="20" min="5"></label>
      <label class="field">Durée max (s)<input class="input" id="dmax" type="number" value="60" min="10"></label>
      <label class="field">Cadrage<select class="input" id="mode"><option value="fit">Vidéo + fond flouté</option><option value="crop">Plein écran recadré</option></select></label>
      <label class="field">Langue<select class="input" id="lang"><option value="">Détection auto</option><option value="fr">Français</option><option value="en">Anglais</option><option value="es">Espagnol</option><option value="de">Allemand</option><option value="it">Italien</option></select></label>
      <label class="field">Pour le compte<select class="input" id="account">${accountOptions("", "Plus tard")}</select></label>
    </div>
    <div class="auto-box" id="auto-box">
      <div class="row"><b>${ic("calendar")}Script automatique</b>
        <select class="input" id="auto_day" aria-label="Quand cette vidéo part">
          <option value="tomorrow">Part demain (script de 8 h)</option><option value="today">Part aujourd'hui</option><option value="">Ne part pas toute seule</option></select></div>
      <div class="auto-accs" id="auto-accs"></div>
      <p class="note" id="auto-note">Ses 3 meilleurs clips seront programmés sur 3 créneaux de la journée, sur les comptes cochés. Une vidéo par jour ; la suivante part le lendemain.</p>
    </div>
    <div class="row"><button class="btn primary" id="go" disabled>${ic("film")}Générer les clips</button>
      ${s.configured.gemini ? "" : `<span class="note warn">Sans clé Gemini, les moments et titres sont choisis de façon basique. <a href="#/reglages">Ajouter la clé</a></span>`}</div>
    <h2 class="section-title">Vidéos traitées</h2><div class="panel" id="jobs"><div class="skel" style="height:40px"></div></div>`;
  let file = null, srcMode = "file", probed = null;
  const pick = f => { file = f; $("#fname").textContent = f.name; $("#go").disabled = false; };
  const validUrl = () => /^https?:\/\/\S+\.\S+/.test($("#url").value.trim());
  $$("[data-src]").forEach(b => b.onclick = () => {
    srcMode = b.dataset.src;
    $$("[data-src]").forEach(x => x.setAttribute("aria-pressed", x === b));
    $("#drop").hidden = srcMode !== "file"; $("#link-box").hidden = srcMode !== "link";
    $("#go").disabled = srcMode === "file" ? !file : !validUrl();
    if (srcMode === "link") $("#url").focus();
  });
  $("#url").oninput = () => { probed = null; $("#probe-out").innerHTML = ""; $("#go").disabled = !validUrl(); };
  $("#probe").onclick = async () => {
    if (!validUrl()) return toast("Colle un lien complet (https://…).", true);
    const b = $("#probe"); b.disabled = true; b.innerHTML = `${ic("refresh", "spin")}Vérification…`;
    try {
      probed = await api("/api/imports/probe", {method: "POST", json: {url: $("#url").value.trim()}});
      $("#probe-out").innerHTML = `<div class="probe">${probed.thumbnail ? `<img src="${esc(probed.thumbnail)}" alt="" referrerpolicy="no-referrer">` : ""}
        <div><b>${esc(probed.title || "Sans titre")}</b><span class="muted">${esc(probed.creator || "")}${probed.duration ? " · " + dur(probed.duration) : ""}</span></div></div>`;
    } catch (e) { $("#probe-out").innerHTML = `<p class="note err">${esc(e.message)}</p>`; }
    b.disabled = false; b.textContent = "Vérifier le lien";
  };
  const goLink = async () => {
    const b = $("#go"); b.disabled = true;
    try {
      const body = {url: $("#url").value.trim(), title: probed?.title ? probed.title + ".mp4" : null, account_id: $("#account").value, ...autoOpts()};
      for (const k of ["n", "dmin", "dmax", "mode", "lang"]) body[k] = $("#" + k).value;
      await api("/api/imports", {method: "POST", json: body});
      toast("Import lancé : téléchargement puis création des clips.");
      $("#url").value = ""; $("#probe-out").innerHTML = ""; probed = null;
    } catch (e) { toast(e.message, true); }
    b.disabled = !validUrl(); await loadState(); renderJobs();
  };
  // script automatique : jour de départ + comptes cochés (ton dernier choix par défaut)
  const autoOpts = () => ({auto_day: $("#auto_day").value,
    auto_accounts: $$("#auto-accs input:checked").map(i => i.value).join(",")});
  api("/api/autopost/plans").then(P => {
    const box = $("#auto-accs"); if (!box) return;
    box.innerHTML = autoAccChecks(P.accounts, P.defaults);
    const upd = () => { $("#auto-accs").hidden = !$("#auto_day").value; };
    $("#auto_day").onchange = upd; upd();
  }).catch(() => {});
  const drop = $("#drop");
  $("#file").onchange =e => e.target.files[0] && pick(e.target.files[0]);
  drop.onkeydown = e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); $("#file").click(); } };
  drop.ondragover = e => { e.preventDefault(); drop.classList.add("over"); };
  drop.ondragleave = () => drop.classList.remove("over");
  drop.ondrop = e => { e.preventDefault(); drop.classList.remove("over"); e.dataTransfer.files[0] && pick(e.dataTransfer.files[0]); };
  // envoi par morceaux de 32 Mo (le tunnel gratuit limite chaque requête à 100 Mo) ; reprend si le réseau coupe
  async function sendFile(f, onProgress) {
    const {id} = await api("/api/uploads", {method: "POST"});
    const CH = 32 * 1024 * 1024;
    let off = 0, tries = 0;
    while (off < f.size) {
      try {
        const r = await fetch(`/api/uploads/${id}?offset=${off}`, {method: "PUT", body: f.slice(off, off + CH)});
        if (r.status === 409) { off = parseInt((await r.json()).detail, 10); continue; }  // le serveur dit où il en est
        if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || r.statusText);
        off += Math.min(CH, f.size - off); tries = 0; onProgress(off / f.size);
      } catch (e) {
        if (++tries > 6) throw new Error("Envoi interrompu : " + e.message);
        await new Promise(res => setTimeout(res, 1500 * tries));
      }
    }
    return id;
  }
  $("#go").onclick = async () => {
    if (srcMode === "link") return goLink();
    const b = $("#go"); b.disabled = true;
    const label = p => b.innerHTML = `${ic("refresh", "spin")}Envoi de la vidéo… ${Math.round(p * 100)} %`;
    label(0);
    try {
      const id = await sendFile(file, label);
      const body = {filename: file.name, account_id: $("#account").value, ...autoOpts()};
      for (const k of ["n", "dmin", "dmax", "mode", "lang"]) body[k] = $("#" + k).value;
      await api(`/api/uploads/${id}/finish`, {method: "POST", json: body});
      toast("Vidéo reçue, traitement lancé."); file = null;
      $("#fname").textContent = "Glisse une vidéo ici ou clique pour choisir";
    } catch (e) { toast(e.message, true); }
    b.innerHTML = `${ic("film")}Générer les clips`; b.disabled = !file;
    await loadState(); renderJobs();
  };
  const PAUSE_IC = `<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M8 5v14M16 5v14"/></svg>`;
  const PLAY_IC = `<svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M7 4l13 8-13 8z"/></svg>`;
  async function renderJobs() {
    const src = await api("/api/sources");
    const el = $("#jobs"); if (!el) return;
    el.innerHTML = src.length ? src.map(r => `
      <div class="job"><span><b>${esc(r.name || r.filename)}</b>${r.creator ? ` <span class="muted">· ${esc(r.creator)}</span>` : ""} <span class="muted">· ${new Date(r.created_at * 1000).toLocaleString("fr-FR", {dateStyle: "short", timeStyle: "short"})}
        ${r.duration ? " · " + dur(r.duration) : ""}</span><br>
        <span class="${r.status === "error" ? "note err" : "muted"}" style="font-size:13px">${r.status === "done" ? `${r.clips} clip${r.clips > 1 ? "s prêts" : " prêt"}` : r.status === "error" ? esc(r.error) : ["queued", "running"].includes(r.status) ? "" : esc(r.stage)}</span>
        ${r.warning ? `<br><span class="note warn">${esc(r.warning)}</span>` : ""}</span>
        <span class="row">${r.status === "done" ? `<a class="btn sm" href="#/bibliotheque?source=${r.id}">Voir les clips</a>` : ""}
          ${["queued", "running"].includes(r.status) && !/pause|Suppression/i.test(r.stage || "") ? `<button class="btn sm ghost" data-pause="${r.id}" title="Mettre en pause : tout est gardé, « Reprendre » repart d'ici">${PAUSE_IC}Pause</button>` : ""}
          ${r.status === "paused" ? `<button class="btn sm primary" data-resume="${r.id}">${PLAY_IC}Reprendre</button>` : ""}
          ${r.stage === "Suppression…" ? "" : ["queued", "running"].includes(r.status)
            ? `<button class="btn sm ghost danger" data-del="${r.id}" data-live="1" title="Arrêter le traitement et supprimer cette vidéo">${ic("x")}Annuler</button>`
            : `<button class="btn sm ghost danger" data-del="${r.id}" title="Supprimer la vidéo et ses clips">${ic("trash")}</button>`}</span>
        ${["queued", "running"].includes(r.status) ? progBar(r) : ""}</div>`).join("")
      : `<p class="muted">Aucune vidéo pour l'instant. La première transcription télécharge le modèle (~460 Mo), elle prend plus de temps.</p>`;
    $$("[data-pause]", el).forEach(b => b.onclick = async () => {
      b.disabled = true;
      try { await api(`/api/sources/${b.dataset.pause}/pause`, {method: "POST"}); toast("Mise en pause : s'arrête dans quelques secondes, tout est gardé."); }
      catch (e) { toast(e.message, true); }
      renderJobs();
    });
    $$("[data-resume]", el).forEach(b => b.onclick = async () => {
      b.disabled = true;
      try { await api(`/api/sources/${b.dataset.resume}/resume`, {method: "POST"}); toast("Reprise : le traitement repart là où il s'était arrêté."); }
      catch (e) { toast(e.message, true); }
      renderJobs();
    });
    $$("[data-del]", el).forEach(b => b.onclick = async () => {
      if (!confirm(b.dataset.live ? "Arrêter le traitement et supprimer cette vidéo de ClipMaker ?"
        : "Supprimer cette vidéo, ses clips et leurs publications de ClipMaker ? (rien n'est supprimé sur YouTube/TikTok)")) return;
      try {
        const r = await api("/api/sources/" + b.dataset.del, {method: "DELETE"});
        toast(r.cancelling ? "Traitement arrêté : la vidéo disparaît dans quelques secondes." : "Vidéo supprimée.");
      } catch (e) { toast(e.message, true); }
      renderJobs();
    });
    if (src.some(r => ["queued", "running"].includes(r.status))) { clearTimeout(renderJobs.t); renderJobs.t = setTimeout(renderJobs, 2000); }
    else loadState();
  }
  renderJobs();
};

/* ================= Script automatique (une vidéo par jour, comptes cochés) ================= */
const PF_NAME = {tiktok: "TikTok", youtube: "YouTube", instagram: "Instagram"};
const autoAccChecks = (accs, checked) => accs.map(a => `<label class="acc-check"><input type="checkbox" value="${a.id}" ${checked.includes(a.id) ? "checked" : ""}>
  ${LOGO[a.platform] || ""}<span>${esc(a.name)} <span class="muted">${PF_NAME[a.platform] || a.platform}</span></span></label>`).join("")
  || `<span class="muted">Aucun compte TikTok, YouTube ou Instagram relié.</span>`;
const fmtDay = (d, P) => d === P.today ? "aujourd'hui" : d === P.tomorrow ? "demain" : new Date(d + "T12:00").toLocaleDateString("fr-FR", {weekday: "long", day: "numeric", month: "short"});

function autoRow(s, P) {
  const p = P.plans[s.id];
  const accs = p ? p.accounts : [];
  let status;
  if (p?.planned && !p.note) {
    const hrs = p.items.map(i => new Date(i.ts * 1000).toLocaleTimeString("fr-FR", {hour: "2-digit", minute: "2-digit"})).join(", ");
    status = `<span class="note ok">✓ Parti ${fmtDay(p.planned_day, P)} : ${p.items.length} clip${p.items.length > 1 ? "s" : ""} à ${hrs}</span>`;
  } else if (p?.planned && p.note) status = `<span class="note err">Rien programmé : ${esc(p.note)}</span>`;
  else if (p?.day) {
    const late = p.day <= P.today && P.done_today;
    status = `<span class="muted">${late ? "Part demain à 8 h (la vidéo d'aujourd'hui est déjà partie)" : p.day <= P.today ? "Part dès que possible aujourd'hui" : `Part ${fmtDay(p.day, P)} à 8 h`}${accs.length ? "" : " · coche au moins un compte"}</span>`;
  } else status = `<span class="muted">Ne part pas toute seule</span>`;
  const daySel = p?.planned && !p.note ? `<button class="btn sm ghost danger" data-aoff="${s.id}" title="Retire les clips pas encore partis">Retirer du script</button>`
    : `<select class="input sm" data-aday="${s.id}" aria-label="Jour de départ">
        <option value="">Pas de script</option>
        <option value="${P.today}" ${p?.day === P.today || (p?.day && p.day < P.today) ? "selected" : ""}>Aujourd'hui</option>
        <option value="${P.tomorrow}" ${p?.day === P.tomorrow ? "selected" : ""}>Demain</option>
        ${[2, 3, 4, 5, 6].map(k => { const d = new Date(Date.now() + k * 864e5); const v = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
          return `<option value="${v}" ${p?.day === v ? "selected" : ""}>${d.toLocaleDateString("fr-FR", {weekday: "long", day: "numeric"})}</option>`; }).join("")}
      </select>`;
  return `<div class="vid-auto" data-auto="${s.id}"><span class="vid-auto-t">${ic("calendar")}Script auto</span>${daySel}
    <div class="auto-accs" ${p?.day || p?.planned ? "" : "hidden"}>${autoAccChecks(P.accounts, p ? accs : P.defaults)}</div>${status}</div>`;
}

function bindAutoRows(root, refresh) {
  const save = async (sid, day) => {
    const row = $(`[data-auto="${sid}"]`, root);
    const accounts = $$(".auto-accs input:checked", row).map(i => +i.value);
    try { await api(`/api/autopost/plan/${sid}`, {method: "POST", json: {day, accounts}}); toast(day ? "Script enregistré." : "Vidéo retirée du script."); }
    catch (e) { toast(e.message, true); }
    refresh();
  };
  $$("[data-aday]", root).forEach(sel => sel.onchange = () => save(sel.dataset.aday, sel.value));
  $$("[data-aoff]", root).forEach(b => b.onclick = () => confirm("Retirer cette vidéo du script ? Les clips pas encore partis sont annulés (une vidéo déjà envoyée en programmé sur YouTube y reste).") && save(b.dataset.aoff, ""));
  $$("[data-auto] .auto-accs input", root).forEach(i => i.onchange = () => {
    const row = i.closest("[data-auto]"), sel = $("[data-aday]", row);
    save(row.dataset.auto, sel ? sel.value : "keep");
  });
}

/* ================= Bibliothèque ================= */
const longDur = s => { s = Math.round(s || 0); const h = Math.floor(s / 3600), m = Math.round(s % 3600 / 60); return h ? `${h} h ${String(m).padStart(2, "0")}` : `${m} min`; };

VIEWS.bibliotheque = async view => {
  const P = S.params, src = P.get("source") || "", acc = P.get("account") || "", stat = P.get("status") || "",
    creator = P.get("creator") || "", person = P.get("person") || "";
  const [clips, sources, AP] = await Promise.all([api(`/api/clips?source=${src}&account=${acc || 0}`), api("/api/sources"),
    api("/api/autopost/plans").catch(() => null)]);
  const state = c => {
    const ps = c.publications;
    if (ps.some(p => p.status === "published")) return "published";
    if (ps.some(p => isUpcoming(p))) return "scheduled";
    return "draft";
  };
  const withClips = sources.filter(s => s.clips);
  const byId = Object.fromEntries(sources.map(s => [s.id, s]));
  const creators = [...new Set(withClips.map(s => s.creator).filter(Boolean))].sort((a, b) => a.localeCompare(b, "fr"));
  const people = [...new Set(withClips.flatMap(s => s.people))].sort((a, b) => a.localeCompare(b, "fr"));
  const match = s => (!creator || s.creator === creator) && (!person || s.people.includes(person));
  const list = clips.filter(c => (!stat || state(c) === stat) && byId[c.source_id] && match(byId[c.source_id]));
  const groups = sources.map(s => ({s, items: list.filter(c => c.source_id === s.id)})).filter(g => g.items.length);
  const sel = (id, label, all, val, opts) => `<select class="input" id="${id}" aria-label="${label}"><option value="">${all}</option>${opts}</select>`;

  const card = c => `
    <button class="clip" data-id="${c.id}">
      <div class="frame">${c.thumb_url ? `<img src="${c.thumb_url}" alt="" loading="lazy">` : ""}
        <div class="top">${c.score ? `<span class="pill" title="Potentiel viral estimé par Gemini">Potentiel <span class="score">${c.score}/10</span></span>` : "<span></span>"}<span class="pill">${dur(c.end - c.start)}</span></div>
        <div class="over">${clipStatus(c)}<span>${c.stats ? compact(c.stats.views) + " vues" : ""}</span></div>
        ${c.rendering ? `<div class="rendering">${ic("refresh", "spin")} Nouveau rendu…</div>` : ""}</div>
      <h4>${esc(c.title)}</h4>
      <div class="meta"><span>${c.account_id && accById(c.account_id) ? esc(accById(c.account_id).name) : "Sans compte"}</span><span>${dur(c.start)} → ${dur(c.end)}</span></div>
    </button>`;

  const group = ({s, items}) => `
    <section class="vid" aria-label="${esc(s.name)}">
      <header class="vid-head">
        <div class="vid-thumb">${s.thumb_url ? `<img src="${s.thumb_url}" alt="Miniature de la vidéo" loading="lazy">` : ""}</div>
        <div class="vid-info">
          <h2>${esc(s.name)}</h2>
          <div class="vid-meta">
            ${s.creator ? `<button class="chip creator ${s.creator === creator ? "on" : ""}" data-creator="${esc(s.creator)}" title="Filtrer par créateur">${ic("film")}${esc(s.creator)}</button>`
              : `<button class="chip ghost" data-edit="${s.id}">+ Créateur</button>`}
            <span>${s.clips} clip${s.clips > 1 ? "s" : ""}</span>${s.duration ? `<span>${longDur(s.duration)}</span>` : ""}
            <span>${new Date(s.created_at * 1000).toLocaleDateString("fr-FR", {day: "numeric", month: "short", year: "numeric"})}</span>
          </div>
          ${s.people.length ? `<div class="chips" aria-label="Personnes dans la vidéo">${s.people.map(p =>
            `<button class="chip ${p === person ? "on" : ""}" data-person="${esc(p)}" title="Filtrer sur ${esc(p)}">${esc(p)}</button>`).join("")}</div>`
            : `<div class="chips"><button class="chip ghost" data-edit="${s.id}">+ Personnes présentes</button></div>`}
        </div>
        <div class="vid-actions">
          <button class="btn sm" data-addclip="${s.id}" ${s.source_deleted ? 'disabled title="Vidéo d\'origine supprimée"' : ""}>${ic("plus")}Ajouter un clip</button>
          <button class="btn sm" data-plan="${s.id}">${ic("send")}Programmer</button>
          <a class="btn sm ghost" href="/api/export/source/${s.id}" download title="Clips + légendes en ZIP">${ic("download")}ZIP</a>
          <button class="btn sm ghost" data-edit="${s.id}">${ic("gear")}Infos</button>
          <button class="btn sm ghost danger" data-delsrc="${s.id}" title="Supprimer cette vidéo et tous ses clips de ClipMaker">${ic("trash")}</button>
        </div>
      </header>
      ${AP ? autoRow(s, AP) : ""}
      <div class="clips">${items.map(card).join("")}</div>
    </section>`;

  view.innerHTML = `
    <div class="page-head"><div><h1>Bibliothèque</h1><p>${list.length} clip${list.length > 1 ? "s" : ""} · ${groups.length} vidéo${groups.length > 1 ? "s" : ""}</p></div>
      <div class="head-actions"><a class="btn primary" href="#/creer">${ic("plus")}Nouvelle vidéo</a></div></div>
    <div class="filters">
      ${sel("f-source", "Vidéo", "Toutes les vidéos", src, withClips.map(s => `<option value="${s.id}" ${s.id === src ? "selected" : ""}>${esc(s.name)}</option>`).join(""))}
      ${creators.length ? sel("f-creator", "Créateur", "Tous les créateurs", creator, creators.map(c => `<option ${c === creator ? "selected" : ""}>${esc(c)}</option>`).join("")) : ""}
      ${people.length ? sel("f-person", "Personne", "Toutes les personnes", person, people.map(p => `<option ${p === person ? "selected" : ""}>${esc(p)}</option>`).join("")) : ""}
      <select class="input" id="f-account" aria-label="Compte">${accountOptions(acc, "Tous les comptes")}</select>
      <div class="seg" role="group" aria-label="Statut">${[["", "Tous"], ["draft", "Brouillons"], ["scheduled", "Programmés"], ["published", "En ligne"]].map(([v, l]) =>
        `<button data-st="${v}" aria-pressed="${v === stat}">${l}</button>`).join("")}</div>
      ${creator || person || src || acc || stat ? `<button class="btn sm ghost" id="f-clear">${ic("x")}Effacer les filtres</button>` : ""}
    </div>
    ${groups.length ? groups.map(group).join("")
    : `<div class="empty"><h3>${clips.length ? "Aucun clip pour ce filtre" : "Pas encore de clips"}</h3>
        <p>${clips.length ? "Change de filtre pour retrouver tes clips." : "Dépose une vidéo dans Créer : les clips rendus arrivent ici, classés par vidéo, prêts à être retouchés et programmés."}</p>
        ${clips.length ? "" : `<a class="btn primary" href="#/creer">${ic("upload")}Déposer une vidéo</a>`}</div>`}`;

  const go = (k, v) => { const p = new URLSearchParams(S.params); v ? p.set(k, v) : p.delete(k); p.delete("clip"); location.hash = "#/bibliotheque?" + p; };
  const on = (id, k) => { const el = $(id); if (el) el.onchange = e => go(k, e.target.value); };
  on("#f-source", "source"); on("#f-creator", "creator"); on("#f-person", "person"); on("#f-account", "account");
  $$("[data-st]").forEach(b => b.onclick = () => go("status", b.dataset.st));
  const clr = $("#f-clear"); if (clr) clr.onclick = () => location.hash = "#/bibliotheque";
  $$("[data-person]").forEach(b => b.onclick = () => go("person", b.dataset.person === person ? "" : b.dataset.person));
  $$("[data-creator]").forEach(b => b.onclick = () => go("creator", b.dataset.creator === creator ? "" : b.dataset.creator));
  $$("[data-edit]").forEach(b => b.onclick = () => editSource(byId[b.dataset.edit]));
  bindAutoRows(view, () => VIEWS.bibliotheque(view));
  $$("[data-delsrc]").forEach(b => b.onclick = async () => {
    const s = byId[b.dataset.delsrc];
    if (!confirm(`Supprimer « ${s.name} » et ses ${s.clips} clip${s.clips > 1 ? "s" : ""} de ClipMaker ?\nLes vidéos déjà en ligne restent sur YouTube / TikTok.`)) return;
    try { await api("/api/sources/" + s.id, {method: "DELETE"}); toast("Vidéo supprimée."); route(); }
    catch (e) { toast(e.message, true); }
  });
  $$("[data-addclip]").forEach(b => b.onclick = () => FX.addClip(byId[b.dataset.addclip]));
  $$("[data-plan]").forEach(b => b.onclick = () => FX.scheduleSource(byId[b.dataset.plan], clips.filter(c => c.source_id === b.dataset.plan)));
  $$(".clip").forEach(b => b.onclick = () => openClip(clips.find(c => c.id == b.dataset.id)));
  const pre = P.get("clip");
  if (pre) { const c = clips.find(c => c.id == pre); if (c) openClip(c); }
  const check = async () => {
    const fresh = await api(`/api/clips?source=${src}&account=${acc || 0}`);
    if (fresh.some(c => c.rendering)) poll(check, 2500); else await VIEWS.bibliotheque(view);
  };
  if (clips.some(c => c.rendering)) poll(check, 2500);
};

/* ---------- infos d'une vidéo importée (titre, créateur, personnes, miniature) ---------- */
function editSource(s) {
  let dlg = $("#src-dialog");
  if (dlg) dlg.remove();
  document.body.insertAdjacentHTML("beforeend", `
    <dialog id="src-dialog" aria-labelledby="sd-title">
      <form method="dialog" class="sd">
        <h2 id="sd-title">Infos de la vidéo</h2>
        <div class="sd-thumb">${s.thumb_url ? `<img id="sd-img" src="${s.thumb_url}" alt="">` : `<img id="sd-img" alt="" hidden>`}
          <div class="sd-thumb-actions"><label class="btn sm">${ic("upload")}Changer la miniature<input type="file" id="sd-file" accept="image/*" hidden></label>
            <span class="note">Image de la vidéo choisie automatiquement.</span></div></div>
        <label class="field">Titre de la vidéo<input class="input" id="sd-t" value="${esc(s.title || s.name)}" maxlength="200"></label>
        <label class="field">Créateur / chaîne<input class="input" id="sd-c" value="${esc(s.creator || "")}" maxlength="80" placeholder="Ex. nom de la chaîne"></label>
        <label class="field">Personnes présentes<textarea class="input" id="sd-p" rows="3" placeholder="Séparées par des virgules">${esc(s.people.join(", "))}</textarea>
          <small>Elles servent de filtres dans la bibliothèque.</small></label>
        <p class="note" id="sd-msg"></p>
        <div class="row">
          <button class="btn primary" value="save" id="sd-save">Enregistrer</button>
          <button class="btn" type="button" id="sd-ai" title="Relit le nom du fichier et la transcription">${ic("refresh")}Redétecter automatiquement</button>
          <button class="btn ghost" value="cancel" style="margin-left:auto">Fermer</button></div>
      </form>
    </dialog>`);
  dlg = $("#src-dialog");
  dlg.showModal();
  dlg.addEventListener("close", () => dlg.remove());
  $("#sd-file").onchange = async e => {
    const f = e.target.files[0]; if (!f) return;
    try {
      await fetch(`/api/sources/${s.id}/thumb`, {method: "PUT", body: f});
      const img = $("#sd-img"); img.src = URL.createObjectURL(f); img.hidden = false; $("#sd-msg").textContent = "Miniature mise à jour.";
    } catch { $("#sd-msg").textContent = "Impossible de changer la miniature."; }
  };
  $("#sd-save").onclick = async e => {
    e.preventDefault();
    await api("/api/sources/" + s.id, {method: "PATCH", json: {title: $("#sd-t").value, creator: $("#sd-c").value, people: $("#sd-p").value}});
    dlg.close(); toast("Infos enregistrées."); route();
  };
  $("#sd-ai").onclick = async e => {
    const b = e.currentTarget; b.disabled = true; $("#sd-msg").textContent = "Analyse en cours…";
    try {
      const r = await api(`/api/sources/${s.id}/analyze`, {method: "POST"});
      $("#sd-t").value = r.title || r.name; $("#sd-c").value = r.creator || ""; $("#sd-p").value = r.people.join(", ");
      $("#sd-msg").textContent = r.creator ? "Détecté. Vérifie puis enregistre." : "Titre et personnes détectés. Le créateur n'est pas mentionné dans la vidéo : renseigne-le à la main.";
    } catch (err) { $("#sd-msg").textContent = err.message; }
    b.disabled = false;
  };
}

/* ---------- fiche clip (panneau latéral) ---------- */
function closeSheet() {
  const sh = $("#sheet");
  if (!sh.classList.contains("open")) return;
  sh.classList.remove("open"); sh.setAttribute("aria-hidden", "true"); $("#scrim").classList.remove("on");
  $("video", sh)?.pause();
}
$("#scrim").onclick = closeSheet;
document.addEventListener("keydown", e => { if (e.key === "Escape") closeSheet(); });

function openClip(c) {
  const sh = $("#sheet");
  clog("fiche clip", c.id);
  const ytAcc = S.accounts.filter(a => a.platform === "youtube"), ttAcc = S.accounts.filter(a => a.platform === "tiktok");
  const defAcc = c.account_id || S.accounts[0]?.id || "";
  const pubs = c.publications;
  sh.innerHTML = `
    <div class="sheet-head"><h2 id="sheet-title">Clip ${dur(c.start)} → ${dur(c.end)}</h2>
      <div class="row">${ttAcc.length ? `<button class="btn sm primary" id="h-studio" title="Ouvre TikTok Studio avec ce clip et sa légende : tu choisis l'heure et tu valides">${ic("calendar")}Programmer sur TikTok</button>` : ""}
      <a class="btn sm" href="${c.url}" download="${esc(c.title.slice(0, 50))}.mp4">${ic("download")}Télécharger</a>
      <button class="btn icon ghost" id="close" aria-label="Fermer">${ic("x")}</button></div></div>
    <div class="sheet-body">
      <div class="media-col"><div class="seg media-toggle" role="group" aria-label="Affichage">
          <button data-media="video" aria-pressed="true">Vidéo</button><button data-media="preview" aria-pressed="false">Aperçu du style</button></div>
        <video src="${c.url}" controls playsinline preload="metadata" ${c.thumb_url ? `poster="${c.thumb_url}"` : ""}></video>
        <div class="preview" id="preview" hidden><img id="preview-img" alt="Aperçu du style sur une image du clip"><span class="preview-busy" id="preview-busy" hidden>${ic("refresh", "spin")}</span></div>
        ${c.score ? `<p class="note" style="margin-top:10px">Potentiel viral estimé par Gemini : <b>${c.score}/10</b></p>` : ""}
        ${c.stats ? `<p class="note">${nf.format(c.stats.views)} vues · ${nf.format(c.stats.likes)} likes · ${nf.format(c.stats.comments)} commentaires</p>` : ""}</div>
      <div class="col">
        <div class="box"><h3>Texte</h3>
          <label class="field">Titre affiché en haut de la vidéo<input class="input" id="c-title" maxlength="90" value="${esc(c.title)}"><small>Modifier le titre relance le rendu du clip (quelques secondes).</small></label>
          <div id="title-opts"></div>
          <label class="field">Légende de publication<textarea class="input" id="c-desc" rows="3">${esc(c.description || "")}</textarea></label>
          <label class="field">Hashtags<input class="input" id="c-tags" value="${esc(c.hashtags || "")}" placeholder="#podcast #humour"></label>
          <div class="row"><label class="field">Compte<select class="input" id="c-acc">${accountOptions(c.account_id, "Aucun")}</select></label></div>
          <div class="row"><button class="btn" id="c-save">Enregistrer</button><button class="btn ghost" id="c-copy">${ic("copy")}Copier légende + hashtags</button>
            <button class="btn ghost danger" id="c-del" style="margin-left:auto">${ic("trash")}Supprimer</button></div>
        </div>
        <div class="box" id="trim-box"></div>
        <div class="box" id="style-box"><div class="skel" style="height:120px"></div></div>
        <div class="box"><h3>Publier</h3>
          ${S.accounts.length || S.studio?.length ? `
          <div class="row"><label class="field">Sur le compte<select class="input" id="p-acc">
              ${S.studio?.length ? `<optgroup label="TikTok Studio">${S.studio.map((t, i) =>
                `<option value="studio:${t.id}" ${i === 0 ? "selected" : ""}>${esc(t.name)} · ${esc(t.browser)}${t.installed ? "" : " (non installé)"}</option>`).join("")}</optgroup>` : ""}
              ${S.accounts.some(a => a.platform !== "tiktok") ? `<optgroup label="Envoi par ClipMaker">${S.accounts.filter(a => a.platform !== "tiktok").map(a =>
                `<option value="${a.id}" ${!S.studio?.length && String(defAcc) === String(a.id) ? "selected" : ""}>${esc(a.name)} · ${PLAT[a.platform]}</option>`).join("")}</optgroup>` : ""}
            </select></label>
            <label class="field">Quand<input class="input" id="p-when" type="datetime-local"><small id="p-when-hint">Vide = maintenant</small></label></div>
          <div id="p-opts"></div>
          <div class="row"><button class="btn primary" id="p-go">${ic("send")}<span id="p-label">Publier maintenant</span></button>
            <button class="btn primary" id="p-studio" hidden title="Ouvre TikTok Studio dans le navigateur de ce compte, avec le clip, la légende, la date et la visibilité">${ic("calendar")}<span id="p-studio-label">Envoyer dans TikTok Studio</span></button>
            <button class="btn" id="p-studio-auto" hidden title="Même chose, puis l'extension clique elle-même sur Publier / Programmer si tout est bien réglé">${ic("send")}<span id="p-studio-auto-label">Publier tout seul</span></button></div>
          <p class="note" id="p-studio-note" hidden>TikTok Studio s'ouvre dans le navigateur de ce compte : l'extension dépose le clip, colle la légende, règle « Quand publier » et « Qui peut voir ». Tu vérifies, puis tu cliques toi-même sur Programmer (ou Publier). Programmation possible de 15 minutes à 10 jours à l'avance.
            ${document.documentElement.dataset.cmExt === "1" ? "" : "<br>Installe l'extension dans Chrome et dans Opera : dossier <code>clipmaker\\extension</code> (voir Réglages)."}</p>`
          : `<p class="note">Connecte d'abord une chaîne YouTube ou un compte TikTok.</p><a class="btn" href="#/comptes">${ic("users")}Connecter un compte</a>`}
        </div>
        ${pubs.length ? `<div class="box"><h3>Historique</h3><div class="pub-list">${pubs.map(p => {
          const a = accById(p.account_id);
          return `<div class="pub-item"><span>${a ? LOGO[a.platform] + " " + esc(a.name) : "Compte supprimé"} · ${p.status === "scheduled" ? fmtWhen(p.scheduled_at) : fmtWhen(p.published_at || p.created_at)}</span>
            <span class="row">${pubStatus(p)}${p.url ? `<a class="btn sm ghost" href="${esc(p.url)}" target="_blank" rel="noopener">${ic("ext")}</a>` : ""}</span></div>
            ${p.error ? `<p class="note err">${esc(p.error)}</p>` : ""}`;
        }).join("")}</div></div>` : ""}
      </div>
    </div>`;
  sh.classList.add("open"); sh.setAttribute("aria-hidden", "false"); $("#scrim").classList.add("on");
  $("#close").onclick = closeSheet; $("#close").focus();
  styleEditor(c);
  FX.clipExtras(c);

  $("#c-save").onclick = async () => {
    try {
      const r = await api("/api/clips/" + c.id, {method: "PATCH", json: {title: $("#c-title").value.trim(), description: $("#c-desc").value,
        hashtags: $("#c-tags").value, account_id: $("#c-acc").value ? +$("#c-acc").value : null}});
      toast(r.rendering ? "Enregistré. Nouveau rendu en cours…" : "Enregistré.");
      closeSheet(); route();
    } catch (e) { toast(e.message, true); }
  };
  $("#c-copy").onclick = async () => {
    await navigator.clipboard.writeText([$("#c-desc").value, $("#c-tags").value].filter(Boolean).join("\n\n"));
    toast("Légende copiée.");
  };
  $("#c-del").onclick = async () => {
    if (!confirm("Supprimer ce clip de ClipMaker ? Le fichier vidéo est effacé. Les vidéos déjà en ligne restent sur YouTube/TikTok.")) return;
    await api("/api/clips/" + c.id, {method: "DELETE"}); toast("Clip supprimé."); closeSheet(); route();
  };
  if (!$("#p-acc")) return;
  const studioTarget = () => $("#p-acc").value.startsWith("studio:") ? $("#p-acc").value.slice(7) : null;
  const opts = () => {
    const a = accById(+$("#p-acc").value), st = studioTarget();
    $("#p-go").hidden = !!st;
    $("#p-studio").hidden = $("#p-studio-auto").hidden = $("#p-studio-note").hidden = !st;
    $("#p-when-hint").textContent = st ? "Vide = Maintenant (tu cliques Publier)" : "Vide = maintenant";
    if (st) {
      $("#p-opts").innerHTML = `<div class="row"><label class="field">Qui peut voir<select class="input" id="p-priv">
        <option value="public">Tout le monde</option><option value="friends">Amis</option><option value="self">Moi uniquement</option></select></label></div>`;
      return;
    }
    $("#p-opts").innerHTML = ["instagram", "facebook"].includes(a?.platform) ? `
      <p class="note">Publié en <b>Reel</b>, visible par tout le monde, avec le titre, la légende et les hashtags du clip. ${a.platform === "instagram" ? "Instagram traite la vidéo 1 à 3 min avant de la mettre en ligne." : "Il apparaît sur ta Page Facebook dans les Reels."} Programmé : ClipMaker publie à l'heure choisie (le PC doit être allumé).</p>`
    : a?.platform === "youtube" ? `
      <div class="row"><label class="field">Visibilité<select class="input" id="p-priv"><option value="public">Publique</option><option value="unlisted">Non répertoriée</option><option value="private">Privée</option></select></label></div>
      <p class="note">Publiée en Short (format 9:16 jusqu'à 3 min, #Shorts ajouté). Un envoi consomme ~1 600 unités de quota Google sur 10 000 par jour. Programmée en Publique : la vidéo part tout de suite en privé et YouTube la publie lui-même à l'heure choisie, même PC éteint (au moins 15 min à l'avance).</p>` : `
      <div class="row"><label class="field">Mode<select class="input" id="p-mode"><option value="inbox">Brouillon dans l'app TikTok (recommandé)</option><option value="direct">Publication directe</option></select></label>
        <label class="field" id="p-priv-f" hidden>Visibilité<select class="input" id="p-priv"><option value="SELF_ONLY">Moi uniquement</option><option value="PUBLIC_TO_EVERYONE">Tout le monde</option><option value="MUTUAL_FOLLOW_FRIENDS">Amis</option></select></label></div>
      <p class="note">Brouillon : la vidéo arrive dans les notifications TikTok, tu ajoutes un son tendance et tu publies. Directe « Tout le monde » : possible seulement après l'audit de ton app TikTok, sinon privée.</p>`;
    const m = $("#p-mode"); if (m) m.onchange = () => $("#p-priv-f").hidden = m.value !== "direct";
  };
  let studioBusy = false;
  const studioGo = async (btn, auto = false) => {
    if (studioBusy) return; studioBusy = true;
    // compte TikTok Studio choisi dans « Sur le compte » (sinon le premier de la liste, pour le bouton du haut)
    const target = studioTarget() || S.studio?.[0]?.id || null;
    const sel = accById(+$("#p-acc").value);
    const acc = sel?.platform === "tiktok" ? sel : S.accounts.find(a => a.platform === "tiktok");
    if (!target && !acc) { studioBusy = false; toast("Connecte d'abord un compte TikTok.", true); return; }
    const pre = FX.preflight ? await FX.preflight(c, target ? "studio:" + target : "acc:" + acc.id, $("#p-when").value, $("#p-priv")?.value) : {force: false};
    if (!pre) { studioBusy = false; return; }
    const keep = btn.innerHTML;
    clog("studio: clic", {clip: c.id, target, acc: acc?.id, ext: document.documentElement.dataset.cmExt});
    btn.disabled = true; btn.textContent = "Envoi…";
    const caption = [c.title, $("#c-desc")?.value || c.description, $("#c-tags")?.value || c.hashtags].filter(Boolean).join("\n\n");
    const ext = document.documentElement.dataset.cmExt === "1";  // extension « ClipMaker vers TikTok Studio »
    // presse-papiers sans attendre : dans certains navigateurs la promesse ne se termine jamais
    try { navigator.clipboard?.writeText(caption).catch(() => {}); } catch {}
    let r;
    try {
      r = await api(`/api/clips/${c.id}/studio`, {method: "POST", json: {target, account_id: target ? null : acc.id,
        when: $("#p-when").value || null, privacy: $("#p-priv")?.value || "public", caption, force: pre.force, auto}});
      clog("studio: réponse", r);
    } catch (e) { clog("studio: erreur", e.message); toast(e.message, true); return; }
    finally { btn.disabled = false; btn.innerHTML = keep; studioBusy = false; }
    if (r.launched) {  // ouvert par ClipMaker sur le PC principal, dans le navigateur de ce compte : l'extension s'en charge
      toast(auto
        ? `TikTok Studio s'ouvre dans ${r.launched}${S.state?.remote ? " sur ton PC principal" : ""} : tout se règle et l'extension valide elle-même. Tu reçois une notification quand c'est fait.`
        : S.state?.remote
        ? `TikTok Studio s'est ouvert dans ${r.launched} sur ton PC principal : clip, légende, date et visibilité s'y règlent. La validation finale se fait sur ce PC.`
        : `TikTok Studio s'ouvre dans ${r.launched} : clip, légende, date et visibilité s'y règlent. Vérifie puis valide.`);
      return;
    }
    if (S.state?.remote) { toast("Ce compte n'a pas de navigateur réglé (Comptes → « TikTok Studio dans ») : rien n'a été ouvert sur ton PC.", true); return; }
    if (!ext) {
      const dl = document.createElement("a");
      dl.href = c.url; dl.download = `${c.title.replace(/[\\/:*?"<>|]/g, "").slice(0, 60) || "clip"}.mp4`;
      document.body.appendChild(dl); dl.click(); dl.remove();
    }
    window.open("https://www.tiktok.com/tiktokstudio/upload", "_blank", "noopener");
    toast(ext ? "TikTok Studio s'ouvre : l'extension dépose le clip et colle la légende. Il reste à choisir l'heure et valider."
      : "Clip téléchargé et légende copiée. Dans TikTok Studio : glisse le fichier, Ctrl+V dans la légende, puis Programmer.");
  };
  // Déclenché dès l'appui (pas au relâchement) : si la fiche bouge sous la souris, le clic n'était jamais validé.
  for (const id of ["#p-studio", "#h-studio", "#p-studio-auto"]) {
    const b = $(id); if (!b) continue;
    const auto = id === "#p-studio-auto";  // l'extension clique elle-même sur Publier / Programmer
    b.onpointerdown = e => { if (e.button !== 0) return; e.preventDefault(); studioGo(b, auto); };
    b.onclick = e => { if (e.detail === 0) studioGo(b, auto); };  // clavier (Entrée / Espace)
  }
  $("#p-acc").onchange = opts; opts();
  $("#p-when").oninput = () => {
    $("#p-label").textContent = $("#p-when").value ? "Programmer" : "Publier maintenant";
    $("#p-studio-label").textContent = $("#p-when").value ? "Programmer dans TikTok Studio" : "Envoyer dans TikTok Studio";
    $("#p-studio-auto-label").textContent = $("#p-when").value ? "Programmer tout seul" : "Publier tout seul";
  };
  $("#p-go").onclick = async () => {
    const b = $("#p-go"); b.disabled = true;
    const pre = FX.preflight ? await FX.preflight(c, "acc:" + $("#p-acc").value, $("#p-when").value, $("#p-priv")?.value) : {force: false};
    if (!pre) { b.disabled = false; return; }
    try {
      await api(`/api/clips/${c.id}/publish`, {method: "POST", json: {account_id: +$("#p-acc").value, when: $("#p-when").value || null,
        privacy: $("#p-priv")?.value || null, mode: $("#p-mode")?.value || null, force: pre.force}});
      toast($("#p-when").value ? "Publication programmée." : "Envoi en cours…");
      closeSheet(); route();
    } catch (e) { toast(e.message, true); b.disabled = false; }
  };
}

/* ---------- éditeur de style (titre + sous-titres) ---------- */
let STYLES = null;
async function loadStyles() {
  if (STYLES) return STYLES;
  STYLES = await api("/api/styles");
  // chaque police s'affiche dans sa propre forme dans le menu
  const css = STYLES.fonts.map(f => `@font-face{font-family:"cm-${f.name}";src:url("${f.url}")}`).join("");
  document.head.insertAdjacentHTML("beforeend", `<style>${css}</style>`);
  return STYLES;
}
const clone = o => JSON.parse(JSON.stringify(o));

const STYLE_FIELDS = {
  title: [
    ["font", "Police", "font"], ["size", "Taille", "range", 30, 130], ["color", "Couleur du texte", "color"],
    ["style", "Forme", "select", [["card", "Carte arrondie (standard)"], ["box", "Cadre par ligne"], ["outline", "Contour"], ["none", "Aucun (ombre)"]]],
    ["box_color", "Couleur du cadre", "color", null, null, s => ["card", "box"].includes(s.style)],
    ["outline_color", "Couleur du contour", "color", null, null, s => s.style === "outline"],
    ["radius", "Arrondi des coins", "range", 0, 60, s => s.style === "card"],
    ["max_width", "Largeur maximale", "range", 500, 1000, s => s.style === "card"],
    ["shadow", "Ombre portée", "check", null, null, s => s.style === "card"],
    ["margin", "Distance du haut", "range", 40, 900], ["wrap", "Caractères par ligne", "range", 10, 36, s => s.style !== "card"],
    ["uppercase", "Majuscules", "check"],
  ],
  subs: [
    ["font", "Police", "font"], ["size", "Taille", "range", 40, 170], ["color", "Couleur du texte", "color"],
    ["words", "Mots affichés à la fois", "range", 1, 6],
    ["highlight_on", "Colorer le mot prononcé", "check"], ["highlight", "Couleur du mot prononcé", "color", null, null, s => s.highlight_on],
    ["pop", "Zoom sur le mot prononcé", "check"],
    ["keywords_on", "Colorer les mots importants et les chiffres", "check"], ["keyword_color", "Couleur des mots importants", "color", null, null, s => s.keywords_on],
    ["outline", "Épaisseur du contour", "range", 0, 16], ["outline_color", "Couleur du contour", "color"],
    ["shadow", "Ombre", "range", 0, 10], ["margin", "Distance du bas", "range", 150, 1200],
    ["uppercase", "Majuscules", "check"],
  ],
};

async function styleEditor(c) {
  const box = $("#style-box");
  let S2;
  try { S2 = await loadStyles(); } catch (e) { box.innerHTML = `<p class="note err">${esc(e.message)}</p>`; return; }
  let st = clone(c.style_effective), part = ["title", "subs", "montage"].includes(S.params.get("part")) ? S.params.get("part") : "title";
  const saved = JSON.stringify(st);
  const fontOpts = v => S2.fonts.map(f => `<option value="${esc(f.name)}" style="font-family:'cm-${esc(f.name)}'" ${f.name === v ? "selected" : ""}>${esc(f.name)}</option>`).join("");
  const field = ([k, label, type, a, b, show]) => {
    const v = st[part][k];
    if (show && !show(st[part])) return "";
    if (type === "check") return `<label class="check"><input type="checkbox" data-f="${k}" ${v ? "checked" : ""}>${label}</label>`;
    if (type === "color") return `<label class="field color-f">${label}<span class="color-in"><input type="color" data-f="${k}" value="${esc(v || "#ffffff")}"><code>${esc((v || "").toUpperCase())}</code></span></label>`;
    if (type === "range") return `<label class="field">${label} <output>${v}</output><input type="range" data-f="${k}" min="${a}" max="${b}" step="1" value="${v}"></label>`;
    if (type === "select") return `<label class="field">${label}<select class="input" data-f="${k}">${a.map(([o, l]) => `<option value="${o}" ${o === v ? "selected" : ""}>${l}</option>`).join("")}</select></label>`;
    if (type === "font") return `<label class="field">${label}<select class="input font-select" data-f="${k}" style="font-family:'cm-${esc(v)}'">${fontOpts(v)}</select></label>`;
  };
  const LEVELS = [["off", "Aucun", "Image fixe, comme la vidéo d'origine."], ["light", "Léger", "Quelques zooms discrets (+5 %) sur les moments forts."],
    ["normal", "Normal", "Zooms plus marqués (+9 %) et légère poussée lente."], ["dynamic", "Dynamique", "Zooms fréquents (+13 %), pour les contenus très rythmés."]];
  const montagePanel = () => {
    const m = st.montage || (st.montage = {level: "off", faces: true});
    return `<div class="montage">
      <div class="seg lvl" role="group" aria-label="Intensité du montage">${LEVELS.map(([v, l]) => `<button data-lvl="${v}" aria-pressed="${m.level === v}">${l}</button>`).join("")}</div>
      <p class="note">${LEVELS.find(l => l[0] === m.level)[2]}</p>
      ${m.level !== "off" ? `
        <div class="mt-line" id="mt-line" aria-label="Moments de zoom"><span class="muted" style="font-size:12px">Analyse de la voix…</span></div>
        <label class="check"><input type="checkbox" data-f="faces" ${m.faces ? "checked" : ""}>Zoomer vers les visages</label>` : ""}
      <p class="note">Les zooms sont calés sur la voix (début de phrase, mot martelé, question). Le découpage, la durée, le titre et les sous-titres ne changent pas : seule l'image de la vidéo s'agrandit.</p>
      <h4 style="margin:18px 0 8px">Intro du clip</h4>
      <label class="check"><input type="checkbox" data-f="intro_flash" ${m.intro_flash ? "checked" : ""}>Flash blanc au début</label>
      <div class="row" style="gap:10px;align-items:flex-end;margin-top:8px">
        <label class="field" style="flex:0 1 200px">Son d'intro<select class="input" data-f="intro_sound">${[["none", "Aucun"], ["whoosh", "Whoosh"], ["impact", "Impact"], ["clic", "Déclic photo"]]
          .map(([v, l]) => `<option value="${v}" ${(m.intro_sound || "none") === v ? "selected" : ""}>${l}</option>`).join("")}</select></label>
        ${m.intro_sound && m.intro_sound !== "none" ? `<label class="field" style="flex:1 1 160px">Volume <b>${m.intro_volume ?? 70}</b><input type="range" min="10" max="150" step="5" data-f="intro_volume" value="${m.intro_volume ?? 70}"></label>
        <button class="btn sm ghost" id="sfx-play" type="button">Écouter</button>` : ""}</div>
      <p class="note">Le flash dure 0,2 s et le son se mélange par-dessus la voix d'origine, sans la couper. Visible dans le clip rendu, pas sur l'aperçu image.</p>
      <h4 style="margin:18px 0 8px">Édits automatiques</h4>
      <label class="check"><input type="checkbox" data-f="hook" ${m.hook !== false ? "checked" : ""}>Ouverture choc : la phrase la plus forte passe d'abord, puis le clip reprend du début</label>
      ${c.extras?.hook ? `<p class="note">Phrase choisie pour ce clip : ${dur(c.extras.hook.s - c.start)} → ${dur(c.extras.hook.e - c.start)} (${(c.extras.hook.e - c.extras.hook.s).toFixed(1).replace(".", ",")} s).</p>`
        : `<p class="note">${c.extras && "hook" in c.extras ? "Aucune phrase assez forte trouvée dans ce clip." : "La phrase sera choisie par Gemini au prochain rendu."}</p>`}
      <label class="check"><input type="checkbox" data-f="audio_norm" ${m.audio_norm !== false ? "checked" : ""}>Son au même volume sur tous les clips (-14 LUFS, souffle réduit)</label>
      <label class="check"><input type="checkbox" data-f="split" ${m.split ? "checked" : ""}>Écran partagé : la vidéo en haut, une vidéo satisfaisante en bas</label>
      ${m.split ? `<div id="sat-box" class="sat-box"><span class="muted" style="font-size:12px">Chargement…</span></div>` : ""}
    </div>`;
  };
  const drawLine = async () => {
    const el = $("#mt-line"); if (!el) return;
    const lvl = st.montage.level;
    try {
      const p = await api(`/api/clips/${c.id}/montage?level=${lvl}`);
      if (!$("#mt-line") || st.montage.level !== lvl) return;
      el.innerHTML = `<div class="mt-track">${p.events.map(e => `<i style="left:${e.t / p.dur * 100}%;width:${(e.hold + 0.65) / p.dur * 100}%;height:${40 + e.amp * 300}%" title="${dur(e.t)} · +${Math.round(e.amp * 100)} %"></i>`).join("")}</div>
        <div class="mt-meta"><span>${p.events.length} zoom${p.events.length > 1 ? "s" : ""}</span>${p.drift ? `<span>poussée lente +${(p.drift * 100).toFixed(1).replace(".", ",")} %</span>` : ""}<span>${dur(p.dur)}</span></div>`;
    } catch { el.textContent = ""; }
  };
  const draw = () => {
    // la fiche ne doit pas bouger quand ce bloc est redessiné (sinon elle remontait à chaque clic)
    const sc = box.closest(".sheet-body"), y = sc?.scrollTop;
    queueMicrotask(() => { if (sc) sc.scrollTop = y; });
    box.innerHTML = `
      <div class="style-head"><h3>Style du texte</h3>${c.style ? '<span class="pill-quiet">Style perso</span>' : '<span class="pill-quiet">Style par défaut</span>'}</div>
      <div class="presets" role="group" aria-label="Styles prêts à l'emploi">${S2.presets.map(p =>
        `<button class="preset" data-preset="${p.id}" style="font-family:'cm-${esc(p.style.subs.font)}'">${esc(p.label)}</button>`).join("")}</div>
      <div class="seg" role="tablist"><button data-part="title" aria-pressed="${part === "title"}">Texte du haut</button><button data-part="subs" aria-pressed="${part === "subs"}">Sous-titres</button><button data-part="montage" aria-pressed="${part === "montage"}">Montage</button></div>
      ${part === "montage" ? montagePanel() : `<div class="style-grid">${STYLE_FIELDS[part].map(field).join("")}</div>`}
      <div class="row"><button class="btn primary" id="s-apply" ${JSON.stringify(st) === saved ? "disabled" : ""}>Appliquer à ce clip</button>
        <button class="btn" id="s-all">Toute la vidéo</button>
        <button class="btn ghost" id="s-def" title="Utilisé pour les prochains clips">Définir par défaut</button>
        ${c.style ? `<button class="btn ghost" id="s-reset">Revenir au style par défaut</button>` : ""}</div>
      <p class="note">L'aperçu est une vraie image du clip rendue avec ce style. Appliquer relance le rendu de la vidéo.</p>`;
    $$("[data-f]", box).forEach(inp => {
      const k = inp.dataset.f;
      const ev = inp.type === "range" || inp.type === "color" ? "input" : "change";
      inp.addEventListener(ev, () => {
        let v = inp.type === "checkbox" ? inp.checked : inp.type === "range" ? +inp.value : inp.value;
        st[part][k] = v;
        if (inp.type === "range") inp.previousElementSibling.textContent = v;
        if (inp.type === "color") inp.nextElementSibling.textContent = v.toUpperCase();
        if (inp.classList.contains("font-select")) inp.style.fontFamily = `'cm-${v}'`;
        $("#s-apply").disabled = JSON.stringify(st) === saved;
        // les champs conditionnels (couleur du cadre…) changent avec certains choix
        if (["style", "highlight_on", "intro_sound", "split", "keywords_on"].includes(k)) draw();
        schedulePreview();
      });
    });
    $$("[data-part]", box).forEach(b => b.onclick = () => { part = b.dataset.part; draw(); if (part === "montage") schedulePreview(true); });
    $$("[data-lvl]", box).forEach(b => b.onclick = () => {
      st.montage.level = b.dataset.lvl; draw(); schedulePreview(true);
    });
    if (part === "montage") drawLine();
    if ($("#sat-box")) FX.satisfyingBox($("#sat-box"));
    $("#sfx-play")?.addEventListener("click", () => {
      const a = new Audio(`/api/sfx/${st.montage.intro_sound}`); a.volume = Math.min(1, (st.montage.intro_volume ?? 70) / 100); a.play();
    });
    $$("[data-preset]", box).forEach(b => b.onclick = () => {
      const keep = st.montage;  // un style prêt à l'emploi change le texte, pas le montage choisi
      st = clone(S2.presets.find(p => p.id === b.dataset.preset).style); st.montage = keep; draw(); schedulePreview(true);
    });
    $("#s-apply").onclick = async () => {
      await api("/api/clips/" + c.id, {method: "PATCH", json: {style: st, title: $("#c-title").value.trim()}});
      toast("Style appliqué. Nouveau rendu en cours…"); closeSheet(); route();
    };
    $("#s-all").onclick = async () => {
      if (!confirm("Appliquer ce style à tous les clips de cette vidéo ? Ils seront tous re-rendus.")) return;
      const r = await api(`/api/sources/${c.source_id}/style`, {method: "POST", json: {style: st}});
      toast(`Style appliqué à ${r.count} clips. Rendus en cours…`); closeSheet(); route();
    };
    $("#s-def").onclick = async () => {
      await api("/api/styles/default", {method: "POST", json: {style: st}}); STYLES = null;
      toast("Style par défaut enregistré pour les prochains clips.");
    };
    const rs = $("#s-reset");
    if (rs) rs.onclick = async () => {
      await api("/api/clips/" + c.id, {method: "PATCH", json: {style: null}});
      toast("Style par défaut rétabli. Nouveau rendu en cours…"); closeSheet(); route();
    };
  };

  // aperçu : vraie frame rendue par le serveur, demandée 350 ms après le dernier changement
  let timer = null, seq = 0;
  const showMedia = which => {
    $$("[data-media]").forEach(b => b.setAttribute("aria-pressed", b.dataset.media === which));
    $(".sheet-body video").hidden = which !== "video";
    $("#preview").hidden = which !== "preview";
    if (which === "preview") $(".sheet-body video").pause();
  };
  const fetchPreview = async () => {
    const my = ++seq;
    $("#preview-busy").hidden = false;
    try {
      const r = await fetch(`/api/clips/${c.id}/preview`, {method: "POST", headers: {"Content-Type": "application/json"},
        body: JSON.stringify({style: st, title: $("#c-title").value.trim()})});
      if (!r.ok) throw new Error((await r.json()).detail);
      const url = URL.createObjectURL(await r.blob());
      if (my !== seq) return URL.revokeObjectURL(url);
      const img = $("#preview-img");
      if (img.src.startsWith("blob:")) URL.revokeObjectURL(img.src);
      img.src = url;
    } catch (e) { if (my === seq) toast(e.message, true); }
    if (my === seq) $("#preview-busy").hidden = true;
  };
  function schedulePreview(now) {
    showMedia("preview");
    clearTimeout(timer); timer = setTimeout(fetchPreview, now ? 0 : 350);
  }
  $$("[data-media]").forEach(b => b.onclick = () => {
    showMedia(b.dataset.media);
    if (b.dataset.media === "preview" && !$("#preview-img").src) fetchPreview();
  });
  $("#c-title").addEventListener("input", () => { if (!$("#preview").hidden) schedulePreview(); });
  draw();
}

/* ================= Publications ================= */
VIEWS.publications = async view => {
  const tab = S.params.get("tab") || "";
  const all = await api("/api/publications");
  const groups = {"": all, scheduled: all.filter(p => isUpcoming(p)),
    published: all.filter(p => ["published", "draft_sent"].includes(p.status)), failed: all.filter(p => p.status === "failed")};
  const list = groups[tab] || all;
  view.innerHTML = `
    <div class="page-head"><div><h1>Publications</h1><p>${groups.scheduled.length} à venir · ${groups.published.length} envoyées${groups.failed.length ? ` · ${groups.failed.length} en échec` : ""}</p></div>
      <div class="head-actions"><a class="btn" href="#/bibliotheque">${ic("film")}Programmer depuis la bibliothèque</a></div></div>
    ${marquee(all)}
    <div class="filters"><div class="seg" role="group" aria-label="Filtrer">${[["", "Toutes"], ["scheduled", "À venir"], ["published", "Envoyées"], ["failed", "Échecs"]].map(([v, l]) =>
      `<button data-tab="${v}" aria-pressed="${v === tab}">${l} <span class="muted">${groups[v].length}</span></button>`).join("")}</div></div>
    ${list.length ? `<div class="panel table-wrap"><table class="t"><thead><tr><th>Clip</th><th>Compte</th><th>Date</th><th>Statut</th><th class="num">Vues</th><th class="num">Likes</th><th></th></tr></thead><tbody>
      ${list.map(p => `<tr><td><a class="row-link title-cell" href="#/bibliotheque?clip=${p.clip_id}">${p.thumb_url ? `<img src="${p.thumb_url}" alt="" loading="lazy">` : ""}<span>${esc(p.title)}</span></a>
        ${p.error ? `<div class="note err" style="max-width:420px">${esc(p.error)}</div>` : ""}</td>
        <td>${platLabel(p.platform).replace(PLAT[p.platform], esc(p.account))}</td>
        <td>${p.status === "scheduled" ? fmtWhen(p.scheduled_at) : fmtWhen(p.published_at || p.created_at)}</td><td>${pubStatus(p)}</td>
        <td class="num">${num(p.stats?.views)}</td><td class="num">${num(p.stats?.likes)}</td>
        <td class="num"><span class="row" style="justify-content:flex-end;flex-wrap:nowrap">
          ${p.url ? `<a class="btn sm ghost" href="${esc(p.url)}" target="_blank" rel="noopener" title="Ouvrir">${ic("ext")}</a>` : ""}
          ${p.status === "failed" ? `<button class="btn sm" data-retry="${p.id}">${ic("refresh")}Réessayer</button>` : ""}
          ${["scheduled", "failed"].includes(p.status) ? `<button class="btn sm ghost danger" data-cancel="${p.id}" title="Annuler">${ic("x")}</button>` : ""}</span></td></tr>`).join("")}
      </tbody></table></div>`
    : `<div class="empty"><h3>${all.length ? "Rien dans cette catégorie" : "Aucune publication"}</h3><p>Ouvre un clip dans la bibliothèque et choisis « Publier » ou une date pour le programmer.</p></div>`}`;
  $$("[data-tab]").forEach(b => b.onclick = () => location.hash = "#/publications" + (b.dataset.tab ? "?tab=" + b.dataset.tab : ""));
  $$("[data-retry]").forEach(b => b.onclick = async () => { await api(`/api/publications/${b.dataset.retry}/retry`, {method: "POST"}); toast("Nouvel envoi lancé."); route(); });
  $$("[data-cancel]").forEach(b => b.onclick = async () => {
    if (!confirm("Annuler cette publication ?")) return;
    await api("/api/publications/" + b.dataset.cancel, {method: "DELETE"}); route();
  });
  if (all.some(p => p.status === "uploading")) poll(() => VIEWS.publications(view));
};

/* ================= Statistiques ================= */
VIEWS.stats = async view => {
  const days = +(S.params.get("days") || 14), acc = S.params.get("account") || "", plat = S.params.get("platform") || "";
  const st = await api(`/api/stats?days=${days}&account=${acc || 0}&platform=${plat}`);
  const go = (k, v) => { const p = new URLSearchParams(S.params); v ? p.set(k, v) : p.delete(k); location.hash = "#/stats?" + p; };
  const t = st.totals;
  view.innerHTML = `
    <div class="page-head"><div><h1>Statistiques</h1><p>Relevé ${ago(st.last_sync)} · automatique toutes les 30 min</p></div>
      <div class="head-actions"><button class="btn" id="sync" ${S.accounts.length ? "" : "disabled"}>${ic("refresh")}Actualiser</button></div></div>
    <div class="filters">
      <div class="seg" role="group" aria-label="Période">${[7, 14, 30].map(d => `<button data-days="${d}" aria-pressed="${d === days}">${d} jours</button>`).join("")}</div>
      <select class="input" id="f-acc" aria-label="Compte">${accountOptions(acc, "Tous les comptes")}</select>
      <select class="input" id="f-plat" aria-label="Plateforme"><option value="">Toutes les plateformes</option>
        <option value="youtube" ${plat === "youtube" ? "selected" : ""}>YouTube Shorts</option><option value="tiktok" ${plat === "tiktok" ? "selected" : ""}>TikTok</option><option value="instagram" ${plat === "instagram" ? "selected" : ""}>Instagram</option><option value="facebook" ${plat === "facebook" ? "selected" : ""}>Facebook</option></select>
    </div>
    ${!S.accounts.length ? `<div class="empty"><h3>Aucun compte connecté</h3><p>Les statistiques viennent directement de YouTube et TikTok. Connecte un compte puis publie un clip pour voir ses vues ici.</p><a class="btn primary" href="#/comptes">${ic("users")}Connecter un compte</a></div>`
    : !st.has_data ? `<div class="empty"><h3>Pas encore de relevé</h3><p>Publie un clip, puis clique « Actualiser ». Les vues TikTok apparaissent quand la vidéo est publiée dans l'app et que son texte reprend le titre du clip.</p></div>`
    : `
    <div class="summary"><div><b>${nf.format(t.views)}</b><span>vues au total</span></div><div><b>${nf.format(t.likes)}</b><span>likes</span></div>
      <div><b>${nf.format(t.comments)}</b><span>commentaires</span></div><div><b>${nf.format(t.shares)}</b><span>partages (TikTok)</span></div>
      <div><b>${t.views ? (t.likes / t.views * 100).toFixed(1).replace(".", ",") + " %" : "—"}</b><span>taux de like</span></div></div>
    <div class="grid-2">
      <div class="panel"><div class="panel-head"><h3>Vues gagnées par jour</h3><span>${days} derniers jours</span></div>${barChart(st.daily)}
        <details class="more" style="margin-top:12px"><summary>Voir en tableau</summary><table class="t"><tbody>${st.daily.map(d =>
          `<tr><td>${new Date(d.day).toLocaleDateString("fr-FR", {weekday: "long", day: "numeric", month: "long"})}</td><td class="num">${d.known ? nf.format(d.views) : "—"}</td></tr>`).join("")}</tbody></table></details></div>
      <div class="panel"><div class="panel-head"><h3>Par compte</h3></div><table class="t"><thead><tr><th>Compte</th><th class="num">Abonnés</th><th class="num">Vues</th><th class="num">Likes</th><th class="num">Comm.</th></tr></thead><tbody>
        ${st.accounts.map(a => `<tr><td><a class="row-link" href="#/stats?account=${a.account_id}">${LOGO[a.platform]} ${esc(a.account)}</a><div class="muted" style="font-size:12px">${a.clips} clip${a.clips > 1 ? "s" : ""}</div></td>
          <td class="num">${num(a.followers)}</td><td class="num">${num(a.views)}</td><td class="num">${num(a.likes)}</td><td class="num">${num(a.comments)}</td></tr>`).join("")}</tbody></table></div>
    </div>
    <h2 class="section-title">Classement des clips</h2>
    <div class="panel table-wrap"><table class="t"><thead><tr><th>#</th><th>Clip</th><th>Comptes</th><th class="num">Vues</th><th class="num">Likes</th><th class="num">Commentaires</th><th class="num">Partages</th><th class="num">Taux de like</th></tr></thead><tbody>
      ${st.clips.map((c, i) => `<tr><td class="muted">${i + 1}</td><td><a class="row-link" href="#/bibliotheque?clip=${c.clip_id}">${esc(c.title)}</a></td><td class="muted">${esc(c.accounts.join(", "))}</td>
        <td class="num">${num(c.views)}</td><td class="num">${num(c.likes)}</td><td class="num">${num(c.comments)}</td><td class="num">${num(c.shares)}</td>
        <td class="num">${c.views ? (c.likes / c.views * 100).toFixed(1).replace(".", ",") + " %" : "—"}</td></tr>`).join("")}
    </tbody></table></div>`}`;
  if (st.has_data) FX.titleStats(view, acc, plat);
  $$("[data-days]").forEach(b => b.onclick = () => go("days", b.dataset.days));
  $("#f-acc").onchange = e => go("account", e.target.value);
  $("#f-plat").onchange = e => go("platform", e.target.value);
  $("#sync").onclick = async () => {
    const b = $("#sync"); b.disabled = true; b.innerHTML = `${ic("refresh", "spin")}Actualisation…`;
    try { const r = await api("/api/sync", {method: "POST"}); r.errors.length ? toast(r.errors[0], true) : toast("Statistiques à jour."); }
    catch (e) { toast(e.message, true); }
    route();
  };
};

/* ================= Comptes ================= */
VIEWS.comptes = async view => {
  const set = await api("/api/settings"), s = S.state;
  const err = S.params.get("err"), ok = S.params.get("ok");
  view.innerHTML = `
    <div class="page-head"><div><h1>Comptes</h1><p>Tes chaînes et celles de tes clients, connectées par les API officielles.</p></div>
      <div class="head-actions">
        <a class="btn" href="/oauth/youtube/start" ${s.configured.youtube ? "" : 'aria-disabled="true" data-need="youtube"'}>${LOGO.youtube}Connecter YouTube</a>
        ${S.accounts.some(a => a.platform === "tiktok") && s.configured.tiktok
          ? `<button class="btn" id="tt-another" type="button">${LOGO.tiktok}Ajouter un autre compte TikTok</button>`
          : `<a class="btn" href="/oauth/tiktok/start" ${s.configured.tiktok ? "" : 'aria-disabled="true" data-need="tiktok"'}>${LOGO.tiktok}Connecter TikTok</a>`}
        <a class="btn" href="/oauth/meta/start?only=instagram" ${s.configured.meta ? "" : 'aria-disabled="true" data-need="meta"'}>${LOGO.instagram}Connecter Instagram</a>
        <a class="btn" href="/oauth/meta/start?only=facebook" ${s.configured.meta ? "" : 'aria-disabled="true" data-need="meta"'}>${LOGO.facebook}Connecter Facebook</a></div></div>
    ${err ? `<p class="note err" style="margin-bottom:16px">Connexion impossible : ${esc(err)}</p>` : ""}
    <div class="box" id="remote-oauth" hidden style="margin-bottom:24px;max-width:760px">
      <h3>Connexion depuis un autre appareil</h3>
      <ol class="guide">
        <li><span>Un nouvel onglet s'est ouvert : connecte-toi et accepte.</span></li>
        <li><span>À la fin, l'onglet affiche une erreur du type « site inaccessible » (adresse <code>127.0.0.1</code>). C'est normal : cette adresse est celle du PC.</span></li>
        <li><span>Copie l'adresse complète de cet onglet (barre d'adresse) et colle-la ici.</span></li></ol>
      <div class="row" style="gap:10px;align-items:flex-end">
        <label class="field" style="flex:1 1 320px">Adresse de la page d'erreur<input class="input" id="ro-url" placeholder="http://127.0.0.1:8000/oauth/…/callback?code=…" autocomplete="off"></label>
        <button class="btn primary" id="ro-ok">Valider la connexion</button></div></div>
    ${S.accounts.length ? `<div class="acc-list">${S.accounts.map(a => `
      <div class="acc-row">${a.avatar ? `<img src="${esc(a.avatar)}" alt="" referrerpolicy="no-referrer">` : `<img alt="">`}
        <div class="who"><b>${esc(a.name)}</b><span>${platLabel(a.platform)}${a.handle ? " · " + esc(a.handle) : ""}${a.followers != null ? " · " + nf.format(a.followers) + " abonnés" : ""}</span>
        ${a.error ? `<div class="note err">${esc(a.error)}</div>` : ""}</div>
        ${a.platform === "tiktok" ? `<label class="field studio-br" title="Navigateur où s'ouvre TikTok Studio pour ce compte">TikTok Studio dans<select class="input sm" data-sbr="${a.id}"><option value="">ce navigateur</option></select></label>` : ""}
        <a class="btn sm ghost" href="#/stats?account=${a.id}">${ic("chart")}Stats</a>
        <button class="btn sm ghost danger" data-del="${a.id}">Déconnecter</button></div>`).join("")}</div>`
    : `<div class="empty"><h3>Aucun compte connecté</h3><p>Pour connecter un compte, il faut d'abord créer une app développeur (gratuite) chez Google et/ou TikTok, puis coller ses identifiants ci-dessous. Tu ne le fais qu'une fois, ensuite tu connectes autant de chaînes que tu veux.</p></div>`}
    <h2 class="section-title">Identifiants développeur</h2>
    <div class="connect">
      <div class="box" id="yt-box"><h3>${LOGO.youtube} YouTube ${s.configured.youtube ? '<span class="status live" style="margin-left:6px">Configuré</span>' : ""}</h3>
        <ol class="guide">
          <li><span>Va sur <a href="https://console.cloud.google.com/" target="_blank" rel="noopener">console.cloud.google.com</a> et crée un projet.</span></li>
          <li><span>« API et services » → Bibliothèque : active <b>YouTube Data API v3</b>.</span></li>
          <li><span>« Écran de consentement OAuth » : type Externe, ajoute ton adresse et celles des clients en <b>utilisateurs test</b>.</span></li>
          <li><span>« Identifiants » → Créer → ID client OAuth → <b>Application Web</b>, URI de redirection autorisé : <span class="copy" data-copy="${esc(s.redirects.youtube)}" title="Copier">${esc(s.redirects.youtube)}</span></span></li>
          <li><span>Colle l'ID client et le code secret ici.</span></li>
        </ol>
        <label class="field">ID client<input class="input" data-k="google_client_id" value="${esc(set.google_client_id)}" placeholder="xxxx.apps.googleusercontent.com" autocomplete="off"></label>
        <label class="field">Code secret du client<input class="input" data-k="google_client_secret" value="${esc(set.google_client_secret)}" type="password" autocomplete="off"></label>
      </div>
      <div class="box" id="tt-box"><h3>${LOGO.tiktok} TikTok ${s.configured.tiktok ? '<span class="status live" style="margin-left:6px">Configuré</span>' : ""}</h3>
        <ol class="guide">
          <li><span>Va sur <a href="https://developers.tiktok.com/" target="_blank" rel="noopener">developers.tiktok.com</a> → Manage apps → crée une app.</span></li>
          <li><span>Ajoute les produits <b>Login Kit</b> et <b>Content Posting API</b> (active « Direct Post » si tu veux publier sans passer par l'app).</span></li>
          <li><span>Scopes : <code>user.info.basic</code>, <code>user.info.stats</code>, <code>video.list</code>, <code>video.upload</code>, <code>video.publish</code>.</span></li>
          <li><span>Plateforme de l'app : <b>Desktop</b> (pas Web). Redirect URI : <span class="copy" data-copy="${esc(s.redirects.tiktok)}" title="Copier">${esc(s.redirects.tiktok)}</span>. En Desktop, TikTok accepte cette adresse locale : pas besoin de tunnel ni de nom de domaine.</span></li>
          <li><span>En mode sandbox, ajoute tes comptes et ceux des clients comme « Target users ». Les publications publiques directes demandent l'audit TikTok.</span></li>
        </ol>
        <label class="field">Client key<input class="input" data-k="tiktok_client_key" value="${esc(set.tiktok_client_key)}" autocomplete="off"></label>
        <label class="field">Client secret<input class="input" data-k="tiktok_client_secret" value="${esc(set.tiktok_client_secret)}" type="password" autocomplete="off"></label>
      </div>
      <div class="box" id="meta-box"><h3>${LOGO.instagram} ${LOGO.facebook} Instagram et Facebook ${s.configured.meta ? '<span class="status live" style="margin-left:6px">Configuré</span>' : ""}</h3>
        <ol class="guide">
          <li><span>Ton compte Instagram doit être <b>professionnel</b> (Créateur ou Entreprise) et <b>relié à une Page Facebook</b> : dans Instagram → Paramètres → Type de compte, puis relie la Page (Centre de comptes ou réglages de la Page).</span></li>
          <li><span>Va sur <a href="https://developers.facebook.com/apps" target="_blank" rel="noopener">developers.facebook.com/apps</a> → <b>Créer une app</b>. Cas d'usage : <b>« Gérer tout sur votre Page »</b>, puis ajoute aussi <b>« Gérer les messages et le contenu sur Instagram »</b>.</span></li>
          <li><span>Produit <b>Facebook Login</b> → Paramètres → <b>URI de redirection OAuth valides</b> : <span class="copy" data-copy="${esc(s.redirects.meta || "")}" title="Copier">${esc(s.redirects.meta || "")}</span>. En mode développement, Meta accepte cette adresse locale.</span></li>
          <li><span>Dans les cas d'usage, ajoute les autorisations : <code>pages_show_list</code>, <code>pages_read_engagement</code>, <code>pages_manage_posts</code>, <code>read_insights</code>, <code>business_management</code>, <code>instagram_basic</code>, <code>instagram_content_publish</code>, <code>instagram_manage_insights</code>.</span></li>
          <li><span><b>Paramètres de l'app → Général</b> : copie l'<b>Identifiant de l'app</b> et la <b>Clé secrète</b> ici.</span></li>
          <li><span>Laisse l'app en <b>mode développement</b> : ça marche tout de suite pour toi (administrateur), sans validation de Meta. Pour les comptes de clients, ajoute-les dans <b>Rôles de l'app → Testeurs</b>.</span></li>
        </ol>
        <label class="field">Identifiant de l'app (App ID)<input class="input" data-k="meta_app_id" value="${esc(set.meta_app_id || "")}" autocomplete="off"></label>
        <label class="field">Clé secrète de l'app<input class="input" data-k="meta_app_secret" value="${esc(set.meta_app_secret || "")}" type="password" autocomplete="off"></label>
        <label class="field">ID de configuration (si ton app utilise « Facebook Login for Business »)<input class="input" data-k="meta_config_id" value="${esc(set.meta_config_id || "")}" autocomplete="off" placeholder="Facebook Login for Business → Configurations"><small>Vide sinon.</small></label>
        <p class="note">Une seule app Meta sert aux deux. « Connecter Instagram » n'ajoute que tes comptes Instagram professionnels (Meta passe quand même par Facebook, car le compte est relié à une Page). « Connecter Facebook » n'ajoute que tes Pages Facebook. Publication en Reel (format vertical, 3 s à 15 min), statistiques de vues et likes.</p>
      </div>
    </div>
    <div class="row" style="margin-top:16px"><button class="btn primary" id="save">Enregistrer les identifiants</button><span class="note">Stockés uniquement sur ce PC (clipmaker.db).</span></div>`;
  if (ok) toast("Compte connecté. Premier relevé des stats en cours.");
  $$("[data-need]").forEach(a => a.onclick = e => { e.preventDefault(); toast(`Renseigne d'abord les identifiants ${({youtube: "YouTube", tiktok: "TikTok", meta: "Meta"})[a.dataset.need]} plus bas.`, true);
    $(({youtube: "#yt-box input", tiktok: "#tt-box input", meta: "#meta-box input"})[a.dataset.need]).focus(); });
  $$("[data-copy]").forEach(el => el.onclick = async () => { await navigator.clipboard.writeText(el.dataset.copy); toast("Adresse copiée."); });
  if ($("[data-sbr]")) api("/api/studio/browsers").then(b => $$("[data-sbr]").forEach(sel => {
    sel.innerHTML = `<option value="">ce navigateur</option>` + b.browsers.map(x => `<option value="${x.id}">${x.name}</option>`).join("");
    sel.value = b.choice[sel.dataset.sbr] || "";
    sel.onchange = async () => { await api(`/api/accounts/${sel.dataset.sbr}/studio-browser`, {method: "POST", json: {browser: sel.value}});
      toast(sel.value ? `TikTok Studio s'ouvrira dans ${sel.selectedOptions[0].text} pour ce compte. Installe l'extension dans ce navigateur.` : "TikTok Studio s'ouvrira dans le navigateur où tu utilises ClipMaker."); };
  })).catch(() => {});
  const another = $("#tt-another");
  if (another) another.onclick = () => {
    const link = location.origin + "/oauth/tiktok/start";
    const n = S.accounts.filter(a => a.platform === "tiktok").length;
    const d = fxDialog(`<form method="dialog" class="sd"><h2>Ajouter un autre compte TikTok</h2>
      <p class="note">TikTok reconnecte automatiquement le compte déjà ouvert dans ton navigateur. Pour en ajouter un autre :</p>
      <ol class="guide">
        <li><span>Dans TikTok for Developers → Sandbox → <b>Sandbox settings → Target Users</b>, ajoute le nouveau compte puis <b>Apply changes</b> (${n}/10 comptes utilisés).</span></li>
        <li><span>Ouvre une <b>fenêtre privée</b> (Ctrl+Maj+N) et colle ce lien : <span class="copy" id="tt-link" title="Copier">${esc(link)}</span></span></li>
        <li><span>Connecte-toi avec le <b>nouveau compte</b> et accepte. Tu reviens sur ClipMaker avec les deux comptes.</span></li>
      </ol>
      <p class="note">Tu peux aussi cliquer « Ouvrir ici » : sur l'écran TikTok, utilise « Changer de compte » s'il est proposé.</p>
      <div class="row" style="justify-content:flex-end;margin-top:12px"><button class="btn ghost" value="cancel">Fermer</button>
        <a class="btn" href="/oauth/tiktok/start">Ouvrir ici</a><button class="btn primary" id="tt-copy" type="button">${ic("copy")}Copier le lien</button></div></form>`);
    const copy = async () => { try { await navigator.clipboard.writeText(link); toast("Lien copié : colle-le dans une fenêtre privée."); } catch { toast(link); } };
    $("#tt-link", d).onclick = copy; $("#tt-copy", d).onclick = copy;
  };
  if (s.remote) {  // hors du PC : le retour OAuth arrive sur 127.0.0.1, on fait coller l'adresse
    $$('a[href^="/oauth/"]:not([data-need])').forEach(a => a.onclick = e => {
      e.preventDefault(); window.open(a.getAttribute("href"), "_blank", "noopener");
      $("#remote-oauth").hidden = false; $("#ro-url").value = ""; $("#remote-oauth").scrollIntoView({behavior: "smooth", block: "center"});
    });
    $("#ro-ok").onclick = async () => {
      try { await api("/api/oauth/finish", {method: "POST", json: {url: $("#ro-url").value}}); toast("Compte connecté. Premier relevé des stats en cours."); await loadState(); route(); }
      catch (e2) { toast(e2.message, true); }
    };
  }
  $("#save").onclick = async () => {
    const body = {}; $$("[data-k]").forEach(i => body[i.dataset.k] = i.value);
    await api("/api/settings", {method: "POST", json: body}); toast("Identifiants enregistrés."); await loadState(); route();
  };
  $$("[data-del]").forEach(b => b.onclick = async () => {
    if (!confirm("Déconnecter ce compte ? Ses publications et stats sont retirées de ClipMaker (rien n'est supprimé sur la plateforme).")) return;
    await api("/api/accounts/" + b.dataset.del, {method: "DELETE"}); toast("Compte déconnecté."); route();
  });
};

/* ================= Réglages ================= */
VIEWS.reglages = async view => {
  const set = await api("/api/settings");
  view.innerHTML = `
    <div class="page-head"><div><h1>Réglages</h1></div></div>
    <div class="connect">
      <div class="box"><h3>Gemini (choix des moments, titres, légendes)</h3>
        ${set.gemini_from_env ? `<p class="note">Clé fournie par <code>start.bat</code> (GEMINI_API_KEY). Elle est prioritaire sur ce champ.</p>` : ""}
        <label class="field">Clé API Gemini<input class="input" data-k="gemini_api_key" value="${esc(set.gemini_api_key)}" type="password" autocomplete="off" placeholder="Clé de aistudio.google.com"></label>
        <p class="note">Modèle utilisé : gemini-3.5-flash. Seule la transcription texte est envoyée, jamais la vidéo.</p></div>
      <div class="box"><h3>URL publique</h3>
        <label class="field">Adresse de ClipMaker<input class="input" data-k="public_url" value="${esc(set.public_url)}"><small>Sert aux adresses de retour OAuth. Laisse http://127.0.0.1:8000 sauf si tu utilises un tunnel https (nécessaire pour TikTok).</small></label></div>
    </div>
    <div class="row" style="margin-top:16px"><button class="btn primary" id="save">Enregistrer</button></div>
    <h2 class="section-title">Accès à distance</h2>
    <div class="box" id="remote"><div class="skel" style="height:90px"></div></div>`;
  $("#save").onclick = async () => {
    const body = {}; $$("[data-k]").forEach(i => body[i.dataset.k] = i.value);
    await api("/api/settings", {method: "POST", json: body}); toast("Réglages enregistrés."); route();
  };
  remotePanel();
};

/* ---------- accès à distance (tunnel Cloudflare + mot de passe) ---------- */
async function remotePanel() {
  const el = $("#remote"); if (!el) return;
  const t = await api("/api/tunnel");
  const running = t.status === "running";
  el.innerHTML = `
    <h3>Ouvrir ClipMaker depuis un téléphone ou un autre ordinateur</h3>
    <p class="note">ClipMaker crée une adresse internet temporaire (https) qui mène à ce PC. Sans compte, sans nom de domaine. Le PC doit rester allumé avec ClipMaker lancé.</p>
    ${!t.available ? `<p class="note err">Le programme de tunnel (bin\\cloudflared.exe) est introuvable.</p>` : ""}
    <div class="row">
      <label class="field">${t.has_password ? "Changer le mot de passe" : "Choisis un mot de passe (8 caractères min.)"}<input class="input" id="pw" type="password" autocomplete="new-password" minlength="8"></label>
      <button class="btn" id="pw-save" style="align-self:end">${t.has_password ? "Changer" : "Définir le mot de passe"}</button></div>
    ${t.has_password ? `<p class="note">Ce mot de passe est demandé depuis tout appareil autre que ce PC. Sur ce PC, aucun mot de passe.</p>` : ""}
    ${running ? `
      <div class="box remote-on">
        <div class="row" style="flex-wrap:nowrap;align-items:flex-start;gap:18px">
          <img src="/api/tunnel/qr.png?${Date.now()}" alt="QR code de l'adresse" width="132" height="132" style="border-radius:6px;background:#fff">
          <div style="display:grid;gap:10px;min-width:0">
            <span class="status live">En ligne</span>
            <a class="remote-url" href="${esc(t.url)}" target="_blank" rel="noopener">${esc(t.url)}</a>
            <div class="row"><button class="btn sm" id="url-copy">${ic("copy")}Copier l'adresse</button><button class="btn sm danger" id="t-stop">Couper l'accès</button></div>
            <p class="note">Scanne le QR code avec ton téléphone, ou ouvre l'adresse. Entre ton mot de passe. L'adresse change à chaque activation.</p>
          </div></div></div>`
    : `<div class="row"><button class="btn primary" id="t-start" ${t.has_password && t.available ? "" : "disabled"}>${ic("link")}Activer l'accès à distance</button>
        ${t.has_password ? "" : '<span class="note">Définis d\'abord le mot de passe.</span>'}</div>`}
    <label class="check"><input type="checkbox" id="t-auto" ${t.auto ? "checked" : ""}>Activer automatiquement au lancement de ClipMaker</label>
    <details class="more"><summary>À savoir</summary><ul class="note" style="margin:8px 0 0 18px;padding:0;display:grid;gap:6px">
      <li>L'adresse est temporaire : elle change à chaque activation, il faut la rouvrir ou rescanner le QR code.</li>
      <li>Les envois de vidéos fonctionnent à distance, par morceaux, mais la vitesse dépend de la connexion du PC (envoi montant).</li>
      <li>La connexion des comptes YouTube/TikTok, les réglages et cet écran restent réservés à ce PC.</li>
      <li>TikTok demande une adresse https fixe pour la connexion du compte : cette adresse temporaire ne convient pas.</li>
      <li>Service gratuit « Quick Tunnel » de Cloudflare, sans garantie de disponibilité.</li></ul></details>`;
  $("#pw-save").onclick = async () => {
    try { await api("/api/password", {method: "POST", json: {password: $("#pw").value}}); toast("Mot de passe enregistré."); remotePanel(); }
    catch (e) { toast(e.message, true); }
  };
  const st = $("#t-start");
  if (st) st.onclick = async () => {
    st.disabled = true; st.innerHTML = `${ic("refresh", "spin")}Création de l'adresse…`;
    try { await api("/api/tunnel/start", {method: "POST"}); } catch (e) { toast(e.message, true); }
    remotePanel();
  };
  const sp = $("#t-stop");
  if (sp) sp.onclick = async () => { await api("/api/tunnel/stop", {method: "POST"}); remotePanel(); };
  const cp = $("#url-copy");
  if (cp) cp.onclick = async () => { await navigator.clipboard.writeText(t.url); toast("Adresse copiée."); };
  $("#t-auto").onchange = e => api("/api/tunnel/auto", {method: "POST", json: {on: e.target.checked}});
}

var VIEWS;
// le premier affichage est lancé par features.js, une fois ses ajouts branchés
