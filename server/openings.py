"""Openings : la cover remplace la bande-son d'une vidéo du jeu (.usm), sans toucher à l'image.

1. la vidéo d'origine est lue dans les archives du jeu (rien n'est modifié) ;
2. la cover est calée sur la chanson d'origine (même départ, à quelques millisecondes près) et au même volume ;
3. elle est encodée comme l'audio d'origine (HCA ou ADX, même fréquence, même nombre de canaux, même débit) ;
4. seule la bande-son est remplacée dans la vidéo (voir usm.py).
Dans le jeu, la DLL du mod substitue la vidéo via CriFs (option de la cover, prise en compte au lancement).
"""
import json
import subprocess
import tempfile
import threading
import wave
from pathlib import Path

import numpy as np

import cri
import tools
import unreal_pak
import usm

# Où sont les vidéos de chaque jeu
CPKS = {
    "P5R": ["CPK/MOVIE_JE.CPK", "CPK/MOVIE.CPK"],
    "P4G": ["data_movie.cpk"],
    "P3P": ["data/umd0.cpk", "data/umd1.cpk"],
}
SUPPORTED_GAMES = set(CPKS) | {"P3R"}
# Vidéos d'opening connues, proposées en premier
KNOWN_OPENINGS = {
    "P3P": ["data/sound/usm/P3OPMV_P3P.usm", "data/sound/usm/P3OPMV_P3PB.usm"],
    "P3R": [
        "P3R/Content/Xrd777/CriData/Stream/Movie_VP9/Anim/MS_Event_Main_100_010_M_Movi_VP9.usm",
        "P3R/Content/Xrd777/CriData/Stream/Astrea/Movie_VP9/Anim/MS_Astrea_OP_Movie_A_Movi_VP9.usm",
        "P3R/Content/Xrd777/CriData/Stream/Astrea/Movie_VP9/Anim/MS_Astrea_OP_Movie_B_Movi_VP9.usm",
    ],
}

_lock = threading.Lock()


def _entries(game: str, game_dir: Path) -> list[tuple[Path, dict]]:
    if game == "P3R":
        paks_dir = next((p for p in (
            game_dir / "P3R" / "Content" / "Paks",
            game_dir.parent.parent / "Content" / "Paks",
            game_dir.parent / "Content" / "Paks",
        ) if p.exists()), None)
        if not paks_dir:
            return []
        out = []
        for pak in sorted(paks_dir.glob("*.pak")):
            try:
                out += [(pak, e) for e in unreal_pak.list_files(pak, unreal_pak.P3R_AES_KEY, ".usm")]
            except Exception:
                continue
        return out
    out = []
    for rel in CPKS.get(game, []):
        cpk = game_dir / rel
        if cpk.exists():
            out += [(cpk, e) for e in cri.list_files(cpk) if e["path"].lower().endswith(".usm")]
    return out


def _read(archive: Path, entry: dict, size: int | None = None) -> bytes:
    if archive.suffix.lower() == ".pak":
        return unreal_pak.read_file(archive, entry, unreal_pak.P3R_AES_KEY, size)
    if entry["size"] != entry["extract_size"]:
        raise RuntimeError(f"{entry['path']} est compressé dans l'archive : non géré.")
    with open(archive, "rb") as f:
        f.seek(entry["offset"])
        return f.read(min(size, entry["size"]) if size else entry["size"])


def list_movies(game: str, game_dir: Path | None, cache_file: Path) -> list[dict]:
    """Vidéos du jeu (nom, durée, audio), en cache."""
    if not game_dir:
        return []
    try:
        cache = json.loads(cache_file.read_text("utf-8"))
    except (OSError, ValueError):
        cache = {}
    key = f"{game}:{game_dir}"
    if key in cache:
        return cache[key]
    movies = []
    for cpk, e in _entries(game, game_dir):
        try:
            inf = usm.info(_read(cpk, e, 400_000))
        except Exception:
            continue
        movies.append({"path": e["path"], "name": Path(e["path"]).name, "duration": round(inf["duration"], 1),
                       "size": e["size"], "audio": inf["audio"], "known": e["path"] in KNOWN_OPENINGS.get(game, [])})
    movies.sort(key=lambda m: (not m["known"], m["path"].lower()))
    if movies:
        with _lock:
            cache[key] = movies
            cache_file.parent.mkdir(parents=True, exist_ok=True)
            cache_file.write_text(json.dumps(cache), "utf-8")
    return movies


def read_movie(game: str, game_dir: Path, path: str) -> bytes:
    for cpk, e in _entries(game, game_dir):
        if e["path"].lower() == path.lower():
            return _read(cpk, e)
    raise RuntimeError(f"Vidéo introuvable dans le jeu : {path}")


def original_audio_wav(data: bytes, dst: Path) -> None:
    """Bande-son d'origine (premier canal) en WAV, pour l'écouter et la comparer."""
    audio = usm.extract_audio(data, 0)
    ext = ".adx" if audio[:2] == b"\x80\x00" else ".hca"
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / f"orig{ext}"
        src.write_bytes(audio)
        tools.decode(src, dst)


def _envelope(wav: Path, rate: int = 100) -> np.ndarray:
    """Attaques de la musique (variations d'énergie), 100 valeurs par seconde."""
    r = subprocess.run([tools.ffmpeg(), "-hide_banner", "-i", str(wav), "-ac", "1", "-ar", "8000", "-f", "f32le", "-"],
                       capture_output=True, creationflags=tools.NO_WINDOW)
    x = np.frombuffer(r.stdout, dtype=np.float32)
    hop = 8000 // rate
    n = len(x) // hop
    e = np.log1p(np.sqrt((x[:n * hop].reshape(n, hop) ** 2).mean(axis=1)) * 100)
    onset = np.maximum(np.diff(e, prepend=e[:1]), 0)
    return (onset - onset.mean()) / (onset.std() + 1e-9)


def align(cover_wav: Path, original_wav: Path, max_shift: float = 30.0) -> tuple[float, float]:
    """Décalage (en secondes) à appliquer à la cover pour tomber pile sur la chanson d'origine.
    Positif : la cover commence plus tard. Renvoie aussi un indice de confiance (0-1)."""
    a, b = _envelope(cover_wav), _envelope(original_wav)
    n = 1 << int(np.ceil(np.log2(len(a) + len(b))))
    corr = np.fft.irfft(np.fft.rfft(b, n) * np.conj(np.fft.rfft(a, n)), n)
    lags = np.concatenate([np.arange(0, n // 2), np.arange(-n // 2, 0)])
    keep = np.abs(lags) <= max_shift * 100
    best = int(np.argmax(np.where(keep, corr, -np.inf)))
    peak = corr[best]
    others = np.sort(corr[keep])[-50:-1]
    conf = float(1 - (others.mean() / peak)) if peak > 0 else 0.0
    return lags[best] / 100.0, max(0.0, min(1.0, conf))


def _upmix(channels: int) -> str:
    """Stéréo → nombre de canaux de la vidéo (5.1 pour P5R)."""
    if channels == 1:
        return "pan=mono|c0=0.5*c0+0.5*c1"
    if channels == 6:
        return "pan=5.1|FL=c0|FR=c1|FC=0.35*c0+0.35*c1|LFE=0*c0|BL=0.5*c0|BR=0.5*c1"
    return f"aformat=channel_layouts=stereo" if channels == 2 else f"pan={channels}c|c0=c0|c1=c1"


def build(master_wav: Path, master_lufs: float, data: bytes, offset: float | None, dst: Path) -> dict:
    """Fabrique la vidéo avec la cover comme bande-son. Renvoie le décalage et le volume utilisés."""
    inf = usm.info(data[:400_000])
    if not inf["audio"]:
        raise RuntimeError("Cette vidéo n'a pas de son.")
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        orig = tmp / "orig.wav"
        original_audio_wav(data, orig)
        target = min(-10.0, tools.loudness(orig) + 6.0)
        confidence = None
        if offset is None:
            offset, confidence = align(master_wav, orig)
        new = {}
        for a in inf["audio"]:
            rate, chans, total = a["rate"], a["channels"], a["samples"]
            codec = "adx" if a["codec"] == 2 else "hca"
            spec = (rate, chans, total, codec)
            if spec in [s for s, _ in new.values()]:
                new[a["channel"]] = next(v for v in new.values() if v[0] == spec)
                continue
            delay = f"adelay={int(offset * 1000)}:all=1," if offset > 0 else ""
            start = f"atrim=start={-offset}," if offset < 0 else ""
            fade_start = max(0.0, total / rate - 1.5)
            wav = tmp / f"cover_{a['channel']}.wav"
            tools.run([tools.ffmpeg(), "-y", "-hide_banner", "-i", master_wav, "-af",
                       f"{start}asetpts=N/SR/TB,{delay}volume={target - master_lufs:.2f}dB,"
                       f"alimiter=limit=0.891:level=disabled,aresample={rate},apad,atrim=end_sample={total},"
                       f"afade=t=out:st={fade_start:.3f}:d=1.5,{_upmix(chans)}",
                       "-ar", str(rate), "-c:a", "pcm_s16le", wav])
            out = tmp / f"cover_{a['channel']}.{codec}"
            args = ["--no-loop"]
            if codec == "hca":
                fs = usm.hca_frame_size(usm.extract_audio(data, a["channel"]))
                args += ["--bitrate", str(fs * 8 * rate // 1024)]
            tools.run([tools.VGAUDIO, "-i", wav, "-o", out, *args])
            new[a["channel"]] = (spec, out.read_bytes())
        result = usm.replace_audio(data, {ch: v[1] for ch, v in new.items()})
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_bytes(result)
    return {"offset": round(float(offset), 3), "confidence": None if confidence is None else round(float(confidence), 2),
            "target_lufs": round(target, 1)}
