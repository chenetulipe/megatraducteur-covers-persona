"""Lecture des fichiers (notamment .usm) dans les archives Unreal Engine 4 (.pak) chiffrées en AES-256."""
import struct
import zlib
from pathlib import Path

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

P3R_AES_KEY = bytes.fromhex("92BADFE2921B376069D3DE8541696D230BA06B5E4320084DD34A26D117D2FFEE")
_PAK_MAGIC = b"\xe1\x12\x6f\x5a"


def _decrypt(key: bytes, data: bytes) -> bytes:
    d = Cipher(algorithms.AES(key), modes.ECB()).decryptor()
    n = (len(data) // 16) * 16
    return d.update(data[:n]) + d.finalize()


def _fstring(b: bytes, pos: int) -> tuple[str, int]:
    ln, = struct.unpack_from("<i", b, pos)
    pos += 4
    if ln == 0:
        return "", pos
    if ln < 0:
        return b[pos:pos + (-ln) * 2 - 2].decode("utf-16-le", "replace"), pos + (-ln) * 2
    return b[pos:pos + ln - 1].decode("utf-8", "replace"), pos + ln


def _parse_entry(enc_entries: bytes, eoff: int) -> dict:
    flags, = struct.unpack_from("<I", enc_entries, eoff)
    p = eoff + 4
    comp = (flags >> 23) & 0x3F
    enc = bool(flags & 0x400000)
    blocks = (flags >> 6) & 0xFFFF
    off32 = bool(flags & 0x80000000)
    sz32 = bool(flags & 0x40000000)
    csz32 = bool(flags & 0x20000000)
    offset, = struct.unpack_from("<I" if off32 else "<Q", enc_entries, p)
    p += 4 if off32 else 8
    usize, = struct.unpack_from("<I" if sz32 else "<Q", enc_entries, p)
    p += 4 if sz32 else 8
    csize = usize
    if comp:
        csize, = struct.unpack_from("<I" if csz32 else "<Q", enc_entries, p)
    return {"offset": offset, "size": usize, "csize": csize, "comp": comp, "enc": enc, "blocks": blocks}


def list_files(pak_path: Path, key: bytes, ext: str = ".usm") -> list[dict]:
    """Liste les fichiers d'un .pak UE4 correspondant à l'extension demandée."""
    out = []
    with open(pak_path, "rb") as f:
        f.seek(-221, 2)
        tail = f.read(221)
        idx = tail.find(_PAK_MAGIC)
        if idx < 0:
            return []
        enc_idx = bool(tail[idx - 1])
        _, ver, off, sz = struct.unpack_from("<IIQQ", tail, idx)
        if ver < 8:
            return []
        f.seek(off)
        raw = _decrypt(key, f.read(sz)) if enc_idx else f.read(sz)
        mount, pos = _fstring(raw, 0)
        pos += 12  # num_entries (4) + path_hash_seed (8)
        has_ph, = struct.unpack_from("<I", raw, pos)
        pos += 4 + (36 if has_ph else 0)
        has_fd, = struct.unpack_from("<I", raw, pos)
        pos += 4
        if not has_fd:
            return []
        fd_off, fd_sz = struct.unpack_from("<QQ", raw, pos)
        pos += 36
        enc_sz, = struct.unpack_from("<i", raw, pos)
        enc_entries = raw[pos + 4:pos + 4 + enc_sz]

        f.seek(fd_off)
        fd_raw = _decrypt(key, f.read(fd_sz)) if enc_idx else f.read(fd_sz)
        dir_count, = struct.unpack_from("<I", fd_raw, 0)
        dpos = 4
        mount_clean = mount.lstrip("./")
        for _ in range(dir_count):
            dname, dpos = _fstring(fd_raw, dpos)
            fcount, = struct.unpack_from("<I", fd_raw, dpos)
            dpos += 4
            for _ in range(fcount):
                fname, dpos = _fstring(fd_raw, dpos)
                eoff, = struct.unpack_from("<i", fd_raw, dpos)
                dpos += 4
                if fname.lower().endswith(ext):
                    path = (mount_clean + dname.lstrip("/") + fname).replace("//", "/")
                    info = _parse_entry(enc_entries, eoff)
                    info["path"] = path
                    out.append(info)
    return out


def read_file(pak_path: Path, entry: dict, key: bytes, limit: int | None = None) -> bytes:
    """Lit tout ou partie (limit octets) d'une entrée .pak (compressée zlib et/ou chiffrée AES)."""
    with open(pak_path, "rb") as f:
        off = entry["offset"]
        if not entry["comp"]:
            f.seek(off + 53)
            to_read = min(limit, entry["size"]) if limit else entry["size"]
            if entry["enc"]:
                aligned = ((to_read + 15) // 16) * 16
                return _decrypt(key, f.read(aligned))[:to_read]
            return f.read(to_read)

        f.seek(off + 48)
        n_blocks, = struct.unpack("<I", f.read(4))
        blocks = [struct.unpack("<QQ", f.read(16)) for _ in range(n_blocks)]
        out = bytearray()
        for s, e in blocks:
            f.seek(off + s)
            chunk = f.read(e - s)
            if entry["enc"]:
                chunk = _decrypt(key, chunk)
            out.extend(zlib.decompress(chunk))
            if limit and len(out) >= limit:
                return bytes(out[:limit])
        return bytes(out[:entry["size"]])
