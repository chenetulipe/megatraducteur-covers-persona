# IQC Covers – Persona (MegaTraducteur FR)

<img src="mod/Preview.png" width="260" alt="IQC Covers – Persona">

Les covers françaises d'[IQC](https://www.youtube.com/@IQC.musique) (dont MegaTraducteur FR fait partie) dans **Persona 5 Royal**, **Persona 4 Golden (64-bit)**, **Persona 3 Reload**, **Persona 3 Portable**, **Persona 4 Arena Ultimax**, **Persona 5 Tactica** et **Persona 5 Strikers** (PC), sous forme de mod Reloaded-II.

Le dépôt contient deux choses :
- le **Covers Lab**, l'outil qui fabrique le mod : on ajoute une cover, on dépose son audio, on choisit ce qu'elle remplace, et le mod est prêt à tester et à partager ;
- le **code du mod** (`mod/`), une petite DLL qui branche les covers sur BGME Framework.

## Pour les joueurs

Glisser le zip du mod dans la fenêtre de Reloaded-II, puis **clic droit sur le mod → Configurer le mod**. Pour chaque cover :

| Choix | Effet |
|---|---|
| **Remplace l'originale** | la cover joue à la place de la musique du jeu (au hasard entre les covers si plusieurs remplacent la même musique) |
| **Aléatoire avec l'originale** | le jeu tire au hasard entre la cover et l'originale |
| **Désactivée** | musique d'origine |

Il faut aussi activer **BGME Framework** (P5R, P4G, P3P), **BGME Framework P3R** (P3R) ou **Universal Redirector** (P5T, P4AU). Reloaded-II télécharge tout seul les dépendances. Pour **P5S**, rien à installer : l'outil écrit la cover dans le fichier de musiques du jeu, après avoir sauvegardé l'originale (réversible d'un clic).

## Covers Lab

### Installation

1. Page **Releases** du dépôt → télécharger **`Covers-Lab-…-windows.zip`**, le dézipper où on veut. Python, les outils et la DLL du mod sont déjà dedans : rien à installer.
2. Double-clic sur **`start.bat`**.

L'outil s'ouvre dans le navigateur (http://127.0.0.1:8006). Garder la fenêtre noire ouverte pendant l'utilisation. Relancer `start.bat` alors que l'outil tourne déjà rouvre simplement la page.

Le SDK .NET 8 (~280 Mo, dans `tools/`, sans droits admin) n'est téléchargé que si on ajoute ou modifie une cover, parce qu'il faut recompiler la DLL du mod. Avec « Code → Download ZIP » (sans Python inclus), il faut Python 3.12 installé : `start.bat` s'occupe des dépendances.

### Utilisation

- **Ajouter une cover** : nom, puis les musiques remplacées jeu par jeu (liste des musiques de chaque jeu, avec recherche). Une cover peut aller dans plusieurs jeux : quand la même musique existe ailleurs (Aria of the Soul dans P3R et P3P), l'outil le propose en un clic.
- **Audio** : glisser un fichier (WAV, MP3, FLAC…) sur la ligne. L'outil coupe les silences, encode au format de chaque jeu (ADX chiffré pour P5R, HCA pour P4G, P3R, P3P et P5T, Ogg Vorbis pour P5S, XWB/MS ADPCM pour P4AU) et le bouton ▶ fait écouter le fichier tel que le jeu le lira.
- **Volume** : la cover est calée sur le volume de la musique d'origine qu'elle remplace, lue directement dans les fichiers du jeu (tous les jeux sauf P3R ; rien n'est modifié). Pour P3R, dont la musique est dans les archives Unreal, un volume de référence est utilisé.
- **Remplace / Aléatoire / Désactivée** : c'est le réglage par défaut du mod, et il est appliqué tout de suite dans Reloaded-II, même jeu lancé.
- Si deux covers remplacent la même musique, elles tournent au hasard entre elles.
- **Openings (vidéos)** : dans la fenêtre d'une cover, partie « Opening », on coche la vidéo du jeu (▶ fait écouter sa bande-son d'origine pour la trouver ; celles de P3P et P3R sont repérées d'office). L'outil remplace uniquement la bande-son de la vidéo : la cover est calée toute seule sur la chanson d'origine (ou décalée à la main, en secondes), au même volume, encodée comme l'original (ADX pour P3P et P3R, HCA stéréo pour P4G, HCA 5.1 pour P5R, toutes les pistes de langue). L'image n'est pas réencodée : elle reste identique octet pour octet. Pour P3R, la vidéo est lue directement dans les `.pak` du jeu et placée dans `UnrealEssentials/`. Pour les jeux CRI (P5R, P4G, P3P), le choix Remplace / Aléatoire / Désactivée est pris en compte au lancement du jeu (Aléatoire : tirage à chaque lancement).
- **Boucle** : l'outil cherche tout seul un passage de la fin qui ressemble à un passage plus tôt, pour que la musique se répète sans coupure. Le lien « boucle 0:58 → 2:52 » fait écouter la jonction. Sans bon passage, toute la chanson boucle. On peut aussi donner les points à la main (`0:12-2:45`) ou `non`.

Le mod se met à jour tout seul après chaque changement. Il est rangé dans `data/mod/` et relié au dossier `Mods` de Reloaded-II par un raccourci (jonction Windows) : pas de copie à faire.

**Réglages** suit Reloaded-II en direct (jeu ajouté, mod coché…). Pour chaque jeu, un bouton **Installer et activer** télécharge ce qui manque (BGME Framework ou BGME Framework P3R, Ryo, et leurs propres dépendances, depuis les GitHub de leurs auteurs), les range dans `Mods` et coche le mod pour le jeu.

### Exporter le mod

Bouton **Exporter** : vérifier le nom, la version (à augmenter à chaque nouvelle version), les crédits, puis **Créer le zip**. Le zip (dans `data/publish/`) a le format attendu par Reloaded-II : on l'installe en le glissant dans sa fenêtre. Les dépendances (Ryo, BGME) sont indiquées dans le mod, Reloaded-II les télécharge.

Image du mod : `mod/Preview.png` (pour en essayer une autre sans toucher au dépôt : mettre un `Preview.png` dans `data/`).

## Comment ça marche

- `covers.json` décrit le mod et les covers. Les fichiers audio des covers sont dans `sources/` (suivi par git) : au lancement, l'outil refait tout seul les fichiers du jeu qui manquent (après un clone par exemple).
- Pour les jeux BGME (P5R, P4G, P3R, P3P), chaque cover devient une **nouvelle piste** par jeu (ID 18501, 18502…), rangée dans `BGME/<jeu>/` du mod. L'option Reloaded-II s'appelle `<JEU>_<Cover>` (ex. `P3P_AriaOfTheSoul`). BGME Framework la charge via Ryo : rien n'est écrasé dans le jeu.
- **P5T et P4AU** : les fichiers refaits (paires `.acb`/`.awb` pour P5T, archives FPAC nommées par leur MD5 pour P4AU) sont rangés dans `P5T/<cover>/` et `P4AU/<cover>/` ; au lancement, la DLL les substitue aux fichiers du jeu via Universal Redirector.
- **P5S** : l'outil remplace directement les sections Ogg chiffrées (Blowfish) dans `data/motor_rsc/data/0x272c6efb.file`, après avoir sauvegardé les originales dans `data/cache/p5s_orig/`.
- La DLL lit la config Reloaded-II et envoie à BGME un script de musique, par exemple :
  ```
  global_bgm[471]:
    music = random_song([471, 18501])
  end
  ```
- Openings : la vidéo refaite est rangée dans `Openings/<JEU>/<chemin dans l'archive du jeu>`. Au lancement, la DLL la substitue à celle du jeu via CriFs (fourni avec BGME Framework), si l'option de la cover l'autorise. Le remplacement de la bande-son (`server/usm.py`) recopie la vidéo bloc par bloc et ne change que les blocs audio, au même rythme.
- Les options de la page « Configurer le mod » sont générées à partir de `covers.json` (`mod/Generated/`), puis la DLL est compilée par l'outil.
- Les ID des musiques d'origine viennent des listes de BGME Framework (`Reloaded-II/Mods/BGME.Framework/<jeu>_PC/music.yaml`). Pour P5T, P5S et P4AU, l'outil lit directement les fichiers du jeu (catalogue fourni pour P5T, sections KOVS pour P5S, en-têtes `.xwb` des archives FPAC pour P4AU) et garde la liste en cache dans `data/cache/`.

## Développement

- `server/` : serveur Python (FastAPI) : covers, conversion, Reloaded-II et dépendances, compilation, export.
- `web/` : interface (React + Vite). `web/dist` est la version compilée, utilisée telle quelle. Pour la modifier : `cd web && npm install && npm run build`.
- `mod/` : code C# du mod Reloaded-II.

Publication : automatique. À chaque modification du mod ou de l'outil sur `main` (nouvelle cover, audio…), GitHub Actions (`.github/workflows/release.yml`) numérote la version, fabrique le zip du mod pour les joueurs et le Covers Lab tout compris, publie une nouvelle Release et supprime les anciennes : il n'en reste qu'une. Liens fixes : `releases/latest/download/IQC-Covers-Persona.zip` (joueurs) et `releases/latest/download/Covers-Lab-windows.zip` (outil). L'outil installé propose la mise à jour tout seul (covers, audio et mod gardés).
