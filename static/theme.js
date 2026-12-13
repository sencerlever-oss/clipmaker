"use strict";
/* Onglet « Thème / IA » : choix du thème du clipping auto, IA Gemini qui le règle, profil modifiable à la main */

ROUTES.splice(3, 0, ["theme", "Thème / IA", "trend"]);

(() => {
  const css = document.createElement("style");
  css.textContent = `
  .th-grid{display:grid;grid-template-columns:minmax(300px,5fr) 7fr;gap:18px;align-items:start}
  @media (max-width:980px){.th-grid{grid-template-columns:1fr}}
  .th-chat{display:grid;gap:10px;position:sticky;top:16px}
  .th-msgs{display:grid;gap:8px;max-height:46vh;overflow:auto;padding-right:4px}
  .th-msg{padding:9px 12px;border-radius:12px;font-size:13px;line-height:1.45;max-width:92%;white-space:pre-wrap}
  .th-msg.user{justify-self:end;background:var(--amber-soft);border:1px solid #ffb54740}
  .th-msg.ia{justify-self:start;background:var(--raised);border:1px solid var(--line-soft)}
  .th-sugg{display:flex;flex-wrap:wrap;gap:6px}
  .th-form{display:grid;gap:12px}
  .th-form .two{display:grid;grid-template-columns:1fr 1fr;gap:12px}
  .th-form .four{display:grid;grid-template-columns:repeat(4,1fr);gap:12px}
  .th-ch{display:grid;grid-template-columns:1fr 1.4fr auto auto;gap:8px;align-items:center}
  .th-vids{display:grid;gap:6px}
  .th-vid{display:grid;grid-template-columns:120px 1fr;gap:10px;align-items:center;font-size:13px}
  .th-vid img{width:120px;aspect-ratio:16/9;object-fit:cover;border-radius:6px;background:var(--rail)}
  .th-vid small{color:var(--muted);display:block}
  .th-auto{display:flex;align-items:center;gap:12px;flex-wrap:wrap}`;
  document.head.appendChild(css);
})();

const TH_SUGG = ["Je veux des clips sur les fonds marins", "Prends surtout la chaîne Zebroloss",
  "Des titres plus courts", "Pas de séries, des clips complets", "Passe sur le gaming"];

VIEWS.theme = async view => {
  const d = await api("/api/theme");
  let P = d.profil;
  const list = a => esc((a || []).join(", "));
  view.innerHTML = `
    <div class="page-head"><div><h1>Thème / IA</h1>
      <p>Choisis le thème des vidéos à clipper, puis affine-le en parlant à l'IA ou à la main.</p></div></div>
    <div class="th-sugg" style="margin-bottom:16px">${Object.entries(d.presets).map(([k, n]) =>
      `<button class="chip ${P.name === n ? "on" : ""}" data-preset="${k}">${esc(n)}</button>`).join("")}</div>
    <div class="th-grid">
      <div class="box th-chat"><h3>Parler à l'IA</h3>
        <div class="th-msgs" id="th-msgs"></div>
        <div class="th-sugg">${TH_SUGG.map(s => `<button class="chip ghost" data-sugg="${esc(s)}">${esc(s)}</button>`).join("")}</div>
        <textarea class="input" id="th-in" rows="3" placeholder="Ex. : je veux des clips sur les fonds marins, prends surtout la chaîne X, des titres plus courts…"></textarea>
        <div class="row"><button class="btn primary" id="th-send">Envoyer</button><button class="btn ghost sm" id="th-clear">Effacer la conversation</button></div>
        ${S.state?.configured?.gemini === false ? `<p class="note warn">Ajoute ta clé Gemini (start.bat ou <a href="#/reglages">Réglages</a>) pour parler à l'IA.</p>` : ""}
      </div>
      <div class="box"><h3>Profil du thème</h3><div class="th-form" id="th-form"></div>
        <div class="row"><button class="btn primary" id="th-save">Enregistrer le profil</button></div></div>
    </div>
    <h2 class="section-title">Clipping automatique</h2>
    <div class="box">
      <div class="th-auto">
        <label class="row" style="gap:8px;cursor:pointer"><input type="checkbox" id="th-auto" ${d.auto ? "checked" : ""}> <b>Clipping auto allumé</b></label>
        <button class="btn" id="th-run">Lancer maintenant</button>
        <span class="note" id="th-state"></span></div>
      <p class="note">Allumé, ClipMaker cherche toutes les 30 min des vidéos du thème, en fait des clips et les programme
        (${P.par_jour} clips par jour, 3 jours d'avance) sur les comptes cochés par défaut.</p>
    </div>
    <h2 class="section-title">Aperçu : vidéos trouvées pour ce thème</h2>
    <div class="box"><div class="row"><button class="btn" id="th-prev">Chercher des vidéos</button><span class="note" id="th-prev-msg"></span></div>
      <div class="th-vids" id="th-vids"></div></div>`;

  const msgs = h => {
    const el = $("#th-msgs");
    el.innerHTML = h.length ? h.map(m => `<div class="th-msg ${m.role === "user" ? "user" : "ia"}">${esc(m.text)}</div>`).join("")
      : `<div class="th-msg ia">Dis-moi ce que tu veux clipper : un thème, des chaînes, un style de titre… Je règle le profil à droite.</div>`;
    el.scrollTop = el.scrollHeight;
  };
  const chList = () => (P.chaines || []).map((c, i) => `<div class="th-ch" data-ch="${i}">
      <input class="input" data-cf="name" value="${esc(c.name)}" placeholder="Nom de la chaîne">
      <input class="input" data-cf="url" value="${esc(c.url)}" placeholder="Lien ou @pseudo (vide = trouvé par le nom)">
      <label title="Ne garder que ses vidéos qui parlent du thème" style="font-size:12px;white-space:nowrap"><input type="checkbox" data-cf="filtre" ${c.filtre ? "checked" : ""}> filtrer</label>
      <button class="btn sm ghost" data-chdel="${i}" title="Retirer">${ic("x")}</button></div>`).join("");
  const form = () => {
    $("#th-form").innerHTML = `
      <div class="two"><label class="field">Nom<input class="input" data-f="name" value="${esc(P.name)}"></label>
        <label class="field">Hashtags toujours ajoutés<input class="input" data-f="hashtags" value="${esc(P.hashtags)}"></label></div>
      <label class="field">Sujet (ce que l'IA doit chercher dans les vidéos)<textarea class="input" data-f="sujet" rows="2">${esc(P.sujet)}</textarea></label>
      <label class="field">Recherches YouTube <small>séparées par des virgules</small><textarea class="input" data-f="recherches" rows="3">${list(P.recherches)}</textarea></label>
      <label class="field">Mots-clés obligatoires <small>une vidéo trouvée par recherche doit en contenir un (vide = pas de filtre)</small><textarea class="input" data-f="mots_cles" rows="2">${list(P.mots_cles)}</textarea></label>
      <div class="two"><label class="field">Mots bonus<input class="input" data-f="bonus" value="${list(P.bonus)}"></label>
        <label class="field">Mots exclus<input class="input" data-f="exclus" value="${list(P.exclus)}"></label></div>
      <div class="field">Chaînes préférées <small>prises en priorité</small><div id="th-chs" style="display:grid;gap:6px">${chList()}</div>
        <div><button class="btn sm ghost" id="th-chadd">${ic("plus")}Ajouter une chaîne</button></div></div>
      <label class="field">Style des titres<input class="input" data-f="titres" value="${esc(P.titres)}"></label>
      <label class="field">Exemples de titres <small>un par ligne</small><textarea class="input" data-f="exemples_titres" rows="3">${esc((P.exemples_titres || []).join("\n"))}</textarea></label>
      <label class="field">Consigne pour choisir les moments<textarea class="input" data-f="consigne" rows="2">${esc(P.consigne)}</textarea></label>
      <div class="four">
        <label class="field">Séries « Partie 1/2 »<select class="input" data-f="series"><option value="1" ${P.series ? "selected" : ""}>Oui</option><option value="0" ${P.series ? "" : "selected"}>Non</option></select></label>
        <label class="field">Parties max<input class="input" type="number" min="2" max="4" data-f="parties_max" value="${P.parties_max}"></label>
        <label class="field">Clips par jour<input class="input" type="number" min="1" max="5" data-f="par_jour" value="${P.par_jour}"></label>
        <label class="field">Vues min. (semaine)<input class="input" type="number" min="0" step="1000" data-f="vues_min" value="${P.vues_min}"></label></div>
      <div class="four">
        <label class="field">Durée min. (s)<input class="input" type="number" data-f="duree_min" value="${P.duree_min}"></label>
        <label class="field">Durée max. (s)<input class="input" type="number" data-f="duree_max" value="${P.duree_max}"></label>
        <label class="field">Sans politique<select class="input" data-f="sans_politique"><option value="1" ${P.sans_politique ? "selected" : ""}>Oui</option><option value="0" ${P.sans_politique ? "" : "selected"}>Non</option></select></label></div>`;
    $("#th-chadd").onclick = () => { P = read(); P.chaines.push({name: "", url: "", filtre: false}); form(); };
    $$("[data-chdel]").forEach(b => b.onclick = () => { P = read(); P.chaines.splice(+b.dataset.chdel, 1); form(); });
  };
  const read = () => {
    const p = {...P};
    $$("[data-f]").forEach(i => {
      const k = i.dataset.f, v = i.value;
      p[k] = k === "exemples_titres" ? v.split("\n").map(s => s.trim()).filter(Boolean)
        : ["recherches", "mots_cles", "bonus", "exclus"].includes(k) ? v.split(",").map(s => s.trim()).filter(Boolean)
        : ["series", "sans_politique"].includes(k) ? v === "1" : v;
    });
    p.chaines = $$("[data-ch]").map(r => ({name: $("[data-cf=name]", r).value.trim(), url: $("[data-cf=url]", r).value.trim(),
      filtre: $("[data-cf=filtre]", r).checked})).filter(c => c.name);
    return p;
  };
  msgs(d.historique); form();

  const send = async text => {
    text = (text || "").trim(); if (!text) return;
    const b = $("#th-send"); b.disabled = true; b.textContent = "L'IA réfléchit…";
    const h = [...d.historique, {role: "user", text}]; msgs(h); $("#th-in").value = "";
    try {
      const r = await api("/api/theme/chat", {method: "POST", json: {message: text}});
      d.historique = r.historique; P = r.profil; msgs(r.historique); form();
      $$("[data-preset]").forEach(c => c.classList.toggle("on", d.presets[c.dataset.preset] === P.name));
      toast("Profil mis à jour par l'IA.");
    } catch (e) { msgs(d.historique); $("#th-in").value = text; toast(e.message, true); }
    b.disabled = false; b.textContent = "Envoyer";
  };
  $("#th-send").onclick = () => send($("#th-in").value);
  $("#th-in").onkeydown = e => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) send($("#th-in").value); };
  $$("[data-sugg]").forEach(b => b.onclick = () => { $("#th-in").value = b.dataset.sugg; $("#th-in").focus(); });
  $("#th-clear").onclick = async () => { await api("/api/theme/chat/clear", {method: "POST"}); d.historique = []; msgs([]); };
  $$("[data-preset]").forEach(b => b.onclick = async () => {
    if (!confirm(`Remplacer le profil actuel par « ${b.textContent} » ?`)) return;
    await api("/api/theme/preset", {method: "POST", json: {key: b.dataset.preset}}); toast("Thème changé."); route();
  });
  $("#th-save").onclick = async () => {
    const r = await api("/api/theme", {method: "POST", json: {profil: read()}}); P = r.profil; form(); toast("Profil enregistré.");
  };
  $("#th-auto").onchange = async e => {
    await api("/api/theme/auto", {method: "POST", json: {on: e.target.checked}});
    toast(e.target.checked ? "Clipping auto allumé." : "Clipping auto éteint.");
  };
  $("#th-run").onclick = async () => { await api("/api/viral/run", {method: "POST"}); toast("Recherche et programmation lancées."); };
  const st = d.etat;
  $("#th-state").textContent = `${st.accounts.length ? "Comptes : " + st.accounts.join(", ") : "Aucun compte connecté (les clips restent dans la bibliothèque)"} · ${st.ready} clip(s) prêt(s)` + (st.busy.on ? ` · ${st.busy.msg || "en cours…"}` : "");

  const showPrev = a => {
    $("#th-prev-msg").textContent = a.busy ? (a.msg || "Recherche…") : a.at ? `${a.msg} pour « ${a.theme} »` : "";
    $("#th-prev").disabled = a.busy;
    $("#th-vids").innerHTML = (a.videos || []).map(v => `<a class="th-vid" href="https://www.youtube.com/watch?v=${esc(v.id)}" target="_blank" rel="noopener">
      <img src="https://i.ytimg.com/vi/${esc(v.id)}/mqdefault.jpg" alt="" loading="lazy">
      <span><b>${esc(v.title)}</b><small>${esc(v.channel)} · ${compact(v.views)} vues${v.fav ? " · chaîne préférée" : v.query ? ` · recherche « ${esc(v.query)} »` : ""}</small></span></a>`).join("");
    if (a.busy) poll(async () => { if ($("#th-vids")) showPrev((await api("/api/theme")).apercu); }, 3000);
  };
  showPrev(d.apercu);
  $("#th-prev").onclick = async () => {
    P = read(); await api("/api/theme", {method: "POST", json: {profil: P}});
    showPrev(await api("/api/theme/apercu", {method: "POST"}));
  };
};
