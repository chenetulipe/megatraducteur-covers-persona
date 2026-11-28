"""Télécharge les outils au premier lancement (rien à faire s'ils sont déjà là).

- VGAudio   : encodage ADX (P5R) et HCA (P4G, P3R)
- vgmstream : lecture des fichiers du jeu dans l'outil
- SDK .NET 8 : compilation de la DLL du mod (dans tools/dotnet, sans droits admin)
(ffmpeg arrive avec le paquet Python imageio-ffmpeg.)
"""
import io
import subprocess
import sys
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


def fetch(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "Covers-Lab"})
    with urllib.request.urlopen(req, timeout=300) as r:
        return r.read()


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

    if not tools.dotnet():
        print("  Installation du SDK .NET 8 (une seule fois, ~200 Mo)...", flush=True)
        try:
            script = tools.TOOLS / "dotnet-install.ps1"
            script.write_bytes(fetch("https://dot.net/v1/dotnet-install.ps1"))
            subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script),
                            "-Channel", "8.0", "-InstallDir", str(tools.TOOLS / "dotnet")], check=True)
        except Exception as e:
            print(f"  Installation de .NET impossible : {e}", flush=True)
        if not tools.dotnet():
            print("  Sans .NET, l'outil marche mais ne peut pas compiler la DLL du mod.", flush=True)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
