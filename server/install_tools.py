"""Télécharge les outils au premier lancement (rien à faire s'ils sont déjà là).

- VGAudio   : encodage ADX (P5R) et HCA (P4G, P3R)
- vgmstream : lecture des fichiers du jeu dans l'outil
- SDK .NET 8 : compilation de la DLL du mod. Gros (~280 Mo) : installé seulement quand on en a besoin
  (cover ajoutée ou modifiée), voir install_dotnet(). Aucun script PowerShell : tout est fait ici.
(ffmpeg arrive avec le paquet Python imageio-ffmpeg.)
"""
import io
import shutil
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tools  # noqa: E402

DOWNLOADS = [
    ("vgmstream", "https://github.com/vgmstream/vgmstream/releases/latest/download/vgmstream-win64.zip",
     tools.VGMSTREAM, tools.VGMSTREAM.parent),
    ("VGAudio", "https://github.com/Thealexbarney/VGAudio/releases/download/v2.2.1/VGAudioCli.zip",
     tools.VGAUDIO, tools.VGAUDIO.parent.parent),
]
# Dernier SDK 8.0 (lien officiel Microsoft, redirige vers le zip de la version courante)
DOTNET_URL = "https://aka.ms/dotnet/8.0/dotnet-sdk-win-x64.zip"


def fetch(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "Covers-Lab"})
    with urllib.request.urlopen(req, timeout=300) as r:
        return r.read()


def _long(p: Path) -> str:
    """Chemin absolu au format « long » de Windows (préfixe \\\\?\\) : pas de limite de 260 caractères."""
    s = str(p.resolve())
    return "\\\\?\\" + s if sys.platform == "win32" and not s.startswith("\\\\?\\") else s


def install_dotnet() -> None:
    """Télécharge et décompresse le SDK .NET 8 dans tools.DOTNET_DIR (sans droits admin)."""
    import os
    dest = tools.DOTNET_DIR
    print("  Téléchargement du SDK .NET 8 (une seule fois, ~280 Mo)...", flush=True)
    req = urllib.request.Request(DOTNET_URL, headers={"User-Agent": "Covers-Lab"})
    with tempfile.TemporaryDirectory() as tmp:
        zpath = Path(tmp) / "dotnet-sdk.zip"
        with urllib.request.urlopen(req, timeout=300) as r, open(zpath, "wb") as out:
            shutil.copyfileobj(r, out, 1 << 20)
        print("  Décompression...", flush=True)
        root = _long(dest)
        with zipfile.ZipFile(zpath) as z:
            for info in z.infolist():
                name = info.filename
                if name.startswith(("/", "\\")) or ".." in Path(name).parts:
                    continue  # chemin suspect : ignoré
                target = os.path.normpath(os.path.join(root, name.replace("/", os.sep)))
                if info.is_dir():
                    os.makedirs(target, exist_ok=True)
                    continue
                os.makedirs(os.path.dirname(target), exist_ok=True)
                with z.open(info) as src, open(target, "wb") as dst:
                    shutil.copyfileobj(src, dst, 1 << 20)
    if not tools.dotnet():
        raise RuntimeError("Le SDK .NET a été téléchargé mais reste introuvable : relance l'outil.")


def main() -> int:
    ok = True
    for name, url, check, dest in DOWNLOADS:
        if check.exists():
            continue
        print(f"  Téléchargement de {name}...", flush=True)
        try:
            dest.mkdir(parents=True, exist_ok=True)
            zipfile.ZipFile(io.BytesIO(fetch(url))).extractall(dest)
        except Exception as e:
            print(f"  Impossible de télécharger {name} : {e}", flush=True)
            ok = False
        if not check.exists():
            print(f"  {name} introuvable après téléchargement ({check}).", flush=True)
            ok = False
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
