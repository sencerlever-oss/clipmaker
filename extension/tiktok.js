// Sur la page d'import de TikTok Studio : dépose le clip en attente dans ClipMaker, colle sa légende,
// règle « Quand publier » et « Qui peut voir ». Par défaut ne publie rien (validation à la main) ;
// avec le bouton « … et valider tout seul » de ClipMaker, clique lui-même sur Publier / Programmer si tout est bon.
// Liste des publications (TikTok Studio → Publications) : titres + dates programmées envoyés à ClipMaker,
// qui vérifie là-dedans avant d'envoyer un clip (jamais deux fois le même).
const DATE_RE = /\b\d{1,2}\s+[a-zéû]{3,5}\.?,?\s+\d{1,2}[:h]\d{2}\b/i;
// élément qui porte lui-même une date (texte direct, même s'il contient aussi une icône, ex. badge « programmé » avec horloge)
const ownText = e => [...e.childNodes].filter(n => n.nodeType === 3).map(n => n.textContent).join(" ").replace(/\s+/g, " ").trim();
const dateEls = () => [...document.querySelectorAll("*")].filter(e => {
  const own = ownText(e);
  return own ? DATE_RE.test(own) : !e.children.length && DATE_RE.test(String(e.textContent || ""));
});
async function readScheduled() {
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  const norm = s => String(s || "").replace(/\s+/g, " ").trim();
  const dates = () => dateEls();
  for (let i = 0; i < 60 && !dates().length; i++) await sleep(500);  // la liste se charge
  await sleep(2000);
  for (let i = 0; i < 3; i++) { window.scrollBy(0, 4000); document.querySelectorAll("*").forEach(e => { if (e.scrollHeight > e.clientHeight + 200) e.scrollTop += 4000; }); await sleep(1500); }
  const all = dates();
  const NUM_RE = /^\d[\d\s.,  ]*\s*[kKmM]?\.?$/;
  const rows = all.map(d => {
    let row = d;  // plus grand bloc autour de la date qui ne contient qu'une date = la ligne de la vidéo
    while (row.parentElement && row.parentElement !== document.body && all.filter(x => row.parentElement.contains(x)).length === 1) row = row.parentElement;
    // vues, likes, commentaires : les nombres affichés après la date (chacun dans son propre élément)
    const nums = [...row.querySelectorAll("*")].filter(e => !e.children.length && !d.contains(e) && NUM_RE.test(norm(e.textContent))
      && (d.compareDocumentPosition(e) & Node.DOCUMENT_POSITION_FOLLOWING)).map(e => norm(e.textContent)).slice(0, 4);
    return {date: (norm(d.textContent).match(DATE_RE) || [""])[0], text: norm(row.textContent).slice(0, 400), nums};
  });
  chrome.runtime.sendMessage({type: "scheduled", rows});
  return rows.length;
}
// Suppression des posts PROGRAMMÉS demandés par ClipMaker (anciens clips remplacés) : une ligne n'est touchée que si
// son titre ET sa date/heure de programmation correspondent exactement. Mode « dry » : repérage et relevé seulement.
const MONTHS = {janv: 1, "févr": 2, fevr: 2, mars: 3, avr: 4, mai: 5, juin: 6, juil: 7, "août": 8, aout: 8, sept: 9, oct: 10, nov: 11, "déc": 12, dec: 12};
const keyOf = s => String(s || "").toLowerCase().normalize("NFKD").replace(/[̀-ͯ]/g, "").replace(/[^a-z0-9]+/g, " ").trim();
async function deleteOld() {
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  const norm = s => String(s || "").replace(/\s+/g, " ").trim();
  const visible = el => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0 && getComputedStyle(el).visibility !== "hidden"; };
  const press = el => {
    el.scrollIntoView({block: "center"});
    const o = {bubbles: true, cancelable: true, view: window, button: 0};
    el.dispatchEvent(new PointerEvent("pointerdown", o)); el.dispatchEvent(new MouseEvent("mousedown", o));
    el.dispatchEvent(new PointerEvent("pointerup", o)); el.dispatchEvent(new MouseEvent("mouseup", o));
    el.dispatchEvent(new MouseEvent("click", o));
  };
  const describe = el => ({tag: el.tagName, text: norm(el.textContent).slice(0, 40), cls: String(el.className || "").slice(0, 80),
    aria: el.getAttribute("aria-label") || "", e2e: el.getAttribute("data-e2e") || "", tt: el.getAttribute("data-tt") || ""});
  const debug = (step, extra) => chrome.runtime.sendMessage({type: "debug", data: {version: "suppr", step, url: location.href, at: new Date().toISOString(), ...extra}});
  const list = await chrome.runtime.sendMessage({type: "delete_list"}).catch(() => null);
  if (!list || !list.items || !list.items.length) return;
  const esc = () => document.dispatchEvent(new KeyboardEvent("keydown", {key: "Escape", bubbles: true}));
  const rows = () => {
    const dates = dateEls();
    return dates.map(d => {
      let row = d;
      while (row.parentElement && row.parentElement !== document.body && dates.filter(x => row.parentElement.contains(x)).length === 1) row = row.parentElement;
      const m = norm(d.textContent).toLowerCase().match(/(\d{1,2})\s+([a-zéû]+)\.?,?\s+(\d{1,2})[:h](\d{2})/);
      const mon = m && (MONTHS[m[2].slice(0, 4)] || MONTHS[m[2].slice(0, 3)]);
      return {row, badge: d, text: keyOf(row.textContent), when: m && mon ? [mon, +m[1], +m[3], +m[4]] : null};
    });
  };
  for (let i = 0; i < 60 && !rows().length; i++) await sleep(500);
  // attendre que les posts programmés (dates à venir) apparaissent aussi, pas seulement les publiés
  const now = new Date(), future = w => w && (w[0] * 100 + w[1]) * 10000 + w[2] * 100 + w[3] > ((now.getMonth() + 1) * 100 + now.getDate()) * 10000 + now.getHours() * 100 + now.getMinutes();
  // la liste est virtualisée et readScheduled l'a fait défiler vers le bas : les posts programmés (les plus récents)
  // sont tout en haut, on y remonte avant de chercher
  const toTop = () => { window.scrollTo(0, 0); document.querySelectorAll("*").forEach(e => { if (e.scrollHeight > e.clientHeight + 200) e.scrollTop = 0; }); };
  toTop();
  await sleep(2000);
  for (let i = 0; i < 30 && !rows().some(x => future(x.when)); i++) { toTop(); await sleep(500); }
  await sleep(2500);
  // relevé de la page : onglets/filtres visibles + haut de la liste (pour voir où TikTok range les posts programmés)
  const tabs = [...document.querySelectorAll("[role='tab'], button, a")].filter(visible).map(e => norm(e.textContent)).filter(t => t && t.length < 40);
  debug("suppr-page", {account: norm((document.querySelector("[data-e2e*='user'], [class*='username'], [class*='nickname']") || {}).textContent).slice(0, 60),
    tabs: [...new Set(tabs)].slice(0, 60), dates: dateEls().slice(0, 15).map(e => norm(e.textContent).slice(0, 60)),
    top: norm((document.querySelector("main") || document.body).innerText).slice(0, 2500)});
  const box = document.createElement("div");
  box.style.cssText = "position:fixed;top:16px;right:16px;z-index:2147483647;max-width:380px;padding:12px 16px;border-radius:12px;white-space:pre-line;font:600 14px/1.45 system-ui,sans-serif;color:#fff;background:#1d1d24";
  document.body.appendChild(box);
  let done = 0;
  for (const it of list.items) {
    box.textContent = `ClipMaker : ${list.dry ? "repérage" : "suppression"} des anciens posts programmés… (${done}/${list.items.length})`;
    const find = () => rows().find(r => r.when && r.when.join() === [it.month, it.day, it.hour, it.minute].join() && r.text.includes(it.key));
    let r = find();
    if (!r) { toTop(); await sleep(1500); r = find(); }
    // liste virtualisée : on descend PAR PETITS PAS depuis le haut (un saut tout en bas sauterait les lignes du milieu)
    // et on s'arrête dès qu'on a dépassé la date cherchée (liste du plus récent au plus ancien)
    const target = [it.month, it.day, it.hour, it.minute].reduce((a, b) => a * 100 + b, 0);
    const val = w => w.reduce((a, b) => a * 100 + b, 0);
    for (let k = 0; !r && k < 60; k++) {
      const ws = rows().filter(x => x.when).map(x => val(x.when));
      if (ws.length && Math.max(...ws) < target) break;  // tout ce qui est affiché est déjà plus ancien
      window.scrollBy(0, 600);
      document.querySelectorAll("*").forEach(e => { if (e.scrollHeight > e.clientHeight + 200) e.scrollTop += 600; });
      await sleep(900);
      r = find();
    }
    if (!r) { debug("suppr-introuvable", {item: it, rows: rows().slice(0, 12).map(x => ({when: x.when, text: x.text.slice(0, 60)}))}); continue; }
    r.row.scrollIntoView({block: "center"});
    r.row.dispatchEvent(new MouseEvent("mouseover", {bubbles: true}));
    await sleep(600);
    const btns = [...r.row.querySelectorAll("button, [role='button']")].filter(visible);
    const more = btns[btns.length - 1];
    if (!more) { debug("suppr-pas-de-bouton", {item: it, html: r.row.outerHTML.slice(0, 3000)}); continue; }
    const before = new Set(document.querySelectorAll("*"));
    press(more);
    await sleep(1500);
    const fresh = [...document.querySelectorAll("*")].filter(e => !before.has(e) && !e.children.length && visible(e) && norm(e.textContent));
    const del = fresh.find(e => /^(supprimer|delete)$/i.test(norm(e.textContent)));
    if (list.dry || !del) {
      debug(list.dry ? "suppr-dry" : "suppr-pas-de-menu", {item: it, buttons: btns.map(describe), menu: fresh.slice(0, 20).map(describe)});
      esc(); await sleep(800);
      if (list.dry) { done++; }
      continue;
    }
    press(del.closest("[role='menuitem'], li, button") || del);
    await sleep(1500);
    const dialogBtns = () => [...document.querySelectorAll("button")].filter(b => visible(b) && !before.has(b) && /^(supprimer|delete)$/i.test(norm(b.textContent)));
    let conf = null;
    for (let k = 0; k < 10 && !conf; k++) { conf = dialogBtns().pop(); if (!conf) await sleep(500); }
    if (!conf) { debug("suppr-pas-de-confirmation", {item: it, nouveaux: [...document.querySelectorAll("*")].filter(e => !before.has(e) && !e.children.length && visible(e)).slice(0, 30).map(describe)}); esc(); continue; }
    press(conf);
    let gone = false;
    for (let k = 0; k < 16 && !gone; k++) { await sleep(500); gone = !find(); }
    if (gone) { done++; chrome.runtime.sendMessage({type: "deleted", data: {id: it.id, ok: true}}); }
    else debug("suppr-toujours-la", {item: it});
  }
  box.textContent = `ClipMaker : ${done}/${list.items.length} anciens posts ${list.dry ? "repérés (rien supprimé)" : "supprimés"}.`;
  box.style.background = done === list.items.length ? "#1f7a4d" : "#b3261e";
  debug("suppr-bilan", {done, total: list.items.length, dry: list.dry});
  // la liste ne charge qu'une partie des posts : après des suppressions, recharger fait remonter les suivants
  if (!list.dry && done > 0 && done < list.items.length) setTimeout(() => location.reload(), 4000);
}
if (window === top && /tiktokstudio\/content/i.test(location.href)) (async () => {
  const p = await chrome.runtime.sendMessage({type: "pending"}).catch(() => null);  // mise à jour de l'extension
  if (p && p.reload) { setTimeout(() => location.reload(), 3000); return; }
  await readScheduled();
  await deleteOld();
  // onglet ouvert par ClipMaker juste pour relever les vues : refermé une fois la liste lue
  if (/[?&]cm=stats/.test(location.search)) setTimeout(() => chrome.runtime.sendMessage({type: "close_me"}), 3000);
})();

(async () => {
  if (!/upload/i.test(location.href)) return;
  const VERSION = "2.11";
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  const waitFor = async (fn, ms) => {
    for (const end = Date.now() + ms; Date.now() < end; await sleep(400)) {
      const el = fn();
      if (el) return el;
    }
    return null;
  };
  const norm = s => String(s || "").replace(/\s+/g, " ").trim();
  const visible = el => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0 && getComputedStyle(el).visibility !== "hidden"; };
  const press = el => {  // vrai clic souris (TikTok écoute pointerdown/mousedown, pas seulement click)
    el.scrollIntoView({block: "center"});
    const o = {bubbles: true, cancelable: true, view: window, button: 0};
    el.dispatchEvent(new PointerEvent("pointerdown", o)); el.dispatchEvent(new MouseEvent("mousedown", o));
    el.dispatchEvent(new PointerEvent("pointerup", o)); el.dispatchEvent(new MouseEvent("mouseup", o));
    el.dispatchEvent(new MouseEvent("click", o));
  };
  const leaves = (root = document) => [...root.querySelectorAll("*")].filter(e => !e.children.length && visible(e) && norm(e.textContent));
  const snapshot = () => new Set(leaves());
  const debug = (step, extra) => chrome.runtime.sendMessage({type: "debug", data: {version: VERSION, step, url: location.href, at: new Date().toISOString(), ...extra}});
  const describe = el => ({text: norm(el.textContent).slice(0, 40), cls: String(el.className || "").slice(0, 80),
    parent: String(el.parentElement?.className || "").slice(0, 80), aria: el.getAttribute("aria-disabled") || el.getAttribute("aria-selected") || ""});

  // seul l'onglet visible prend le clip (un vieil onglet TikTok Studio resté ouvert derrière ne doit pas le « voler »)
  if (document.hidden) await new Promise(r => document.addEventListener("visibilitychange", () => { if (!document.hidden) r(); }));
  const p = await chrome.runtime.sendMessage({type: "pending"}).catch(() => null);
  // nouvelle version de l'extension sur le disque : elle vient de se recharger, on recharge la page pour la prendre
  if (p && p.reload && window === top) { setTimeout(() => location.reload(), 3000); return; }
  if (!p || !p.pending) return;
  // seul le cadre qui contient la zone d'import s'en occupe
  const input = await waitFor(() => document.querySelector('input[type="file"][accept*="video"]') || document.querySelector('input[type="file"]'), 30000);
  if (!input) return;

  const box = document.createElement("div");
  box.style.cssText = "position:fixed;top:16px;right:16px;z-index:2147483647;max-width:380px;padding:12px 16px;border-radius:12px;white-space:pre-line;" +
    "font:600 14px/1.45 system-ui,sans-serif;color:#fff;background:#1d1d24;box-shadow:0 8px 30px rgba(0,0,0,.35)";
  const say = (t, ok) => { box.textContent = `ClipMaker (v${VERSION}) : ` + t; box.style.background = ok === false ? "#b3261e" : ok ? "#1f7a4d" : "#1d1d24"; };
  document.body.appendChild(box);
  say("récupération du clip…");

  // fichier envoyé par l'extension, morceau par morceau
  const parts = [];
  const err = await new Promise(resolve => {
    const port = chrome.runtime.connect({name: "file"});
    port.onMessage.addListener(m => {
      if (m.chunk) { const b = atob(m.chunk); const a = new Uint8Array(b.length); for (let i = 0; i < b.length; i++) a[i] = b.charCodeAt(i); parts.push(a); }
      if (m.end) resolve(null);
      if (m.error) resolve(m.error);
    });
    port.postMessage({file: p.file});
  });
  if (err) { say(err === "déjà déposé" ? "clip déjà déposé dans un autre onglet." : "impossible de récupérer le clip (" + err + ").", false); return; }

  const file = new File(parts, p.name, {type: "video/mp4"});
  const drop = inp => {
    const dt = new DataTransfer();
    dt.items.add(file);
    inp.files = dt.files;
    inp.dispatchEvent(new Event("change", {bubbles: true}));
  };
  await sleep(2500);  // laisse la page d'import finir de se charger (déposer trop tôt fait planter TikTok)
  drop(input);
  say("clip déposé, envoi à TikTok en cours…");
  chrome.runtime.sendMessage({type: "done"});
  // page « Une erreur est survenue » de TikTok : on clique « Réessayer » et on redépose le même clip (3 fois max)
  const crashed = () => leaves().find(e => /^(une erreur est survenue|something went wrong)/i.test(norm(e.textContent)));
  for (let k = 0; k < 3; k++) {
    const bad = await waitFor(() => crashed() || document.querySelector('.public-DraftEditor-content[contenteditable="true"]'), 20000);
    if (!bad || !crashed()) break;
    debug("page-erreur", {essai: k + 1});
    say(`TikTok a affiché une erreur, nouvel essai (${k + 1}/3)…`);
    const retry = [...document.querySelectorAll("button")].find(b => /^(réessayer|retry|try again)$/i.test(norm(b.textContent)));
    if (retry) press(retry);
    const inp = await waitFor(() => document.querySelector('input[type="file"][accept*="video"]') || document.querySelector('input[type="file"]'), 30000);
    if (!inp) break;
    await sleep(3000);
    drop(inp);
  }

  const report = [];

  /* ---------- 1. Légende : on vide ce que TikTok a prérempli (nom du fichier), puis on colle ---------- */
  const selectAll = ed => { const sel = getSelection(), r = document.createRange(); r.selectNodeContents(ed); sel.removeAllRanges(); sel.addRange(r); };
  // NB : pas de document.execCommand ni de faux Retour arrière dans l'éditeur de TikTok (Draft.js) : ça le fait
  // planter (« Une erreur est survenue »). On sélectionne tout et on colle par-dessus : le collage remplace tout le texte
  // prérempli (nom du fichier), sans laisser de lettres.
  async function setCaption(ed, text) {
    const first = norm(text.split("\n")[0]).slice(0, 25);
    for (let attempt = 0; attempt < 4; attempt++) {
      // l'éditeur suit la sélection avec un temps de retard : on la lui laisse lire avant de coller
      ed.focus(); selectAll(ed); await sleep(600);
      const data = new DataTransfer();
      data.setData("text/plain", text);
      ed.dispatchEvent(new ClipboardEvent("paste", {clipboardData: data, bubbles: true, cancelable: true}));
      await sleep(1000);
      const t = norm(ed.innerText);
      // réussi seulement si la légende est là UNE fois et qu'il n'y a RIEN avant (pas de « cli » restant du nom du fichier)
      if (t.startsWith(first) && t.split(first).length - 1 === 1) return true;
    }
    return false;
  }
  const ed = await waitFor(() => document.querySelector('.public-DraftEditor-content[contenteditable="true"]'), 120000);
  if (!ed) report.push("✗ Légende : zone introuvable. Clique dans la description, Ctrl+A puis Ctrl+V (la légende est copiée).");
  else {
    await sleep(2500);  // laisse TikTok finir de préremplir la description
    let ok = await setCaption(ed, p.caption);
    await sleep(2500);  // TikTok repréremplit parfois une fois la vidéo analysée : on revérifie
    const first = norm(p.caption.split("\n")[0]).slice(0, 25);
    const now = norm(ed.innerText);
    if (!now.startsWith(first) || now.split(first).length - 1 !== 1) ok = await setCaption(ed, p.caption);
    report.push(ok ? "✓ Légende collée" : "✗ Légende : vérifie-la (Ctrl+A puis Ctrl+V, elle est copiée).");
  }

  /* ---------- 2. Qui peut voir cette publication ---------- */
  const PRIV = {public: ["tout le monde", "everyone"], friends: ["amis", "friends"], self: ["moi uniquement", "only me", "privé", "private"]};
  const PRIV_FR = {public: "Tout le monde", friends: "Amis", self: "Moi uniquement"};
  async function setPrivacy(priv) {
    const zone = document.querySelector('[data-e2e="video_visibility_container"]');
    const btn = zone?.querySelector('button[role="combobox"]') || zone?.querySelector("button");
    if (!btn) return false;
    const is = el => PRIV[priv].includes(norm(el.textContent).toLowerCase());
    if (is(btn)) return true;
    const before = snapshot();
    press(btn); await sleep(800);
    const poi = document.querySelector('[data-e2e="poi_container"]');  // « Tout Le Monde » existe aussi comme lieu
    const opt = leaves().filter(e => !before.has(e) && !zone.contains(e) && !(poi && poi.contains(e)) && is(e))[0];
    if (!opt) { debug("visibilite", {options: leaves().filter(e => !before.has(e)).slice(0, 40).map(describe)}); press(btn); return false; }
    press(opt.closest('[role="option"], li, label, button') || opt);
    await sleep(800);
    return is(btn) || norm(btn.textContent).toLowerCase().includes(PRIV[priv][0]);
  }
  try {
    const okPriv = await setPrivacy(p.privacy || "public");
    report.push(okPriv ? `✓ Visibilité : ${PRIV_FR[p.privacy || "public"]}` : `✗ Visibilité : choisis « ${PRIV_FR[p.privacy || "public"]} » à la main`);
  } catch (e) { report.push(`✗ Visibilité : choisis « ${PRIV_FR[p.privacy || "public"]} » à la main`); }

  /* ---------- 3. Quand publier : Programmer + date + heure ---------- */
  const MONTHS = [["janv", "jan"], ["févr", "fevr", "feb"], ["mars", "mar"], ["avr", "apr"], ["mai", "may"], ["juin", "jun"],
    ["juil", "jul"], ["août", "aout", "aug"], ["sept", "sep"], ["oct"], ["nov"], ["déc", "dec"]];
  const monthOf = txt => {  // « novembre 2026 », « Nov 2026 », « 2026-11 », « 11/2026 »
    const t = txt.toLowerCase(), y = (t.match(/20\d\d/) || [])[0];
    if (!y) return null;
    let m = MONTHS.findIndex(ns => ns.some(n => new RegExp("(^|[^a-zà-ÿ])" + n).test(t)));
    if (m < 0) { const n = t.match(/20\d\d[-/.](\d{1,2})|(\d{1,2})[-/.]20\d\d/); if (n) m = Number(n[1] || n[2]) - 1; }
    return m >= 0 ? {y: Number(y), m} : null;
  };
  const pad = n => String(n).padStart(2, "0");
  const val = e => e.tagName === "INPUT" ? e.value : (ownText(e) || norm(e.textContent));
  // HTML du menu ouvert (calendrier / liste d'heures), pour corriger si TikTok change encore
  const popupHtml = el => {
    let p = el;
    for (let i = 0; i < 7 && p.parentElement && p.parentElement !== document.body; i++) p = p.parentElement;
    return p.outerHTML.replace(/<svg[\s\S]*?<\/svg>/g, "<svg/>").replace(/ style="[^"]*"/g, "").slice(0, 7000);
  };
  const freshHtml = before => { const f = leaves().filter(e => !before.has(e)); return f.length ? popupHtml(f[Math.floor(f.length / 2)]) : "(rien d'ouvert)"; };

  async function pickTime(timeInput, d) {
    const before = snapshot();
    press(timeInput); await sleep(800);
    const want = pad(d.getHours()) + ":" + pad(d.getMinutes());
    // déc. 2026 : roue à deux colonnes, listbox « Hours » et « Minutes » (boutons role=option, minutes de 5 en 5)
    const wcols = [...document.querySelectorAll('.TimePicker__column, [role="listbox"]')].filter(visible);
    const hc = wcols.find(c => /hour|heure/i.test(c.getAttribute("aria-label") || "")) || wcols[0];
    const mc = wcols.find(c => /minute/i.test(c.getAttribute("aria-label") || "")) || wcols.find(c => c !== hc);
    if (hc && mc && hc !== mc) {
      const opts = c => [...c.querySelectorAll('[role="option"], .TimePicker__item')].filter(o => o.getAttribute("data-disabled") !== "true" && /^\d{1,2}$/.test(norm(o.textContent)));
      const h = opts(hc).find(o => Number(norm(o.textContent)) === d.getHours());
      const m = opts(mc).sort((a, b) => Math.abs(Number(norm(a.textContent)) - d.getMinutes()) - Math.abs(Number(norm(b.textContent)) - d.getMinutes()))[0];
      if (h && m) {
        for (const o of [h, m]) {
          o.scrollIntoView({block: "center"}); await sleep(350);
          press(o); await sleep(600);
          if (o.getAttribute("aria-selected") !== "true") { o.click(); await sleep(500); }
        }
        await sleep(400);
        if (norm(val(timeInput)).startsWith(pad(d.getHours()) + ":")) {
          document.dispatchEvent(new KeyboardEvent("keydown", {key: "Escape", bubbles: true})); await sleep(400);
          return true;
        }
        // la valeur ne s'applique qu'à la fermeture du menu
        press(timeInput); await sleep(700);
        if (norm(val(timeInput)).startsWith(pad(d.getHours()) + ":")) return true;
        debug("heure-roue", {voulu: want, affiche: val(timeInput), h: h.getAttribute("aria-selected"), m: m.getAttribute("aria-selected"), popup: popupHtml(h)});
        return false;
      }
    }
    // liste d'heures complètes (« 14:00 », « 14:15 »…) : on prend l'exacte, sinon la plus proche
    const hm = leaves().filter(e => !before.has(e) && /^\d{1,2}:\d{2}$/.test(norm(e.textContent)));
    if (hm.length >= 4) {
      const mins = e => { const [a, b] = norm(e.textContent).split(":").map(Number); return a * 60 + b; };
      const target = d.getHours() * 60 + d.getMinutes();
      const opt = hm.find(e => norm(e.textContent).padStart(5, "0") === want) ||
        [...hm].sort((a, b) => Math.abs(mins(a) - target) - Math.abs(mins(b) - target))[0];
      opt.scrollIntoView({block: "center"}); await sleep(300);
      press(opt.closest('[role="option"], li, button') || opt); await sleep(800);
      if (norm(val(timeInput)).startsWith(pad(d.getHours()) + ":")) return true;
      debug("heure-liste", {voulu: want, affiche: val(timeInput), choix: describe(opt), popup: popupHtml(opt)});
      return false;
    }
    const fresh = leaves().filter(e => !before.has(e) && /^\d{1,2}$/.test(norm(e.textContent)));
    const cols = new Map();  // colonnes du sélecteur : heures puis minutes
    for (const e of fresh) { const k = e.parentElement?.parentElement || e.parentElement; if (!cols.has(k)) cols.set(k, []); cols.get(k).push(e); }
    const groups = [...cols.values()].filter(g => g.length >= 4);
    const hours = groups.find(g => g.length >= 24 || g.some(e => norm(e.textContent) === "23")) || groups[0];
    const mins = groups.find(g => g !== hours);
    if (!hours || !mins) { debug("heure", {options: fresh.slice(0, 80).map(describe), popup: freshHtml(before)}); return false; }
    const h = hours.find(e => Number(norm(e.textContent)) === d.getHours());
    const m = [...mins].sort((a, b) => Math.abs(Number(norm(a.textContent)) - d.getMinutes()) - Math.abs(Number(norm(b.textContent)) - d.getMinutes()))[0];
    if (!h || !m) return false;
    press(h); await sleep(400); press(m); await sleep(500);
    document.body.dispatchEvent(new MouseEvent("mousedown", {bubbles: true})); await sleep(300);  // referme le sélecteur
    await sleep(300);
    return norm(val(timeInput)).startsWith(pad(d.getHours()) + ":");
  }

  // valeur du champ date (« 2026-11-15 », « 15/11/2026 »…) → {y, m, d}
  const parseDate = v => {
    let x = norm(v).match(/(20\d\d)\D(\d{1,2})\D(\d{1,2})/);
    if (x) return {y: +x[1], m: +x[2] - 1, d: +x[3]};
    x = norm(v).match(/(\d{1,2})\D(\d{1,2})\D(20\d\d)/);
    if (x) return {y: +x[3], m: +x[2] - 1, d: +x[1]};
    x = norm(v).toLowerCase().match(/(\d{1,2})\s+([a-zéû]+)\.?,?\s+(20\d\d)/);  // « 6 déc. 2026 »
    const mo = x && monthOf(x[2] + " " + x[3]);
    return mo ? {y: mo.y, m: mo.m, d: +x[1]} : null;
  };
  // titre du calendrier : TikTok affiche le mois et l'année dans deux éléments séparés (« Novembre » / « 2026 »)
  const calTitle = fresh => {
    const mt = fresh.find(e => /month-title/.test(e.className)), yt = fresh.find(e => /year-title/.test(e.className));
    if (mt && yt) { const mo = monthOf(norm(mt.textContent) + " " + norm(yt.textContent)); if (mo) return {e: mt, mo}; }
    const one = fresh.map(e => ({e, mo: monthOf(norm(e.textContent))})).find(x => x.mo);
    if (one) return one;
    for (const e of fresh) {  // mois et année dans des éléments voisins
      const w = e.parentElement, mo = w && monthOf(norm(w.textContent));
      if (mo && norm(w.textContent).length < 30) return {e, mo};
    }
    return null;
  };

  async function pickDate(dateInput, d) {
    const want = {y: d.getFullYear(), m: d.getMonth()};
    const done = () => { const v = parseDate(val(dateInput)); return !!v && v.y === d.getFullYear() && v.m === d.getMonth() && v.d === d.getDate(); };
    if (done()) return true;
    const before = snapshot();
    press(dateInput); await sleep(800);
    for (let turn = 0; turn < 4; turn++) {
      const fresh = leaves().filter(e => !before.has(e));
      const title = calTitle(fresh);
      if (!title) { debug("date", {options: fresh.slice(0, 80).map(describe), popup: freshHtml(before)}); return false; }
      const diff = (want.y * 12 + want.m) - (title.mo.y * 12 + title.mo.m);
      if (diff !== 0) {
        // flèches mois précédent / suivant, à côté du titre du mois
        const head = title.e.parentElement?.parentElement || title.e.parentElement;
        const arrows = [...head.querySelectorAll("*")].filter(a => visible(a) && !norm(a.textContent) && (a.matches("svg, button, span, i, div") && a.getBoundingClientRect().width < 60));
        const arrow = diff > 0 ? arrows[arrows.length - 1] : arrows[0];
        if (!arrow) { debug("date-fleches", {head: [...head.querySelectorAll("*")].slice(0, 40).map(describe)}); return false; }
        press(arrow.closest("button, span, div") || arrow); await sleep(600);
        continue;
      }
      // les cases du mois affiché : du premier « 1 » jusqu'au « 1 » suivant (les jours du mois d'avant / d'après sont aussi affichés)
      let cells = fresh.filter(e => /(^|\s)day(\s|$)/.test(String(e.className)) && /^\d{1,2}$/.test(norm(e.textContent)));
      if (cells.length >= 28) {
        const a = cells.findIndex(e => norm(e.textContent) === "1");
        const b = cells.findIndex((e, i) => i > a && norm(e.textContent) === "1");
        cells = cells.slice(a, b > a ? b : undefined);
      } else {
        const bad = /disabled|invalid|other|prev|next|gray|grey|outside/i;
        cells = fresh.filter(e => /^\d{1,2}$/.test(norm(e.textContent)) && !bad.test(e.className + " " + (e.parentElement?.className || "")) && e !== title.e);
      }
      const day = cells.find(e => norm(e.textContent) === String(d.getDate()));
      if (!day) { debug("date-jours", {options: fresh.slice(0, 80).map(describe), popup: freshHtml(before)}); return false; }
      press(day); await sleep(800);
      if (!done()) { day.click(); await sleep(800); }
      if (!done()) debug("date-apres", {value: val(dateInput), day: describe(day)});
      return done();
    }
    return false;
  }

  async function setSchedule(when) {
    const zone = document.querySelector('[data-e2e="schedule_container"]');
    if (!zone) return "zone « Quand publier » introuvable";
    const radio = zone.querySelector('input[type="radio"][value="schedule"]');
    if (radio && !radio.checked) { press(radio.closest("label") || radio); await sleep(1200); }
    if (radio && !radio.checked) { radio.click(); await sleep(1200); }
    // déc. 2026 : TikTok a remplacé le choix « Programmer » par un interrupteur (Switch) qui fait apparaître date et heure
    const sw = zone.querySelector('input[type="checkbox"], [role="switch"]');
    const swOn = () => sw && (sw.checked || sw.getAttribute("aria-checked") === "true");
    if (sw && !swOn()) { press(sw.closest("label") || sw.parentElement || sw); await sleep(1500); }
    if (sw && !swOn()) { sw.click(); await sleep(1500); }
    if (!radio && !sw) return "bouton « Programmer » introuvable";
    // TikTok peut demander une confirmation la première fois (« Autoriser » / « Allow »)
    const allow = leaves().find(e => /^(autoriser|allow|ok|continuer|continue)$/i.test(norm(e.textContent)));
    if (allow && !zone.contains(allow)) { press(allow.closest("button") || allow); await sleep(1000); }
    const d = new Date(when);
    // champs date / heure : <input> (ancienne page) ou simple case cliquable qui affiche « 2026-12-06 » / « 18:00 »
    const TIME = /^\d{1,2}:\d{2}$/, DATE = /^(20\d\d\D\d{1,2}\D\d{1,2}|\d{1,2}\D\d{1,2}\D20\d\d)$/;
    const find2 = root => {
      const ins = [...root.querySelectorAll("input")].filter(i => !["radio", "checkbox"].includes(i.type) && visible(i) && !/searchInput/i.test(i.className));
      const own = [...root.querySelectorAll("div, span, button, p")].filter(e => visible(e) && (TIME.test(ownText(e)) || DATE.test(ownText(e))));
      const all = [...ins, ...own];
      const t = all.find(e => TIME.test(norm(val(e)).slice(0, 5)) || TIME.test(norm(val(e))));
      const d = all.find(e => e !== t && DATE.test(norm(val(e)).slice(0, 10)) || e !== t && /\d{4}|\d{1,2}[/.-]\d{1,2}/.test(norm(val(e))) && e.tagName === "INPUT");
      return [t, d];
    };
    let [timeInput, dateInput] = [null, null];
    // déc. 2026 : menus déroulants « Select date » (« 6 déc. 2026 ») et « Select time » (« 14:55 »)
    const trig = re => [...document.querySelectorAll('[role="combobox"]')].find(e => re.test(e.getAttribute("aria-label") || "") && visible(e));
    for (let k = 0; k < 10 && !(timeInput && dateInput); k++) {
      dateInput = trig(/date/i); timeInput = trig(/time|heure/i);
      if (timeInput && dateInput) break;
      [timeInput, dateInput] = find2(zone.parentElement || document);
      if (!(timeInput && dateInput)) [timeInput, dateInput] = find2(document);
      if (!(timeInput && dateInput)) await sleep(500);
    }
    if (!timeInput || !dateInput) {
      const html = (zone.parentElement || zone).outerHTML.replace(/<svg[\s\S]*?<\/svg>/g, "<svg/>").replace(/<path[^>]*>/g, "");
      debug("programmer", {switch: sw ? {on: swOn(), cls: String(sw.className).slice(0, 60)} : null, radio: !!radio, html: html.slice(0, 9000)});
      return "champs date/heure introuvables";
    }
    const okDate = await pickDate(dateInput, d);
    const okTime = await pickTime(timeInput, d);
    const label = `${d.toLocaleDateString("fr-FR", {weekday: "long", day: "numeric", month: "long"})} à ${pad(d.getHours())}:${pad(d.getMinutes())}`;
    if (okDate && okTime) return `✓ Programmé : ${label} (affiché : ${val(dateInput)} ${val(timeInput)})`;
    return `✗ Programmé mais ${!okDate ? "la date" : ""}${!okDate && !okTime ? " et " : ""}${!okTime ? "l'heure" : ""} à régler à la main : ${label}`;
  }
  if (p.when) {
    try {
      const r = await setSchedule(p.when);
      report.push(r.startsWith("✓") || r.startsWith("✗") ? r : `✗ Quand publier : ${r}. Choisis « Programmer » et l'heure à la main.`);
    } catch (e) { report.push("✗ Quand publier : choisis « Programmer » et l'heure à la main."); }
  } else report.push("✓ Quand publier : Maintenant");

  const allOk = report.every(r => r.startsWith("✓"));
  const verb = p.when ? "Programmer" : "Publier";

  /* ---------- 4. (mode automatique) clic final sur « Publier » / « Programmer » ---------- */
  // Seulement si TOUT est bon (légende, visibilité, date) : sinon on s'arrête et c'est toi qui finis.
  if (p.auto && allOk) {
    say(report.join("\n") + `\n\nMode automatique : attente de la fin de l'envoi à TikTok, puis clic sur « ${verb} »…`, true);
    const FINAL = /^(publier|programmer|post|schedule)$/i;
    const finalBtn = () => document.querySelector('button[data-e2e="post_video_button"]') ||
      [...document.querySelectorAll("button")].filter(b => visible(b) && FINAL.test(norm(b.textContent))).pop();
    const enabled = b => b && !b.disabled && b.getAttribute("aria-disabled") !== "true" && !/disabled/i.test(b.className);
    // 1) la vidéo doit être entièrement envoyée à TikTok (sinon le bouton est actif mais le clic ne fait rien)
    const uploading = () => leaves().some(e => !box.contains(e) && (/^\d{1,3}\s?%$/.test(norm(e.textContent)) ||
      /(en cours de téléversement|téléversement en cours|uploading|chargement en cours|traitement en cours|processing)/i.test(norm(e.textContent))));
    await waitFor(() => !uploading(), 10 * 60000);
    await sleep(3000);
    const btn = await waitFor(() => { const b = finalBtn(); return enabled(b) && !uploading() ? b : null; }, 10 * 60000);
    if (!btn) {
      debug("bouton-final", {buttons: [...document.querySelectorAll("button")].filter(visible).slice(0, 40).map(describe)});
      report.push(`✗ Mode automatique : bouton « ${verb} » introuvable ou resté grisé. Clique-le toi-même.`);
    } else {
      const SUCCESS = /(vidéo (a été )?(publiée|programmée)|publication programmée|a été programmée|a été publiée|est programmée|your video (has been|is being) (posted|scheduled|published)|video (scheduled|posted|published)|en cours de publication|being posted|gérer les publications|manage posts|importer une autre vidéo|upload another video)/i;
      let okDone = false;
      for (let attempt = 0; attempt < 2 && !okDone; attempt++) {
        const before = snapshot();
        const url0 = location.href;
        chrome.runtime.sendMessage({type: "clicked"});
        if (attempt) btn.click(); else press(btn);  // 2e essai : clic natif
        await sleep(2500);
        // fenêtre de confirmation éventuelle (« Publier maintenant », « Programmer », « Continuer », …)
        for (let k = 0; k < 2; k++) {
          const conf = leaves().find(e => !before.has(e) && /^(publier maintenant|post now|continuer|continue|confirmer|confirm|publier|post|programmer|schedule)$/i.test(norm(e.textContent))
            && !btn.contains(e) && e.closest('[role="dialog"], [class*="modal"], [class*="Modal"]'));
          if (!conf) break;
          press(conf.closest("button") || conf); await sleep(2500);
        }
        // succès : TikTok quitte la page d'import, ou un NOUVEAU message de réussite apparaît
        okDone = !!(await waitFor(() => location.href !== url0 && !/upload/i.test(location.href) ||
          leaves().some(e => !before.has(e) && !box.contains(e) && SUCCESS.test(norm(e.textContent))), 45000));
      }
      report.push(okDone ? `✓ ${verb} : cliqué automatiquement, confirmé par TikTok` : `✗ Mode automatique : clic fait, mais TikTok n'a rien confirmé. Vérifie la page.`);
      if (!okDone) debug("apres-clic", {buttons: [...document.querySelectorAll("button")].filter(visible).slice(0, 40).map(describe),
        nouveaux: leaves().filter(e => !box.contains(e)).slice(-40).map(describe)});
    }
  } else if (p.auto) {
    report.push(`✗ Mode automatique annulé : un réglage n'a pas pu être fait, donc rien n'a été publié. Corrige-le puis clique toi-même sur « ${verb} ».`);
  }

  const finalOk = report.every(r => r.startsWith("✓"));
  const sent = p.auto && finalOk;
  say(report.join("\n") + (sent ? "" : `\n\nVérifie puis clique toi-même sur « ${verb} ».`), finalOk);
  if (box.isConnected) setTimeout(() => box.remove(), finalOk ? 30000 : 90000);
  // alerte sur le téléphone ; « auto » : la vidéo est partie (ou programmée), plus rien à valider
  chrome.runtime.sendMessage({type: "report", data: {ok: finalOk, auto: sent, lines: report}});
  if (!finalOk) debug("bilan", {report});
  // TikTok affiche la liste des publications après « Programmer » : on la relève pour l'anti-doublon
  if (sent && window === top) { await sleep(4000); if (/tiktokstudio\/content/i.test(location.href)) readScheduled(); }
})();
