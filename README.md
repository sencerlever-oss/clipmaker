# ClipMaker

Transforme de longues vidéos (fichier, lien YouTube ou Twitch) en **clips verticaux** pour TikTok, YouTube Shorts et
Instagram Reels. L'IA (Gemini) choisit les meilleurs moments, écrit les titres et ajoute les sous-titres.
Tu peux ensuite programmer les clips sur tes comptes, à la main ou en automatique.

![Vue d'ensemble](docs/1-vue-ensemble.png)

**[⬇️ Télécharger ClipMaker (zip complet, Windows)](https://github.com/sencerlever-oss/clipmaker/releases/latest)**

Aucune clé, aucun compte et aucune vidéo ne sont fournis : chacun utilise les siens.

---

## Sommaire

1. [Installation](#1-installation-une-seule-fois)
2. [Faire des clips](#2-faire-des-clips)
3. [Clipping automatique par thème (IA)](#3-clipping-automatique-par-thème-onglet--thème--ia-)
4. [Publier sur TikTok](#4-publier-sur-tiktok-le-plus-simple)
5. [YouTube et Instagram](#5-youtube-et-instagram-facultatif)
6. [En cas de problème](#6-en-cas-de-problème)

---

## 1. Installation (une seule fois)

ClipMaker tourne sur **Windows**, sur ton PC.

1. **Python** : installe [Python 3.11 ou plus récent](https://www.python.org/downloads/).
   ⚠️ Pendant l'installation, coche **« Add Python to PATH »**.
2. **ClipMaker** : télécharge le [zip complet](https://github.com/sencerlever-oss/clipmaker/releases/latest)
   (ou bouton vert **Code**, puis **Download ZIP**) et dézippe-le où tu veux, par exemple dans Documents.
3. **Dépendances** : dans le dossier, fais un clic droit dans un espace vide, puis « Ouvrir dans le Terminal ».
   Tape ensuite :
   ```
   python -m venv .venv
   .venv\Scripts\python -m pip install -r requirements.txt
   ```
   Compte quelques minutes.
4. **Clé IA gratuite** : va sur https://aistudio.google.com/apikey et clique « Create API key ».
   Ouvre `start.bat` avec le Bloc-notes, remplace `COLLE_TA_CLE_GEMINI_ICI` par ta clé, puis enregistre.
   Pour vérifier la clé : double-clique `verifier_cles.bat`.
5. **Lancement** : double-clique `start.bat`. Le site s'ouvre sur http://127.0.0.1:8000.
   Laisse la fenêtre noire ouverte : si tu la fermes, ClipMaker s'arrête.

> Démarrage avec Windows (facultatif) : `Win + R`, tape `shell:startup`, puis mets dans ce dossier un raccourci
> vers `demarrage.vbs` (il lance ClipMaker sans fenêtre).

---

## 2. Faire des clips

![Créer des clips](docs/5-creer.png)

- Onglet **Créer** : dépose une vidéo ou colle un lien YouTube / Twitch.
- Les clips arrivent dans **Bibliothèque**, avec une note sur 10. Ouvre un clip pour modifier le titre,
  les sous-titres, le cadrage, etc.
- Le PC doit rester allumé pendant le traitement.

![Bibliothèque](docs/6-bibliotheque.png)

- Onglet **Publications** : le planning de tout ce qui est programmé, en liste ou en calendrier.

![Publications](docs/8-publications.png)

> Ne clippe que des vidéos dont tu as le droit de reprendre des extraits.

---

## 3. Clipping automatique par thème (onglet « Thème / IA »)

### Choisir un thème
En haut de l'onglet, choisis un thème de départ : **Espace / nature**, **Gaming**, **Humour**, **Podcasts**,
ou **Thème libre**.

### Le régler en parlant à l'IA
Écris ce que tu veux en français normal, par exemple :

- « je veux des clips sur les fonds marins »
- « prends surtout la chaîne X »
- « des titres plus courts »
- « pas de séries, des clips complets »
- « évite les vidéos pour enfants »

| Parler à l'IA | Le profil du thème, modifiable à la main |
|---|---|
| ![Chat IA](docs/2-chat-ia.png) | ![Profil du thème](docs/3-profil-theme.png) |

L'IA met à jour le **profil du thème**, à droite :

| Réglage | À quoi il sert |
|---|---|
| Recherches YouTube | ce que ClipMaker tape dans YouTube pour trouver des vidéos |
| Mots-clés obligatoires | une vidéo trouvée doit en contenir un dans son titre (évite le hors-sujet) |
| Mots bonus / exclus | font passer une vidéo devant, ou l'écartent |
| Chaînes préférées | prises en priorité (« filtrer » : ne garder que leurs vidéos sur le thème) |
| Style et exemples de titres | comment l'IA écrit les titres des clips |
| Séries « Partie 1/2 » | découpe une histoire en plusieurs clips qui se suivent |
| Clips par jour, vues min., durées | rythme de publication et qualité des vidéos retenues |

Tu peux tout corriger à la main, puis cliquer **Enregistrer le profil**.

### Voir ce que le thème trouve
**Chercher des vidéos** montre les vidéos YouTube que ce thème trouverait (simple aperçu, rien n'est lancé).

![Aperçu des vidéos trouvées](docs/4-apercu-videos.png)

### Lancer le clipping auto
Coche **Clipping auto allumé**. Toutes les 30 min, ClipMaker prend les meilleures vidéos du thème, en fait des
clips et les programme (1 à 5 par jour, 3 jours d'avance) sur les comptes cochés par défaut.
Sans compte connecté, les clips restent dans la Bibliothèque. En série, « PARTIE 1/2 » s'affiche sous les
sous-titres et les parties sortent dans l'ordre. **Lancer maintenant** fait un passage tout de suite.

---

## 4. Publier sur TikTok (le plus simple)

Ça passe par une **extension de navigateur** qui remplit TikTok Studio à ta place : pas besoin d'appli développeur.
Navigateurs compatibles : Chrome, Opera, Opera GX, Edge, Brave, Vivaldi (pas Firefox ni Safari).
ClipMaker ouvre TikTok Studio dans le premier installé, dans cet ordre : Chrome, Opera GX, Opera, Brave, Vivaldi,
Edge. **C'est dans ce navigateur-là** qu'il faut installer l'extension et se connecter à TikTok.

1. **Installer l'extension** (une seule fois) :
   - ouvre la page des extensions (`chrome://extensions`, `edge://extensions`, `opera://extensions`,
     `brave://extensions`) ;
   - active le **Mode développeur** (en haut à droite) ;
   - clique **Charger l'extension non empaquetée** et choisis le dossier `extension` de ClipMaker.
2. **Se connecter à TikTok** : dans ce même navigateur, va sur https://www.tiktok.com et connecte-toi.
3. **Envoyer un clip** : dans ClipMaker, ouvre un clip. Dans « Sur le compte », choisis
   « Mon TikTok · (ton navigateur) », règle la date et l'heure, puis :
   - **Envoyer dans TikTok Studio** : l'extension dépose la vidéo, colle la légende et règle la date.
     Tu vérifies, puis tu cliques toi-même sur Programmer.
   - **Publier tout seul** : pareil, mais l'extension clique elle-même sur Programmer / Publier.

TikTok n'accepte une programmation qu'entre 15 minutes et 10 jours à l'avance.

---

## 5. YouTube et Instagram (facultatif)

Ces plateformes demandent de créer sa propre « appli développeur » (gratuit, une seule fois).
Les identifiants se collent dans **Réglages**, puis on clique **Connecter** dans l'onglet **Comptes**.

![Comptes](docs/7-comptes.png)

### YouTube (Google)
1. Sur https://console.cloud.google.com, crée un projet.
2. « API et services », puis « Bibliothèque » : active **YouTube Data API v3**.
3. « Écran de consentement OAuth » : type **Externe**. Ajoute-toi en « utilisateur test », puis clique
   **Publier l'application** (sinon la connexion expire tous les 7 jours).
4. « Identifiants », puis « Créer », puis « ID client OAuth » : type **Application Web**.
   URI de redirection autorisée : `http://127.0.0.1:8000/oauth/youtube/callback`
5. Copie l'ID client et le code secret dans **Réglages > YouTube**.
6. **Comptes > Connecter YouTube**. Sur l'écran « Google n'a pas validé cette application », clique
   « Paramètres avancés », puis « Continuer ».

### Instagram (Meta)
Il faut un compte Instagram **pro** (Créateur ou Entreprise) relié à une page Facebook.
1. Sur https://developers.facebook.com : « Mes applications », puis « Créer une app » (type Entreprise).
2. Ajoute le produit « Connexion Facebook » / « Instagram ».
3. Copie l'App ID et la clé secrète dans **Réglages > Meta**.
4. Meta exige une adresse https pour le retour de connexion : il faut un tunnel (Tailscale Funnel, ngrok…).
   Mets son adresse dans **Réglages > Adresse de ClipMaker**.
5. **Comptes > Connecter Instagram**.

### Accès depuis le téléphone
**Réglages > Accès à distance** crée une adresse https temporaire vers ton PC, protégée par un mot de passe.
Le programme nécessaire (cloudflared) se télécharge tout seul la première fois.

---

## 6. En cas de problème

- **Le site ne s'ouvre pas** : vérifie que la fenêtre de `start.bat` est ouverte et n'affiche pas d'erreur.
- **« Clé Gemini » refusée** : relance `verifier_cles.bat`, puis recrée une clé si besoin.
- **L'IA du thème ne répond pas** : même chose, c'est la clé Gemini.
- **TikTok ne se remplit pas** : vérifie que l'extension est activée et que tu es connecté à TikTok dans ce
  navigateur, puis recharge la page TikTok Studio.
- **Après une mise à jour de l'extension** : page des extensions, puis la flèche « Recharger » sur ClipMaker.
- **YouTube bloque (« not a bot »)** : c'est souvent passager, ClipMaker réessaie tout seul plus tard.
