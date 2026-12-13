"use strict";
/* ClipMaker — vérifications avant envoi, « Publier partout », bandeau de mise à jour, bilan de la semaine.
   Chargé après features.js. */

P.check = '<path d="M4 12.5l5 5L20 6.5"/>';
P.alert = '<path d="M12 3l10 18H2z"/><path d="M12 10v5M12 18h.01"/>';

/* ---------- vérifications ---------- */
const checksHtml = list => list.length
  ? `<ul class="checks">${list.map(x => `<li class="${x.level}">${ic(x.level === "error" ? "x" : "alert")}<span>${esc(x.msg)}</span></li>`).join("")}</ul>`
  : `<p class="checks-ok">${ic("check")}Prêt à publier</p>`;

async function runChecks(c, destinations, when, privacy) {
  try { return await api(`/api/clips/${c.id}/checks`, {method: "POST", json: {destinations, when: when || null, privacy: privacy || {}}}); }
  catch { return {}; }
}

/* Avant un envoi : bloque sur une erreur ; un doublon peut être forcé après confirmation.
   Renvoie null (annulé) ou {force}. */
FX.preflight = async (c, dest, when, privacy) => {
  const res = (await runChecks(c, [dest], when, {[dest]: privacy}))[dest] || [];
  const errs = res.filter(x => x.level === "error");
  if (!errs.length) return {force: false};
  const dup = errs.filter(x => /déjà/.test(x.msg));
  if (dup.length === errs.length) return confirm(dup[0].msg + "\n\nLe publier quand même une deuxième fois ?") ? {force: true} : null;
  toast(errs.find(x => !/déjà/.test(x.msg)).msg, true);
  return null;
};

/* Encadré de vérification sous « Publier » pour la destination choisie */
function singleChecks(c) {
  const acc = $("#p-acc"); if (!acc) return;
  if (!$("#p-checks")) $("#p-opts").insertAdjacentHTML("afterend", `<div id="p-checks" class="checks-box"></div>`);
  let t = null;
  const refresh = () => {
    clearTimeout(t);
    t = setTimeout(async () => {
      const v = acc.value; if (!v) return;
      const dest = v.startsWith("studio:") ? v : "acc:" + v;
      const r = await runChecks(c, [dest], $("#p-when").value, {[dest]: $("#p-priv")?.value});
      if ($("#p-checks")) $("#p-checks").innerHTML = checksHtml(r[dest] || []);
    }, 250);
  };
  acc.addEventListener("change", refresh);
  $("#p-when").addEventListener("input", refresh);
  $("#p-opts").addEventListener("change", refresh);
  refresh();
}

/* ---------- Publier partout : une seule publication TikTok (TikTok Studio ouvert sur le PC principal) + les autres comptes ---------- */
function publishAll(c) {
  const box = $("#p-acc")?.closest(".box"); if (!box) return;
  const others = S.accounts.filter(a => a.platform !== "tiktok");  // TikTok : uniquement via TikTok Studio
  const studio = S.studio || [];
  if (!studio.length && !others.length) return;
  box.insertAdjacentHTML("afterend", `
    <div class="box" id="pa-box"><h3>Publier partout</h3>
      <p class="note">Un clic : TikTok (une seule publication, TikTok Studio s'ouvre sur ton PC principal dans le navigateur du compte) puis tes autres comptes, décalés dans le temps. Un compte où ce clip est déjà publié est ignoré.</p>
      ${studio.length ? `<div class="field">TikTok<div class="seg" role="radiogroup" aria-label="Compte TikTok" id="pa-tt">
        <button type="button" data-tt="" aria-pressed="false">Aucun</button>
        ${studio.map((t, i) => `<button type="button" data-tt="${t.id}" aria-pressed="${i === 0}">${esc(t.name)} · ${esc(t.browser)}</button>`).join("")}</div></div>` : ""}
      ${others.length ? `<div class="field">Autres comptes<div class="pa-accs">${others.map(a =>
        `<label class="check"><input type="checkbox" data-pa="${a.id}" checked>${LOGO[a.platform] || ""}${esc(a.name)} · ${PLAT[a.platform]}</label>`).join("")}</div></div>` : ""}
      <div class="row"><label class="field">À partir de<input class="input" id="pa-when" type="datetime-local"><small>Vide = maintenant</small></label>
        <label class="field">Écart entre les comptes<select class="input" id="pa-gap">
          ${[[0, "Aucun (tous en même temps)"], [15, "15 min"], [30, "30 min"], [60, "1 h"], [120, "2 h"], [240, "4 h"]].map(([v, l]) =>
            `<option value="${v}" ${v === 30 ? "selected" : ""}>${l}</option>`).join("")}</select></label>
        <label class="field">Visibilité<select class="input" id="pa-priv"><option value="public">Tout le monde</option><option value="friends">Amis (TikTok)</option><option value="self">Moi uniquement</option></select></label></div>
      <div id="pa-plan"></div>
      <div class="row"><button class="btn primary" id="pa-go">${ic("send")}<span id="pa-label">Publier partout</span></button></div>
    </div>`);
  const tt = () => $("#pa-tt [aria-pressed=true]")?.dataset.tt || "";
  $$("#pa-tt [data-tt]").forEach(b => b.onclick = () => { $$("#pa-tt [data-tt]").forEach(x => x.setAttribute("aria-pressed", String(x === b))); draw(); });

  // une heure par destination : TikTok d'abord, puis chaque compte décalé de l'écart choisi
  const plan = () => {
    const base = $("#pa-when").value ? new Date($("#pa-when").value) : null, gap = +$("#pa-gap").value;
    const dests = [];
    const st = studio.find(t => t.id === tt());
    if (st) dests.push({key: "studio:" + st.id, label: `${st.name} · TikTok Studio (${st.browser})`});
    for (const a of others) if ($(`[data-pa="${a.id}"]`)?.checked) dests.push({key: "acc:" + a.id, label: `${a.name} · ${PLAT[a.platform]}`, acc: a});
    dests.forEach((d, i) => {
      const off = i * gap * 60000;
      d.at = base ? new Date(base.getTime() + off) : off ? new Date(Date.now() + off) : null;
      // YouTube programmé : au moins 15 min d'avance
      if (d.acc?.platform === "youtube" && d.at && d.at - Date.now() < 16 * 60000) d.at = off || base ? new Date(Date.now() + 16 * 60000) : null;
    });
    return dests;
  };
  const priv = d => d.key.startsWith("studio:") ? $("#pa-priv").value : $("#pa-priv").value === "public" ? "public" : "private";
  let checked = {}, timer = null;
  const draw = () => {
    clearTimeout(timer);
    timer = setTimeout(async () => {
      const ds = plan();
      if (!ds.length) { $("#pa-plan").innerHTML = `<p class="note">Choisis au moins un compte.</p>`; $("#pa-go").disabled = true; return; }
      checked = {};
      await Promise.all(ds.map(async d => {
        const w = d.at ? localInput(d.at) : null;
        checked[d.key] = (await runChecks(c, [d.key], w, {[d.key]: priv(d)}))[d.key] || [];
      }));
      $("#pa-plan").innerHTML = `<div class="pa-plan">${ds.map(d => {
        const list = checked[d.key] || [], dup = list.some(x => x.level === "error" && /déjà/.test(x.msg));
        return `<div class="pa-row ${dup ? "skip" : ""}"><b>${esc(d.label)}</b><span class="muted">${dup ? "ignoré : déjà publié" : d.at ? fmtWhen(d.at.getTime() / 1000) : "maintenant"}</span>${checksHtml(list)}</div>`;
      }).join("")}</div>`;
      const n = ds.filter(d => !(checked[d.key] || []).some(x => x.level === "error" && /déjà/.test(x.msg))).length;
      $("#pa-label").textContent = n ? `Publier sur ${n} compte${n > 1 ? "s" : ""}` : "Rien à publier";
      $("#pa-go").disabled = !n;
    }, 250);
  };
  $("#pa-box").addEventListener("change", draw);
  $("#pa-when").addEventListener("input", draw);
  draw();

  $("#pa-go").onclick = async () => {
    const ds = plan().filter(d => !(checked[d.key] || []).some(x => x.level === "error" && /déjà/.test(x.msg)));
    const blocking = ds.flatMap(d => (checked[d.key] || []).filter(x => x.level === "error").map(x => `${d.label} : ${x.msg}`));
    if (blocking.length) { toast(blocking[0], true); return; }
    const b = $("#pa-go"); b.disabled = true;
    const caption = [c.title, $("#c-desc")?.value || c.description, $("#c-tags")?.value || c.hashtags].filter(Boolean).join("\n\n");
    const done = [], failed = [];
    for (const d of ds) {
      const when = d.at ? localInput(d.at) : null;
      try {
        if (d.key.startsWith("studio:")) {
          const r = await api(`/api/clips/${c.id}/studio`, {method: "POST", json: {target: d.key.slice(7), when, privacy: priv(d), caption}});
          if (!r.launched) {
            if (S.state?.remote) throw new Error("navigateur introuvable sur ton PC principal");
            window.open("https://www.tiktok.com/tiktokstudio/upload", "_blank", "noopener");
          }
        } else {
          await api(`/api/clips/${c.id}/publish`, {method: "POST", json: {account_id: d.acc.id, when, privacy: priv(d)}});
        }
        done.push(d.label);
      } catch (e) { failed.push(`${d.label} : ${e.message}`); }
    }
    toast(failed.length ? `Envoyé sur ${done.length} compte(s). Échec : ${failed.join(" · ")}` : `C'est parti sur ${done.length} compte${done.length > 1 ? "s" : ""}.`, !!failed.length);
    if (!failed.length) { closeSheet(); route(); } else b.disabled = false;
  };
}

const baseExtras = FX.clipExtras;
FX.clipExtras = c => { baseExtras(c); singleChecks(c); publishAll(c); };

/* ---------- mise à jour installée : bandeau + redémarrage ---------- */
async function checkVersion() {
  if (S.state?.remote) return;
  let v; try { v = await api("/api/version"); } catch { return; }
  let bar = $("#upd-bar");
  if (!v.stale) { bar?.remove(); return; }
  if (!bar) { document.body.insertAdjacentHTML("afterbegin", `<div id="upd-bar" class="upd-bar" role="status"></div>`); bar = $("#upd-bar"); }
  bar.innerHTML = `<span>${ic("refresh")}<span><b>ClipMaker a été mis à jour.</b> Redémarre-le pour utiliser la nouvelle version${v.running ? ` (${v.running} rendu${v.running > 1 ? "s" : ""} en cours : ${v.running > 1 ? "ils reprendront" : "il reprendra"} tout seul${v.running > 1 ? "s" : ""})` : ""}.</span></span>
    <button class="btn sm primary" id="upd-go">Redémarrer maintenant</button>`;
  $("#upd-go").onclick = async () => {
    const b = $("#upd-go"); b.disabled = true; b.innerHTML = `${ic("refresh", "spin")}Redémarrage…`;
    try { await api("/api/restart", {method: "POST"}); } catch {}
    await new Promise(r => setTimeout(r, 4000));
    for (let i = 0; i < 40; i++) {  // attend que la nouvelle version réponde
      try { const v2 = await api("/api/version"); if (!v2.stale) { location.reload(); return; } } catch {}
      await new Promise(r => setTimeout(r, 1000));
    }
    b.disabled = false; b.textContent = "Redémarrer maintenant";
    toast("ClipMaker ne répond pas encore : relance start.bat si besoin.", true);
  };
}
setTimeout(checkVersion, 1500); setInterval(checkVersion, 60000);

/* ---------- Réglages : bilan de la semaine par mail ---------- */
async function reportPanel() {
  const el = $("#fx-report"); if (!el) return;
  let r; try { r = await api("/api/report"); } catch { el.innerHTML = `<p class="note">Réglable uniquement depuis le PC où tourne ClipMaker.</p>`; return; }
  el.innerHTML = `
    <h3>Chaque lundi matin : vues gagnées par compte, clips qui ont le mieux marché, meilleures heures</h3>
    ${r.mail ? "" : `<p class="note">Renseigne d'abord ton adresse Gmail et son mot de passe d'application dans « Adresse par mail » ci-dessus.</p>`}
    <div class="row"><label class="check"><input type="checkbox" id="rp-on" ${r.on ? "checked" : ""} ${r.mail ? "" : "disabled"}><b>Recevoir le bilan de la semaine</b></label>
      ${r.mail ? `<button class="btn sm ghost" id="rp-test">Envoyer celui de cette semaine</button>` : ""}</div>
    ${r.last ? `<p class="note">Dernier bilan : ${new Date(r.last * 1000).toLocaleString("fr-FR", {dateStyle: "short", timeStyle: "short"})}</p>` : ""}`;
  $("#rp-on").onchange = async e => { await api("/api/report", {method: "POST", json: {on: e.target.checked}}); reportPanel(); };
  $("#rp-test")?.addEventListener("click", async e => {
    e.target.disabled = true;
    try { await api("/api/report/test", {method: "POST"}); toast("Bilan envoyé : regarde ta boîte Gmail."); }
    catch (err) { toast(err.message, true); }
    e.target.disabled = false;
  });
}
FX.reportPanel = reportPanel;
