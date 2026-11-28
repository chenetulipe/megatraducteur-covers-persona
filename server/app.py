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
import modbuild
import project
import tools
import updater

ROOT = tools.ROOT
DATA = Path(os.environ["COVERS_DATA"]) if os.environ.get("COVERS_DATA") else ROOT / "data"
SOURCES = DATA / "sources"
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


@app.on_event("startup")
def _startup():
    threading.Thread(target=run_build, daemon=True).start()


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
    return [project.GAMES[game]["framework"], *OUR_DEPS]


def reloaded_status() -> dict:
    """Où en est le branchement avec Reloaded-II, étape par étape et jeu par jeu."""
    mid = project.load()["mod"]["id"]
    mod = mod_dir()
    paths = reloaded_paths()
    out = {"installed": bool(paths), "manual": bool(load_config().get("reloaded_dir")), "root": "", "mod": str(mod),
           "linked": False, "running": False, "games": {}}
    if not paths:
        return out
    target = paths["mods"] / mid
    out.update(root=str(paths["root"]), running=deps.reloaded_running(),
               linked=target.exists() and mod.exists() and target.resolve() == mod.resolve())
    for game, info in project.GAMES.items():
        _, cfg = _app_config(paths, game)
        enabled = set((cfg or {}).get("EnabledMods") or [])
        out["games"][game] = {"added": cfg is not None, "framework_id": info["framework"],
                              "missing": deps.missing(needed_mods(game), paths["mods"]),
                              "enabled": mid in enabled and info["framework"] in enabled}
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
    for mid in (project.GAMES[body.game]["framework"], project.load()["mod"]["id"]):
        if mid not in enabled:
            enabled.append(mid)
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

def source_file(key: str) -> Path | None:
    files = [p for p in SOURCES.glob(key + ".*") if p.suffix.lower() in AUDIO_EXT]
    return files[0] if files else None


def built_file(cover: dict) -> Path:
    return mod_dir() / "BGME" / cover["game"] / f"{project.file_stem(cover)}.{tools.FORMATS[cover['game']]['ext']}"


def cover_view(c: dict, modes: dict) -> dict:
    src = source_file(c["key"])
    built = built_file(c)
    return {**c, "source": src.name if src else "", "built": built.exists(),
            "version": int(built.stat().st_mtime) if built.exists() else 0,
            "user_mode": modes.get(c["key"], c.get("mode"))}


def convert_cover(key: str) -> dict:
    data = project.load()
    c = project.find(data, key)
    src = source_file(key)
    if not c or not src:
        raise HTTPException(404, "Pas de fichier source pour cette cover.")
    dst = built_file(c)
    for old in dst.parent.glob(f"{c['cue_id']}_*"):
        old.unlink()
    duration = tools.convert(src, c["game"], dst, c.get("loop", ""))
    with _lock:
        data = project.load()
        project.find(data, key)["duration"] = round(duration, 1)
        project.save(data)
    shutil.rmtree(CACHE / key, ignore_errors=True)
    schedule_build()
    return cover_view(project.find(project.load(), key), user_modes())


class CoverIn(BaseModel):
    game: str | None = None
    title: str | None = None
    targets: list[int] | None = None
    target_names: list[str] | None = None
    mode: str | None = None
    loop: str | None = None
    description: str | None = None


@app.post("/api/covers")
def add_cover(body: CoverIn):
    if body.game not in project.GAMES:
        raise HTTPException(400, "Choisis un jeu.")
    if not (body.title or "").strip():
        raise HTTPException(400, "Donne un nom à la cover.")
    if not body.targets:
        raise HTTPException(400, "Choisis la musique du jeu qu'elle remplace.")
    with _lock:
        data = project.load()
        c = {"key": project.make_key(data, body.game, body.title), "game": body.game, "title": body.title.strip(),
             "cue_id": project.next_cue(data, body.game), "targets": body.targets,
             "target_names": body.target_names or [], "mode": body.mode if body.mode in project.MODES else "Remplacer",
             "loop": (body.loop or "").strip()}
        data["covers"].append(c)
        project.save(data)
    schedule_build()
    return cover_view(c, user_modes())


@app.patch("/api/covers/{key}")
def edit_cover(key: str, body: CoverIn):
    with _lock:
        data = project.load()
        c = project.find(data, key)
        if not c:
            raise HTTPException(404, "Cover introuvable.")
        changes = {k: v for k, v in body.model_dump().items() if v is not None and k != "game"}
        if "mode" in changes and changes["mode"] not in project.MODES:
            raise HTTPException(400, "Mode inconnu.")
        if "targets" in changes and not changes["targets"]:
            raise HTTPException(400, "Choisis au moins une musique à remplacer.")
        loop_changed = "loop" in changes and changes["loop"] != c.get("loop", "")
        c.update(changes)
        project.save(data)
    if "mode" in changes:
        write_user_mode(key, changes["mode"])
    if loop_changed and source_file(key):
        return convert_cover(key)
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
    if built_file(c).exists():
        built_file(c).unlink()
    src = source_file(key)
    if src:
        trash = DATA / "corbeille"
        trash.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(trash / f"{time.strftime('%Y%m%d_%H%M%S')}_{src.name}"))
    write_user_mode(key, None)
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


@app.get("/api/covers/{key}/play")
def play_cover(key: str):
    c = project.find(project.load(), key)
    if not c or not built_file(c).exists():
        raise HTTPException(404, "Cette cover n'a pas encore de fichier audio.")
    built = built_file(c)
    wav = CACHE / key / f"{int(built.stat().st_mtime)}.wav"
    if not wav.exists():
        shutil.rmtree(wav.parent, ignore_errors=True)
        tools.decode(built, wav)
    return FileResponse(wav, media_type="audio/wav", headers=NO_CACHE)


@app.post("/api/covers/{key}/reveal")
def reveal(key: str):
    c = project.find(project.load(), key)
    f = (source_file(key) or (built_file(c) if c else None))
    if not f or not f.exists():
        raise HTTPException(404, "Pas encore de fichier.")
    subprocess.Popen(["explorer", "/select,", str(f)])
    return {"ok": True}


@app.get("/api/music/{game}")
def music(game: str):
    if game not in project.GAMES:
        raise HTTPException(404, "Jeu inconnu.")
    paths = reloaded_paths()
    return project.music(game, paths["mods"] if paths else None)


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
    missing = [c["title"] for c in data["covers"] if not built_file(c).exists()]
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
