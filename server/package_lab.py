"""Fabrique le paquet « tout compris » du Covers Lab pour Windows (utilisé par GitHub Actions).

    python server/package_lab.py [dossier de sortie]

Le zip contient l'outil, un Python embarqué avec ses dépendances, VGAudio, vgmstream et la DLL du mod déjà
compilée (prebuilt/). On le dézippe, on double-clique sur start.bat : rien à installer.
À lancer après install_tools.py et release_build.py.
"""
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PYTHON_VERSION = "3.12.10"
PYTHON_URL = f"https://www.python.org/ftp/python/{PYTHON_VERSION}/python-{PYTHON_VERSION}-embed-amd64.zip"
GET_PIP_URL = "https://bootstrap.pypa.io/get-pip.py"


def download(url: str, dst: Path) -> None:
    req = urllib.request.Request(url, headers={"User-Agent": "Covers-Lab-release"})
    with urllib.request.urlopen(req, timeout=300) as r, open(dst, "wb") as f:
        shutil.copyfileobj(r, f)


def embedded_python(dst: Path, work: Path) -> None:
    """Python embarqué (celui de python.org) + pip + dépendances de l'outil."""
    zpath = work / "python-embed.zip"
    download(PYTHON_URL, zpath)
    zipfile.ZipFile(zpath).extractall(dst)
    # Le fichier ._pth active « import site » (nécessaire à pip) et ajoute server/ au chemin des modules
    pth = next(dst.glob("python*._pth"))
    lines = [ln for ln in pth.read_text("utf-8").splitlines() if ln.strip() and not ln.lstrip().startswith("#")]
    lines += ["Lib\\site-packages", "..\\server", "import site"]
    pth.write_text("\n".join(lines) + "\n", "utf-8")
    exe = dst / "python.exe"
    get_pip = work / "get-pip.py"
    download(GET_PIP_URL, get_pip)
    subprocess.run([exe, get_pip, "--no-warn-script-location", "--disable-pip-version-check"], check=True)
    subprocess.run([exe, "-m", "pip", "install", "--no-warn-script-location", "--disable-pip-version-check",
                    "-r", ROOT / "requirements.txt"], check=True)
    # Vérification : le serveur doit pouvoir s'importer avec ce Python
    subprocess.run([exe, "-c", "import sys; sys.path.insert(0, r'%s'); import app" % (ROOT / "server")],
                   check=True, cwd=ROOT)
    for cache in dst.rglob("__pycache__"):
        shutil.rmtree(cache, ignore_errors=True)


def main() -> int:
    out_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "dist"
    out_dir.mkdir(parents=True, exist_ok=True)
    version = (ROOT / "VERSION").read_text("utf-8").strip()
    stage = ROOT / "dist_stage"
    shutil.rmtree(stage, ignore_errors=True)
    top = stage / "Covers-Lab"
    top.mkdir(parents=True)

    # 1. Fichiers du dépôt (suivis par git), tels qu'ils sont dans l'arbre de travail
    files = subprocess.run(["git", "ls-files", "-z"], capture_output=True, check=True, cwd=ROOT).stdout.decode("utf-8")
    for rel in filter(None, files.split("\0")):
        if rel.startswith(".github/"):
            continue
        dst = top / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / rel, dst)

    # 2. Outils déjà téléchargés, DLL du mod compilée
    for name in ("vgmstream", "vgaudio"):
        if (ROOT / "tools" / name).exists():
            shutil.copytree(ROOT / "tools" / name, top / "tools" / name)
    if not (ROOT / "prebuilt" / "dll").exists():
        raise SystemExit("prebuilt/ absent : lance d'abord server/release_build.py")
    shutil.copytree(ROOT / "prebuilt", top / "prebuilt")

    # 3. Python embarqué avec ses dépendances (dans un dossier de travail propre)
    work = stage / "_work"
    work.mkdir()
    embedded_python(top / "python", work)
    shutil.rmtree(work)

    # 4. Zip
    zip_path = out_dir / f"Covers-Lab-v{version}-windows.zip"
    zip_path.unlink(missing_ok=True)
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for f in sorted(top.rglob("*")):
            if f.is_file():
                z.write(f, f.relative_to(stage).as_posix())
    shutil.rmtree(stage, ignore_errors=True)
    print(f"  Paquet : {zip_path} ({zip_path.stat().st_size // (1024 * 1024)} Mo)", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
