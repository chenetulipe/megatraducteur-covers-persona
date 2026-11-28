# MegaTraducteur FR – Covers Persona

Les covers françaises de [MegaTraducteur FR](https://www.youtube.com/@MegaTraducteurFR) dans **Persona 5 Royal**, **Persona 4 Golden (64-bit)** et **Persona 3 Reload** (PC), sous forme de mod Reloaded-II.

Le dépôt contient deux choses :
- le **Covers Lab**, l'outil qui fabrique le mod : on ajoute une cover, on dépose son audio (ou on la télécharge depuis YouTube), on choisit ce qu'elle remplace, et le mod est prêt à tester et à publier ;
- le **code du mod** (`mod/`), une petite DLL qui branche les covers sur BGME Framework.

## Pour les joueurs

Le mod se télécharge sur GameBanana. Dans Reloaded-II : **clic droit sur le mod → Configurer le mod**. Pour chaque cover :

| Choix | Effet |
|---|---|
| **Remplace l'originale** | la cover joue à la place de la musique du jeu |
| **Aléatoire avec l'originale** | le jeu tire au hasard entre la cover et l'originale |
| **Désactivée** | musique d'origine |

Il faut aussi activer **BGME Framework** (P5R, P4G) ou **BGME Framework P3R** (P3R). Ryo Framework et BGME Framework API sont téléchargés tout seuls par Reloaded-II.

## Covers Lab

### Installation

1. **Code → Download ZIP** (ou les Releases), dézipper où on veut.
2. Double-clic sur **`start.bat`**.

Au premier lancement, tout s'installe tout seul : Python (si besoin), ffmpeg, yt-dlp, VGAudio, vgmstream et le SDK .NET 8 (dans `tools/`, sans droits admin). L'outil s'ouvre ensuite dans le navigateur (http://127.0.0.1:8006). Garder la fenêtre noire ouverte pendant l'utilisation.

### Utilisation

- **Ajouter une cover** : nom, jeu, musique remplacée (liste des musiques du jeu, avec recherche), lien YouTube facultatif.
- **Audio** : glisser un fichier (WAV, MP3, FLAC…) sur la ligne, ou bouton **YouTube**. L'outil coupe les silences, normalise le volume et encode au format du jeu (ADX chiffré pour P5R, HCA pour P4G/P3R). Le bouton ▶ fait écouter le fichier tel que le jeu le lira.
- **Remplace / Aléatoire / Désactivée** : c'est le réglage par défaut du mod, et il est appliqué tout de suite dans Reloaded-II, même jeu lancé.
- Si deux covers remplacent la même musique, elles tournent au hasard entre elles.
- **Boucle** : par défaut toute la chanson boucle. On peut donner des points de boucle en échantillons (`352800-5000000`) ou `non`.

Le mod se met à jour tout seul après chaque changement. Il est rangé dans `data/mod/` et relié au dossier `Mods` de Reloaded-II par un raccourci (jonction Windows) : pas de copie à faire. **Réglages** vérifie que tout est branché (Reloaded-II, Ryo, BGME, mod activé pour chaque jeu) et propose d'activer le mod.

### Publier sur GameBanana

Bouton **Publier** :
1. vérifier le nom, la version (à augmenter à chaque publication), les crédits ;
2. **Créer le zip** : `data/publish/` contient le zip du mod, `Preview.png` et `description_gamebanana.txt` (texte à coller sur la page) ;
3. sur GameBanana : une page par jeu (P5R, P4G, P3R), le même zip marche pour les trois.

Le zip a le format attendu par Reloaded-II (un dossier de mod à la racine) : les joueurs l'installent en le glissant dans Reloaded-II ou avec le bouton « 1-Click Install » de GameBanana. Les dépendances (Ryo, BGME) sont indiquées dans le mod, Reloaded-II les télécharge.

Pour changer l'image du mod : mettre un `Preview.png` dans `data/`.

## Comment ça marche

- `covers.json` décrit le mod et les covers. Les fichiers audio restent hors de git (`data/`).
- Chaque cover devient une **nouvelle piste** (ID 18501, 18502… par jeu), rangée dans `BGME/<jeu>/` du mod. BGME Framework la charge via Ryo : rien n'est écrasé dans le jeu.
- La DLL lit la config Reloaded-II et envoie à BGME un script de musique, par exemple :
  ```
  global_bgm[471]:
    music = random_song([471, 18501])
  end
  ```
- Les options de la page « Configurer le mod » sont générées à partir de `covers.json` (`mod/Generated/`), puis la DLL est compilée par l'outil.
- Les ID des musiques d'origine viennent des listes de BGME Framework (`Reloaded-II/Mods/BGME.Framework/<jeu>_PC/music.yaml`).

## Développement

- `server/` : serveur Python (FastAPI) : covers, conversion, YouTube, Reloaded-II, compilation, publication.
- `web/` : interface (React + Vite). `web/dist` est la version compilée, utilisée telle quelle. Pour la modifier : `cd web && npm install && npm run build`.
- `mod/` : code C# du mod Reloaded-II.

Pour publier une version de l'outil : changer `VERSION`, puis créer une Release GitHub avec le tag correspondant (`v1.1.0`). L'outil propose alors la mise à jour (les covers, l'audio et le mod sont gardés).
