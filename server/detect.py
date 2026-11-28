"""Trouve Reloaded-II et lit ce qui y est installé."""
import json
import os
from pathlib import Path


def is_reloaded_dir(p: Path) -> bool:
    return (p / "Reloaded-II.exe").exists()


def reloaded_paths(override: str = "") -> dict | None:
    """Dossiers de Reloaded-II : celui choisi à la main, sinon celui de ses réglages Windows.

    Renvoie {"root", "mods", "apps", "user"} ou None si Reloaded-II est introuvable.
    """
    if override:
        root = Path(override)
        if root.name.lower() == "mods" and is_reloaded_dir(root.parent):
            root = root.parent
        if is_reloaded_dir(root):
            return {"root": root, "mods": root / "Mods", "apps": root / "Apps", "user": root / "User" / "Mods"}
        return None
    cfg = Path(os.environ.get("APPDATA", "")) / "Reloaded-Mod-Loader-II" / "ReloadedII.json"
    try:
        data = json.loads(cfg.read_text("utf-8-sig"))
    except (OSError, ValueError):
        return None
    mods = Path(data.get("ModConfigDirectory", ""))
    if not data.get("ModConfigDirectory") or not mods.exists():
        return None
    root = Path(data["LauncherPath"]).parent if data.get("LauncherPath") else mods.parent
    apps = Path(data["ApplicationConfigDirectory"]) if data.get("ApplicationConfigDirectory") else root / "Apps"
    user = Path(data["ModUserConfigDirectory"]) if data.get("ModUserConfigDirectory") else root / "User" / "Mods"
    return {"root": root, "mods": mods, "apps": apps, "user": user}
