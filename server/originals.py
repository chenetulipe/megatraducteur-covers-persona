"""Musiques d'origine des jeux : on les lit directement dans les archives du jeu (sans rien modifier)
pour mesurer leur volume et caler les covers dessus."""
import json
import re
import struct
import tempfile
import threading
from pathlib import Path

import cri
import p4au
import p5s
import p5t
import tools

# Volume de référence (LUFS) quand la musique d'origine n'est pas lisible (P3R : archives Unreal).
DEFAULT_LUFS = {"P5R": -12.0, "P4G": -12.0, "P3P": -12.0, "P3R": -10.0, "P5T": -10.0, "P5S": -10.0, "P4AU": -10.0}

_lock = threading.Lock()


def _cpk_files(game_dir: Path, game: str) -> list[Path]:
    if game == "P5R":
        return [game_dir / "CPK" / "BASE.CPK"]
    if game == "P4G":
        return [game_dir / "data.cpk"]
    if game == "P3P":
        return [game_dir / "data" / "umd0.cpk", game_dir / "data" / "umd1.cpk"]
    return []


def _awb_clip(cpk_path: Path, entry: dict, index: int) -> bytes:
    """Lit un seul clip d'un AWB rangé (non compressé) dans un CPK, sans extraire tout l'AWB."""
    with open(cpk_path, "rb") as f:
        base = entry["offset"]
        f.seek(base)
        head = f.read(16)
        if head[:4] != b"AFS2":
            raise RuntimeError("AWB illisible")
        off_size, id_size = head[5], head[6]
        count = struct.unpack_from("<I", head, 8)[0]
        align = struct.unpack_from("<I", head, 12)[0] & 0xFFFF
        if index >= count:
            raise RuntimeError(f"Piste {index} absente de l'AWB ({count} pistes)")
        table = f.read(count * id_size + (count + 1) * off_size)
        off_fmt = {2: "<H", 4: "<I", 8: "<Q"}[off_size]
        pos = count * id_size
        start = struct.unpack_from(off_fmt, table, pos + index * off_size)[0]
        end = struct.unpack_from(off_fmt, table, pos + (index + 1) * off_size)[0]
        if align > 1:
            start = (start + align - 1) // align * align
        f.seek(base + start)
        return f.read(end - start)


def read_original(game: str, game_dir: Path, track: dict) -> tuple[bytes, str] | None:
    """Octets du fichier audio d'origine d'une piste (et son extension), ou None si introuvable."""
    out = track.get("output_path", "")
    if game == "P5T":
        pair = p5t.find_pair(game_dir, out)
        return (pair[1].read_bytes(), ".awb") if pair else None
    if game == "P5S":
        kvs = p5s.read_original(game_dir, track, tools.ROOT / "data" / "cache" / "p5s_orig")
        return (kvs, ".kvs") if kvs else None
    if game == "P4AU":
        return p4au.read_original(game_dir, track)
    m = re.search(r"(\d+)\.\w+$", out)
    if not m:
        return None
    index = int(m.group(1))
    for cpk_path in _cpk_files(game_dir, game):
        if not cpk_path.exists():
            continue
        files = cri.list_files(cpk_path)
        if game == "P5R":
            entry = next((f for f in files if f["path"].upper() == "SOUND/BGM.AWB"), None)
            if entry:
                return _awb_clip(cpk_path, entry, index), ".adx"
        elif game == "P4G":
            entry = next((f for f in files if f["path"].lower() == "sound/adx2/bgm/snd00_bgm.awb"), None)
            if entry:
                return _awb_clip(cpk_path, entry, index), ".hca"
        elif game == "P3P":
            names = {f"data/sound/bgm/{index}.adx", f"data/sound/bgm/{index:02d}.adx"}
            entry = next((f for f in files if f["path"].lower() in names), None)
            if entry and entry["size"] == entry["extract_size"]:
                with open(cpk_path, "rb") as fh:
                    fh.seek(entry["offset"])
                    return fh.read(entry["size"]), ".adx"
    return None


def measure_track(game: str, game_dir: Path | None, track: dict, cache_file: Path) -> float | None:
    """Volume (LUFS) d'une musique d'origine, gardé en cache."""
    key = f"{game}:{track['cue_id']}"
    with _lock:
        try:
            cache = json.loads(cache_file.read_text("utf-8"))
        except (OSError, ValueError):
            cache = {}
    if key in cache:
        return cache[key]
    if not game_dir:
        return None
    try:
        found = read_original(game, game_dir, track)
    except Exception:
        found = None
    if not found:
        return None
    data, ext = found
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / f"orig{ext}"
        src.write_bytes(data)
        wav = Path(tmp) / "orig.wav"
        try:
            tools.decode(src, wav, hcakey=p5t.HCA_KEY if game == "P5T" else None)
            value = tools.loudness(wav)
        except Exception:
            return None
    with _lock:
        try:
            cache = json.loads(cache_file.read_text("utf-8"))
        except (OSError, ValueError):
            cache = {}
        cache[key] = value
        cache_file.parent.mkdir(parents=True, exist_ok=True)
        cache_file.write_text(json.dumps(cache, indent=1), "utf-8")
    return value
