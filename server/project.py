"""Le projet : covers.json (infos du mod + liste des covers) et la liste des musiques de chaque jeu.

Une cover peut aller dans plusieurs jeux (Aria of the Soul : P3R et P3P). Pour chaque jeu elle a :
- un ID de nouvelle piste (cue_id, 18501, 18502…),
- les musiques d'origine qu'elle remplace (targets),
- son mode (Remplacer / Aleatoire / Desactivee).
L'option dans Reloaded-II s'appelle <JEU>_<clé> (P3R_AriaOfTheSoul).
"""
import json
import re
import threading
import unicodedata
from pathlib import Path

import p5s
import p5t
import tools

ROOT = tools.ROOT
PROJECT_FILE = ROOT / "covers.json"
GAMES = {
    "P5R": {"name": "Persona 5 Royal", "exe": "p5r.exe", "framework": "BGME.Framework", "music": "P5R_PC"},
    "P4G": {"name": "Persona 4 Golden", "exe": "p4g.exe", "framework": "BGME.Framework", "music": "P4G_PC"},
    "P3R": {"name": "Persona 3 Reload", "exe": "p3r.exe", "framework": "BGME.Framework.P3R", "music": "P3R_PC"},
    "P3P": {"name": "Persona 3 Portable", "exe": "p3p.exe", "framework": "BGME.Framework", "music": "P3P_PC"},
    "P4AU": {"name": "Persona 4 Arena Ultimax", "exe": "p4u2.exe", "framework": "reloaded.universal.redirector", "music": "P4AU_PC"},
    "P5T": {"name": "Persona 5 Tactica", "exe": "persona 5 tactica.exe", "framework": "reloaded.universal.redirector", "music": "P5T_PC"},
    "P5S": {"name": "Persona 5 Strikers", "exe": "game.exe", "framework": "", "music": "P5S_PC"},
}
MODES = ("Remplacer", "Aleatoire", "Desactivee")
CUE_MIN, CUE_MAX = 18500, 18999  # IDs des nouvelles pistes créées par le mod

DEFAULT_MOD = {
    "id": "megatraducteur.covers",
    "name": "IQC Covers - Persona",
    "author": "IQC (MegaTraducteur FR)",
    "version": "1.0.0",
    "description": "Les covers françaises d'IQC / MegaTraducteur FR dans les jeux Persona.",
    "youtube": "https://www.youtube.com/@IQC.musique",
    "credits": "",
}

_lock = threading.RLock()


def _migrate(data: dict) -> bool:
    """Ancien format (une cover = un jeu, clé « P3R_Nom ») vers le format multi-jeux."""
    changed = False
    for c in data["covers"]:
        if "games" in c:
            continue
        game = c.pop("game")
        old_key = c["key"]
        if old_key.startswith(game + "_"):
            c["key"] = old_key[len(game) + 1:]
        c["games"] = {game: {"cue_id": c.pop("cue_id"), "targets": c.pop("targets"),
                             "target_names": c.pop("target_names", []), "mode": c.pop("mode", "Remplacer")}}
        c.pop("youtube", None)
        c["old_key"] = old_key
        changed = True
    return changed


def load() -> dict:
    with _lock:
        try:
            data = json.loads(PROJECT_FILE.read_text("utf-8-sig"))
        except (OSError, ValueError):
            data = {}
        data["mod"] = {**DEFAULT_MOD, **data.get("mod", {})}
        data.setdefault("covers", [])
        if _migrate(data):
            save(data)
        return data


def save(data: dict) -> None:
    with _lock:
        out = json.loads(json.dumps(data))
        for c in out["covers"]:
            c.pop("old_key", None)
        PROJECT_FILE.write_text(json.dumps(out, indent=2, ensure_ascii=False) + "\n", "utf-8")


def find(data: dict, key: str) -> dict | None:
    return next((c for c in data["covers"] if c["key"] == key), None)


def option(game: str, key: str) -> str:
    """Nom de l'option dans la config Reloaded-II (et de la propriété C#)."""
    return f"{game}_{key}"


def make_key(data: dict, title: str) -> str:
    """Identifiant stable tiré du nom : « Aria of the Soul » → AriaOfTheSoul."""
    ascii_title = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode()
    words = re.findall(r"[A-Za-z0-9]+", ascii_title)
    base = "".join(w[:1].upper() + w[1:] for w in words) or "Cover"
    if base[0].isdigit():
        base = "Cover" + base
    keys = {c["key"] for c in data["covers"]}
    key, n = base, 2
    while key in keys:
        key, n = f"{base}{n}", n + 1
    return key


def next_cue(data: dict, game: str) -> int:
    used = {c["games"][game]["cue_id"] for c in data["covers"] if game in c.get("games", {})}
    for cue in range(CUE_MIN + 1, CUE_MAX + 1):
        if cue not in used:
            return cue
    raise RuntimeError("Plus d'ID libre pour ce jeu.")


def file_stem(cover: dict, game: str) -> str:
    """Nom du fichier audio dans le mod : 18501_LifeWillChange (l'ID en tête est lu par BGME/Ryo)."""
    return f"{cover['games'][game]['cue_id']}_{cover['key']}"


# ---------- musiques des jeux (listes fournies par BGME Framework) ----------

_music_cache: dict[str, list] = {}


def music(game: str, mods_dir: Path | None) -> list[dict]:
    """Musiques du jeu : nom, catégorie, ID. Lues dans BGME Framework (ou catalogue P5T)."""
    if game == "P5T":
        return p5t.TRACKS
    if game in ("P5S", "P4AU"):
        return []
    if game in _music_cache:
        return _music_cache[game]
    tracks = []
    if mods_dir:
        f = mods_dir / "BGME.Framework" / GAMES[game]["music"] / "music.yaml"
        if f.exists():
            text = f.read_text("utf-8", "ignore")
            for block in re.split(r"\n- name: ", "\n" + text.split("tracks:", 1)[-1])[1:]:
                name = block.split("\n", 1)[0].strip().strip("'\"")
                cue = re.search(r"\n\s+cue_id: (-?\d+)", block)
                cat = re.search(r"\n\s+category: (.*)", block)
                path = re.search(r"\n\s+output_path: (.*)", block)
                tags = re.findall(r"\n\s+- (.+)", block.split("cue_id")[0])
                if cue and int(cue.group(1)) >= 0:
                    tracks.append({"cue_id": int(cue.group(1)), "name": name,
                                   "category": (cat.group(1).strip().strip("'\"") if cat else ""),
                                   "tags": [t.strip().strip("'\"") for t in tags],
                                   "output_path": path.group(1).strip() if path else ""})
    if tracks:
        _music_cache[game] = tracks
    return tracks


def _norm(name: str) -> str:
    """Nom simplifié pour retrouver la même musique d'un jeu à l'autre."""
    name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    name = re.sub(r"\(.*?\)|-[^-]*-", " ", name)  # « (Interlude) », « -Reload- »…
    return " ".join(re.findall(r"[a-z0-9]+", name))


def same_music(name: str, mods_dir: Path | None) -> dict[str, list[dict]]:
    """Les musiques qui portent le même nom dans chaque jeu (Aria of the Soul → P3R, P3P)."""
    key = _norm(name)
    out = {}
    for game in GAMES:
        found = [t for t in music(game, mods_dir) if key and _norm(t["name"]) == key]
        if found:
            out[game] = found
    return out
