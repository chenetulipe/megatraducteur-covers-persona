"""Persona 4 Arena Ultimax (P4AU) : lecture et remplacement des BGM.

Les fichiers de ``asset/`` sont des archives FPAC chiffrées par un XOR répétitif
de 43 octets (la phase dépend du fichier). Chaque archive contient une paire
``.xwb`` / ``.xsb`` XACT ; le ``.xwb`` est du MS ADPCM 4 bits stéréo en blocs de
140 octets (128 échantillons).

On remplace le ``.xwb`` dans l'archive et on ré-assemble le FPAC : les entrées
sont réalignées sur 0x40, leurs tailles et offsets mis à jour, et le tout est
ré-chiffré avec la phase d'origine. Le ``.xsb`` (cues) est recopié tel quel.

``p4au_paths.json`` (livré avec ce module) associe chaque asset à son chemin
d'origine (``data/sound/bgm/…``) : c'est ce qui distingue les 228 BGM des
10 000 autres assets (voix, effets) sans lister tout le dossier.
"""
import json
import re
import struct
import tempfile
import wave
from pathlib import Path

import tools

ASSET_DIR = "asset"
BLOCK = 140          # bloc MS ADPCM stéréo : 128 échantillons
SPB = 128            # échantillons par bloc
COEFS = [(256, 0), (512, -256), (0, 0), (192, 64), (240, 0), (460, -208), (392, -232)]
STEPS = [230, 230, 230, 230, 307, 409, 512, 614, 768, 614, 512, 409, 307, 230, 230, 230]
# Coefficients essayés pour chaque bloc (5 = musique). Le prédicteur 5 suffit
# pour de la musique ; les autres n'apportaient quasi rien (48 dB de SNR).
PREDICTORS = (5,)

KEY = bytes.fromhex(
    "10 22 bf ba c5 04 08 9d 73 90 b7 fe 29 95 ff e0 "
    "6a 01 3f fb b9 3a 2c 6e ec 13 96 af ff eb a4 73 "
    "d3 4e 52 19 e8 ad 27 71 59 7a ba"
)
PAT = KEY[:16]


# ---------- chiffrement FPAC ----------

def _xor(data: bytes, phase: int) -> bytes:
    """XOR avec la clé répétée, en partant de l'index ``phase``."""
    if not data:
        return b""
    n = len(data)
    reps = (phase + n) // len(KEY) + 1
    cyc = (KEY * reps)[phase:phase + n]
    return (int.from_bytes(data, "little") ^ int.from_bytes(cyc, "little")).to_bytes(n, "little")


def _phase(data: bytes) -> int | None:
    o = data.find(PAT)
    return None if o < 0 else (-o) % len(KEY)


def _asset_path(game_dir: Path, track: dict) -> Path:
    return game_dir / ASSET_DIR / track["asset"]


def _read_head(path: Path, size: int = 0x1000) -> tuple[bytes, int] | None:
    with open(path, "rb") as f:
        raw = f.read(size)
    phase = _phase(raw)
    if phase is None:
        return None
    return _xor(raw, phase), phase


# ---------- FPAC ----------

def parse_fpac(plain: bytes) -> tuple[int, int, list[dict]] | None:
    if not plain.startswith(b"FPAC"):
        return None
    hdr, total, count = struct.unpack_from("<III", plain, 4)
    if hdr < 0x20 or hdr > 0x10000 or count > 64 or hdr + count * 0x30 > len(plain):
        return None
    entries = []
    for i in range(count):
        off = hdr - 0x60 + i * 0x30
        name = plain[off:off + 32].split(b"\0", 1)[0].decode("utf-8", "replace")
        flags, doff, size, crc = struct.unpack_from("<IIII", plain, off + 32)
        entries.append({"name": name, "flags": flags, "offset": doff, "size": size, "crc": crc})
    return hdr, total, entries


# ---------- XWB ----------

def parse_xwb(xwb: bytes) -> dict | None:
    """Lit l'en-tête d'un XACT wave bank (une seule entrée)."""
    if not xwb.startswith(b"WBND"):
        return None
    ver = struct.unpack_from("<I", xwb, 4)[0]
    off = 0x08 if ver <= 41 else 0x0C
    base = struct.unpack_from("<I", xwb, off)[0]
    entry = struct.unpack_from("<I", xwb, off + 0x08)[0]
    sub = 0x08 + (0x10 if ver <= 21 else 0x40)
    elem = struct.unpack_from("<I", xwb, base + sub)[0]
    if ver <= 21:
        suboff = 0x08
    elif ver <= 22:
        suboff = base - 0x20
    else:
        suboff = 0x10
    data_off = struct.unpack_from("<I", xwb, off + 0x10 + suboff)[0]
    data_size_off = off + 0x14 + suboff
    data_size = struct.unpack_from("<I", xwb, data_size_off)[0]
    info = struct.unpack_from("<I", xwb, entry)[0]
    fmt = struct.unpack_from("<I", xwb, entry + 4)[0]
    stream_off = struct.unpack_from("<I", xwb, entry + 0x08)[0]
    stream_size = struct.unpack_from("<I", xwb, entry + 0x0C)[0]
    loop_start = struct.unpack_from("<I", xwb, entry + 0x10)[0]
    loop_length = struct.unpack_from("<I", xwb, entry + 0x14)[0]
    loop_end = loop_start + loop_length if ver > 38 else loop_length
    return {
        "version": ver, "base": base, "entry": entry, "elem": elem,
        "data_offset": data_off, "data_size": data_size, "data_size_offset": data_size_off,
        "entry_info": info, "num_samples": (info >> 4) & 0x0FFFFFFF, "flags": info & 0xF,
        "format": fmt, "tag": fmt & 3, "channels": (fmt >> 2) & 7,
        "sample_rate": (fmt >> 5) & 0x3FFFF, "block_align": (fmt >> 23) & 0xFF,
        "bits": (fmt >> 31) & 1,
        "stream_offset": stream_off, "stream_size": stream_size,
        "loop_start": loop_start, "loop_length": loop_length, "loop_end": loop_end,
    }


# ---------- catalogue ----------

def _read_asset_header(game_dir: Path, asset: str) -> dict | None:
    head = _read_head(game_dir / ASSET_DIR / asset)
    if not head:
        return None
    plain, phase = head
    parsed = parse_fpac(plain)
    if not parsed:
        return None
    hdr, total, entries = parsed
    xwb_entry = next((e for e in entries if e["name"].lower().endswith(".xwb")), None)
    if not xwb_entry:
        return None
    start = hdr + xwb_entry["offset"]
    info = parse_xwb(plain[start:start + 0xAC])
    if not info:
        return None
    return {"hdr": hdr, "total": total, "phase": phase, "entries": entries,
            "xwb": xwb_entry, "info": info}


def _paths_map(cache_file: Path) -> dict[str, str]:
    """MD5 de l'asset → chemin d'origine (data/sound/bgm/…), si le catalogue est là."""
    for p in (Path(__file__).resolve().parent / "p4au_paths.json", cache_file.parent / "p4au_paths.json"):
        try:
            data = json.loads(p.read_text("utf-8"))
            if isinstance(data, dict) and data:
                return data
        except (OSError, ValueError):
            pass
    return {}


def list_tracks(game_dir: Path | None, cache_file: Path) -> list[dict]:
    """Catalogue des BGM (cache JSON ; le premier scan lit 4 Ko par asset)."""
    if not game_dir:
        return []
    try:
        cached = json.loads(cache_file.read_text("utf-8"))
        if isinstance(cached, list) and cached:
            return cached
    except (OSError, ValueError):
        pass
    asset_dir = game_dir / ASSET_DIR
    if not asset_dir.exists():
        return []
    paths = _paths_map(cache_file)
    # Avec le catalogue on va droit aux 228 BGM : lister les 10 000 assets prend ~25 s sur un disque lent.
    names = list(paths) if paths else [f.name for f in asset_dir.iterdir() if f.is_file()]
    tracks = []
    for asset in names:
        path = paths.get(asset)
        try:
            got = _read_asset_header(game_dir, asset)
        except (OSError, struct.error):
            continue
        if not got:
            continue
        xwb = got["xwb"]
        info = got["info"]
        name = xwb["name"]
        if not name.lower().endswith(".xwb"):
            continue
        stem = name[:-4]
        if not paths and not re.match(r"^\d+_", stem):
            continue  # sans catalogue : heuristique BGM
        xsb = next((e for e in got["entries"] if e["name"].lower().endswith(".xsb")), None)
        label = Path(path).stem if path else stem
        tracks.append({
            "cue_id": 0,
            "name": label,
            "category": "BGM",
            "path": path or "",
            "output_path": asset,
            "asset": asset,
            "xwb_name": name,
            "xsb_name": xsb["name"] if xsb else "",
            "xwb_size": xwb["size"],
            "sample_rate": info["sample_rate"],
            "channels": info["channels"],
            "num_samples": info["num_samples"],
            "loop_start": info["loop_start"],
            "loop_end": info["loop_end"],
            "flags": info["flags"],
            "duration": round(info["num_samples"] / info["sample_rate"], 1) if info["sample_rate"] else 0,
        })
    tracks.sort(key=lambda t: t["name"])
    for i, t in enumerate(tracks):
        t["cue_id"] = i
    if tracks:
        cache_file.parent.mkdir(parents=True, exist_ok=True)
        cache_file.write_text(json.dumps(tracks, indent=2, ensure_ascii=False), "utf-8")
    return tracks


# ---------- lecture de l'original ----------

def read_original(game_dir: Path, track: dict) -> tuple[bytes, str] | None:
    """Extrait le .xwb d'origine (déchiffré) de l'archive FPAC."""
    path = _asset_path(game_dir, track)
    if not path.exists():
        return None
    head = _read_head(path)
    if not head:
        return None
    plain, phase = head
    parsed = parse_fpac(plain)
    if not parsed:
        return None
    hdr, _, entries = parsed
    e = next((e for e in entries if e["name"] == track["xwb_name"]), None)
    if not e:
        return None
    pos = hdr + e["offset"]
    with open(path, "rb") as f:
        f.seek(pos)
        enc = f.read(e["size"])
    return _xor(enc, phase + pos), ".xwb"


# ---------- encodage MS ADPCM ----------

def _clamp16(x: int) -> int:
    return -32768 if x < -32768 else (32767 if x > 32767 else x)


def _encode_channel(samples: list[int], ci: int, delta: int) -> tuple[list[int], int]:
    c1, c2 = COEFS[ci]
    s1, s2 = samples[1], samples[0]
    codes = []
    err = 0
    for s in samples[2:]:
        pred = (s1 * c1 + s2 * c2) >> 8
        code = int(round((s - pred) / delta))
        if code > 7:
            code = 7
        elif code < -8:
            code = -8
        val = _clamp16(pred + code * delta)
        e = s - val
        err += e * e
        s2, s1 = s1, val
        delta = max(16, (STEPS[code & 15] * delta) >> 8)
        codes.append(code & 15)
    return codes, err


def _best_channel(samples: list[int]) -> tuple[int, int, list[int]]:
    best = None
    for ci in PREDICTORS:
        c1, c2 = COEFS[ci]
        pred = (samples[1] * c1 + samples[0] * c2) >> 8
        delta = max(16, min(32767, abs(samples[2] - pred)))
        codes, err = _encode_channel(samples, ci, delta)
        if best is None or err < best[0]:
            best = (err, ci, delta, codes)
    return best[1], best[2], best[3]


def encode_adpcm(pcm: bytes, channels: int = 2) -> bytes:
    """Encode du PCM s16le en MS ADPCM XACT (blocs de 140 octets, stéréo)."""
    if channels != 2:
        raise RuntimeError("P4AU : seul le stéréo est pris en charge.")
    frames = len(pcm) // 4
    out = bytearray()
    for start in range(0, frames, SPB):
        chunk = pcm[start * 4:(start + SPB) * 4]
        n = len(chunk) // 4
        vals = struct.unpack("<" + "h" * (n * 2), chunk)
        left = list(vals[0::2])
        right = list(vals[1::2])
        if n < SPB:
            left += [0] * (SPB - n)
            right += [0] * (SPB - n)
        il, dl, cl = _best_channel(left)
        ir, dr, cr = _best_channel(right)
        out += struct.pack("<BBhhhhhh", il, ir, dl, dr, left[1], right[1], left[0], right[0])
        for a, b in zip(cl, cr):
            out.append((a << 4) | b)
    return bytes(out)


def _prepare_pcm(master_wav: Path, rate: int, channels: int, gain_db: float) -> bytes:
    with tempfile.TemporaryDirectory() as tmp:
        wav = Path(tmp) / "cover.wav"
        tools.run([tools.ffmpeg(), "-y", "-hide_banner",
                   "-i", str(master_wav),
                   "-af", f"volume={gain_db:.2f}dB,alimiter=limit=0.891:level=disabled",
                   "-ar", str(rate), "-ac", str(channels), "-c:a", "pcm_s16le", wav])
        with wave.open(str(wav)) as w:
            return w.readframes(w.getnframes())


# ---------- fabrication de l'asset ----------

def _read_entry(src: Path, hdr: int, entry: dict, phase: int) -> bytes:
    pos = hdr + entry["offset"]
    with open(src, "rb") as f:
        f.seek(pos)
        return _xor(f.read(entry["size"]), phase + pos)


def build_asset(master_wav: Path, game_dir: Path, track: dict, dst: Path, gain_db: float,
                loop: tuple[float, float] | None = None) -> Path:
    """Écrit l'archive FPAC modifiée dans ``dst`` (le .xwb est refait à la durée de la cover)."""
    src = _asset_path(game_dir, track)
    if not src.exists():
        raise RuntimeError(f"Asset P4AU introuvable : {src}")
    head = _read_head(src)
    if not head:
        raise RuntimeError(f"Asset P4AU illisible : {src.name}")
    plain, phase = head
    parsed = parse_fpac(plain)
    if not parsed:
        raise RuntimeError(f"FPAC invalide : {src.name}")
    hdr, _, entries = parsed
    index = next((i for i, e in enumerate(entries) if e["name"] == track["xwb_name"]), None)
    if index is None:
        raise RuntimeError(f"{track['xwb_name']} absent de {src.name}")
    xwb = _read_entry(src, hdr, entries[index], phase)
    info = parse_xwb(xwb)
    if not info:
        raise RuntimeError(f"XWB invalide : {track['xwb_name']}")
    if info["channels"] != 2 or info["tag"] != 2:
        raise RuntimeError(f"{track['xwb_name']} n'est pas un XWB MS ADPCM stéréo.")
    if info["stream_offset"] != 0:
        raise RuntimeError(f"{track['xwb_name']} : flux audio décalé, non pris en charge.")

    rate = info["sample_rate"]
    pcm = _prepare_pcm(master_wav, rate, info["channels"], gain_db)
    num_samples = len(pcm) // (2 * info["channels"])
    if not num_samples:
        raise RuntimeError(f"Cover vide pour {track['xwb_name']}.")
    adpcm = encode_adpcm(pcm, info["channels"])

    # Boucle : celle de la cover (sinon lecture simple, flags & 8).
    flags = info["flags"]
    if loop:
        loop_start = max(0, min(int(round(loop[0] * rate)), num_samples - 1))
        loop_end = max(loop_start + 1, min(int(round(loop[1] * rate)), num_samples))
        flags &= ~8
    else:
        loop_start = loop_end = 0
        flags |= 8

    new = bytearray(xwb[:info["data_offset"]])
    new += adpcm
    struct.pack_into("<I", new, info["data_size_offset"], len(adpcm))
    struct.pack_into("<I", new, info["entry"], (num_samples << 4) | flags)
    struct.pack_into("<I", new, info["entry"] + 8, 0)
    struct.pack_into("<I", new, info["entry"] + 12, len(adpcm))
    struct.pack_into("<I", new, info["entry"] + 16, loop_start)
    struct.pack_into("<I", new, info["entry"] + 20, loop_end - loop_start if info["version"] > 38 else loop_end)

    # Ré-assemble le FPAC : entrées alignées sur 0x40, tailles et offsets à jour.
    sizes = [e["size"] for e in entries]
    sizes[index] = len(new)
    offsets, cur = [], 0
    for size in sizes:
        offsets.append(cur)
        cur = (cur + size + 0x3F) & ~0x3F
    body = bytearray(cur)
    for i, e in enumerate(entries):
        data = bytes(new) if i == index else _read_entry(src, hdr, e, phase)
        body[offsets[i]:offsets[i] + len(data)] = data

    out = bytearray(plain[:hdr])
    for i, e in enumerate(entries):
        base = hdr - 0x60 + i * 0x30
        struct.pack_into("<I", out, base + 32, e["flags"])
        struct.pack_into("<I", out, base + 36, offsets[i])
        struct.pack_into("<I", out, base + 40, sizes[i])
    out += body
    if len(out) % 16:
        out += bytes(16 - len(out) % 16)
    struct.pack_into("<I", out, 8, len(out) - 0x10)

    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_bytes(_xor(bytes(out), phase))
    return dst
