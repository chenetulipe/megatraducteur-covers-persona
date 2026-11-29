"""Persona 5 Strikers (P5S) : lecture et remplacement des musiques dans 0x272c6efb.file.

Les 114 musiques BGM sont stockées bout à bout dans data/motor_rsc/data/0x272c6efb.file
(conteneur TSRS/KTSR), chaque piste étant une section KOVS (Ogg Vorbis) chiffrée en Blowfish ECB.
"""
import json
import struct
import subprocess
import tempfile
from pathlib import Path

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

import tools

BGM_FILE_REL = Path("data/motor_rsc/data/0x272c6efb.file")
TSRS_START = 56          # taille de l'en-tête IDRK0000
KTSR_HDR = 0x50          # 0x10 (TSRS) + 0x40 (KTSR)
SEC_TYPE_KOVS = 0x15F4D409
SEC_HDR = 32


def _bgm_path(game_dir: Path | None) -> Path | None:
    if not game_dir:
        return None
    p = game_dir / BGM_FILE_REL
    return p if p.exists() else None


def _read_seed_and_sections(bgm_path: Path) -> tuple[bytes, list[dict]]:
    """Lit la clé Blowfish et l'index des sections (index, ktid, pos, sec_sz, kvs_sz)."""
    sz = bgm_path.stat().st_size
    sections = []
    with open(bgm_path, "rb") as f:
        f.seek(TSRS_START)
        tsrs = f.read(KTSR_HDR)
        seed_len = tsrs[0x30]
        seed = tsrs[0x31:0x31 + seed_len]
        pos = TSRS_START + KTSR_HDR
        idx = 0
        while pos + SEC_HDR <= sz:
            f.seek(pos)
            sec_type, sec_sz, ktid, hdr_sz, kvs_sz = struct.unpack_from("<IIIII", f.read(SEC_HDR), 0)
            if sec_sz == 0:
                break
            sections.append({"index": idx, "ktid": ktid, "pos": pos, "sec_sz": sec_sz, "hdr_sz": hdr_sz, "kvs_sz": kvs_sz})
            pos += sec_sz
            idx += 1
    return seed, sections


def _decrypt_kvs(seed: bytes, raw_sec: bytes, hdr_sz: int, sec_sz: int, kvs_sz: int) -> bytes:
    """Déchiffre une section KOVS complète et renvoie les octets .kvs."""
    buf = bytearray(raw_sec)
    enc_len = ((sec_sz - hdr_sz - 8) // 8) * 8
    if seed and enc_len > 0:
        dec = Cipher(algorithms.Blowfish(seed), modes.ECB()).decryptor()
        buf[hdr_sz:hdr_sz + enc_len] = dec.update(bytes(buf[hdr_sz:hdr_sz + enc_len]))
    return bytes(buf[hdr_sz:hdr_sz + kvs_sz])


def list_tracks(game_dir: Path | None, cache_file: Path) -> list[dict]:
    """Catalogue des 114 pistes BGM de P5S (mis en cache dans cache_file)."""
    bgm = _bgm_path(game_dir)
    if not bgm:
        return []
    try:
        cached = json.loads(cache_file.read_text("utf-8"))
        if isinstance(cached, list) and cached:
            return cached
    except (OSError, ValueError):
        pass
    _, sections = _read_seed_and_sections(bgm)
    tracks = []
    for s in sections:
        ktid = s["ktid"]
        tracks.append({
            "cue_id": s["index"],
            "name": f"BGM #{s['index']:03d} (0x{ktid:08x})",
            "category": "P5S",
            "output_path": f"0x{ktid:08x}.kvs",
            "ktid": ktid,
            "pos": s["pos"],
            "sec_sz": s["sec_sz"],
        })
    if tracks:
        cache_file.parent.mkdir(parents=True, exist_ok=True)
        cache_file.write_text(json.dumps(tracks, indent=2), "utf-8")
    return tracks


def read_original(game_dir: Path, track: dict, backup_dir: Path | None = None) -> bytes | None:
    """Extrait le .kvs d'origine d'une piste (depuis le backup si déjà patchée)."""
    bgm = _bgm_path(game_dir)
    if not bgm:
        return None
    seed, sections = _read_seed_and_sections(bgm)
    idx = track["cue_id"]
    if idx >= len(sections):
        return None
    s = sections[idx]
    raw_sec = None
    if backup_dir:
        bak = backup_dir / f"{s['ktid']:08x}.bin"
        if bak.exists():
            raw_sec = bak.read_bytes()
    if raw_sec is None:
        with open(bgm, "rb") as f:
            f.seek(s["pos"])
            raw_sec = f.read(s["sec_sz"])
    _, sec_sz, _, hdr_sz, kvs_sz = struct.unpack_from("<IIIII", raw_sec, 0)
    return _decrypt_kvs(seed, raw_sec, hdr_sz, sec_sz, kvs_sz)


def build_section(ogg_path: Path, ktid: int, target_sec_sz: int, seed: bytes) -> bytes:
    """Encapsule un .ogg Vorbis en section KOVS chiffrée de taille exactement target_sec_sz."""
    ogg = bytearray(ogg_path.read_bytes())
    # KOVS : les 256 premiers octets de l'Ogg sont XORés avec leur index
    for i in range(min(256, len(ogg))):
        ogg[i] ^= i & 0xFF
    kvs = b"KOVS" + struct.pack("<I", len(ogg)) + bytes(24) + bytes(ogg)
    if SEC_HDR + len(kvs) + 8 > target_sec_sz:
        raise RuntimeError(f"Piste Ogg trop lourde ({len(kvs)} octets) pour l'emplacement P5S ({target_sec_sz - SEC_HDR - 8} max).")
    buf = bytearray(target_sec_sz)
    struct.pack_into("<IIIII", buf, 0, SEC_TYPE_KOVS, target_sec_sz, ktid, SEC_HDR, len(kvs))
    buf[SEC_HDR:SEC_HDR + len(kvs)] = kvs
    enc_len = ((target_sec_sz - SEC_HDR - 8) // 8) * 8
    if seed and enc_len > 0:
        enc = Cipher(algorithms.Blowfish(seed), modes.ECB()).encryptor()
        buf[SEC_HDR:SEC_HDR + enc_len] = enc.update(bytes(buf[SEC_HDR:SEC_HDR + enc_len]))
    return bytes(buf)


def encode_ogg_for_slot(master_wav: Path, dst_ogg: Path, gain_db: float, loop: tuple[float, float] | None, max_bytes: int) -> None:
    """Encode en Ogg Vorbis 48 kHz (avec LOOPSTART/LOOPLENGTH) en tenant dans max_bytes."""
    dst_ogg.parent.mkdir(parents=True, exist_ok=True)
    meta = []
    if loop is not None:
        start_s = max(0, int(round(loop[0] * 48000)))
        end_s = max(start_s + 1, int(round(loop[1] * 48000)))
        meta = ["-metadata", f"LOOPSTART={start_s}", "-metadata", f"LOOPLENGTH={end_s - start_s}"]
    for bitrate in ("224k", "160k", "128k", "96k", "64k"):
        tools.run([
            tools.ffmpeg(), "-y", "-hide_banner", "-i", master_wav,
            "-af", f"volume={gain_db:.2f}dB,alimiter=limit=0.891:level=disabled",
            "-ar", "48000", "-ac", "2", "-c:a", "libvorbis", "-b:a", bitrate,
            *meta, dst_ogg,
        ])
        if dst_ogg.stat().st_size <= max_bytes:
            return
    raise RuntimeError(f"Impossible de faire tenir la cover dans {max_bytes} octets.")


def sync_game(game_dir: Path | None, active_ogg_by_cue: dict[int, Path], backup_dir: Path) -> None:
    """Applique les remplacements P5S dans 0x272c6efb.file et restaure les pistes désactivées."""
    bgm = _bgm_path(game_dir)
    if not bgm:
        return
    seed, sections = _read_seed_and_sections(bgm)
    backup_dir.mkdir(parents=True, exist_ok=True)
    by_idx = {s["index"]: s for s in sections}
    by_ktid = {s["ktid"]: s for s in sections}

    # 1. Restaurer les pistes qui étaient patchées mais ne sont plus actives
    for bak in list(backup_dir.glob("*.bin")):
        try:
            ktid = int(bak.stem, 16)
        except ValueError:
            continue
        s = by_ktid.get(ktid)
        if not s:
            continue
        if s["index"] not in active_ogg_by_cue:
            raw_orig = bak.read_bytes()
            if len(raw_orig) == s["sec_sz"]:
                with open(bgm, "r+b") as f:
                    f.seek(s["pos"])
                    f.write(raw_orig)
            bak.unlink()

    # 2. Sauvegarder puis écrire les pistes actives
    for cue, ogg_path in active_ogg_by_cue.items():
        s = by_idx.get(cue)
        if not s or not ogg_path.exists():
            continue
        bak = backup_dir / f"{s['ktid']:08x}.bin"
        if not bak.exists():
            with open(bgm, "rb") as f:
                f.seek(s["pos"])
                bak.write_bytes(f.read(s["sec_sz"]))
        sec_bytes = build_section(ogg_path, s["ktid"], s["sec_sz"], seed)
        with open(bgm, "r+b") as f:
            f.seek(s["pos"])
            f.write(sec_bytes)
