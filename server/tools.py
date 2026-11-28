"""Outils externes : ffmpeg (conversion), VGAudio (encodage ADX/HCA), vgmstream (lecture), yt-dlp, dotnet."""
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

# P5R : ADX chiffré. P4G / P3R : HCA non chiffré (Ryo le lit directement).
FORMATS = {
    "P5R": {"ext": "adx", "rate": 44100, "args": ["--keycode", P5R_KEYCODE]},
    "P4G": {"ext": "hca", "rate": 44100, "args": []},
    "P3R": {"ext": "hca", "rate": 48000, "args": []},
}
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def ffmpeg() -> str:
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except ImportError:
        return shutil.which("ffmpeg") or "ffmpeg"


def dotnet() -> str | None:
    """Un dotnet avec un SDK 8 ou plus : celui de tools/, du profil, ou du système."""
    for exe in (TOOLS / "dotnet" / "dotnet.exe", Path.home() / ".dotnet" / "dotnet.exe", shutil.which("dotnet")):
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
    try:
        import yt_dlp  # noqa: F401
        ytdlp = True
    except ImportError:
        ytdlp = False
    return {"vgaudio": VGAUDIO.exists(), "vgmstream": VGMSTREAM.exists(), "dotnet": bool(dotnet()), "ytdlp": ytdlp}


def run(cmd, cwd=None, env=None) -> subprocess.CompletedProcess:
    r = subprocess.run([str(c) for c in cmd], capture_output=True, cwd=cwd, env=env, creationflags=NO_WINDOW)
    if r.returncode != 0:
        out = (r.stderr or b"").decode("utf-8", "ignore") + (r.stdout or b"").decode("utf-8", "ignore")
        raise RuntimeError(f"{Path(str(cmd[0])).name} a échoué :\n{out[-1200:]}")
    return r


def convert(src: Path, game: str, dst: Path, loop: str = "") -> float:
    """Convertit n'importe quel fichier audio au format du jeu. Renvoie la durée en secondes.

    loop : "" = toute la chanson boucle, "non" = pas de boucle, "début-fin" = points en échantillons.
    """
    fmt = FORMATS[game]
    dst.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        wav = Path(tmp) / "cover.wav"
        # Stéréo, bonne fréquence, silences de début/fin coupés, volume normalisé.
        run([ffmpeg(), "-y", "-hide_banner", "-i", src,
             "-af", "silenceremove=start_periods=1:start_threshold=-60dB,"
                    "areverse,silenceremove=start_periods=1:start_threshold=-60dB,areverse,"
                    "loudnorm=I=-14:TP=-1:LRA=11",
             "-ac", "2", "-ar", str(fmt["rate"]), "-c:a", "pcm_s16le", "-map_metadata", "-1", wav])
        with wave.open(str(wav)) as w:
            samples = w.getnframes()
        value = (loop or "").strip().lower()
        if value in ("non", "no", "0"):
            loop_args = ["--no-loop"]
        elif value:
            start, _, end = value.partition("-")
            if not (start.isdigit() and end.isdigit() and int(start) < int(end) < samples):
                raise RuntimeError(f"Points de boucle invalides : « {loop} » (la chanson fait {samples} échantillons).")
            loop_args = ["-l", value]
        else:
            loop_args = ["-l", f"0-{samples - 1}"]
        out = Path(tmp) / f"cover.{fmt['ext']}"
        run([VGAUDIO, "-i", wav, "-o", out, *loop_args, *fmt["args"]])
        shutil.move(str(out), str(dst))
    return samples / fmt["rate"]


def decode(src: Path, dst: Path) -> None:
    """Décode un ADX/HCA du jeu en WAV (une seule lecture, sans boucle) pour l'écouter."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    run([VGMSTREAM, "-i", "-o", dst, src])


def youtube(url: str, dst_stem: Path) -> Path:
    """Télécharge la piste audio d'une vidéo YouTube. Renvoie le fichier obtenu."""
    for old in dst_stem.parent.glob(dst_stem.name + ".*"):
        old.unlink()
    dst_stem.parent.mkdir(parents=True, exist_ok=True)
    run([sys.executable, "-m", "yt_dlp", "-q", "--no-warnings", "--no-playlist", "-f", "bestaudio",
         "-o", f"{dst_stem}.%(ext)s", url])
    files = [p for p in dst_stem.parent.glob(dst_stem.name + ".*") if p.suffix not in (".part", ".ytdl")]
    if not files:
        raise RuntimeError("yt-dlp n'a rien téléchargé.")
    return files[0]
