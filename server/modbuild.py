"""Fabrique le dossier du mod Reloaded-II à partir de covers.json, et le zip à publier."""
import hashlib
import json
import shutil
import zipfile
from pathlib import Path

import p5t
import project
import tools

ROOT = tools.ROOT
SRC = ROOT / "mod"
GENERATED = SRC / "Generated" / "CoversConfig.g.cs"
PREBUILT = ROOT / "prebuilt"  # DLL déjà compilée, fournie avec les Releases (voir server/release_build.py)

MODE_ENUM = {"Remplacer": "Remplacer", "Aleatoire": "Aleatoire", "Desactivee": "Desactivee"}

# Pour que Reloaded-II télécharge tout seul les dépendances manquantes chez les joueurs.
GITHUB_DEPS = {
    "reloaded.sharedlib.hooks": {"Config": {"UserName": "Sewer56", "RepositoryName": "Reloaded.SharedLib.Hooks.ReloadedII",
                                            "UseReleaseTag": True, "AssetFileName": "reloaded.sharedlib.hooks.zip"},
                                 "ReleaseMetadataName": "Sewer56.Update.ReleaseMetadata.json"},
    "Ryo.Reloaded": {"Config": {"UserName": "RyoTune", "RepositoryName": "Ryo", "UseReleaseTag": False, "AssetFileName": "Mod.zip"},
                     "ReleaseMetadataName": "Ryo.Reloaded.ReleaseMetadata.json"},
    "crifs.v2.hook": {"Config": {"UserName": "Sewer56", "RepositoryName": "CriFs.V2.Hook.ReloadedII", "UseReleaseTag": False,
                                 "AssetFileName": "Mod.zip"},
                      "ReleaseMetadataName": "CriFs.V2.Hook.ReleaseMetadata.json"},
    "reloaded.universal.redirector": {"Config": {"UserName": "Reloaded-Project", "RepositoryName": "reloaded.universal.redirector",
                                                 "UseReleaseTag": False, "AssetFileName": "Reloaded.Universal.Redirector1.2.9.7z"},
                                      "ReleaseMetadataName": "Reloaded.Universal.Redirector.ReleaseMetadata.json"},
    "UnrealEssentials": {"Config": {"UserName": "AnimatedSwine37", "RepositoryName": "UnrealEssentials",
                                      "UseReleaseTag": False, "AssetFileName": "Mod.zip"},
                         "ReleaseMetadataName": "UnrealEssentials.ReleaseMetadata.json"},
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
        for c in [c for c in data["covers"] if game in c["games"]]:
            g = c["games"][game]
            mode = MODE_ENUM.get(g.get("mode"), "Remplacer")
            desc = c.get("description") or f"Cover FR de {c['title']}."
            if g.get("target_names"):
                desc += f" Remplace : {', '.join(g['target_names'])}."
            if g.get("movies"):
                desc += " Bande-son de la vidéo d'opening remplacée (pris en compte au lancement du jeu)."
            lines += [f'    [Category("{_cs(project.GAMES[game]["name"])}")]',
                      f'    [DisplayName("{_cs(c["title"])}")]',
                      f'    [Description("{_cs(desc)}")]',
                      f"    [DefaultValue(CoverMode.{mode})]",
                      f"    public CoverMode {project.option(game, c['key'])} {{ get; set; }} = CoverMode.{mode};", ""]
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
        "ModDependencies": ["reloaded.sharedlib.hooks"],
        "OptionalDependencies": ["BGME.Framework", "BGME.Framework.P3R", "BGME.Framework.API", "Ryo.Reloaded",
                                 "crifs.v2.hook", "reloaded.universal.redirector", "UnrealEssentials"],
        "SupportedAppId": [g["exe"] for g in project.GAMES.values()],
        "ProjectUrl": m.get("youtube") or "",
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
    # DLL déjà compilée par la publication (identique à ce qu'on obtiendrait) : pas besoin du SDK .NET
    pre_stamp = PREBUILT / "stamp.txt"
    if (pre_stamp.exists() and pre_stamp.read_text().strip() == h.hexdigest()
            and (PREBUILT / "dll" / "megatraducteur.covers.dll").exists()):
        if out.exists():
            shutil.rmtree(out)
        shutil.copytree(PREBUILT / "dll", out)
        stamp.parent.mkdir(parents=True, exist_ok=True)
        stamp.write_text(h.hexdigest())
        return True
    exe = tools.dotnet()
    if not exe:
        import install_tools
        install_tools.install_dotnet()  # gros téléchargement, fait seulement quand une compilation est nécessaire
        exe = tools.dotnet()
    if not exe:
        raise RuntimeError("Le SDK .NET 8 est introuvable : relance l'outil pour l'installer.")
    if out.exists():
        shutil.rmtree(out)
    import os
    env = dict(os.environ, DOTNET_CLI_TELEMETRY_OPTOUT="1", DOTNET_NOLOGO="1")
    # Le modèle de mod Reloaded exige cette variable (posée par Reloaded-II), mais la compilation n'y écrit rien
    env.setdefault("RELOADEDIIMODS", str(build_dir / "mods"))
    tools.run([exe, "build", SRC / "megatraducteur.covers.csproj", "-c", "Release", "-o", out, "--nologo", "-v", "q"], env=env)
    tools.run([exe, "build-server", "shutdown"], env=env)
    stamp.write_text(h.hexdigest())
    return True


def _p5t_redirects(mod_dir: Path, stem_dir: str) -> list[dict]:
    folder = mod_dir / "P5T" / stem_dir
    if not folder.exists():
        return []
    out = []
    for f in sorted(folder.iterdir()):
        if f.is_file():
            track_stem = f.name.split(".acb")[0].split(".awb")[0]
            out.append({"stem": track_stem, "old": str(p5t.CRI_DIR_REL / f.name), "file": f"P5T/{stem_dir}/{f.name}"})
    return out


def _p4au_redirects(mod_dir: Path, stem_dir: str) -> list[dict]:
    """Chaque asset FPAC refait (nommé par son MD5) remplace asset/<md5> du jeu.

    Le « stem » est le MD5 de l'asset : deux covers qui visent la même musique
    sont ainsi départagées (ou tirées au hasard avec l'originale).
    """
    folder = mod_dir / "P4AU" / stem_dir
    if not folder.exists():
        return []
    return [{"stem": f.name, "old": f"asset/{f.name}", "file": f"P4AU/{stem_dir}/{f.name}"}
            for f in sorted(folder.iterdir()) if f.is_file()]


def _redirects(mod_dir: Path, cover: dict, game: str) -> list[dict]:
    stem = project.file_stem(cover, game)
    if game == "P5T":
        return _p5t_redirects(mod_dir, stem)
    if game == "P4AU":
        return _p4au_redirects(mod_dir, stem)
    return []


def build(data: dict, mod_dir: Path, build_dir: Path) -> dict:
    """Met le dossier du mod à jour : DLL, ModConfig.json, covers.json, image. L'audio y est déjà."""
    mod_dir.mkdir(parents=True, exist_ok=True)
    rebuilt = build_dll(data, build_dir)
    dll = build_dir / "dll"
    for f in dll.iterdir():
        if f.suffix in (".dll", ".json") and f.name != "megatraducteur.covers.runtimeconfig.json":
            shutil.copy2(f, mod_dir / f.name)
    (mod_dir / "ModConfig.json").write_text(json.dumps(mod_config(data), indent=2, ensure_ascii=False), "utf-8")
    runtime = [{"key": project.option(game, c["key"]), "game": game, "cueId": g["cue_id"], "targets": g["targets"],
                "movies": [{"bind": "R2\\" + m["path"].replace("/", "\\"), "file": f"Openings/{game}/{m['path']}"}
                           for m in g.get("movies", [])],
                "redirects": _redirects(mod_dir, c, game)}
               for c in data["covers"] for game, g in c["games"].items() if game != "P5S"]
    (mod_dir / "covers.json").write_text(json.dumps(runtime, indent=2), "utf-8")
    preview = ROOT / "data" / "Preview.png"
    shutil.copy2(preview if preview.exists() else SRC / "Preview.png", mod_dir / "Preview.png")

    # Retire l'audio des covers supprimées
    wanted = {f"{game}/{project.file_stem(c, game)}" for c in data["covers"] for game in c["games"]}
    for f in (mod_dir / "BGME").rglob("*.*") if (mod_dir / "BGME").exists() else []:
        if f"{f.parent.name}/{f.stem}" not in wanted:
            f.unlink()
    if (mod_dir / "P5T").exists():
        for d in (mod_dir / "P5T").iterdir():
            if d.is_dir() and f"P5T/{d.name}" not in wanted:
                shutil.rmtree(d, ignore_errors=True)
    if (mod_dir / "P4AU").exists():
        for d in (mod_dir / "P4AU").iterdir():
            if d.is_dir() and f"P4AU/{d.name}" not in wanted:
                shutil.rmtree(d, ignore_errors=True)
    return {"rebuilt": rebuilt}


def publish(data: dict, mod_dir: Path, out_dir: Path) -> dict:
    """Zip du mod à partager : un dossier du mod à la racine (format attendu par Reloaded-II)."""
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
    return {"zip": str(zip_path), "size": zip_path.stat().st_size, "dir": str(out_dir)}
