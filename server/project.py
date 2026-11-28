"""Le projet : covers.json (infos du mod + liste des covers) et la liste des musiques de chaque jeu."""
import json
import re
import threading
from pathlib import Path

import tools

ROOT = tools.ROOT
PROJECT_FILE = ROOT / "covers.json"
GAMES = {
    "P5R": {"name": "Persona 5 Royal", "exe": "p5r.exe", "framework": "BGME.Framework", "music": "P5R_PC"},
    "P4G": {"name": "Persona 4 Golden", "exe": "p4g.exe", "framework": "BGME.Framework", "music": "P4G_PC"},
    "P3R": {"name": "Persona 3 Reload", "exe": "p3r.exe", "framework": "BGME.Framework.P3R", "music": "P3R_PC"},
}
MODES = ("Remplacer", "Aleatoire", "Desactivee")
CUE_MIN, CUE_MAX = 18500, 18999  # IDs des nouvelles pistes créées par le mod

DEFAULT_MOD = {
    "id": "megatraducteur.covers",
    "name": "MegaTraducteur FR - Covers Persona",
    "author": "MegaTraducteur FR",
    "version": "1.0.0",
    "description": "Les covers françaises de MegaTraducteur FR dans Persona 5 Royal, Persona 4 Golden et Persona 3 Reload.",
    "youtube": "https://www.youtube.com/@MegaTraducteurFR",
    "gamebanana": "",
    "credits": "",
}

_lock = threading.RLock()


def load() -> dict:
    with _lock:
        try:
            data = json.loads(PROJECT_FILE.read_text("utf-8-sig"))
        except (OSError, ValueError):
            data = {}
        data["mod"] = {**DEFAULT_MOD, **data.get("mod", {})}
        data.setdefault("covers", [])
        return data


def save(data: dict) -> None:
    with _lock:
        PROJECT_FILE.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", "utf-8")


def find(data: dict, key: str) -> dict | None:
    return next((c for c in data["covers"] if c["key"] == key), None)


def make_key(data: dict, game: str, title: str) -> str:
    """Identifiant stable (nom de l'option dans la config Reloaded) : P5R_LifeWillChange."""
    words = re.findall(r"[A-Za-z0-9]+", title.encode("ascii", "ignore").decode() or "Cover")
    base = f"{game}_" + ("".join(w[:1].upper() + w[1:] for w in words) or "Cover")
    keys = {c["key"] for c in data["covers"]}
    key, n = base, 2
    while key in keys:
        key, n = f"{base}{n}", n + 1
    return key


def next_cue(data: dict, game: str) -> int:
    used = {c["cue_id"] for c in data["covers"] if c["game"] == game}
    for cue in range(CUE_MIN + 1, CUE_MAX + 1):
        if cue not in used:
            return cue
    raise RuntimeError("Plus d'ID libre pour ce jeu.")


def file_stem(cover: dict) -> str:
    """Nom du fichier audio dans le mod : 18501_LifeWillChange (l'ID en tête est lu par BGME/Ryo)."""
    return f"{cover['cue_id']}_{cover['key'].split('_', 1)[1]}"


# ---------- musiques des jeux (listes fournies par BGME Framework) ----------

_music_cache: dict[str, list] = {}


def music(game: str, mods_dir: Path | None) -> list[dict]:
    """Musiques du jeu : nom, catégorie, ID. Lues dans BGME Framework (installé dans Reloaded-II)."""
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
                tags = re.findall(r"\n\s+- (.+)", block.split("cue_id")[0])
                if cue and int(cue.group(1)) >= 0:
                    tracks.append({"cue_id": int(cue.group(1)), "name": name,
                                   "category": (cat.group(1).strip().strip("'\"") if cat else ""),
                                   "tags": [t.strip().strip("'\"") for t in tags]})
    if tracks:
        _music_cache[game] = tracks
    return tracks
