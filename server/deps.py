"""Installe dans Reloaded-II les mods dont on a besoin (BGME Framework, Ryo…), avec leurs propres dépendances.

Les mods sont pris dans la dernière version publiée sur GitHub par leurs auteurs, comme le fait Reloaded-II.
Chaque mod indique où trouver ses dépendances (ModConfig.json > PluginData > GitHubDependencies) :
on suit cet arbre et on n'installe que ce qui manque.
"""
import json
import re
import shutil
import subprocess
import tempfile
import urllib.request
from pathlib import Path

import tools

# Sources connues, pour les mods qui ne sont décrits nulle part ailleurs.
KNOWN = {
    "BGME.Framework": ("RyoTune", "BGME", "BGME.Framework"),
    "BGME.Framework.API": ("RyoTune", "BGME", "BGME.Framework.API"),
    "BGME.Framework.P3R": ("RyoTune", "BGME", "BGME.Framework.P3R"),
    "Ryo.Reloaded": ("RyoTune", "Ryo", "Ryo.Reloaded"),
    "SharedScans.Reloaded": ("RyoTune", "SharedScans", "SharedScans.Reloaded"),
    "Unreal.ObjectsEmitter.Reloaded": ("RyoTune", "Unreal.ObjectsEmitter", "Unreal.ObjectsEmitter.Reloaded"),
    "UnrealEssentials": ("AnimatedSwine37", "UnrealEssentials", "UnrealEssentials"),
    "reloaded.universal.redirector": ("Reloaded-Project", "reloaded.universal.redirector", "Reloaded.Universal.Redirector"),
}

_releases: dict[str, dict] = {}


def _get(url: str, timeout: int = 60) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "Covers-Lab", "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def _latest(user: str, repo: str) -> dict:
    key = f"{user}/{repo}"
    if key not in _releases:
        _releases[key] = json.loads(_get(f"https://api.github.com/repos/{key}/releases/latest"))
    return _releases[key]


def _read_config(folder: Path) -> dict | None:
    try:
        return json.loads((folder / "ModConfig.json").read_text("utf-8-sig"))
    except (OSError, ValueError):
        return None


def _sources(cfg: dict | None) -> dict:
    """Où trouver les dépendances d'un mod, d'après son ModConfig.json."""
    out = {}
    deps = ((cfg or {}).get("PluginData") or {}).get("GitHubDependencies", {}).get("IdToConfigMap", {})
    for mid, info in deps.items():
        c = info.get("Config", {})
        prefix = (info.get("ReleaseMetadataName") or mid).replace(".ReleaseMetadata.json", "")
        if prefix.startswith("Sewer56.Update") or prefix == "AWB.Stream.Emulator":
            prefix = mid
        out[mid] = (c.get("UserName"), c.get("RepositoryName"), prefix, c.get("AssetFileName"))
    return out


def _download(mod_id: str, source: tuple, mods_dir: Path) -> None:
    user, repo, prefix, asset_name = (*source, None)[:4]
    rel = _latest(user, repo)
    assets = rel.get("assets", [])
    pattern = re.compile(rf"^{re.escape(prefix)}[\d.]*\.(7z|zip)$", re.I)
    asset = next((a for a in assets if pattern.match(a["name"])), None)
    if not asset and asset_name:
        asset = next((a for a in assets if a["name"].lower() == asset_name.lower()), None)
    if not asset:
        raise RuntimeError(f"{mod_id} : aucun fichier à télécharger dans la dernière version de {user}/{repo}.")
    with tempfile.TemporaryDirectory() as tmp:
        archive = Path(tmp) / asset["name"]
        archive.write_bytes(_get(asset["browser_download_url"], timeout=300))
        out = Path(tmp) / "x"
        out.mkdir()
        # tar de Windows (libarchive) sait ouvrir les .7z de Reloaded-II, y compris le filtre BCJ2.
        tools.run(["tar", "-xf", archive, "-C", out])
        root = out
        if not (root / "ModConfig.json").exists():
            found = list(out.rglob("ModConfig.json"))
            if not found:
                raise RuntimeError(f"{mod_id} : l'archive ne contient pas de mod Reloaded-II.")
            root = found[0].parent
        cfg = _read_config(root) or {}
        dest = mods_dir / (cfg.get("ModId") or mod_id)
        if dest.exists():
            shutil.rmtree(dest)
        shutil.copytree(root, dest)


def ensure(mod_ids: list[str], mods_dir: Path, sources: dict | None = None, done: set | None = None) -> list[str]:
    """Installe les mods manquants et leurs dépendances. Renvoie la liste de ce qui a été installé."""
    done = done if done is not None else set()
    installed = []
    for mid in mod_ids:
        if mid in done:
            continue
        done.add(mid)
        folder = mods_dir / mid
        cfg = _read_config(folder)
        if cfg is None:
            src = (sources or {}).get(mid) or KNOWN.get(mid)
            if not src:
                raise RuntimeError(f"Je ne sais pas où télécharger {mid} : installe-le depuis Reloaded-II (« Télécharger des mods »).")
            _download(mid, src, mods_dir)
            installed.append(mid)
            cfg = _read_config(folder)
        installed += ensure((cfg or {}).get("ModDependencies") or [], mods_dir, _sources(cfg), done)
    return installed


def missing(mod_ids: list[str], mods_dir: Path, done: set | None = None) -> list[str]:
    """Ce qui manque (sans rien télécharger)."""
    done = done if done is not None else set()
    out = []
    for mid in mod_ids:
        if mid in done:
            continue
        done.add(mid)
        cfg = _read_config(mods_dir / mid)
        if cfg is None:
            out.append(mid)
        else:
            out += missing(cfg.get("ModDependencies") or [], mods_dir, done)
    return out


def reloaded_running() -> bool:
    r = subprocess.run(["tasklist", "/FI", "IMAGENAME eq Reloaded-II.exe", "/NH"], capture_output=True,
                       creationflags=tools.NO_WINDOW)
    return b"Reloaded-II.exe" in r.stdout
