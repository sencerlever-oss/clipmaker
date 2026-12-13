"use strict";
/* ClipMaker — fonctions avancées : titres au choix, découpe, ajout de clip, planning, calendrier,
   statistiques utiles, notifications, stockage, export et sauvegarde. Chargé après app.js. */

const FX = {};
const fmtSize = b => b >= 1e9 ? (b / 1e9).toFixed(1).replace(".", ",") + " Go" : b >= 1e6 ? Math.round(b / 1e6) + " Mo" : Math.max(1, Math.round(b / 1e3)) + " Ko";
const pad = n => String(n).padStart(2, "0");
const localInput = d => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
const dayInput = d => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;

function fxDialog(html, cls = "") {
  $("#fx-dialog")?.remove();
  document.body.insertAdjacentHTML("beforeend", `<dialog id="fx-dialog" class="fx-dialog ${cls}">${html}</dialog>`);
  const d = $("#fx-dialog");
  d.addEventListener("close", () => d.remove());
  d.showModal();
  return d;
}

/* ================= fiche d'un clip : titres, découpe, créneaux conseillés ================= */
FX.clipExtras = c => { titleOptions(c); trimBox(c); slotHints(c); editsBox(c); };

/* ---------- édits : variante de titre (A/B) et découpe en parties ---------- */
function editsBox(c) {
  const anchor = $("#trim-box"); if (!anchor) return;
  const ex = c.extras || {};
  const others = (c.title_options || []).filter(t => t && t !== c.title);
  const dur_ = c.end - c.start;
  anchor.insertAdjacentHTML("afterend", `<div class="box" id="edits-box"><h3>Tests et séries</h3>
    ${ex.variant ? `<p class="note">Ce clip est la <b>variante ${esc(ex.variant)}</b>${ex.variant_of ? ` du <a href="#/bibliotheque?clip=${ex.variant_of}">clip d'origine</a>` : ""}. Compare-les dans Statistiques → Titres.</p>` : ""}
    ${ex.part ? `<p class="note">Partie <b>${ex.part.n}/${ex.part.of}</b> d'une série${ex.part.n < ex.part.of ? " : la fin du clip annonce la partie suivante." : "."}</p>` : ""}
    <div class="field">Tester un autre titre (variante ${ex.variant && ex.variant !== "A" ? "supplémentaire" : "B"})
      <div class="row" style="gap:8px;align-items:center;flex-wrap:nowrap">
        <select class="input" id="ab-title" style="flex:1;min-width:0">${others.map(t => `<option>${esc(t)}</option>`).join("")}<option value="">Autre titre…</option></select>
        <button class="btn" id="ab-go">Créer la variante</button></div>
      <small>Même vidéo, autre titre. Publie chaque version sur un compte ou à un moment différent : ClipMaker compare leurs vues.</small></div>
    ${!ex.part && dur_ >= 30 ? `<div class="row" style="margin-top:10px"><button class="btn ghost" id="sp-go">Couper en 2 parties</button>
      <small class="muted">Coupe sur la fin de phrase la plus proche du milieu, ajoute « (partie 1/2) » et une carte « Partie 2 sur mon profil ».</small></div>` : ""}
  </div>`);
  $("#ab-go").onclick = async () => {
    let t = $("#ab-title").value;
    if (!t) t = (prompt("Titre de la variante :") || "").trim();
    if (!t) return;
    try {
      await api(`/api/clips/${c.id}/variant`, {method: "POST", json: {title: t}});
      toast("Variante créée. Rendu en cours…"); closeSheet(); route();
    } catch (e) { toast(e.message, true); }
  };
  const sp = $("#sp-go");
  if (sp) sp.onclick = async () => {
    if (!confirm("Couper ce clip en 2 parties ? Les deux seront re-rendus.")) return;
    try { await api(`/api/clips/${c.id}/split`, {method: "POST"}); toast("Clip coupé en 2 parties. Rendus en cours…"); closeSheet(); route(); }
    catch (e) { toast(e.message, true); }
  };
}

/* ---------- vidéos satisfaisantes (écran partagé) ---------- */
FX.satisfyingBox = async el => {
  const draw = async () => {
    let r;
    try { r = await api("/api/satisfying"); } catch (e) { el.textContent = e.message; return; }
    el.innerHTML = `<p class="note">${r.files.length ? `${r.files.length} vidéo${r.files.length > 1 ? "s" : ""} : une est tirée au hasard pour chaque clip (son coupé).`
      : "Aucune vidéo pour l'instant : ajoute des vidéos dont tu as les droits (parkour, slime, savon…). Sans vidéo, le clip reste en plein écran."}</p>
      ${r.files.length ? `<ul class="sat-list">${r.files.map(f => `<li><span>${esc(f.name)}</span><small class="muted">${fmtSize(f.size)}</small><button class="btn sm ghost danger" data-sdel="${esc(f.name)}" aria-label="Retirer">${ic("x")}</button></li>`).join("")}</ul>` : ""}
      <label class="btn sm" style="margin-top:6px">${ic("upload")}Ajouter des vidéos<input type="file" accept="video/*" multiple hidden id="sat-up"></label>
      <span class="muted" id="sat-msg" style="font-size:12px;margin-left:8px"></span>`;
    $$("[data-sdel]", el).forEach(b => b.onclick = async () => {
      if (!confirm(`Retirer ${b.dataset.sdel} ?`)) return;
      await api("/api/satisfying/" + encodeURIComponent(b.dataset.sdel), {method: "DELETE"}); draw();
    });
    $("#sat-up", el).onchange = async e => {
      const files = [...e.target.files];
      for (const [i, f] of files.entries()) {
        $("#sat-msg", el).textContent = `Envoi ${i + 1}/${files.length} : ${f.name}…`;
        const res = await fetch("/api/satisfying?name=" + encodeURIComponent(f.name), {method: "POST", body: f});
        if (!res.ok) { toast((await res.json().catch(() => ({}))).detail || "Envoi impossible.", true); break; }
      }
      draw();
    };
  };
  draw();
};

/* ---------- statistiques : quels titres marchent ---------- */
FX.titleStats = async (view, acc, plat) => {
  let r;
  try { r = await api(`/api/stats/titles?account=${acc || 0}&platform=${plat || ""}`); } catch { return; }
  if (!r.angles.length) return;
  const best = r.angles[0];
  view.insertAdjacentHTML("beforeend", `<h2 class="section-title">Titres</h2>
    <div class="grid-2">
      <div class="panel"><div class="panel-head"><h3>Vues moyennes par type de titre</h3></div>
        <table class="t"><thead><tr><th>Type</th><th class="num">Clips</th><th class="num">Vues moy.</th><th class="num">Taux de like</th></tr></thead><tbody>
        ${r.angles.map(a => `<tr><td>${esc(a.angle)}${a === best && r.angles.length > 1 && a.clips >= 2 ? ' <span class="pill-quiet">le meilleur</span>' : ""}</td><td class="num">${a.clips}</td>
          <td class="num">${num(a.avg)}</td><td class="num">${a.views ? (a.likes / a.views * 100).toFixed(1).replace(".", ",") + " %" : "—"}</td></tr>`).join("")}</tbody></table>
        <p class="note">Question = titre avec « ? » ; Situation = « Quand… », « Le jour où… » ; sinon Affirmation choc. Fiable à partir de ~5 clips par type.</p></div>
      <div class="panel"><div class="panel-head"><h3>Tests A/B</h3></div>
        ${r.tests.length ? r.tests.map(t => `<table class="t" style="margin-bottom:12px"><tbody>${t.variants.map(v => `<tr>
          <td style="width:28px"><b>${esc(v.variant)}</b></td><td><a class="row-link" href="#/bibliotheque?clip=${v.clip_id}">${esc(v.title)}</a></td>
          <td class="num">${num(v.views)} vues${v.best ? ' <span class="pill-quiet">gagnant</span>' : ""}</td></tr>`).join("")}</tbody></table>`).join("")
        : `<p class="note">Aucun test en cours. Dans un clip, « Créer la variante » rend la même vidéo avec un autre titre ; publie les deux pour les comparer ici.</p>`}</div>
    </div>`);
};

function titleOptions(c) {
  const el = $("#title-opts"); if (!el) return;
  let opts = (c.title_options || []).filter(Boolean);
  const draw = () => {
    const cur = $("#c-title").value.trim();
    el.innerHTML = `<div class="title-opts">
      ${opts.length > 1 ? `<span class="note">Titres proposés :</span>${opts.map((t, i) => `<button type="button" class="chip ${t === cur ? "on" : ""}" data-ti="${i}">${esc(t)}</button>`).join("")}` : ""}
      ${S.state.configured.gemini ? `<button type="button" class="chip ghost" id="ti-more">${ic("refresh")}${opts.length > 1 ? "Autres titres" : "Proposer 3 titres"}</button>` : ""}</div>`;
    $$("[data-ti]", el).forEach(b => b.onclick = () => {
      $("#c-title").value = opts[+b.dataset.ti];
      $("#c-title").dispatchEvent(new Event("input"));
      draw(); toast("Titre choisi : clique sur « Enregistrer » pour refaire le rendu.");
    });
    const more = $("#ti-more");
    if (more) more.onclick = async () => {
      more.disabled = true; more.innerHTML = `${ic("refresh", "spin")}Gemini réfléchit…`;
      try {
        const r = await api(`/api/clips/${c.id}/suggest`, {method: "POST"});
        opts = r.title_options;
        if (!$("#c-desc").value.trim() && r.description) $("#c-desc").value = r.description;
        if (!$("#c-tags").value.trim() && r.hashtags) $("#c-tags").value = r.hashtags;
      } catch (e) { toast(e.message, true); }
      draw();
    };
  };
  $("#c-title").addEventListener("input", () => $$("[data-ti]", el).forEach(b => b.classList.toggle("on", opts[+b.dataset.ti] === $("#c-title").value.trim())));
  draw();
}

async function trimBox(c) {
  const box = $("#trim-box"); if (!box) return;
  const srcs = await api("/api/sources").catch(() => []);
  const src = srcs.find(s => s.id === c.source_id) || {};
  if (src.source_deleted) {
    box.innerHTML = `<h3>Découpage</h3><p class="note">La vidéo d'origine a été supprimée pour gagner de la place : le début et la fin de ce clip ne peuvent plus changer.</p>`;
    return;
  }
  const total = src.duration || c.end + 30;
  let start = c.start, end = c.end, win = null, words = [], drag = null, snap = true, strip = null, stopAt = null;
  let span = Math.min(total, Math.max(24, (c.end - c.start) + 16));  // largeur de la fenêtre visible (zoom)
  box.tabIndex = -1;
  box.innerHTML = `
    <div class="style-head"><h3>Découpage</h3><label class="check" style="min-height:0"><input type="checkbox" id="tr-snap" checked>Caler sur les mots</label></div>
    <div class="tl-video"><video id="tl-v" src="/api/sources/${c.source_id}/media#t=${c.start.toFixed(2)}" preload="metadata" playsinline></video>
      <span class="tl-time" id="tl-time"></span></div>
    <div class="tl-bar">
      <button class="btn sm primary" id="tl-play">${ic("film")}Lire la sélection</button>
      <button class="btn sm ghost" id="tl-in" title="Raccourci : I">[ Début ici</button>
      <button class="btn sm ghost" id="tl-out" title="Raccourci : O">Fin ici ]</button>
      <span class="tl-zoom" role="group" aria-label="Zoom"><button class="btn sm ghost" data-z="1.6" aria-label="Dézoomer">−</button><button class="btn sm ghost" data-z="0.6" aria-label="Zoomer">+</button></span>
    </div>
    <canvas class="tl-canvas" id="tr-wave" height="120" aria-label="Timeline : vignettes et son autour du clip. Glisse les poignées pour le début et la fin, clique ailleurs pour déplacer la tête de lecture."></canvas>
    <div class="tr-row">
      <div class="tr-side"><span class="muted">Début</span><b id="tr-s"></b>
        <span class="nudge"><button class="btn sm ghost" data-n="s:-0.5">−0,5 s</button><button class="btn sm ghost" data-n="s:0.5">+0,5 s</button></span>
        <span class="tr-word" id="tr-sw"></span></div>
      <div class="tr-mid"><b id="tr-d"></b></div>
      <div class="tr-side right"><span class="muted">Fin</span><b id="tr-e"></b>
        <span class="nudge"><button class="btn sm ghost" data-n="e:-0.5">−0,5 s</button><button class="btn sm ghost" data-n="e:0.5">+0,5 s</button></span>
        <span class="tr-word" id="tr-ew"></span></div>
    </div>
    <div class="row"><button class="btn primary" id="tr-apply" disabled>Appliquer le découpage</button><button class="btn ghost" id="tr-reset" disabled>Annuler</button>
      <span class="note">Le clip est re-rendu avec ses titres, sous-titres et montage.</span></div>
    <p class="note">Raccourcis (après un clic sur la timeline) : <b>Espace</b> lecture/pause · <b>I</b> début ici · <b>O</b> fin ici · <b>← →</b> ±0,1 s (<b>Maj</b> : ±1 s). Molette sur la timeline : zoom.</p>`;
  const v = $("#tl-v"), cv = $("#tr-wave"), ctx = cv.getContext("2d");
  const css = n => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
  const STRIP_H = 64;

  async function load(center) {
    const mid = center ?? (start + end) / 2;
    let a = Math.max(0, mid - span / 2), b = Math.min(total, a + span);
    a = Math.max(0, b - span);
    const w = await api(`/api/sources/${c.source_id}/wave?start=${a.toFixed(2)}&end=${b.toFixed(2)}`);
    win = {a: w.start, b: w.start + w.rms.length * w.step || b, rms: w.rms, step: w.step};
    words = w.words;
    const n = Math.max(6, Math.min(24, Math.round(cv.clientWidth / 80)));
    const img = new Image();
    img.onload = () => { strip = {img, a: win.a, b: win.b}; draw(); };
    img.src = `/api/sources/${c.source_id}/strip?start=${win.a.toFixed(1)}&end=${win.b.toFixed(1)}&n=${n}`;
    draw();
  }
  const X = t => (t - win.a) / (win.b - win.a) * cv.width;
  const T = x => win.a + x / cv.width * (win.b - win.a);
  function draw() {
    if (!win || !cv.isConnected) return;  // fiche fermée ou remplacée
    const dpr = window.devicePixelRatio || 1, W = cv.clientWidth;
    if (cv.width !== Math.round(W * dpr)) { cv.width = Math.round(W * dpr); cv.height = 120 * dpr; }
    const H = cv.height, SH = STRIP_H * dpr, n = win.rms.length, bw = cv.width / Math.max(n, 1);
    ctx.clearRect(0, 0, cv.width, H);
    // vignettes
    if (strip && Math.abs(strip.a - win.a) < 0.2) ctx.drawImage(strip.img, 0, 0, cv.width, SH);
    else { ctx.fillStyle = "#222"; ctx.fillRect(0, 0, cv.width, SH); }
    // son
    const mid = SH + (H - SH) / 2, amp = (H - SH) / 2 - 3 * dpr;
    for (let i = 0; i < n; i++) {
      const t = win.a + i * win.step, h = Math.max(1 * dpr, win.rms[i] * amp);
      ctx.fillStyle = t >= start && t <= end ? css("--ink-2") : "#5a4448";
      ctx.fillRect(i * bw, mid - h, Math.max(1, bw - 1), h * 2);
    }
    // hors sélection : assombri
    const sx = X(start), ex = X(end);
    ctx.fillStyle = "rgba(0,0,0,.55)";
    ctx.fillRect(0, 0, Math.max(0, sx), H); ctx.fillRect(ex, 0, cv.width - ex, H);
    // cadre de sélection + poignées
    ctx.strokeStyle = css("--amber") || "#f5b544"; ctx.lineWidth = 2 * dpr;
    ctx.strokeRect(sx, dpr, ex - sx, H - 2 * dpr);
    ctx.fillStyle = css("--amber") || "#f5b544";
    for (const x of [sx, ex]) ctx.fillRect(x - 4 * dpr, H / 2 - 16 * dpr, 8 * dpr, 32 * dpr);
    // tête de lecture
    const pt = v.currentTime;
    if (pt >= win.a && pt <= win.b) { ctx.fillStyle = "#fff"; ctx.fillRect(X(pt) - dpr, 0, 2 * dpr, H); }
    $("#tr-s").textContent = dur(start); $("#tr-e").textContent = dur(end);
    $("#tl-time").textContent = `${dur(pt)}${pt >= start && pt <= end ? ` · ${(pt - start).toFixed(1).replace(".", ",")} s dans le clip` : ""}`;
    const d = end - start;
    $("#tr-d").textContent = `${d.toFixed(1).replace(".", ",")} s`;
    $("#tr-d").className = d < 3 || d > 180 ? "err" : "";
    const first = words.find(w => w.s >= start - 0.05), last = [...words].reverse().find(w => w.e <= end + 0.05);
    $("#tr-sw").textContent = first ? `« ${first.w}… »` : "";
    $("#tr-ew").textContent = last ? `« …${last.w} »` : "";
    const changed = Math.abs(start - c.start) > 0.01 || Math.abs(end - c.end) > 0.01;
    $("#tr-apply").disabled = !changed || d < 3 || d > 180; $("#tr-reset").disabled = !changed;
  }
  const snapS = t => { if (!snap || !words.length) return t; const w = words.reduce((a, b) => Math.abs(b.s - t) < Math.abs(a.s - t) ? b : a); return Math.abs(w.s - t) < 1.2 ? Math.max(0, w.s - 0.05) : t; };
  const snapE = t => { if (!snap || !words.length) return t; const w = words.reduce((a, b) => Math.abs(b.e - t) < Math.abs(a.e - t) ? b : a); return Math.abs(w.e - t) < 1.2 ? w.e + 0.15 : t; };
  const setS = t => { start = Math.max(0, Math.min(t, end - 3)); };
  const setE = t => { end = Math.min(total, Math.max(t, start + 3)); };
  const seek = t => { v.currentTime = Math.max(0, Math.min(total, t)); draw(); };
  const edge = () => { if (win && (start < win.a + 0.5 || end > win.b - 0.5)) load(); else draw(); };
  const px = e => (e.clientX - cv.getBoundingClientRect().left) * (cv.width / cv.clientWidth);

  cv.onpointerdown = e => {
    if (!win) return;
    box.focus({preventScroll: true});
    const x = px(e), tol = 10 * (window.devicePixelRatio || 1);
    drag = Math.abs(x - X(start)) < tol ? "s" : Math.abs(x - X(end)) < tol ? "e" : "p";
    cv.setPointerCapture(e.pointerId); cv.onpointermove(e);
  };
  cv.onpointermove = e => {
    if (!win) return;
    const x = px(e), tol = 10 * (window.devicePixelRatio || 1);
    if (!drag) { cv.style.cursor = Math.abs(x - X(start)) < tol || Math.abs(x - X(end)) < tol ? "ew-resize" : "pointer"; return; }
    const t = T(x);
    if (drag === "s") { setS(snapS(t)); seek(start); }
    else if (drag === "e") { setE(snapE(t)); seek(end); }
    else seek(t);
  };
  cv.onpointerup = () => { if (drag && drag !== "p") edge(); drag = null; };
  cv.addEventListener("wheel", e => {
    e.preventDefault();
    const t = win ? T(px(e)) : (start + end) / 2;
    span = Math.max(6, Math.min(total, span * (e.deltaY > 0 ? 1.25 : 0.8)));
    clearTimeout(cv._z); cv._z = setTimeout(() => load(t), 120);
  }, {passive: false});
  $$("[data-z]", box).forEach(b => b.onclick = () => { span = Math.max(6, Math.min(total, span * +b.dataset.z)); load(v.currentTime || (start + end) / 2); });
  $$("[data-n]", box).forEach(b => b.onclick = () => {
    const [k, val] = b.dataset.n.split(":"); k === "s" ? (setS(start + +val), seek(start)) : (setE(end + +val), seek(end)); edge();
  });
  $("#tl-in").onclick = () => { setS(v.currentTime); edge(); };
  $("#tl-out").onclick = () => { setE(v.currentTime); edge(); };
  $("#tr-snap").onchange = e => { snap = e.target.checked; };
  $("#tr-reset").onclick = () => { start = c.start; end = c.end; seek(start); load(); };

  // lecture
  const playSel = () => { stopAt = end; v.currentTime = start; v.play().catch(() => toast("Lecture impossible pour ce format de vidéo.", true)); };
  const toggle = () => { if (!v.paused) v.pause(); else if (v.currentTime >= start && v.currentTime < end - 0.2) { stopAt = end; v.play(); } else playSel(); };
  $("#tl-play").onclick = () => v.paused ? playSel() : v.pause();
  v.onclick = toggle;
  let raf = null;
  const tick = () => { if (stopAt != null && v.currentTime >= stopAt) { v.pause(); v.currentTime = stopAt; } draw(); if (!v.paused) raf = requestAnimationFrame(tick); };
  v.onplay = () => { $("#tl-play").innerHTML = `${ic("x")}Pause`; cancelAnimationFrame(raf); raf = requestAnimationFrame(tick); };
  v.onpause = () => { stopAt = null; $("#tl-play") && ($("#tl-play").innerHTML = `${ic("film")}Lire la sélection`); draw(); };
  v.onseeked = draw;
  v.onloadedmetadata = () => { if (Math.abs(v.currentTime - start) > 0.5) v.currentTime = start; };

  // raccourcis clavier (quand la timeline a le focus)
  box.addEventListener("keydown", e => {
    if (e.target.matches("input, textarea, select")) return;
    const k = e.key.toLowerCase(), st = e.shiftKey ? 1 : 0.1;
    if (k === " ") { e.preventDefault(); toggle(); }
    else if (k === "i") { setS(v.currentTime); edge(); }
    else if (k === "o") { setE(v.currentTime); edge(); }
    else if (k === "arrowleft") { e.preventDefault(); seek(v.currentTime - st); }
    else if (k === "arrowright") { e.preventDefault(); seek(v.currentTime + st); }
  });

  $("#tr-apply").onclick = async () => {
    try {
      await api("/api/clips/" + c.id, {method: "PATCH", json: {start: +start.toFixed(2), end: +end.toFixed(2)}});
      v.pause(); toast("Découpage appliqué. Nouveau rendu en cours…"); closeSheet(); route();
    } catch (e) { toast(e.message, true); }
  };
  new ResizeObserver(() => draw()).observe(cv);
  const stopVid = new MutationObserver(() => { if (!$("#sheet").classList.contains("open")) { v.pause(); stopVid.disconnect(); } });
  stopVid.observe($("#sheet"), {attributes: true, attributeFilter: ["class"]});
  load().catch(() => { box.innerHTML = `<h3>Découpage</h3><p class="note">Timeline indisponible pour ce clip.</p>`; });
}

async function slotHints(c) {
  const sel = $("#p-acc"), when = $("#p-when"); if (!sel || !when) return;
  const wrap = document.createElement("div"); wrap.className = "slot-hints";
  when.closest(".row").after(wrap);
  const upd = async () => {
    const b = await api(`/api/best-hours?account=${sel.value}`).catch(() => null);
    if (!b) return;
    wrap.innerHTML = b.enough
      ? `<span class="note">Créneaux qui marchent le mieux pour ce compte :</span>${b.suggested.map(h => `<button type="button" class="chip" data-h="${h}">${h} h</button>`).join("")}`
      : `<span class="note">Créneaux conseillés : disponibles après 5 clips publiés avec des stats (${b.n} pour l'instant).</span>`;
    $$("[data-h]", wrap).forEach(x => x.onclick = () => {
      const d = new Date(); d.setMinutes(0, 0, 0); d.setHours(+x.dataset.h);
      if (d.getTime() < Date.now() + 10 * 60000) d.setDate(d.getDate() + 1);
      when.value = localInput(d); when.dispatchEvent(new Event("input"));
    });
  };
  sel.addEventListener("change", upd); upd();
}

/* ================= ajouter un clip à la main ================= */
FX.addClip = async s => {
  const d = fxDialog(`<form method="dialog" class="sd wide">
    <h2>Ajouter un clip · ${esc(s.name)}</h2>
    <p class="note">Clique sur la phrase de <b>début</b>, puis sur celle de <b>fin</b>. Tu pourras affiner ensuite au dixième de seconde dans le clip.</p>
    <input class="input" id="ac-q" type="search" placeholder="Chercher un mot dans la transcription…" aria-label="Chercher dans la transcription">
    <div class="tr-list" id="ac-list"><div class="skel" style="height:200px"></div></div>
    <div class="ac-sel" id="ac-sel">Aucune sélection</div>
    <label class="field">Titre (facultatif)<input class="input" id="ac-title" maxlength="90" placeholder="${S.state.configured.gemini ? "Vide : Gemini propose 3 titres" : "Titre affiché en haut"}"></label>
    <div class="row"><button class="btn primary" id="ac-go" disabled>${ic("plus")}Créer le clip</button><button class="btn ghost" value="cancel" style="margin-left:auto">Fermer</button></div>
  </form>`, "wide");
  let segs = [], a = null, b = null;
  try { segs = await api(`/api/sources/${s.id}/transcript`); } catch (e) { $("#ac-list").innerHTML = `<p class="note err">${esc(e.message)}</p>`; return; }
  const sel = () => {
    if (a == null) return $("#ac-sel").textContent = "Aucune sélection";
    const st = segs[Math.min(a, b ?? a)].s, en = segs[Math.max(a, b ?? a)].e, len = en - st;
    $("#ac-sel").innerHTML = `${dur(st)} → ${dur(en)} · <b class="${len < 3 || len > 180 ? "err" : ""}">${Math.round(len)} s</b>${b == null ? " · clique sur la phrase de fin" : ""}${len > 180 ? " (3 min max)" : ""}`;
    $("#ac-go").disabled = b == null || len < 3 || len > 180;
  };
  const list = q => {
    const ql = q.trim().toLowerCase();
    $("#ac-list").innerHTML = segs.map((g, i) => (!ql || g.t.toLowerCase().includes(ql)) ? `<button type="button" class="tr-seg" data-i="${i}">
      <span class="tr-time">${dur(g.s)}</span><span>${esc(g.t)}</span></button>` : "").join("") || `<p class="note">Aucune phrase ne contient « ${esc(q)} ».</p>`;
    mark();
    $$(".tr-seg", d).forEach(x => x.onclick = () => {
      const i = +x.dataset.i;
      if (a == null || b != null) { a = i; b = null; } else b = i;
      mark(); sel();
    });
  };
  const mark = () => $$(".tr-seg", d).forEach(x => {
    const i = +x.dataset.i, lo = Math.min(a ?? -1, b ?? a ?? -1), hi = Math.max(a ?? -1, b ?? a ?? -1);
    x.classList.toggle("in", a != null && i >= lo && i <= hi);
  });
  $("#ac-q").oninput = e => list(e.target.value);
  list("");
  $("#ac-go").onclick = async e => {
    e.preventDefault();
    const st = segs[Math.min(a, b)].s, en = segs[Math.max(a, b)].e;
    const btn = $("#ac-go"); btn.disabled = true; btn.innerHTML = `${ic("refresh", "spin")}Création…`;
    try {
      await api(`/api/sources/${s.id}/clips`, {method: "POST", json: {start: Math.max(0, st - 0.1), end: en + 0.2, title: $("#ac-title").value}});
      d.close(); toast("Clip créé : rendu en cours…"); route();
    } catch (err) { toast(err.message, true); btn.disabled = false; btn.innerHTML = `${ic("plus")}Créer le clip`; }
  };
};

/* ================= programmer toute une vidéo ================= */
FX.scheduleSource = async (s, clips) => {
  if (!S.accounts.some(a => a.platform !== "tiktok")) { toast("Programmer en série marche pour YouTube, Instagram et Facebook. TikTok : un clip à la fois via TikTok Studio.", true); return; }
  const tomorrow = new Date(Date.now() + 86400000);
  const d = fxDialog(`<form method="dialog" class="sd">
    <h2>Programmer · ${esc(s.name)}</h2>
    <p class="note">${clips.length} clip${clips.length > 1 ? "s" : ""}, publiés du meilleur potentiel au moins bon. Ceux déjà publiés ou programmés sur ce compte sont ignorés.</p>
    <p class="note">TikTok n'est pas ici : il passe uniquement par TikTok Studio, clip par clip (fiche du clip → « Envoyer dans TikTok Studio »).</p>
    <div class="row"><label class="field">Compte<select class="input" id="sc-acc">${S.accounts.filter(a => a.platform !== "tiktok").map(a =>
      `<option value="${a.id}">${esc(a.name)} · ${PLAT[a.platform]}</option>`).join("")}</select></label>
      <label class="field">À partir du<input class="input" id="sc-day" type="date" value="${dayInput(tomorrow)}"></label>
      <label class="field">Par jour<select class="input" id="sc-n"><option value="1">1 clip</option><option value="2" selected>2 clips</option><option value="3">3 clips</option></select></label></div>
    <div class="field">Heures de publication<div class="hours" id="sc-hours"></div><small id="sc-hint"></small></div>
    <div id="sc-opts"></div>
    <div class="row"><button class="btn primary" id="sc-go">${ic("send")}Programmer</button><button class="btn ghost" value="cancel" style="margin-left:auto">Fermer</button></div>
  </form>`);
  let picked = new Set([12, 18]);
  const drawHours = best => {
    $("#sc-hours").innerHTML = Array.from({length: 17}, (_, i) => i + 7).map(h =>
      `<button type="button" class="chip ${picked.has(h) ? "on" : ""} ${best.includes(h) ? "best" : ""}" data-h="${h}" title="${best.includes(h) ? "Conseillé d'après tes stats" : ""}">${h} h</button>`).join("");
    $$("[data-h]", d).forEach(b => b.onclick = () => { const h = +b.dataset.h; picked.has(h) ? picked.delete(h) : picked.add(h); drawHours(best); });
  };
  const upd = async () => {
    const acc = accById(+$("#sc-acc").value);
    const b = await api(`/api/best-hours?account=${acc.id}`).catch(() => ({enough: false, n: 0, suggested: []}));
    if (b.enough && b.suggested.length) picked = new Set(b.suggested.slice(0, 3));
    $("#sc-hint").textContent = b.enough ? "Les heures soulignées ont donné le plus de vues sur ce compte." : `Pas encore assez de publications avec des stats pour conseiller des heures (${b.n}/5) : choisis les tiennes.`;
    drawHours(b.suggested || []);
    $("#sc-opts").innerHTML = ["instagram", "facebook"].includes(acc.platform)
      ? `<p class="note">Publiés en Reels, visibles par tout le monde.</p>`
      : acc.platform === "youtube"
      ? `<label class="field">Visibilité<select class="input" id="sc-priv"><option value="public">Publique</option><option value="unlisted">Non répertoriée</option><option value="private">Privée</option></select></label>`
      : `<label class="field">Mode TikTok<select class="input" id="sc-mode"><option value="inbox">Brouillon dans l'app TikTok</option><option value="direct">Publication directe (privée tant que l'app n'est pas auditée)</option></select></label>`;
  };
  $("#sc-acc").onchange = upd; upd();
  $("#sc-go").onclick = async e => {
    e.preventDefault();
    if (!picked.size) return toast("Choisis au moins une heure.", true);
    const n = +$("#sc-n").value;
    try {
      const r = await api(`/api/sources/${s.id}/schedule`, {method: "POST", json: {account_id: +$("#sc-acc").value, start: $("#sc-day").value,
        per_day: n, hours: [...picked].sort((a, b) => a - b), privacy: $("#sc-priv")?.value || null, mode: $("#sc-mode")?.value || null}});
      d.close();
      toast(r.count ? `${r.count} publication${r.count > 1 ? "s" : ""} programmée${r.count > 1 ? "s" : ""}.` : "Rien à programmer : tous les clips le sont déjà sur ce compte.");
      if (r.count) location.hash = "#/publications?view=cal";
    } catch (err) { toast(err.message, true); }
  };
};

/* ================= publications : calendrier ================= */
const viewToggle = cal => `<div class="seg" role="group" aria-label="Affichage"><button data-pv="list" aria-pressed="${!cal}">Liste</button><button data-pv="cal" aria-pressed="${cal}">Calendrier</button></div>`;
const bindToggle = () => $$("[data-pv]").forEach(b => b.onclick = () => location.hash = "#/publications" + (b.dataset.pv === "cal" ? "?view=cal" : ""));
const origPublications = VIEWS.publications;
VIEWS.publications = async view => {
  if (S.params.get("view") !== "cal") {
    await origPublications(view);
    $(".head-actions", view)?.insertAdjacentHTML("afterbegin", viewToggle(false));
    return bindToggle();
  }
  const off = +(S.params.get("w") || 0);
  const all = await api("/api/publications");
  const mon = new Date(); mon.setHours(0, 0, 0, 0); mon.setDate(mon.getDate() - (mon.getDay() + 6) % 7 + off * 7);
  const days = Array.from({length: 7}, (_, i) => new Date(mon.getTime() + i * 86400000));
  const at = p => (p.status === "scheduled" ? p.scheduled_at : p.published_at || p.scheduled_at || p.created_at) * 1000;
  const today = new Date().toDateString();
  view.innerHTML = `
    <div class="page-head"><div><h1>Publications</h1><p>Semaine du ${days[0].toLocaleDateString("fr-FR", {day: "numeric", month: "long"})} au ${days[6].toLocaleDateString("fr-FR", {day: "numeric", month: "long", year: "numeric"})}</p></div>
      <div class="head-actions">${viewToggle(true)}
        <div class="seg" role="group" aria-label="Semaine"><button data-w="${off - 1}" aria-label="Semaine précédente">‹</button><button data-w="0">Aujourd'hui</button><button data-w="${off + 1}" aria-label="Semaine suivante">›</button></div></div></div>
    <div class="cal">${days.map(dd => {
      const items = all.filter(p => new Date(at(p)).toDateString() === dd.toDateString()).sort((a, b) => at(a) - at(b));
      return `<section class="cal-day ${dd.toDateString() === today ? "today" : ""}" aria-label="${dd.toLocaleDateString("fr-FR", {weekday: "long", day: "numeric"})}">
        <h3>${dd.toLocaleDateString("fr-FR", {weekday: "short"})} <span>${dd.getDate()}</span></h3>
        ${items.map(p => `<article class="cal-item ${p.status}">
          <div class="cal-top"><span>${new Date(at(p)).toLocaleTimeString("fr-FR", {hour: "2-digit", minute: "2-digit"})}</span>${LOGO[p.platform] || ""}</div>
          <a href="#/bibliotheque?clip=${p.clip_id}">${esc(p.title)}</a>
          <div class="cal-bot"><span class="muted">${esc(p.account)}</span>${p.status === "scheduled" ? `<button class="chip ghost" data-move="${p.id}" data-at="${at(p)}">Déplacer</button>` : pubStatus(p)}</div>
        </article>`).join("") || `<p class="cal-empty">—</p>`}
      </section>`;
    }).join("")}</div>`;
  bindToggle();
  $$("[data-w]").forEach(b => b.onclick = () => location.hash = `#/publications?view=cal&w=${b.dataset.w}`);
  $$("[data-move]").forEach(b => b.onclick = () => {
    const d = fxDialog(`<form method="dialog" class="sd"><h2>Déplacer la publication</h2>
      <label class="field">Nouvelle date<input class="input" type="datetime-local" id="mv-when" value="${localInput(new Date(+b.dataset.at))}"></label>
      <div class="row"><button class="btn primary" id="mv-go">Déplacer</button><button class="btn ghost" value="cancel" style="margin-left:auto">Annuler</button></div></form>`);
    $("#mv-go").onclick = async e => {
      e.preventDefault();
      try { await api(`/api/publications/${b.dataset.move}`, {method: "PATCH", json: {when: $("#mv-when").value}}); d.close(); toast("Publication déplacée."); route(); }
      catch (err) { toast(err.message, true); }
    };
  });
};

/* ================= statistiques : ce qui marche, clips qui décollent ================= */
const origStats = VIEWS.stats;
VIEWS.stats = async view => {
  await origStats(view);
  $(".head-actions", view)?.insertAdjacentHTML("afterbegin", `<a class="btn ghost" href="/api/export/stats.csv" download>${ic("download")}Exporter (CSV)</a>`);
  const acc = S.params.get("account") || 0;
  const ins = await api(`/api/insights?account=${acc}`).catch(() => null);
  if (!ins || !S.accounts.length) return;
  const sec = document.createElement("div");
  sec.innerHTML = `
    ${ins.trending.length ? `<h2 class="section-title">Clips qui décollent</h2><div class="panel"><table class="t"><tbody>
      ${ins.trending.map(t => `<tr><td><a class="row-link" href="#/bibliotheque?clip=${t.clip_id}">${esc(t.title)}</a></td><td>${LOGO[t.platform] || ""} ${esc(t.account)}</td>
        <td class="num"><b>+${nf.format(t.gain)}</b> vues en 24 h</td><td class="num">${t.url ? `<a class="btn sm ghost" href="${esc(t.url)}" target="_blank" rel="noopener">${ic("ext")}</a>` : ""}</td></tr>`).join("")}
    </tbody></table></div>` : ""}
    <h2 class="section-title">Ce qui marche</h2>
    ${ins.enough ? `<div class="insights">${ins.groups.filter(g => g.rows.length).map(g => {
      const max = Math.max(1, ...g.rows.map(r => r.median));
      return `<div class="panel"><div class="panel-head"><h3>${esc(g.name)}</h3><span>vues médianes</span></div>
        ${g.rows.map(r => `<div class="ins-row"><span>${esc(r.label)} <span class="muted">· ${r.n} clip${r.n > 1 ? "s" : ""}</span></span>
          <span class="ins-bar"><i style="width:${r.median / max * 100}%"></i></span><b>${nf.format(r.median)}</b></div>`).join("")}</div>`;
    }).join("")}</div>
    <p class="note" style="margin-top:10px">Basé sur ${ins.n} clips publiés. Médiane = valeur du milieu, moins sensible à un clip exceptionnel. Avec peu de clips par case, prends ces tendances avec prudence.</p>`
    : `<div class="empty"><h3>Pas encore assez de données</h3><p>Les comparaisons (durée, type de titre, montage, heure de mise en ligne) apparaissent à partir de 5 clips publiés avec des stats. Pour l'instant : ${ins.n}.</p></div>`}`;
  view.append(sec);
  // comparatif par compte (seulement sur la vue « tous les comptes »)
  if (+acc) return;
  const cmp = (await api("/api/insights/accounts").catch(() => [])).filter(a => a.n);
  if (cmp.length < 2) return;
  const cell = x => x ? `${esc(x.label)} <span class="muted">· ${nf.format(x.median)} vues (${x.n})</span>` : `<span class="muted">pas assez de clips</span>`;
  const cmpEl = document.createElement("div");
  cmpEl.innerHTML = `<h2 class="section-title">Comparatif par compte</h2>
    <div class="panel" style="overflow-x:auto"><table class="t cmp"><thead><tr><th>Compte</th><th class="num">Clips</th><th class="num">Vues médianes</th><th class="num">Likes / vues</th>
      <th>Meilleure durée</th><th>Meilleur type de titre</th><th>Meilleur créneau</th></tr></thead><tbody>
      ${cmp.map(a => `<tr><td>${LOGO[a.platform] || ""} <b>${esc(a.name)}</b></td><td class="num">${a.n}</td><td class="num"><b>${nf.format(a.median)}</b></td>
        <td class="num">${a.like_rate == null ? "—" : String(a.like_rate).replace(".", ",") + " %"}</td>
        <td>${cell(a.duration)}</td><td>${cell(a.title)}</td><td>${cell(a.hour)}</td></tr>`).join("")}
    </tbody></table></div>
    <p class="note" style="margin-top:10px">Une case s'affiche quand au moins 2 groupes ont chacun 2 clips. Quand tu choisis un compte dans Créer, Gemini reçoit ce qui marche sur ce compte (durée, type de titre, meilleurs titres) pour choisir et titrer les clips.</p>`;
  view.append(cmpEl);
};

/* ================= réglages : notifications, stockage, export, sauvegarde ================= */
const origReglages = VIEWS.reglages;
VIEWS.reglages = async view => {
  await origReglages(view);
  view.insertAdjacentHTML("beforeend", `
    <h2 class="section-title">Notifications</h2><div class="box" id="fx-notif" style="max-width:720px"><div class="skel" style="height:80px"></div></div>
    <h2 class="section-title">Extension TikTok Studio</h2><div class="box" style="max-width:720px">
      <h3>Dépose le clip et sa légende tout seuls dans TikTok Studio ${document.documentElement.dataset.cmExt === "1" ? '<span class="status live" style="margin-left:6px">Installée</span>' : ""}</h3>
      <p class="note">Avec le bouton « Programmer via TikTok Studio » d'un clip : TikTok Studio s'ouvre, le clip et la légende sont déposés automatiquement. Tu choisis l'heure et tu valides toi-même. À installer une fois, sur le PC où tourne ClipMaker, dans Opera, Chrome ou Edge.</p>
      <ol class="guide">
        <li><span>Ouvre la page des extensions : <code>opera://extensions</code> (Opera), <code>chrome://extensions</code> (Chrome) ou <code>edge://extensions</code> (Edge), en la copiant dans la barre d'adresse.</span></li>
        <li><span>Active le <b>Mode développeur</b> (interrupteur en haut à droite).</span></li>
        <li><span>Clique <b>Charger l'extension non empaquetée</b> et choisis le dossier <span class="copy" data-copy="(dossier ClipMaker)\\extension" title="Copier">(dossier ClipMaker)\\extension</span></span></li>
        <li><span>Recharge ClipMaker (F5) : « Installée » apparaît ici.</span></li></ol></div>
    <h2 class="section-title">Adresse par mail</h2><div class="box" id="fx-mail" style="max-width:720px"><div class="skel" style="height:80px"></div></div>
    <h2 class="section-title">Bilan de la semaine</h2><div class="box" id="fx-report" style="max-width:720px"><div class="skel" style="height:60px"></div></div>
    <h2 class="section-title">Espace disque</h2><div class="box" id="fx-store"><div class="skel" style="height:80px"></div></div>
    <h2 class="section-title">Export et sauvegarde</h2><div class="box" id="fx-backup" style="max-width:720px"><div class="skel" style="height:80px"></div></div>`);
  notifPanel(); mailPanel(); FX.reportPanel?.(); storagePanel(); backupPanel();
};

async function mailPanel() {
  const el = $("#fx-mail"); if (!el) return;
  let m;
  try { m = await api("/api/mail"); } catch { el.innerHTML = `<p class="note">Réglable uniquement depuis le PC où tourne ClipMaker.</p>`; return; }
  const last = m.last_sent ? new Date(parseFloat(m.last_sent) * 1000).toLocaleString("fr-FR", {dateStyle: "short", timeStyle: "short"}) : "";
  el.innerHTML = `
    <h3>Reçois la nouvelle adresse d'accès à distance par mail à chaque changement</h3>
    <p class="note">Le mail part de ton Gmail vers lui-même et est mis à la corbeille automatiquement après 24 h. Seuls ces mails-là sont touchés.</p>
    <ol class="guide">
      <li><span>Active la <b>validation en deux étapes</b> sur ton compte Google si ce n'est pas déjà fait.</span></li>
      <li><span>Ouvre <a href="https://myaccount.google.com/apppasswords" target="_blank" rel="noopener">myaccount.google.com/apppasswords</a>, crée un mot de passe nommé « ClipMaker » et copie les 16 lettres.</span></li>
      <li><span>Colle-les ci-dessous avec ton adresse Gmail, enregistre, puis envoie un test.</span></li></ol>
    <div class="row" style="gap:12px;align-items:flex-end">
      <label class="field" style="flex:1 1 220px">Adresse Gmail<input id="ml-addr" type="email" value="${esc(m.address)}" placeholder="toi@gmail.com" autocomplete="off"></label>
      <label class="field" style="flex:1 1 200px">Mot de passe d'application<input id="ml-pw" type="password" placeholder="${m.has_password ? "déjà enregistré" : "16 lettres"}" autocomplete="new-password"></label>
      <button class="btn sm" id="ml-save">Enregistrer</button></div>
    <div class="row"><label class="check"><input type="checkbox" id="ml-on" ${m.on ? "checked" : ""} ${m.address && m.has_password ? "" : "disabled"}><b>Envoyer la nouvelle adresse par mail</b></label>
      ${m.address && m.has_password ? `<button class="btn sm ghost" id="ml-test">Envoyer un test</button>` : ""}</div>
    ${last ? `<p class="note">Dernier envoi : ${last}</p>` : ""}
    ${m.last_error ? `<p class="note" style="color:var(--danger,#ff6b6b)">${esc(m.last_error)}</p>` : ""}`;
  $("#ml-save").onclick = async () => {
    try { await api("/api/mail", {method: "POST", json: {address: $("#ml-addr").value, password: $("#ml-pw").value}}); toast("Enregistré."); mailPanel(); }
    catch (err) { toast(err.message, true); }
  };
  $("#ml-on").onchange = async e => { await api("/api/mail", {method: "POST", json: {on: e.target.checked}}); if (e.target.checked) toast("L'adresse actuelle part dans les 30 secondes."); mailPanel(); };
  $("#ml-test")?.addEventListener("click", async e => {
    e.target.disabled = true;
    try { await api("/api/mail/test", {method: "POST"}); toast("Mail de test envoyé : regarde ta boîte Gmail."); }
    catch (err) { toast(err.message, true); }
    e.target.disabled = false;
  });
}

async function notifPanel() {
  const el = $("#fx-notif"); if (!el) return;
  let n;
  try { n = await api("/api/notify"); } catch { el.innerHTML = `<p class="note">Réglable uniquement depuis le PC où tourne ClipMaker.</p>`; return; }
  const perm = "Notification" in window ? Notification.permission : "unsupported";
  const link = n.topic ? `https://ntfy.sh/${n.topic}` : "";
  el.innerHTML = `
    <h3>Prévenu quand des clips sont prêts, publiés, en échec, ou quand un clip décolle</h3>
    <div class="row"><span><b>Sur cet ordinateur</b> <span class="muted">· ${perm === "granted" ? "activées" : perm === "denied" ? "bloquées par le navigateur" : perm === "unsupported" ? "non prises en charge" : "pas encore activées"}</span></span>
      ${perm === "default" ? `<button class="btn sm" id="nt-browser">Activer</button>` : ""}</div>
    <div class="row"><label class="check"><input type="checkbox" id="nt-on" ${n.on ? "checked" : ""}><b>Sur ton téléphone</b>&nbsp;avec l'app gratuite ntfy</label></div>
    ${n.on && n.topic ? `<div class="row" style="flex-wrap:nowrap;align-items:flex-start;gap:16px">
        <img src="/api/qr?text=${encodeURIComponent(link)}" width="120" height="120" alt="QR code du sujet ntfy" style="border-radius:6px;background:#fff">
        <ol class="guide"><li><span>Installe <b>ntfy</b> (App Store ou Google Play).</span></li>
          <li><span>Dans l'app : <b>+</b> → s'abonner au sujet <span class="copy" data-copy="${esc(n.topic)}" title="Copier">${esc(n.topic)}</span> (ou scanne le QR code).</span></li>
          <li><span><button class="btn sm" id="nt-test">Envoyer un test</button></span></li></ol></div>
      <p class="note">Les messages (titre du clip, compte) passent par le service public ntfy.sh. Le sujet est secret : ne le partage pas. <button class="chip ghost" id="nt-new">Changer de sujet</button></p>` : ""}`;
  $("#nt-browser")?.addEventListener("click", async () => { await Notification.requestPermission(); notifPanel(); });
  $("#nt-on").onchange = async e => { await api("/api/notify", {method: "POST", json: {on: e.target.checked}}); notifPanel(); };
  $("#nt-test")?.addEventListener("click", async () => { try { await api("/api/notify/test", {method: "POST"}); toast("Test envoyé : regarde ton téléphone."); } catch (err) { toast(err.message, true); } });
  $("#nt-new")?.addEventListener("click", async () => { if (confirm("Créer un nouveau sujet ? Il faudra te réabonner dans l'app ntfy.")) { await api("/api/notify", {method: "POST", json: {regenerate: true}}); notifPanel(); } });
  $$("[data-copy]", el).forEach(x => x.onclick = async () => { await navigator.clipboard.writeText(x.dataset.copy); toast("Sujet copié."); });
}

async function storagePanel() {
  const el = $("#fx-store"); if (!el) return;
  const s = await api("/api/storage");
  el.innerHTML = `
    <div class="row" style="justify-content:space-between"><span>ClipMaker occupe <b>${fmtSize(s.total)}</b>${s.backups ? ` (+ ${fmtSize(s.backups)} de sauvegardes)` : ""} · il reste <b>${fmtSize(s.disk_free)}</b> sur le disque</span>
      <label class="field" style="flex:0 0 auto">Supprimer automatiquement les vidéos d'origine
        <select class="input" id="st-auto"><option value="0">Jamais</option>${[7, 14, 30, 60].map(d => `<option value="${d}" ${s.auto_days === d ? "selected" : ""}>après ${d} jours</option>`).join("")}</select></label></div>
    ${s.sources.length ? `<div class="table-wrap"><table class="t"><thead><tr><th>Vidéo</th><th class="num">Vidéo d'origine</th><th class="num">Clips</th><th class="num">Autres</th><th></th></tr></thead><tbody>
      ${s.sources.map(r => `<tr><td>${esc(r.name)}<div class="muted" style="font-size:12px">${new Date(r.created_at * 1000).toLocaleDateString("fr-FR")}</div></td>
        <td class="num">${r.source_deleted ? '<span class="muted">supprimée</span>' : fmtSize(r.source)}</td><td class="num">${fmtSize(r.clips)}</td><td class="num">${fmtSize(r.other)}</td>
        <td class="num">${!r.source_deleted && r.source ? `<button class="btn sm ghost danger" data-purge="${r.id}">Supprimer l'original</button>` : ""}</td></tr>`).join("")}
    </tbody></table></div>` : `<p class="note">Aucune vidéo.</p>`}
    <p class="note">Supprimer l'original libère la plus grosse partie de la place. Les clips, leurs textes et leurs stats restent, mais on ne peut plus changer le découpage, le style ou le montage de ces clips, ni en créer d'autres.</p>`;
  $("#st-auto").onchange = async e => { try { await api("/api/storage/auto", {method: "POST", json: {days: +e.target.value}}); toast("Réglage enregistré."); } catch (err) { toast(err.message, true); } };
  $$("[data-purge]", el).forEach(b => b.onclick = async () => {
    if (!confirm("Supprimer définitivement la vidéo d'origine de ce PC ? Les clips déjà rendus restent. Cette action est irréversible.")) return;
    try { await api(`/api/sources/${b.dataset.purge}/purge`, {method: "POST"}); toast("Vidéo d'origine supprimée."); storagePanel(); } catch (err) { toast(err.message, true); }
  });
}

async function backupPanel() {
  const el = $("#fx-backup"); if (!el) return;
  let list = [];
  try { list = await api("/api/backups"); } catch { el.innerHTML = `<p class="note">Réservé au PC où tourne ClipMaker.</p>`; return; }
  el.innerHTML = `
    <div class="row"><a class="btn" href="/api/export/all" download>${ic("download")}Tous les clips + légendes (ZIP)</a>
      <a class="btn" href="/api/export/stats.csv" download>${ic("download")}Statistiques (CSV)</a></div>
    <div class="row" style="justify-content:space-between"><span><b>Sauvegardes de la base</b> <span class="muted">· une automatique par jour, les 7 dernières sont gardées</span></span>
      <button class="btn sm" id="bk-now">Sauvegarder maintenant</button></div>
    ${list.length ? `<div class="bk-list">${list.slice(0, 10).map(b => `<div class="pub-item"><span>${esc(b.name)}</span><span class="row"><span class="muted">${fmtSize(b.size)}</span>
      <a class="btn sm ghost" href="/api/backups/${encodeURIComponent(b.name)}" download>${ic("download")}</a></span></div>`).join("")}</div>` : ""}
    <p class="note">La base contient tes réglages, comptes connectés, publications et stats (pas les vidéos). Elle contient aussi tes identifiants Google/TikTok : garde les sauvegardes privées. Pour restaurer : ferme ClipMaker et remplace <code>clipmaker.db</code> par la sauvegarde.</p>`;
  $("#bk-now").onclick = async () => { try { const r = await api("/api/backups", {method: "POST"}); toast("Sauvegarde créée : " + r.name); backupPanel(); } catch (e) { toast(e.message, true); } };
}

/* ================= notifications dans le navigateur ================= */
let lastEvent = null;
async function pollEvents() {
  try {
    if (lastEvent == null) { lastEvent = (await api("/api/state")).events_last || 0; return; }
    const evs = await api(`/api/events?since=${lastEvent}`);
    for (const e of evs) {
      lastEvent = Math.max(lastEvent, e.id);
      toast(`${e.title} · ${e.body}`, e.kind === "error" || e.kind === "failed");
      if ("Notification" in window && Notification.permission === "granted" && document.hidden) {
        const n = new Notification(e.title, {body: e.body, tag: "clipmaker-" + e.id});
        n.onclick = () => { window.focus(); if ((e.link || "").startsWith("#")) location.hash = e.link; else if (e.link) window.open(e.link, "_blank", "noopener"); };
      }
    }
  } catch {}
}
pollEvents(); setInterval(pollEvents, 15000);

route();

/* ================= Tendances ================= */
VIEWS.tendances = async view => {
  const kind = ["cc", "niche"].includes(S.params.get("kind")) ? S.params.get("kind") : "all", niche = S.params.get("niche") || "", days = +(S.params.get("days") || 60), chan = S.params.get("channel") || "";
  const go = (k, v) => { const p = new URLSearchParams(S.params); v ? p.set(k, v) : p.delete(k); location.hash = "#/tendances?" + p; };
  const r = await api(`/api/trends?kind=${kind}&days=${days}&channel=${encodeURIComponent(chan)}&niche=${encodeURIComponent(niche)}`);
  const st = r.status;
  const ageTxt = v => {
    if (!v.published) return "";
    const d = (Date.now() / 1000 - v.published) / 86400;
    const t = d < 1 ? "aujourd'hui" : d < 2 ? "hier" : `il y a ${Math.round(d)} j`;
    return v.exact ? t : "≈ " + t;
  };
  const pill = v => v.license === "cc" ? `<span class="tr-pill ok">Creative Commons</span>`
    : `<span class="tr-pill ${["authorized", "own"].includes(v.rights) ? "ok" : "warn"}">${esc(r.rights[v.rights] || "Droits à vérifier")}</span>`;
  const card = (v, i) => `<article class="tr-card">
      <a class="tr-thumb" href="${esc(v.url)}" target="_blank" rel="noopener"><img src="${esc(v.thumb)}" alt="" loading="lazy" referrerpolicy="no-referrer"><span class="tr-rank">${i + 1}</span><span class="tr-dur">${dur(v.duration)}</span></a>
      <div class="tr-body"><h3 title="${esc(v.title)}">${esc(v.title)}</h3>
        <div class="tr-meta"><span>${esc(v.channel || "")}</span>${pill(v)}${kind === "niche" && !niche ? `<span class="tr-pill">${esc(v.niche)}</span>` : ""}</div>
        <div class="tr-nums"><b>${num(v.views)}</b> vues${v.per_day != null && kind !== "cc" ? ` · <b>${num(v.per_day)}</b>/jour` : ""}${v.growth ? ` · <span class="tr-up">+${nf.format(v.growth)} en 24 h</span>` : ""}<span class="muted"> · ${ageTxt(v)}</span></div>
        <div class="row tr-act">${v.importable ? `<button class="btn sm primary" data-imp="${esc(v.id)}">${ic("download")}Importer et clipper</button>`
          : `<button class="btn sm" disabled title="Marque la chaîne comme autorisée si tu as l'accord du créateur">${ic("download")}Importer</button>
             <button class="btn sm ghost" data-auth="${esc(v.channel_id)}">J'ai l'autorisation</button>`}
          ${!v.followed && v.license !== "cc" && v.channel_id ? `<button class="btn sm ghost" data-follow="${esc(v.channel_id)}" title="Ajouter aux chaînes suivies">${ic("plus")}Suivre</button>` : ""}
          <a class="btn sm ghost" href="${esc(v.url)}" target="_blank" rel="noopener">${ic("ext")}YouTube</a></div></div></article>`;
  view.innerHTML = `
    <div class="page-head"><div><h1>Tendances</h1><p>${st.on ? `Relevé en cours : ${esc(st.msg)} (${st.done}/${st.total})` : st.last ? `Relevé ${ago(st.last)} · automatique toutes les 3 h` : "Premier relevé à lancer"}</p></div>
      <div class="head-actions"><button class="btn" id="tr-refresh" ${st.on ? "disabled" : ""}>${ic("refresh", st.on ? "spin" : "")}${st.on ? "Relevé en cours…" : "Actualiser"}</button></div></div>
    <div class="filters">
      <div class="seg" role="tablist" aria-label="Type">${[["all", "Chaînes suivies"], ["niche", "Niches"], ["cc", "Libres de droits"]].map(([v, l]) => `<button data-kind="${v}" aria-pressed="${v === kind}">${l}</button>`).join("")}</div>
      ${kind === "all" ? `<div class="seg" role="group" aria-label="Période">${[[7, "7 jours"], [30, "30 jours"], [60, "2 mois"]].map(([d, l]) => `<button data-days="${d}" aria-pressed="${d === days}">${l}</button>`).join("")}</div>
      <select class="input" id="tr-chan" aria-label="Chaîne"><option value="">Toutes les chaînes</option>${r.channels.filter(c => c.id.startsWith("UC")).map(c => `<option value="${esc(c.id)}" ${c.id === chan ? "selected" : ""}>${esc(c.name || c.handle)}</option>`).join("")}</select>` : ""}
      ${kind === "niche" ? `<div class="tr-chips" role="group" aria-label="Niche"><button class="chip ${niche ? "" : "on"}" data-niche="">Toutes</button>${r.niches.map(n => `<button class="chip ${n.name === niche ? "on" : ""}" data-niche="${esc(n.name)}">${esc(n.name)}</button>`).join("")}
        <button class="chip ghost" id="tr-pick">${ic("plus")}Choisir mes niches</button></div>` : ""}
    </div>
    <p class="note" style="margin:-4px 0 16px">${kind === "niche"
      ? "Vidéos longues mises en ligne ce mois-ci dans tes niches, classées par vues par jour. Souvent des chaînes plus petites : « Suivre » les ajoute à ta veille. Importables seulement avec l'accord du créateur."
      : kind === "cc"
      ? "Vidéos publiées sous licence Creative Commons : leur auteur autorise la réutilisation (en le citant). Importables directement. Sujets : " + r.topics.map(esc).join(", ") + ` · <a href="#" id="tr-topics">modifier</a>`
      : "Classées par vues par jour depuis leur sortie : ce qui démarre le plus fort en premier. Seules les chaînes dont tu as l'autorisation (ta chaîne, un client, une campagne de clipping) peuvent être importées."}</p>
    ${r.videos.length ? `<div class="tr-grid">${r.videos.map(card).join("")}</div>`
      : `<div class="empty"><h3>${st.on ? "Relevé en cours…" : "Rien pour l'instant"}</h3><p>${st.on ? "Les vidéos apparaissent dès que chaque chaîne est relevée." : "Clique « Actualiser » pour relever les chaînes suivies."}</p></div>`}
    ${kind === "all" ? `<details class="more panel" style="margin-top:24px" ${S.params.get("chans") ? "open" : ""}><summary><b>Chaînes suivies (${r.channels.length})</b></summary>
      <div class="row" style="gap:8px;align-items:flex-end;margin:12px 0">
        <label class="field" style="flex:1 1 260px">Ajouter une chaîne<input class="input" id="tr-new" placeholder="https://www.youtube.com/@nom ou @nom" autocomplete="off"></label>
        <label class="field">Droits<select class="input" id="tr-new-r">${Object.entries(r.rights).map(([k, l]) => `<option value="${k}">${l}</option>`).join("")}</select></label>
        <button class="btn primary" id="tr-add">${ic("plus")}Ajouter</button></div>
      <table class="t"><thead><tr><th>Chaîne</th><th class="num">Abonnés</th><th class="num">Vidéos</th><th>Droits</th><th></th></tr></thead><tbody>
      ${r.channels.map(c => `<tr><td><b>${esc(c.name || c.handle)}</b>${c.error ? `<div class="note err">${esc(c.error)}</div>` : !c.id.startsWith("UC") ? `<div class="muted" style="font-size:12px">pas encore relevée</div>` : ""}</td>
        <td class="num">${num(c.followers)}</td><td class="num">${c.videos}</td>
        <td><select class="input sm" data-rights="${esc(c.id)}">${Object.entries(r.rights).map(([k, l]) => `<option value="${k}" ${k === c.rights ? "selected" : ""}>${l}</option>`).join("")}</select></td>
        <td class="num"><button class="btn sm ghost danger" data-rm="${esc(c.id)}" aria-label="Ne plus suivre">${ic("x")}</button></td></tr>`).join("")}
      </tbody></table>
      <p class="note">« Clipping autorisé » : le créateur t'a donné son accord (campagne de clipping, message, mention dans sa description). Sans accord, ses vidéos restent visibles ici pour la veille mais ne peuvent pas être importées.</p></details>` : ""}`;

  $$("[data-kind]").forEach(b => b.onclick = () => go("kind", b.dataset.kind === "all" ? "" : b.dataset.kind));
  $$("[data-niche]").forEach(b => b.onclick = () => go("niche", b.dataset.niche));
  $$("[data-follow]").forEach(b => b.onclick = async () => {
    b.disabled = true; b.innerHTML = `${ic("refresh", "spin")}Ajout…`;
    try { await api("/api/trends/channels", {method: "POST", json: {channel: b.dataset.follow, rights: "unknown"}}); toast("Chaîne ajoutée à ta veille."); route(); }
    catch (e) { toast(e.message, true); b.disabled = false; }
  });
  const pick = $("#tr-pick"); if (pick) pick.onclick = () => nichePicker(r);
  $$("[data-days]").forEach(b => b.onclick = () => go("days", b.dataset.days));
  const ch = $("#tr-chan"); if (ch) ch.onchange = e => go("channel", e.target.value);
  $("#tr-refresh").onclick = async () => { await api("/api/trends/refresh", {method: "POST"}); toast("Relevé lancé (1 à 2 min)."); setTimeout(route, 1500); };
  $$("[data-imp]").forEach(b => b.onclick = async () => {
    const v = r.videos.find(x => x.id === b.dataset.imp);
    b.disabled = true;
    try {
      await api("/api/imports", {method: "POST", json: {url: v.url, title: v.title, n: 5, dmin: 20, dmax: 60, mode: "fit", lang: ""}});
      toast("Import lancé : suis l'avancement dans Créer.");
      b.innerHTML = `${ic("download")}Importée`;
    } catch (e) { toast(e.message, true); b.disabled = false; }
  });
  $$("[data-auth]").forEach(b => b.onclick = async () => {
    const v = r.videos.find(x => x.channel_id === b.dataset.auth);
    if (!confirm(`Confirmes-tu que ${v?.channel || "cette chaîne"} t'autorise à clipper ses vidéos (campagne de clipping, accord écrit…) ?\n\nSans accord, les clips risquent d'être retirés et tes comptes sanctionnés.`)) return;
    await api("/api/trends/channels/" + encodeURIComponent(b.dataset.auth), {method: "PATCH", json: {rights: "authorized"}}); route();
  });
  $$("[data-rights]").forEach(s => s.onchange = async () => {
    await api("/api/trends/channels/" + encodeURIComponent(s.dataset.rights), {method: "PATCH", json: {rights: s.value}}); toast("Droits enregistrés.");
  });
  $$("[data-rm]").forEach(b => b.onclick = async () => {
    if (!confirm("Ne plus suivre cette chaîne ?")) return;
    await api("/api/trends/channels/" + encodeURIComponent(b.dataset.rm), {method: "DELETE"}); go("chans", "1");
  });
  const add = $("#tr-add");
  if (add) add.onclick = async () => {
    const v = $("#tr-new").value.trim(); if (!v) return;
    add.disabled = true; add.innerHTML = `${ic("refresh", "spin")}Relevé…`;
    try { await api("/api/trends/channels", {method: "POST", json: {channel: v, rights: $("#tr-new-r").value}}); toast("Chaîne ajoutée."); go("chans", "1"); }
    catch (e) { toast(e.message, true); add.disabled = false; add.innerHTML = `${ic("plus")}Ajouter`; }
  };
  const tp = $("#tr-topics");
  if (tp) tp.onclick = async e => {
    e.preventDefault();
    const v = prompt("Sujets à chercher (séparés par des virgules) :", r.topics.join(", "));
    if (v == null) return;
    await api("/api/trends/topics", {method: "POST", json: {topics: v.split(",")}}); toast("Sujets enregistrés : ils seront cherchés au prochain relevé."); route();
  };
  if (st.on) poll(() => VIEWS.tendances(view));
};

function nichePicker(r) {
  const on = new Set(r.niches.map(n => n.name));
  const custom = r.niches.filter(n => n.custom);
  const d = fxDialog(`<form method="dialog" class="sd wide"><h2>Mes niches</h2>
    <p class="note">Coche les types de vidéos à surveiller (15 max). Les nouvelles niches sont relevées tout de suite.</p>
    <div class="niche-grid">${r.catalog.map(n => `<label class="check"><input type="checkbox" value="${esc(n)}" ${on.has(n) ? "checked" : ""}>${esc(n)}</label>`).join("")}
      ${custom.map(n => `<label class="check"><input type="checkbox" value="${esc(n.name)}" data-q="${esc(n.queries.join(", "))}" checked>${esc(n.name)} <small class="muted">(perso)</small></label>`).join("")}</div>
    <h4 style="margin:14px 0 6px">Niche perso</h4>
    <div class="row" style="gap:8px;align-items:flex-end">
      <label class="field" style="flex:1 1 160px">Nom<input class="input" id="nc-name" placeholder="ex. Pêche à la carpe"></label>
      <label class="field" style="flex:2 1 220px">Mots-clés YouTube (virgules)<input class="input" id="nc-q" placeholder="pêche carpe, carpodrome"></label></div>
    <div class="row" style="justify-content:flex-end;margin-top:16px"><button class="btn ghost" value="cancel">Annuler</button><button class="btn primary" id="nc-save" value="ok">Enregistrer</button></div></form>`);
  $("#nc-save", d).onclick = async e => {
    e.preventDefault();
    const list = $$(".niche-grid input:checked", d).map(i => i.dataset.q ? {name: i.value, queries: i.dataset.q.split(",").map(s => s.trim())} : {name: i.value});
    const nm = $("#nc-name", d).value.trim();
    if (nm) list.push({name: nm, queries: ($("#nc-q", d).value || nm).split(",").map(s => s.trim()).filter(Boolean)});
    if (list.length > 15) return toast("15 niches maximum.", true);
    try {
      const res = await api("/api/trends/niches", {method: "POST", json: {niches: list}});
      d.close(); toast(res.new.length ? `Relevé de ${res.new.length} nouvelle${res.new.length > 1 ? "s" : ""} niche${res.new.length > 1 ? "s" : ""} en cours…` : "Niches enregistrées.");
      setTimeout(route, 800);
    } catch (err) { toast(err.message, true); }
  };
}