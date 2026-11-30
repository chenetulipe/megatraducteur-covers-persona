"""MegaTraducteur Covers Lab — serveur local (API + interface)."""
import json
import os
import shutil
import subprocess
import threading
import time
import warnings
from pathlib import Path

from fastapi import FastAPI, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

warnings.filterwarnings("ignore", category=DeprecationWarning)

import deps
import detect
import looper
import modbuild
import openings
import originals
import p4au
import p5s
import p5t
import project
import tools
import updater

ROOT = tools.ROOT
DATA = Path(os.environ["COVERS_DATA"]) if os.environ.get("COVERS_DATA") else ROOT / "data"
SOURCES = Path(os.environ["COVERS_SOURCES"]) if os.environ.get("COVERS_SOURCES") else ROOT / "sources"  # suivi par git
CACHE = DATA / "cache"
BUILD = DATA / "build"
PUBLISH = DATA / "publish"
CONFIG_FILE = DATA / "config.json"
DIST = ROOT / "web" / "dist"
AUDIO_EXT = {".wav", ".mp3", ".flac", ".ogg", ".m4a", ".aiff", ".aif", ".webm", ".opus", ".aac"}
NO_CACHE = {"Cache-Control": "no-store"}
UPDATE_EXIT = 42  # code de sortie qui demande à start.bat de relancer l'outil (mise à jour)

app = FastAPI(title="MegaTraducteur Covers Lab")
_lock = threading.RLock()


@app.exception_handler(RuntimeError)
def _tool_error(_, exc: RuntimeError):
    """Une erreur d'outil (ffmpeg, VGAudio, dotnet) devient un message lisible."""
    return JSONResponse(status_code=500, content={"detail": str(exc)})


# ---------- réglages de l'outil ----------

def load_config() -> dict:
    cfg = {"reloaded_dir": ""}
    try:
        cfg.update(json.loads(CONFIG_FILE.read_text("utf-8-sig")))
    except (OSError, ValueError):
        pass
    return cfg


def save_config(cfg: dict) -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    CONFIG_FILE.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), "utf-8")


def mod_dir() -> Path:
    return DATA / "mod" / project.load()["mod"]["id"]


# ---------- construction du mod (en arrière-plan, regroupée) ----------

BUILD_STATE = {"status": "idle", "message": "", "at": 0.0, "rebuilt": False}
_build_timer: threading.Timer | None = None
_build_lock = threading.Lock()


def run_build() -> dict:
    with _build_lock:
        BUILD_STATE.update(status="building", message="")
        try:
            res = modbuild.build(project.load(), mod_dir(), BUILD)
            BUILD_STATE.update(status="ready", message="", at=time.time(), rebuilt=res["rebuilt"])
            link_reloaded()
        except Exception as e:
            BUILD_STATE.update(status="error", message=str(e), at=time.time())
        return dict(BUILD_STATE)


def schedule_build(delay: float = 1.0) -> None:
    """Reconstruit le mod un peu après la dernière modification (plusieurs clics = une seule compilation)."""
    global _build_timer
    if _build_timer:
        _build_timer.cancel()
    BUILD_STATE.update(status="pending")
    _build_timer = threading.Timer(delay, run_build)
    _build_timer.daemon = True
    _build_timer.start()


def prepare() -> None:
    """Au lancement : construit le mod, puis encode les covers dont le mod n'a pas encore l'audio
    (dépôt tout juste cloné, nouvelle cover ajoutée sur un autre PC…)."""
    run_build()
    for c in project.load()["covers"]:
        if not source_file(c["key"]):
            continue
        view = cover_view(c, {})
        if not all(g["built"] for g in view["games"].values()):
            try:
                convert_cover(c["key"])
            except Exception as e:
                print(f"  {c['title']} : conversion impossible ({e})", flush=True)
        elif "P5T" in c["games"] and c["games"]["P5T"].get("targets") and game_dir("P5T"):
            p5t_dir = mod_dir() / "P5T" / project.file_stem(c, "P5T")
            if not p5t_dir.exists() or not any(p5t_dir.iterdir()):
                try:
                    build_p5t_pairs(c, c["games"]["P5T"])
                    schedule_build()
                except Exception as e:
                    print(f"  {c['title']} (P5T) : {e}", flush=True)


@app.on_event("startup")
def _startup():
    migrate_sources()
    threading.Thread(target=prepare, daemon=True).start()


# ---------- Reloaded-II ----------
# Le mod vit dans data/mod/<id>. Dans le dossier Mods de Reloaded-II, une jonction Windows pointe dessus :
# tout ce que l'outil change est vu tout de suite par Reloaded-II, sans copie.

def _is_link(p: Path) -> bool:
    import ctypes
    attrs = ctypes.windll.kernel32.GetFileAttributesW(str(p))
    return attrs not in (-1, 0xFFFFFFFF) and bool(attrs & 0x400)


def reloaded_paths() -> dict | None:
    if os.environ.get("COVERS_NO_RELOADED"):  # tests : ne jamais toucher au vrai Reloaded-II
        return None
    return detect.reloaded_paths(load_config().get("reloaded_dir", ""))


def _app_config(paths: dict, game: str) -> tuple[Path, dict | None]:
    f = paths["apps"] / project.GAMES[game]["exe"] / "AppConfig.json"
    try:
        return f, json.loads(f.read_text("utf-8-sig"))
    except (OSError, ValueError):
        return f, None


OUR_DEPS = ["reloaded.sharedlib.hooks", "BGME.Framework.API", "Ryo.Reloaded"]


def needed_mods(game: str) -> list[str]:
    """Mods à installer pour que les covers marchent dans ce jeu."""
    if game == "P5S":
        return []
    if game in ("P5T", "P4AU"):
        return [project.GAMES[game]["framework"], "reloaded.sharedlib.hooks"]
    if game == "P3R":
        return [project.GAMES[game]["framework"], *OUR_DEPS, "UnrealEssentials"]
    return [project.GAMES[game]["framework"], *OUR_DEPS]


def reloaded_status() -> dict:
    """Où en est le branchement avec Reloaded-II, étape par étape et jeu par jeu."""
    mid = project.load()["mod"]["id"]
    mod = mod_dir()
    paths = reloaded_paths()
    out = {"installed": bool(paths), "manual": bool(load_config().get("reloaded_dir")), "root": "", "mod": str(mod),
           "linked": False, "running": False, "games": {}}
    # P5S se patche directement dans le jeu : rien à installer ni à activer dans Reloaded-II.
    out["games"]["P5S"] = {"added": True, "framework_id": "", "missing": [], "enabled": True}
    if not paths:
        return out
    target = paths["mods"] / mid
    out.update(root=str(paths["root"]), running=deps.reloaded_running(),
               linked=target.exists() and mod.exists() and target.resolve() == mod.resolve())
    for game, info in project.GAMES.items():
        if game == "P5S":
            continue
        _, cfg = _app_config(paths, game)
        enabled = set((cfg or {}).get("EnabledMods") or [])
        ok = mid in enabled and info["framework"] in enabled and (game != "P3R" or "UnrealEssentials" in enabled)
        out["games"][game] = {"added": cfg is not None, "framework_id": info["framework"],
                              "missing": deps.missing(needed_mods(game), paths["mods"]),
                              "enabled": ok}
    return out


def link_reloaded() -> dict:
    paths = reloaded_paths()
    mod = mod_dir()
    if not paths or not paths["mods"].exists() or not mod.exists():
        return reloaded_status()
    target = paths["mods"] / mod.name
    if target.exists() and target.resolve() == mod.resolve():
        return reloaded_status()
    if _is_link(target):
        os.rmdir(target)  # retire seulement le lien, pas son contenu
    elif target.exists():
        # Ancienne copie du mod installée à la main : mise de côté
        backup = DATA / f"ancien_mod_reloaded_{time.strftime('%Y%m%d_%H%M%S')}"
        shutil.move(str(target), str(backup))
    subprocess.run(["cmd", "/c", "mklink", "/J", str(target), str(mod)], capture_output=True,
                   creationflags=tools.NO_WINDOW)
    return reloaded_status()


def write_user_mode(key: str, mode: str | None) -> None:
    """Applique un réglage directement dans la config Reloaded-II du mod (pris en compte même jeu lancé)."""
    paths = reloaded_paths()
    if not paths:
        return
    f = paths["user"] / project.load()["mod"]["id"] / "Config.json"
    try:
        cfg = json.loads(f.read_text("utf-8-sig"))
    except (OSError, ValueError):
        cfg = {}
    if mode is None:
        cfg.pop(key, None)
    else:
        cfg[key] = mode
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(cfg, indent=2), "utf-8")


def user_modes() -> dict:
    paths = reloaded_paths()
    if not paths:
        return {}
    try:
        return json.loads((paths["user"] / project.load()["mod"]["id"] / "Config.json").read_text("utf-8-sig"))
    except (OSError, ValueError):
        return {}


@app.post("/api/reloaded/link")
def api_link():
    run_build()
    return link_reloaded()


class GameIn(BaseModel):
    game: str


@app.post("/api/reloaded/enable")
def api_enable(body: GameIn):
    """Installe ce qui manque (BGME Framework, Ryo…) puis coche le mod et BGME pour le jeu dans Reloaded-II."""
    paths = reloaded_paths()
    if not paths:
        raise HTTPException(404, "Reloaded-II est introuvable.")
    if body.game not in project.GAMES:
        raise HTTPException(400, "Jeu inconnu.")
    f, cfg = _app_config(paths, body.game)
    if cfg is None:
        info = project.GAMES[body.game]
        raise HTTPException(409, f"{info['name']} n'est pas encore ajouté dans Reloaded-II : ouvre Reloaded-II, clique sur « + » et choisis {info['exe']}.")
    try:
        installed = deps.ensure(needed_mods(body.game), paths["mods"])
    except Exception as e:
        raise HTTPException(502, f"Téléchargement impossible : {e}")
    link_reloaded()
    enabled = list(cfg.get("EnabledMods") or [])
    for mid in [*needed_mods(body.game), project.load()["mod"]["id"]]:
        if mid not in enabled:
            enabled.append(mid)
    if body.game == "P3R":
        for key_list in (enabled, cfg.setdefault("SortedMods", [])):
            mod_id = project.load()["mod"]["id"]
            if "UnrealEssentials" in key_list and mod_id in key_list:
                ui, mi = key_list.index("UnrealEssentials"), key_list.index(mod_id)
                if ui > mi:
                    key_list.insert(mi, key_list.pop(ui))
    cfg["EnabledMods"] = enabled
    f.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), "utf-8")
    return {**reloaded_status(), "installed_mods": installed}


@app.post("/api/reloaded/install")
def api_install_reloaded():
    """Télécharge l'installateur officiel de Reloaded-II et le lance."""
    import urllib.request
    url = "https://github.com/Reloaded-Project/Reloaded-II/releases/latest/download/Setup.exe"
    dst = DATA / "Reloaded-II-Setup.exe"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Covers-Lab"})
        with urllib.request.urlopen(req, timeout=120) as r:
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(r.read())
    except Exception as e:
        raise HTTPException(502, f"Téléchargement de Reloaded-II impossible : {e}")
    os.startfile(str(dst))
    return {"ok": True}


# ---------- covers ----------
# Une cover = un fichier source (data/sources/<clé>.*) et, pour chaque jeu choisi, un fichier au format
# du jeu dans le mod (BGME/<JEU>/<ID>_<clé>.adx|hca), au volume de la musique d'origine et avec ses boucles.

def source_file(key: str) -> Path | None:
    files = [p for p in SOURCES.glob(key + ".*") if p.suffix.lower() in AUDIO_EXT]
    return files[0] if files else None


def p4au_dir(cover: dict) -> Path:
    """Dossier des assets P4AU refaits : un fichier FPAC par musique remplacée."""
    return mod_dir() / "P4AU" / project.file_stem(cover, "P4AU")


def built_file(cover: dict, game: str) -> Path:
    if game == "P4AU":
        return p4au_dir(cover)
    return mod_dir() / "BGME" / game / f"{project.file_stem(cover, game)}.{tools.FORMATS[game]['ext']}"


def p4au_built(cover: dict, g: dict) -> bool:
    names = p4au_asset_names(g)
    d = p4au_dir(cover)
    return bool(names) and all((d / n).exists() for n in names)


def p4au_asset_names(g: dict) -> list[str]:
    tracks = {t["cue_id"]: t for t in _music_list("P4AU")}
    return [tracks[cue]["asset"] for cue in g.get("targets", []) if cue in tracks]


def build_p4au(cover: dict, g: dict, master: Path, gain_db: float, loop: tuple[float, float] | None) -> None:
    """Refait les archives FPAC de chaque musique remplacée (une par piste)."""
    d = p4au_dir(cover)
    shutil.rmtree(d, ignore_errors=True)
    gd = game_dir("P4AU")
    if not gd or not g.get("targets"):
        return
    tracks = {t["cue_id"]: t for t in _music_list("P4AU")}
    for cue in g["targets"]:
        track = tracks.get(cue)
        if track:
            p4au.build_asset(master, gd, track, d / track["asset"], gain_db, loop)


def movie_file(game: str, path: str) -> Path:
    """Vidéo refaite : UnrealEssentials/<chemin> pour P3R, Openings/<JEU>/<chemin> pour les jeux CRI."""
    if game == "P3R":
        return mod_dir() / "UnrealEssentials" / Path(path)
    return mod_dir() / "Openings" / game / Path(path)


def cleanup_movies(key: str, game: str) -> None:
    """Retire les vidéos qui ne sont plus utilisées par aucune cover."""
    used = {(g, m["path"].lower()) for c in project.load()["covers"] for g, v in c["games"].items()
            for m in v.get("movies", [])}
    root = mod_dir() / "UnrealEssentials" if game == "P3R" else mod_dir() / "Openings" / game
    if root.exists():
        for f in root.rglob("*.*"):
            rel = f.relative_to(root).as_posix().lower()
            if (game, rel) not in used:
                f.unlink()


def cleanup_p5t(cue_id: int) -> None:
    root = mod_dir() / "P5T"
    if root.exists():
        for d in root.glob(f"{cue_id}_*"):
            shutil.rmtree(d, ignore_errors=True)


def build_p5t_pairs(c: dict, g: dict) -> None:
    """Fabrique les paires .acb/.awb P5T dans P5T/<cue_id>_<clé>/ à partir du .hca déjà encodé."""
    cleanup_p5t(g["cue_id"])
    gd = game_dir("P5T")
    hca = built_file(c, "P5T")
    if not gd or not hca.exists():
        return
    out_dir = mod_dir() / "P5T" / project.file_stem(c, "P5T")
    for cue in g.get("targets", []):
        track = p5t.BY_ID.get(cue)
        if not track:
            continue
        pair = p5t.find_pair(gd, track["output_path"])
        if pair:
            orig_acb, orig_awb = pair
            p5t.build_pair(hca, orig_acb, out_dir / orig_acb.name, out_dir / orig_awb.name)


def sync_p5s() -> None:
    """Applique les covers P5S actives dans 0x272c6efb.file et restaure celles désactivées."""
    gd = game_dir("P5S")
    if not gd:
        return
    modes = user_modes()
    active: dict[int, Path] = {}
    for c in project.load()["covers"]:
        g = c["games"].get("P5S")
        if not g or not g.get("targets"):
            continue
        mode = modes.get(project.option("P5S", c["key"]), g.get("mode", "Remplacer"))
        if mode == "Desactivee":
            continue
        ogg = built_file(c, "P5S")
        if ogg.exists():
            for cue in g["targets"]:
                active[cue] = ogg
    p5s.sync_game(gd, active, CACHE / "p5s_orig")


def game_dir(game: str) -> Path | None:
    """Dossier du jeu, d'après Reloaded-II (là où l'exe a été ajouté)."""
    paths = reloaded_paths()
    if paths:
        _, cfg = _app_config(paths, game)
        loc = (cfg or {}).get("AppLocation")
        if loc:
            return Path(loc).parent
    if game == "P5S":
        for drive in ("C:\\Program Files (x86)\\Steam", "D:\\SteamLibrary", "E:\\SteamLibrary", "F:\\SteamLibrary"):
            cand = Path(drive) / "steamapps" / "common" / "P5S"
            if (cand / p5s.BGM_FILE_REL).exists():
                return cand
    if game == "P4AU":
        for drive in ("C:\\Program Files (x86)\\Steam", "D:\\SteamLibrary", "E:\\SteamLibrary", "F:\\SteamLibrary"):
            for folder in ("P4U2", "Persona 4 Arena Ultimax"):
                cand = Path(drive) / "steamapps" / "common" / folder
                if (cand / "asset").is_dir():
                    return cand
    return None


def migrate_sources() -> None:
    """Range les fichiers sources au bon endroit : ancien dossier data/sources → sources/ (suivi par git),
    puis anciens noms (P3R_Aria… → Aria…) après le passage au format multi-jeux."""
    old_dir = DATA / "sources"
    if old_dir.exists() and old_dir != SOURCES:
        SOURCES.mkdir(parents=True, exist_ok=True)
        for f in old_dir.iterdir():
            if f.is_file() and not (SOURCES / f.name).exists():
                shutil.move(str(f), str(SOURCES / f.name))
        if not any(old_dir.iterdir()):
            old_dir.rmdir()
    data = project.load()
    for c in data["covers"]:
        old = c.get("old_key")
        if old and old != c["key"] and not source_file(c["key"]):
            src = source_file(old)
            if src:
                src.rename(src.with_name(c["key"] + src.suffix))


def parse_loop(text: str) -> tuple[float, float] | str | None:
    """« 1:05.2-2:48 » ou « 65.2-168 » (secondes) → (65.2, 168.0) ; « non » → "non" ; vide → None (auto)."""
    text = (text or "").strip().lower().replace(",", ".")
    if not text:
        return None
    if text in ("non", "no", "0"):
        return "non"

    def sec(v: str) -> float:
        parts = [float(p) for p in v.strip().split(":")]
        return sum(p * 60 ** i for i, p in enumerate(reversed(parts)))
    try:
        a, b = text.split("-", 1)
        a, b = sec(a), sec(b)
    except ValueError:
        raise HTTPException(400, "Boucle : écris « début-fin » en secondes ou minutes (ex. 1:05-2:48), ou « non ».")
    if b <= a:
        raise HTTPException(400, "Boucle : la fin doit être après le début.")
    return a, b


def _music_list(game: str) -> list[dict]:
    if game == "P5S":
        return p5s.list_tracks(game_dir("P5S"), CACHE / "p5s_tracks.json")
    if game == "P4AU":
        return p4au.list_tracks(game_dir("P4AU"), CACHE / "p4au_tracks.json")
    paths = reloaded_paths()
    return project.music(game, paths["mods"] if paths else None)


def target_lufs(game: str, g: dict) -> tuple[float, bool]:
    """Volume visé : celui des musiques d'origine remplacées (moyenne), sinon la référence du jeu."""
    tracks = {t["cue_id"]: t for t in _music_list(game)}
    values = []
    for cue in g["targets"]:
        if cue in tracks:
            v = originals.measure_track(game, game_dir(game), tracks[cue], CACHE / "loudness.json")
            if v is not None:
                values.append(v)
    if values:
        return round(sum(values) / len(values), 1), True
    return originals.DEFAULT_LUFS[game], False


def convert_cover(key: str, games: list[str] | None = None) -> dict:
    """Prépare la cover (silences, boucle, volume) puis l'encode pour chaque jeu."""
    data = project.load()
    c = project.find(data, key)
    src = source_file(key)
    if not c or not src:
        raise HTTPException(404, "Pas de fichier source pour cette cover.")
    master = CACHE / "master" / f"{key}.wav"
    stamp = f"{src.name}:{int(src.stat().st_mtime)}"
    if not master.exists() or c.get("master") != stamp:
        c["duration"] = round(tools.master(src, master), 1)
        c["lufs"] = round(tools.loudness(master), 1)
        c["master"] = stamp
        c.pop("loop_auto", None)

    manual = parse_loop(c.get("loop", ""))
    if manual is None:
        if not c.get("loop_auto"):
            c["loop_auto"] = looper.find_loop(master)
        loop = (c["loop_auto"]["start"], c["loop_auto"]["end"])
    elif manual == "non":
        loop = None
    else:
        loop = (manual[0], min(manual[1], c["duration"]))
    c["loop_used"] = list(loop) if loop else None

    for game in games or list(c["games"]):
        g = c["games"][game]
        if game == "P4AU":
            if g.get("targets"):
                lufs, measured = target_lufs(game, g)
                g["target_lufs"], g["measured"] = lufs, measured
                build_p4au(c, g, master, min(-8.0, lufs + 3.0) - c["lufs"], loop)
            else:
                shutil.rmtree(p4au_dir(c), ignore_errors=True)
            continue
        dst = built_file(c, game)
        for old in dst.parent.glob(f"{g['cue_id']}_*"):
            old.unlink()
        if g.get("targets"):
            lufs, measured = target_lufs(game, g)
            boosted = min(-8.0, lufs + 3.0)
            g["target_lufs"], g["measured"] = lufs, measured
            max_bytes = None
            if game == "P5S":
                gd = game_dir("P5S")
                caps = [p5s.slot_capacity(gd, cue) for cue in g["targets"]] if gd else []
                caps = [cap for cap in caps if cap and cap > 0]
                if caps:
                    max_bytes = min(caps)
            tools.convert(master, game, dst, boosted - c["lufs"], loop, max_bytes)
            if game == "P5T":
                build_p5t_pairs(c, g)
            elif game == "P5S":
                sync_p5s()
        elif game == "P5T":
            cleanup_p5t(g["cue_id"])
        elif game == "P5S":
            sync_p5s()
        shutil.rmtree(CACHE / "play" / f"{key}_{game}", ignore_errors=True)
        for m in g.get("movies", []):
            data_movie = openings.read_movie(game, game_dir(game), m["path"])
            res = openings.build(master, c["lufs"], data_movie, m.get("offset"), movie_file(game, m["path"]))
            m.update(result=res)
            shutil.rmtree(CACHE / "movie" / f"{key}_{game}", ignore_errors=True)

    with _lock:
        fresh = project.load()
        cur = project.find(fresh, key)
        if cur:
            for k in ("duration", "lufs", "master", "loop_auto", "loop_used"):
                if k in c:
                    cur[k] = c[k]
                else:
                    cur.pop(k, None)
            for game in c["games"]:
                if game in cur["games"]:
                    for k in ("target_lufs", "measured", "movies"):
                        if k in c["games"][game]:
                            cur["games"][game][k] = c["games"][game][k]
            project.save(fresh)
    schedule_build()
    return cover_view(project.find(project.load(), key), user_modes())


def cover_view(c: dict, modes: dict) -> dict:
    src = source_file(c["key"])
    games = {}
    for game, g in c["games"].items():
        built = built_file(c, game)
        opt = project.option(game, c["key"])
        movies = []
        for m in g.get("movies", []):
            f = movie_file(game, m["path"])
            movies.append({**m, "built": f.exists(), "version": int(f.stat().st_mtime) if f.exists() else 0})
        if game == "P4AU":
            files = [f for f in built.glob("*") if f.is_file()] if built.exists() else []
            music_ok = not g.get("targets") or p4au_built(c, g)
            version = int(max((f.stat().st_mtime for f in files), default=0))
        else:
            music_ok = built.exists() or not g.get("targets")
            version = int(built.stat().st_mtime) if built.exists() else 0
        games[game] = {**g, "movies": movies, "option": opt, "music_built": music_ok,
                       "built": music_ok and all(m["built"] for m in movies),
                       "version": version,
                       "user_mode": modes.get(opt, g.get("mode"))}
    return {**{k: v for k, v in c.items() if k != "old_key"}, "games": games, "source": src.name if src else ""}


class MovieIn(BaseModel):
    path: str
    offset: float | None = None


class GameTargets(BaseModel):
    targets: list[int] = []
    target_names: list[str] = []
    movies: list[MovieIn] = []


class CoverIn(BaseModel):
    title: str | None = None
    games: dict[str, GameTargets] | None = None
    loop: str | None = None
    description: str | None = None


def _apply_games(data: dict, c: dict, games: dict[str, GameTargets]) -> tuple[list[str], list[str]]:
    """Met à jour les jeux d'une cover. Renvoie (jeux ajoutés, jeux retirés)."""
    for game, gt in games.items():
        if game not in project.GAMES:
            raise HTTPException(400, f"Jeu inconnu : {game}.")
        if not gt.targets and not gt.movies:
            raise HTTPException(400, f"{project.GAMES[game]['name']} : choisis au moins une musique ou une vidéo à remplacer.")
    added = [g for g in games if g not in c["games"]]
    removed = [g for g in c["games"] if g not in games]
    for game in removed:
        del c["games"][game]
    for game, gt in games.items():
        old_movies = {m["path"]: m for m in c["games"].get(game, {}).get("movies", [])}
        movies = []
        for m in gt.movies:
            prev = old_movies.get(m.path, {})
            entry = {"path": m.path, "offset": m.offset}
            if prev.get("result") and prev.get("offset") == m.offset:
                entry["result"] = prev["result"]
            movies.append(entry)
        if game in c["games"]:
            c["games"][game].update(targets=gt.targets, target_names=gt.target_names, movies=movies)
        else:
            c["games"][game] = {"cue_id": project.next_cue(data, game), "targets": gt.targets,
                                "target_names": gt.target_names, "movies": movies, "mode": "Remplacer"}
    return added, removed


@app.post("/api/covers")
def add_cover(body: CoverIn):
    if not (body.title or "").strip():
        raise HTTPException(400, "Donne un nom à la cover.")
    if not body.games:
        raise HTTPException(400, "Choisis au moins un jeu et la musique qu'elle remplace.")
    parse_loop(body.loop or "")
    with _lock:
        data = project.load()
        c = {"key": project.make_key(data, body.title), "title": body.title.strip(), "games": {},
             "loop": (body.loop or "").strip(), "description": (body.description or "").strip()}
        _apply_games(data, c, body.games)
        data["covers"].append(c)
        project.save(data)
    schedule_build()
    return cover_view(c, user_modes())


@app.patch("/api/covers/{key}")
def edit_cover(key: str, body: CoverIn):
    added, removed = [], []
    with _lock:
        data = project.load()
        c = project.find(data, key)
        if not c:
            raise HTTPException(404, "Cover introuvable.")
        if body.loop is not None:
            parse_loop(body.loop)
        loop_changed = body.loop is not None and body.loop.strip() != c.get("loop", "")
        if body.title is not None and body.title.strip():
            c["title"] = body.title.strip()
        if body.description is not None:
            c["description"] = body.description.strip()
        if body.loop is not None:
            c["loop"] = body.loop.strip()
        changed_games = []
        if body.games is not None:
            if not body.games:
                raise HTTPException(400, "Garde au moins un jeu.")
            old_files = {g: p4au_dir(c) if g == "P4AU" else built_file(c, g) for g in c["games"]}
            old_cues = {g: v["cue_id"] for g, v in c["games"].items()}
            before = {g: (v.get("targets"), [(m["path"], m.get("offset")) for m in v.get("movies", [])])
                      for g, v in c["games"].items()}
            added, removed = _apply_games(data, c, body.games)
            changed_games = [g for g, v in c["games"].items() if g in before and before[g] !=
                             (v.get("targets"), [(m["path"], m.get("offset")) for m in v.get("movies", [])])]
        project.save(data)
    for game in removed:
        if game == "P4AU":
            shutil.rmtree(old_files[game], ignore_errors=True)
        elif old_files[game].exists():
            old_files[game].unlink()
        if game == "P5T":
            cleanup_p5t(old_cues[game])
        write_user_mode(project.option(game, key), None)
    for game in removed + changed_games:
        cleanup_movies(key, game)
    if source_file(key) and (loop_changed or added or changed_games):
        return convert_cover(key, None if loop_changed else added + changed_games)
    schedule_build()
    return cover_view(c, user_modes())


class ModeIn(BaseModel):
    game: str
    mode: str


@app.post("/api/covers/{key}/mode")
def set_mode(key: str, body: ModeIn):
    if body.mode not in project.MODES:
        raise HTTPException(400, "Mode inconnu.")
    with _lock:
        data = project.load()
        c = project.find(data, key)
        if not c or body.game not in c["games"]:
            raise HTTPException(404, "Cover introuvable pour ce jeu.")
        c["games"][body.game]["mode"] = body.mode
        project.save(data)
    write_user_mode(project.option(body.game, key), body.mode)
    if body.game == "P5S":
        sync_p5s()
    schedule_build()
    return cover_view(c, user_modes())


@app.delete("/api/covers/{key}")
def delete_cover(key: str):
    with _lock:
        data = project.load()
        c = project.find(data, key)
        if not c:
            raise HTTPException(404, "Cover introuvable.")
        data["covers"].remove(c)
        project.save(data)
    for game in c["games"]:
        if game == "P4AU":
            shutil.rmtree(p4au_dir(c), ignore_errors=True)
        elif built_file(c, game).exists():
            built_file(c, game).unlink()
        if game == "P5T":
            cleanup_p5t(c["games"][game]["cue_id"])
        elif game == "P5S":
            sync_p5s()
        for m in c["games"][game].get("movies", []):
            movie_file(game, m["path"]).unlink(missing_ok=True)
        write_user_mode(project.option(game, key), None)
    src = source_file(key)
    if src:
        trash = DATA / "corbeille"
        trash.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(trash / f"{time.strftime('%Y%m%d_%H%M%S')}_{src.name}"))
    schedule_build()
    return {"ok": True}


@app.post("/api/covers/{key}/source")
async def upload_source(key: str, file: UploadFile):
    if not project.find(project.load(), key):
        raise HTTPException(404, "Cover introuvable.")
    ext = Path(file.filename or "").suffix.lower()
    if ext not in AUDIO_EXT:
        raise HTTPException(400, f"Format non pris en charge ({ext or 'inconnu'}). Utilise un WAV, MP3, FLAC, OGG…")
    SOURCES.mkdir(parents=True, exist_ok=True)
    old = source_file(key)
    if old:
        old.unlink()
    (SOURCES / f"{key}{ext}").write_bytes(await file.read())
    return convert_cover(key)


@app.post("/api/covers/{key}/convert")
def reconvert(key: str):
    return convert_cover(key)


def _decoded(c: dict, game: str) -> Path:
    if game == "P4AU":
        master = CACHE / "master" / f"{c['key']}.wav"
        if not master.exists():
            raise HTTPException(404, "Cette cover n'a pas encore de fichier audio pour ce jeu.")
        return master
    built = built_file(c, game)
    if not built.exists():
        raise HTTPException(404, "Cette cover n'a pas encore de fichier audio pour ce jeu.")
    wav = CACHE / "play" / f"{c['key']}_{game}" / f"{int(built.stat().st_mtime)}.wav"
    if not wav.exists():
        shutil.rmtree(wav.parent, ignore_errors=True)
        tools.decode(built, wav)
    return wav


@app.get("/api/covers/{key}/play")
def play_cover(key: str, game: str):
    c = project.find(project.load(), key)
    if not c or game not in c["games"]:
        raise HTTPException(404, "Cover introuvable.")
    return FileResponse(_decoded(c, game), media_type="audio/wav", headers=NO_CACHE)


@app.get("/api/covers/{key}/junction")
def play_junction(key: str, game: str):
    """Les secondes avant la fin de boucle puis le début de boucle : ce qu'on entend quand la musique se répète."""
    c = project.find(project.load(), key)
    if not c or game not in c["games"] or not c.get("loop_used"):
        raise HTTPException(404, "Pas de boucle pour cette cover.")
    wav = _decoded(c, game)
    out = wav.with_name(wav.stem + "_jonction.wav")
    if not out.exists():
        tools.loop_preview(wav, tuple(c["loop_used"]), out)
    return FileResponse(out, media_type="audio/wav", headers=NO_CACHE)


@app.post("/api/covers/{key}/reveal")
def reveal(key: str):
    c = project.find(project.load(), key)
    f = source_file(key) or next((built_file(c, g) for g in (c or {}).get("games", {})), None)
    if not f or not f.exists():
        raise HTTPException(404, "Pas encore de fichier.")
    subprocess.Popen(["explorer", "/select,", str(f)])
    return {"ok": True}


@app.get("/api/music/{game}")
def music(game: str):
    if game not in project.GAMES:
        raise HTTPException(404, "Jeu inconnu.")
    return _music_list(game)


@app.get("/api/movies/{game}")
def movies(game: str):
    """Vidéos du jeu (pour choisir l'opening)."""
    if game not in openings.SUPPORTED_GAMES:
        return []
    return openings.list_movies(game, game_dir(game), CACHE / "movies.json")


@app.get("/api/movies/{game}/original")
def movie_original(game: str, path: str):
    """Bande-son d'origine d'une vidéo, pour l'écouter."""
    if game not in openings.SUPPORTED_GAMES or not game_dir(game):
        raise HTTPException(404, "Vidéos introuvables pour ce jeu.")
    wav = CACHE / "movie_orig" / game / (path.replace("/", "_") + ".wav")
    if not wav.exists():
        wav.parent.mkdir(parents=True, exist_ok=True)
        openings.original_audio_wav(openings.read_movie(game, game_dir(game), path), wav)
    return FileResponse(wav, media_type="audio/wav")


@app.get("/api/covers/{key}/movie")
def movie_cover(key: str, game: str, path: str):
    """Bande-son de la vidéo refaite avec la cover."""
    f = movie_file(game, path)
    if not f.exists():
        raise HTTPException(404, "Vidéo pas encore faite.")
    wav = CACHE / "movie" / f"{key}_{game}" / (path.replace("/", "_") + f"_{int(f.stat().st_mtime)}.wav")
    if not wav.exists():
        wav.parent.mkdir(parents=True, exist_ok=True)
        openings.original_audio_wav(f.read_bytes(), wav)
    return FileResponse(wav, media_type="audio/wav", headers=NO_CACHE)


@app.get("/api/music-match")
def music_match(name: str):
    """La même musique dans les autres jeux (pour proposer d'y mettre la cover aussi)."""
    paths = reloaded_paths()
    return project.same_music(name, paths["mods"] if paths else None)


# ---------- projet, build, publication ----------

class ModIn(BaseModel):
    name: str | None = None
    author: str | None = None
    version: str | None = None
    description: str | None = None
    youtube: str | None = None
    credits: str | None = None


@app.patch("/api/mod")
def edit_mod(body: ModIn):
    with _lock:
        data = project.load()
        data["mod"].update({k: v.strip() for k, v in body.model_dump().items() if v is not None})
        project.save(data)
    schedule_build()
    return data["mod"]


@app.post("/api/build")
def api_build():
    res = run_build()
    if res["status"] == "error":
        raise HTTPException(500, res["message"])
    return res


@app.post("/api/publish")
def api_publish(body: ModIn):
    if body.model_dump(exclude_none=True):
        edit_mod(body)
    res = run_build()
    if res["status"] == "error":
        raise HTTPException(500, res["message"])
    data = project.load()
    missing = [c["title"] for c in data["covers"] if not all(cover_view(c, {})["games"][g]["built"] for g in c["games"])]
    out = modbuild.publish(data, mod_dir(), PUBLISH)
    out["missing"] = missing
    return out


class OpenIn(BaseModel):
    what: str


@app.post("/api/open")
def open_folder(body: OpenIn):
    target = {"mod": mod_dir(), "sources": SOURCES, "publish": PUBLISH, "root": ROOT}.get(body.what)
    if not target:
        raise HTTPException(400, "Dossier inconnu.")
    target.mkdir(parents=True, exist_ok=True)
    os.startfile(str(target))
    return {"ok": True}


class ConfigIn(BaseModel):
    reloaded_dir: str | None = None


@app.post("/api/config")
def set_config(body: ConfigIn):
    if body.reloaded_dir and not detect.reloaded_paths(body.reloaded_dir):
        raise HTTPException(400, "Ce dossier ne contient pas Reloaded-II.exe. Choisis le dossier où se trouve Reloaded-II.exe.")
    cfg = load_config()
    if body.reloaded_dir is not None:
        cfg["reloaded_dir"] = body.reloaded_dir
    save_config(cfg)
    project._music_cache.clear()
    link_reloaded()
    return cfg


class BrowseIn(BaseModel):
    start: str = ""


@app.post("/api/browse")
def browse(body: BrowseIn):
    import tkinter as tk
    from tkinter import filedialog
    root = tk.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    path = filedialog.askdirectory(initialdir=body.start or None)
    root.destroy()
    return {"path": path.replace("/", "\\") if path else ""}


@app.get("/api/state")
def state():
    data = project.load()
    modes = user_modes()
    return {"mod": data["mod"], "covers": [cover_view(c, modes) for c in data["covers"]],
            "games": {k: v["name"] for k, v in project.GAMES.items()},
            "reloaded": reloaded_status(), "build": BUILD_STATE, "tools": tools.status(),
            "config": load_config(), "version": updater.current_version()}


@app.get("/api/update")
def api_check_update(force: bool = False):
    return updater.check(force)


@app.post("/api/update")
def api_apply_update():
    try:
        res = updater.apply()
    except Exception as e:
        raise HTTPException(500, f"Mise à jour impossible : {e}")
    threading.Timer(0.8, lambda: os._exit(UPDATE_EXIT)).start()  # start.bat relance l'outil
    return res


@app.get("/api/whoami")
def whoami():
    return {"app": "covers-lab", "root": str(ROOT), "version": updater.current_version()}


# ---------- interface ----------

if DIST.exists():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")


@app.get("/{path:path}")
def index(path: str):
    f = DIST / path
    if path and f.is_file() and DIST in f.resolve().parents:
        return FileResponse(f)
    return FileResponse(DIST / "index.html", headers=NO_CACHE)


def _port_free(port: int) -> bool:
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        try:
            sock.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def _already_running(port: int) -> bool:
    import urllib.request
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/whoami", timeout=2) as r:
            return json.loads(r.read()).get("app") == "covers-lab"
    except Exception:
        return False


if __name__ == "__main__":
    import sys
    import uvicorn
    import webbrowser
    port = int(os.environ.get("COVERS_PORT", "8006"))
    if not _port_free(port):
        if _already_running(port):
            # L'outil tourne déjà (autre fenêtre) : on ouvre juste la page.
            print(f"  Le Covers Lab est déjà ouvert : http://127.0.0.1:{port}")
            if not os.environ.get("COVERS_NO_BROWSER"):
                webbrowser.open(f"http://127.0.0.1:{port}")
            sys.exit(0)
        port = next((p for p in range(port + 1, port + 30) if _port_free(p)), port)
        print(f"  Port 8006 occupé par un autre programme : utilisation du port {port}.")
    print(f"  Ouvert sur http://127.0.0.1:{port}")
    if not os.environ.get("COVERS_NO_BROWSER"):
        threading.Timer(1.5, lambda: webbrowser.open(f"http://127.0.0.1:{port}")).start()
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
