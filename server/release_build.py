"""Fabrique le mod pour les joueurs sans interface (utilisé par GitHub Actions, mais utilisable à la main).

    python server/release_build.py [dossier de sortie]

- encode les covers des jeux BGME (P5R, P4G, P3R, P3P) à partir de sources/ ;
- compile la DLL, range le tout dans un zip au format Reloaded-II (dist/ par défaut) ;
- garde la DLL compilée dans prebuilt/ : le Covers Lab fourni dans les Releases n'a ainsi pas besoin du
  SDK .NET tant qu'on ne change pas les covers.

Ce qui demande les fichiers du jeu (P5T, P4AU, P5S, vidéos d'opening) n'est pas refait ici : il faut le
Covers Lab sur un PC qui a le jeu.
"""
import json
import os
import shutil
import sys
from pathlib import Path

os.environ["COVERS_NO_RELOADED"] = "1"  # ne jamais toucher à un Reloaded-II
sys.path.insert(0, str(Path(__file__).resolve().parent))

import app  # noqa: E402
import modbuild  # noqa: E402
import project  # noqa: E402
import tools  # noqa: E402

BGME_GAMES = ("P5R", "P4G", "P3R", "P3P")


def main() -> int:
    out_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else tools.ROOT / "dist"
    covers_file = project.PROJECT_FILE
    original = covers_file.read_bytes()  # l'encodage réécrit covers.json (durées, boucles) : on le remet après
    try:
        app.migrate_sources()
        failed = []
        for c in project.load()["covers"]:
            games = [g for g, v in c["games"].items() if g in BGME_GAMES and v.get("targets")]
            if not games:
                print(f"  {c['title']} : rien à encoder ici (jeu requis).", flush=True)
                continue
            if not app.source_file(c["key"]):
                failed.append(f"{c['title']} : fichier audio absent de sources/")
                continue
            print(f"  Encodage : {c['title']} ({', '.join(games)})", flush=True)
            try:
                app.convert_cover(c["key"], games)
            except Exception as e:  # une cover cassée ne doit pas passer inaperçue
                failed.append(f"{c['title']} : {e}")
        if app._build_timer:
            app._build_timer.cancel()
        res = app.run_build()
        if res["status"] == "error":
            failed.append(f"compilation : {res['message']}")
        if failed:
            print("\n  ERREURS :\n   - " + "\n   - ".join(failed), flush=True)
            return 1

        data = project.load()
        out_dir.mkdir(parents=True, exist_ok=True)
        info = modbuild.publish(data, app.mod_dir(), out_dir)
        print(f"  Zip du mod : {info['zip']} ({info['size'] // 1024} Ko)", flush=True)

        pre = modbuild.PREBUILT
        shutil.rmtree(pre, ignore_errors=True)
        shutil.copytree(app.BUILD / "dll", pre / "dll")
        shutil.copy2(app.BUILD / "stamp.txt", pre / "stamp.txt")
        print(f"  DLL compilée gardée dans {pre}", flush=True)
        (out_dir / "mod.json").write_text(json.dumps({"zip": Path(info["zip"]).name}), "utf-8")
    finally:
        covers_file.write_bytes(original)
    return 0


if __name__ == "__main__":
    sys.exit(main())
