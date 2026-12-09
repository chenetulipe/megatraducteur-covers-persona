"""Outils externes : ffmpeg (conversion), VGAudio (encodage ADX/HCA), vgmstream (lecture), dotnet."""
import os
import shutil
import subprocess
import sys
import tempfile
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / "tools"
VGAUDIO = TOOLS / "vgaudio" / "net451_standalone" / "VGAudioCli.exe"
VGMSTREAM = TOOLS / "vgmstream" / "vgmstream-cli.exe"
P5R_KEYCODE = "9923540143823782"  # sans ce chiffrement, l'ADX sort saturé dans P5R

# P5R : ADX chiffré. P4G / P3P / P3R / P5T : HCA non chiffré. P5S : Ogg Vorbis (KOVS).
# P4AU n'est pas ici : son XWB/MS ADPCM est refait par p4au.py.
FORMATS = {
    "P5R": {"ext": "adx", "rate": 44100, "args": ["--keycode", P5R_KEYCODE]},
    "P4G": {"ext": "hca", "rate": 44100, "args": []},
    "P3P": {"ext": "hca", "rate": 44100, "args": []},
    "P3R": {"ext": "hca", "rate": 48000, "args": []},
    "P5T": {"ext": "hca", "rate": 48000, "args": []},
    "P5S": {"ext": "ogg", "rate": 48000, "args": []},
}
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _dotnet_dir() -> Path:
    """Dossier d'installation du SDK .NET.

    Le SDK contient des chemins de ~180 caractères : si le dossier de l'outil est déjà profond
    (ex. Téléchargements\\xxx-main\\xxx-main), l'extraction dépasse la limite de 260 caractères de Windows.
    Dans ce cas on installe dans un dossier court du profil utilisateur.
    """
    local = TOOLS / "dotnet"
    if os.name != "nt" or len(str(local)) <= 70:
        return local
    return Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "CoversLab" / "dotnet"


DOTNET_DIR = _dotnet_dir()


def ffmpeg() -> str:
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except ImportError:
        return shutil.which("ffmpeg") or "ffmpeg"


def dotnet() -> str | None:
    """Un dotnet avec un SDK 8 ou plus : celui de tools/, du profil, ou du système."""
    for exe in (DOTNET_DIR / "dotnet.exe", TOOLS / "dotnet" / "dotnet.exe", Path.home() / ".dotnet" / "dotnet.exe", shutil.which("dotnet")):
        if not exe or not Path(exe).exists():
            continue
        r = subprocess.run([str(exe), "--list-sdks"], capture_output=True, creationflags=NO_WINDOW)
        for line in r.stdout.decode("utf-8", "ignore").splitlines():
            try:
                if int(line.split(".")[0]) >= 8:
                    return str(exe)
            except ValueError:
                pass
    return None


def status() -> dict:
    return {"vgaudio": VGAUDIO.exists(), "vgmstream": VGMSTREAM.exists(), "dotnet": bool(dotnet())}


def run(cmd, cwd=None, env=None) -> subprocess.CompletedProcess:
    r = subprocess.run([str(c) for c in cmd], capture_output=True, cwd=cwd, env=env, creationflags=NO_WINDOW)
    if r.returncode != 0:
        out = (r.stderr or b"").decode("utf-8", "ignore") + (r.stdout or b"").decode("utf-8", "ignore")
        raise RuntimeError(f"{Path(str(cmd[0])).name} a échoué :\n{out[-1200:]}")
    return r


def master(src: Path, dst: Path) -> float:
    """Prépare la cover une fois pour toutes : stéréo 48 kHz, silences de début et de fin coupés.
    Renvoie la durée en secondes."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    run([ffmpeg(), "-y", "-hide_banner", "-i", src,
         "-af", "silenceremove=start_periods=1:start_threshold=-60dB,"
                "areverse,silenceremove=start_periods=1:start_threshold=-60dB,areverse",
         "-ac", "2", "-ar", "48000", "-c:a", "pcm_s16le", "-map_metadata", "-1", dst])
    with wave.open(str(dst)) as w:
        return w.getnframes() / w.getframerate()


def loudness(wav: Path) -> float:
    """Volume perçu (LUFS intégrés, norme EBU R128)."""
    r = subprocess.run([ffmpeg(), "-hide_banner", "-nostats", "-i", str(wav), "-af", "ebur128=framelog=quiet",
                        "-f", "null", "-"], capture_output=True, creationflags=NO_WINDOW)
    text = r.stderr.decode("utf-8", "ignore")
    import re
    m = re.findall(r"I:\s+(-?\d+(?:\.\d+)?) LUFS", text)
    if not m:
        raise RuntimeError("Mesure du volume impossible.")
    return float(m[-1])


def convert(master_wav: Path, game: str, dst: Path, gain_db: float, loop: tuple[float, float] | None,
            max_bytes: int | None = None) -> None:
    """Encode la cover au format du jeu, avec le volume voulu et les points de boucle (en secondes).

    loop = None : pas de boucle. max_bytes : taille maximale (P5S : place fixe dans le .file).
    """
    fmt = FORMATS[game]
    dst.parent.mkdir(parents=True, exist_ok=True)
    if fmt["ext"] == "ogg":
        meta = []
        if loop is not None:
            start = max(0, int(round(loop[0] * fmt["rate"])))
            end = max(start + 1, int(round(loop[1] * fmt["rate"])))
            meta = ["-metadata", f"LOOPSTART={start}", "-metadata", f"LOOPLENGTH={end - start}"]
        bitrates = ["192k"] if max_bytes is None else ["192k", "160k", "128k", "96k", "64k", "48k"]
        for bitrate in bitrates:
            run([ffmpeg(), "-y", "-hide_banner", "-i", master_wav,
                 "-af", f"volume={gain_db:.2f}dB,alimiter=limit=0.891:level=disabled",
                 "-ar", str(fmt["rate"]), "-ac", "2", "-c:a", "libvorbis", "-b:a", bitrate, *meta, dst])
            if max_bytes is None or dst.stat().st_size <= max_bytes:
                return
        raise RuntimeError(f"Impossible de faire tenir la cover dans {max_bytes} octets.")
    with tempfile.TemporaryDirectory() as tmp:
        wav = Path(tmp) / "cover.wav"
        # Gain fixe (garde les nuances de la chanson) + limiteur pour ne jamais saturer.
        run([ffmpeg(), "-y", "-hide_banner", "-i", master_wav,
             "-af", f"volume={gain_db:.2f}dB,alimiter=limit=0.891:level=disabled",
             "-ar", str(fmt["rate"]), "-c:a", "pcm_s16le", wav])
        with wave.open(str(wav)) as w:
            samples = w.getnframes()
        if loop is None:
            loop_args = ["--no-loop"]
        else:
            start = max(0, int(round(loop[0] * fmt["rate"])))
            end = min(samples - 1, int(round(loop[1] * fmt["rate"])))
            if end <= start:
                start, end = 0, samples - 1
            loop_args = ["-l", f"{start}-{end}"]
        out = Path(tmp) / f"cover.{fmt['ext']}"
        run([VGAUDIO, "-i", wav, "-o", out, *loop_args, *fmt["args"]])
        shutil.move(str(out), str(dst))


def loop_preview(wav: Path, loop: tuple[float, float], dst: Path, around: float = 6.0) -> None:
    """Extrait pour l'écoute : les dernières secondes avant la fin de boucle, puis le début de la boucle."""
    a, b = loop
    run([ffmpeg(), "-y", "-hide_banner", "-i", wav, "-filter_complex",
         f"[0]atrim={max(0, b - around)}:{b},asetpts=N/SR/TB[x];"
         f"[0]atrim={a}:{a + around},asetpts=N/SR/TB[y];[x][y]concat=n=2:v=0:a=1",
         "-c:a", "pcm_s16le", dst])


def decode(src: Path, dst: Path, hcakey: str | None = None) -> None:
    """Décode un ADX/HCA du jeu en WAV (une seule lecture, sans boucle) pour l'écouter."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    if hcakey:
        (src.parent / ".hcakey").write_text(hcakey, "utf-8")
    run([VGMSTREAM, "-i", "-o", dst, src])
