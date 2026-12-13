// Service worker : parle à ClipMaker (sur ce PC) à la place de la page TikTok.
const API = "http://127.0.0.1:8000";
let taken = null; // un même clip n'est déposé qu'une fois (la page TikTok peut avoir plusieurs cadres)

chrome.runtime.onMessage.addListener((msg, _sender, reply) => {
  if (msg.type === "pending") {
    fetch(API + "/api/studio/pending").then(r => r.json())
      .then(p => {
        // mise à jour automatique : ClipMaker a une version plus récente de l'extension sur le disque
        if (p.ext_version && p.ext_version !== chrome.runtime.getManifest().version) {
          reply({pending: false, reload: true});
          setTimeout(() => chrome.runtime.reload(), 300);
          return;
        }
        reply(p.pending && p.file !== taken ? p : {pending: false});
      })
      .catch(() => reply({pending: false}));
    return true;
  }
  if (msg.type === "done") {
    fetch(API + "/api/studio/done", {method: "POST"}).catch(() => {});
  }
  if (msg.type === "report") {  // bilan (prêt / à finir à la main) : ClipMaker l'envoie sur le téléphone
    fetch(API + "/api/studio/report", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(msg.data)}).catch(() => {});
  }
  if (msg.type === "clicked") {  // « Programmer » va être cliqué : ClipMaker ne renverra jamais ce clip sans vérifier
    fetch(API + "/api/studio/clicked", {method: "POST"}).catch(() => {});
  }
  if (msg.type === "scheduled") {  // liste des publications TikTok Studio (titres + dates) : anti-doublon
    fetch(API + "/api/studio/scheduled", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({rows: msg.rows})}).catch(() => {});
  }
  if (msg.type === "delete_list") {  // posts programmés à retirer de TikTok Studio (anciens clips remplacés)
    fetch(API + "/api/studio/delete-list").then(r => r.json()).then(reply).catch(() => reply(null));
    return true;
  }
  if (msg.type === "deleted") {
    fetch(API + "/api/studio/deleted", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(msg.data)}).catch(() => {});
  }
  if (msg.type === "close_me" && _sender.tab && /tiktokstudio\/content.*cm=stats/.test(_sender.tab.url || _sender.url || "")) {
    chrome.tabs.remove(_sender.tab.id).catch(() => {});  // onglet de relevé des vues ouvert par ClipMaker
  }
  if (msg.type === "debug") {  // relevé de la page (structure des réglages) pour adapter l'extension
    fetch(API + "/api/studio/debug", {method: "POST", body: JSON.stringify(msg.data)}).catch(() => {});
  }
});

// le fichier vidéo est envoyé à la page par morceaux (base64), via un port
chrome.runtime.onConnect.addListener(port => {
  if (port.name !== "file") return;
  port.onMessage.addListener(async ({file}) => {
    if (taken === file) return port.postMessage({error: "déjà déposé"});
    taken = file;
    try {
      const r = await fetch(API + file);
      if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || "clip introuvable");
      const buf = new Uint8Array(await r.arrayBuffer());
      const CH = 3 * 1024 * 1024;
      for (let i = 0; i < buf.length; i += CH) {
        const part = buf.subarray(i, i + CH);
        let s = "";
        for (let j = 0; j < part.length; j += 0x8000) s += String.fromCharCode.apply(null, part.subarray(j, j + 0x8000));
        port.postMessage({chunk: btoa(s)});
      }
      port.postMessage({end: true});
    } catch (e) {
      taken = null;
      port.postMessage({error: String(e.message || e)});
    }
  });
});
