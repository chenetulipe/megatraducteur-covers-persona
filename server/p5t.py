"""Persona 5 Tactica (CRI ADX2 dans Unity) : catalogue des musiques et réécriture des paires .acb/.awb.

Dans P5T, chaque musique est une paire <nom>.acb<md5> + <nom>.awb<md5> dans CriStreamingData.
Le .acb contient les métadonnées (@UTF) et le début du flux (AwbFile) ; le .awb contient le flux HCA complet.
On remplace la paire via Reloaded Universal Redirector.
"""
import hashlib
import struct
from pathlib import Path

import cri_table

CRI_DIR_REL = Path("Persona 5 Tactica_Data") / "StreamingAssets" / "aa" / "StandaloneWindows64" / "CriStreamingData"
HCA_KEY = "00ABAA94AAAE4AB8"

_CATS = {
    "d": "Exploration / Donjon",
    "b": "Combat",
    "e": "Événement",
    "c": "Cinématique",
    "s": "Système / Menu",
}

_STEMS = [
    "000_bgm_d00", "001_bgm_d01", "002_bgm_d02", "003_bgm_d03", "004_bgm_d04",
    "005_bgm_d05", "006_bgm_d06", "007_bgm_d07", "008_bgm_d08", "009_bgm_d09",
    "010_bgm_d10", "011_bgm_d11", "012_bgm_d12", "013_bgm_d13", "014_bgm_d14",
    "015_bgm_d15", "016_bgm_d16", "017_bgm_d17", "018_bgm_d18", "019_bgm_d19",
    "020_bgm_d20",
    "021_bgm_b01", "022_bgm_b02", "023_bgm_b03", "024_bgm_b04", "025_bgm_b05",
    "026_bgm_b06", "027_bgm_b07", "028_bgm_b08", "029_bgm_b09", "030_bgm_b10",
    "031_bgm_b11", "032_bgm_b12", "033_bgm_b13", "034_bgm_b14", "035_bgm_b15",
    "036_bgm_b16", "037_bgm_b17", "038_bgm_b18", "039_bgm_b19", "040_bgm_b20",
    "041_bgm_e01", "042_bgm_e02", "043_bgm_e03", "044_bgm_e04", "045_bgm_e05",
    "046_bgm_e06", "047_bgm_e07", "048_bgm_e08", "049_bgm_e09", "050_bgm_e10",
    "051_bgm_e11", "052_bgm_e12", "053_bgm_e13", "054_bgm_e14", "055_bgm_e15",
    "056_bgm_e16", "057_bgm_e17", "058_bgm_e18", "059_bgm_e19", "060_bgm_e20",
    "061_bgm_e21", "062_bgm_e22", "063_bgm_e23", "064_bgm_e24", "065_bgm_e25",
    "066_bgm_c06", "067_bgm_c07", "068_bgm_c08", "069_bgm_c09", "070_bgm_c10",
    "071_bgm_c11", "072_bgm_c12", "073_bgm_c13", "074_bgm_c14", "075_bgm_c15",
    "076_bgm_c16", "077_bgm_c17", "078_bgm_c18", "079_bgm_c19", "080_bgm_c20",
    "081_bgm_s01", "082_bgm_s02", "083_bgm_s03", "084_bgm_s04", "085_bgm_s05",
    "086_bgm_s06", "087_bgm_s07", "088_bgm_s08", "089_bgm_s09", "090_bgm_s10",
    "091_bgm_s11", "092_bgm_s12", "093_bgm_s13", "094_bgm_s14", "095_bgm_s15",
    "096_bgm_s16", "097_bgm_s17", "098_bgm_s18", "099_bgm_s19", "100_bgm_s20",
    "bgm_endroll", "bgm_endroll_dlc",
]


def _track_entry(idx: int, stem: str) -> dict:
    if stem.startswith("bgm_endroll"):
        cat = "Générique"
        name = "Endroll (DLC)" if stem.endswith("_dlc") else "Endroll"
    else:
        kind = stem.split("_")[2][0]
        cat = _CATS.get(kind, "BGM")
        name = stem
    return {"cue_id": idx, "name": name, "category": cat, "tags": [], "output_path": stem}


TRACKS = [_track_entry(i, s) for i, s in enumerate(_STEMS)]
BY_ID = {t["cue_id"]: t for t in TRACKS}


def find_pair(game_dir: Path, stem: str) -> tuple[Path, Path] | None:
    cri_dir = game_dir / CRI_DIR_REL
    if not cri_dir.exists():
        return None
    acb = next(cri_dir.glob(f"{stem}.acb*"), None)
    awb = next(cri_dir.glob(f"{stem}.awb*"), None)
    return (acb, awb) if acb and awb else None


def build_afs2(tracks: list[bytes], align: int = 32, subkey: int = 0) -> bytes:
    n = len(tracks)
    pos = 16 + n * 4 + (n + 1) * 4
    offs = [pos]
    chunks = []
    cur = pos
    for tr in tracks:
        start = (cur + align - 1) // align * align
        chunks.append((start - cur, tr))
        cur = start + len(tr)
        offs.append(cur)
    out = bytearray(b"AFS2" + bytes([2, 4, 4, 0]) + struct.pack("<IHH", n, align, subkey))
    for i in range(n):
        out += struct.pack("<I", i)
    for o in offs:
        out += struct.pack("<I", o)
    for pad, tr in chunks:
        out += bytes(pad) + tr
    return bytes(out)


def _hca_info(hca: bytes) -> tuple[int, int, int, int, int, bool]:
    hdr_sz = struct.unpack_from(">H", hca, 6)[0]
    pos = 8
    ch, rate, blocks, bsize, has_loop = 2, 48000, 0, 0, False
    while pos + 4 <= hdr_sz:
        tag = bytes(b & 0x7F for b in hca[pos:pos + 4])
        if tag == b"fmt\0":
            ch = hca[pos + 4]
            rate = int.from_bytes(hca[pos + 5:pos + 8], "big")
            blocks = struct.unpack_from(">I", hca, pos + 8)[0]
            pos += 16
        elif tag == b"comp":
            bsize = struct.unpack_from(">H", hca, pos + 4)[0]
            pos += 16
        elif tag == b"loop":
            has_loop = True
            pos += 16
        elif tag in (b"ciph", b"rva\0", b"vbr\0"):
            pos += 8
        elif tag == b"ath\0":
            pos += 6
        elif tag == b"comm":
            pos += 5 + hca[pos + 4]
        elif tag == b"pad\0":
            break
        else:
            pos += 4
    return hdr_sz, ch, rate, blocks, bsize, has_loop


def build_pair(hca_path: Path, orig_acb: Path, out_acb: Path, out_awb: Path) -> None:
    """Fabrique la paire .acb/.awb P5T à partir d'un .hca encodé et du .acb d'origine."""
    hca = hca_path.read_bytes()
    hdr_sz, ch, rate, blocks, bsize, has_loop = _hca_info(hca)
    prefetch = hca[:min(len(hca), hdr_sz + max(5, 3) * bsize)] if bsize else hca[:min(len(hca), hdr_sz + 4096)]

    tbl = cri_table.parse(orig_acb.read_bytes())
    r = tbl.rows[0]
    st_wf = cri_table.parse(r["WaveformTable"])
    n_waves = max(1, len(st_wf.rows))

    ext_awb = build_afs2([hca] * n_waves)
    int_awb = build_afs2([prefetch] * n_waves)

    r["AwbFile"] = int_awb
    if r.get("StreamAwbAfs2Header"):
        st_hdr = cri_table.parse(r["StreamAwbAfs2Header"])
        for row in st_hdr.rows:
            row["Header"] = ext_awb[:32]
        r["StreamAwbAfs2Header"] = cri_table.serialize(st_hdr)

    if r.get("StreamAwbHash"):
        st_hash = cri_table.parse(r["StreamAwbHash"])
        md5 = hashlib.md5(ext_awb).digest()
        for row in st_hash.rows:
            row["Hash"] = md5
        r["StreamAwbHash"] = cri_table.serialize(st_hash)

    for w in st_wf.rows:
        w["EncodeType"] = 2
        w["Streaming"] = 2
        w["NumChannels"] = ch
        w["SamplingRate"] = rate
        w["NumSamples"] = blocks * 1024
        w["LoopFlag"] = 2 if has_loop else 1
    r["WaveformTable"] = cri_table.serialize(st_wf)

    out_acb.parent.mkdir(parents=True, exist_ok=True)
    out_acb.write_bytes(cri_table.serialize(tbl))
    out_awb.write_bytes(ext_awb)
