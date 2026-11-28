"""Fabrique le dossier du mod Reloaded-II à partir de covers.json, et le zip à publier."""
import hashlib
import json
import shutil
import zipfile
from pathlib import Path

import project
import tools

ROOT = tools.ROOT
SRC = ROOT / "mod"
GENERATED = SRC / "Generated" / "CoversConfig.g.cs"

MODE_ENUM = {"Remplacer": "Remplacer", "Aleatoire": "Aleatoire", "Desactivee": "Desactivee"}

# Pour que Reloaded-II télécharge tout seul les dépendances manquantes chez les joueurs.
GITHUB_DEPS = {
    "reloaded.sharedlib.hooks": {"Config": {"UserName": "Sewer56", "RepositoryName": "Reloaded.SharedLib.Hooks.ReloadedII",
                                            "UseReleaseTag": True, "AssetFileName": "reloaded.sharedlib.hooks.zip"},
                                 "ReleaseMetadataName": "Sewer56.Update.ReleaseMetadata.json"},
    "Ryo.Reloaded": {"Config": {"UserName": "RyoTune", "RepositoryName": "Ryo", "UseReleaseTag": False, "AssetFileName": "Mod.zip"},
                     "ReleaseMetadataName": "Ryo.Reloaded.ReleaseMetadata.json"},
}
for _id in ("BGME.Framework", "BGME.Framework.API", "BGME.Framework.P3R"):
    GITHUB_DEPS[_id] = {"Config": {"UserName": "RyoTune", "RepositoryName": "BGME", "UseReleaseTag": False, "AssetFileName": "Mod.zip"},
                        "ReleaseMetadataName": f"{_id}.ReleaseMetadata.json"}


def _cs(s: str) -> str:
    return s.replace("\\", "\\\\").replace('"', '\\"')


def config_source(data: dict) -> str:
    """Une option Reloaded-II par cover, rangées par jeu."""
    lines = ["// Généré par le Covers Lab à partir de covers.json : ne pas modifier à la main.",
             "using System.ComponentModel;", "", "namespace megatraducteur.covers.Configuration;", "",
             "public partial class Config", "{"]
    for game in project.GAMES:
        for c in [c for c in data["covers"] if c["game"] == game]:
            mode = MODE_ENUM.get(c.get("mode"), "Remplacer")
            desc = c.get("description") or f"Cover FR de {c['title']}."
            if c.get("target_names"):
                desc += f" Remplace : {', '.join(c['target_names'])}."
            lines += [f'    [Category("{_cs(project.GAMES[game]["name"])}")]',
                      f'    [DisplayName("{_cs(c["title"])}")]',
                      f'    [Description("{_cs(desc)}")]',
                      f"    [DefaultValue(CoverMode.{mode})]",
                      f"    public CoverMode {c['key']} {{ get; set; }} = CoverMode.{mode};", ""]
    lines.append("}")
    return "\n".join(lines) + "\n"


def mod_config(data: dict) -> dict:
    m = data["mod"]
    plugin = {"GitHubDependencies": {"IdToConfigMap": GITHUB_DEPS}}
    return {
        "ModId": m["id"],
        "ModName": m["name"],
        "ModAuthor": m["author"],
        "ModVersion": m["version"],
        "ModDescription": m["description"] + " Chaque cover peut remplacer la musique d'origine ou tourner au hasard avec elle (clic droit > Configurer le mod).",
        "ModDll": f"{m['id']}.dll",
        "ModIcon": "Preview.png",
        "ModR2RManagedDll32": "",
        "ModR2RManagedDll64": "",
        "ModNativeDll32": "",
        "ModNativeDll64": "",
        "IsLibrary": False,
        "ReleaseMetadataFileName": f"{m['id']}.ReleaseMetadata.json",
        "PluginData": plugin,
        "IsUniversalMod": False,
        "ModDependencies": ["reloaded.sharedlib.hooks", "BGME.Framework.API", "Ryo.Reloaded"],
        "OptionalDependencies": ["BGME.Framework", "BGME.Framework.P3R"],
        "SupportedAppId": [g["exe"] for g in project.GAMES.values()],
        "ProjectUrl": m.get("gamebanana") or m.get("youtube") or "",
    }


def build_dll(data: dict, build_dir: Path) -> bool:
    """Compile la DLL si les options ou le code ont changé. Renvoie True si elle a été recompilée."""
    source = config_source(data)
    GENERATED.parent.mkdir(parents=True, exist_ok=True)
    if not GENERATED.exists() or GENERATED.read_text("utf-8") != source:
        GENERATED.write_text(source, "utf-8")
    h = hashlib.sha1()
    for f in sorted(SRC.rglob("*")):
        if f.is_file() and "bin" not in f.parts and "obj" not in f.parts:
            h.update(str(f.relative_to(SRC)).encode() + f.read_bytes())
    stamp = build_dir / "stamp.txt"
    out = build_dir / "dll"
    if stamp.exists() and stamp.read_text() == h.hexdigest() and (out / "megatraducteur.covers.dll").exists():
        return False
    exe = tools.dotnet()
    if not exe:
        raise RuntimeError("Le SDK .NET 8 est introuvable : relance start.bat pour l'installer.")
    if out.exists():
        shutil.rmtree(out)
    import os
    env = dict(os.environ, DOTNET_CLI_TELEMETRY_OPTOUT="1", DOTNET_NOLOGO="1")
    tools.run([exe, "build", SRC / "megatraducteur.covers.csproj", "-c", "Release", "-o", out, "--nologo", "-v", "q"], env=env)
    tools.run([exe, "build-server", "shutdown"], env=env)
    stamp.write_text(h.hexdigest())
    return True


def build(data: dict, mod_dir: Path, build_dir: Path) -> dict:
    """Met le dossier du mod à jour : DLL, ModConfig.json, covers.json, image. L'audio y est déjà."""
    mod_dir.mkdir(parents=True, exist_ok=True)
    rebuilt = build_dll(data, build_dir)
    dll = build_dir / "dll"
    for f in dll.iterdir():
        if f.suffix in (".dll", ".json") and f.name != "megatraducteur.covers.runtimeconfig.json":
            shutil.copy2(f, mod_dir / f.name)
    (mod_dir / "ModConfig.json").write_text(json.dumps(mod_config(data), indent=2, ensure_ascii=False), "utf-8")
    runtime = [{"key": c["key"], "game": c["game"], "cueId": c["cue_id"], "targets": c["targets"]} for c in data["covers"]]
    (mod_dir / "covers.json").write_text(json.dumps(runtime, indent=2), "utf-8")
    preview = ROOT / "data" / "Preview.png"
    shutil.copy2(preview if preview.exists() else SRC / "Preview.png", mod_dir / "Preview.png")

    # Retire l'audio des covers supprimées
    wanted = {f"{c['game']}/{project.file_stem(c)}" for c in data["covers"]}
    for f in (mod_dir / "BGME").rglob("*.*") if (mod_dir / "BGME").exists() else []:
        if f"{f.parent.name}/{f.stem}" not in wanted:
            f.unlink()
    return {"rebuilt": rebuilt}


def gamebanana_text(data: dict) -> str:
    """Description prête à coller sur GameBanana."""
    m = data["mod"]
    lines = [f"[b]{m['name']}[/b]", "", m["description"], ""]
    for game, info in project.GAMES.items():
        covers = [c for c in data["covers"] if c["game"] == game]
        if not covers:
            continue
        lines.append(f"[b]{info['name']}[/b]")
        lines += [f"- {c['title']}" + (f" (remplace : {', '.join(c['target_names'])})" if c.get("target_names") else "")
                  for c in covers]
        lines.append("")
    lines += [
        "[b]Réglages[/b]",
        "Dans Reloaded-II : clic droit sur le mod > Configurer le mod. Pour chaque cover :",
        "- Remplace l'originale",
        "- Aléatoire avec l'originale (le jeu tire au hasard à chaque fois)",
        "- Désactivée",
        "",
        "[b]Installation[/b]",
        "1. Installer Reloaded-II et y ajouter le jeu.",
        "2. Glisser le zip du mod dans la fenêtre de Reloaded-II (ou bouton 1-Click Install).",
        "3. Activer le mod. Reloaded-II télécharge tout seul Ryo Framework et BGME Framework API.",
        "4. Activer aussi BGME Framework (P5R, P4G) ou BGME Framework P3R (P3R).",
        "",
        "[b]Crédits[/b]",
        f"Covers : {m['author']} ({m['youtube']})",
    ]
    if m.get("credits"):
        lines.append(m["credits"])
    lines.append("Frameworks : BGME Framework et Ryo Framework (RyoTune).")
    return "\n".join(lines) + "\n"


def publish(data: dict, mod_dir: Path, out_dir: Path) -> dict:
    """Zip à envoyer sur GameBanana : un dossier du mod à la racine (format attendu par Reloaded-II)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    m = data["mod"]
    safe = "".join(ch if ch.isalnum() or ch in "-_." else "-" for ch in m["name"]).strip("-")
    while "--" in safe:
        safe = safe.replace("--", "-")
    zip_path = out_dir / f"{safe}-v{m['version']}.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(mod_dir.rglob("*")):
            if f.is_file():
                z.write(f, f"{m['id']}/{f.relative_to(mod_dir).as_posix()}")
    desc = out_dir / "description_gamebanana.txt"
    desc.write_text(gamebanana_text(data), "utf-8")
    shutil.copy2(mod_dir / "Preview.png", out_dir / "Preview.png")
    return {"zip": str(zip_path), "description": str(desc), "size": zip_path.stat().st_size, "dir": str(out_dir)}
