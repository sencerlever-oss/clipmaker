# ClipMaker

Transforme de longues vidéos (fichier, lien YouTube ou Twitch) en clips verticaux pour TikTok, YouTube Shorts et
Instagram Reels. L'IA (Gemini) choisit les meilleurs moments, écrit les titres et ajoute les sous-titres.
Tu peux ensuite programmer les clips sur tes comptes.

![Vue d'ensemble](docs/1-vue-ensemble.png)

## Clipping automatique par thème

Dans l'onglet **Thème / IA**, tu choisis le thème des vidéos à clipper : espace et nature, gaming, humour, podcasts,
ou un thème libre. Ensuite, tu règles ce thème en parlant à l'IA en français normal :

- « je veux des clips sur les fonds marins »
- « prends surtout la chaîne X »
- « des titres plus courts »
- « pas de séries, des clips complets »

| Parler à l'IA | Profil du thème modifiable |
|---|---|
| ![Chat IA](docs/2-chat-ia.png) | ![Profil](docs/3-profil-theme.png) |

L'IA met à jour le profil : recherches YouTube, chaînes prioritaires, mots-clés, style des titres,
séries « Partie 1/2 ». Le bouton « Chercher des vidéos » montre ce que le thème trouve avant de lancer quoi que ce soit.

![Aperçu des vidéos trouvées](docs/4-apercu-videos.png)

Quand « Clipping auto » est coché, ClipMaker cherche des vidéos du thème toutes les 30 min, en fait des clips
et les programme (1 à 5 par jour, 3 jours d'avance).

## Installation (Windows)

1. Installe [Python 3.11 ou plus récent](https://www.python.org/downloads/) en cochant « Add Python to PATH ».
2. Télécharge ce dépôt (bouton vert **Code**, puis **Download ZIP**) et dézippe-le.
3. Dans le dossier, ouvre un terminal et tape :
   ```
   python -m venv .venv
   .venv\Scripts\python -m pip install -r requirements.txt
   ```
4. Crée ta clé Gemini gratuite sur https://aistudio.google.com/apikey et colle-la dans `start.bat`,
   à la place de `COLLE_TA_CLE_GEMINI_ICI`.
5. Double-clique `start.bat` : le site s'ouvre sur http://127.0.0.1:8000.

Le guide complet est dans [LISEZMOI.txt](LISEZMOI.txt) : publication TikTok via l'extension, YouTube, Instagram.

Aucune clé, aucun compte et aucune donnée ne sont fournis : chacun utilise les siens.
Ne clippe que des vidéos dont tu as le droit de reprendre des extraits.
