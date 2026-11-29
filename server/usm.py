"""Vidéos CRI (.usm) : lecture des infos, extraction de l'audio, et remplacement de l'audio sans toucher à l'image.

Un .usm est une suite de blocs : CRID (sommaire), @SFV (vidéo), @SFA (audio, un canal par langue).
Pour remplacer l'audio, on garde tous les blocs d'origine dans le même ordre et on ne change que le contenu
des blocs audio : la nouvelle piste HCA est découpée au même rythme que l'ancienne (mêmes horodatages),
donc l'image et la synchro ne bougent pas.
"""
import struct
from pathlib import Path

from cri_utf import read_utf

HEAD = 0x20  # taille d'un en-tête de bloc (8 octets signature+taille, puis 0x18 d'infos)


def _chunks(data: bytes):
    p = 0
    while p + 8 <= len(data):
        sig = data[p:p + 4]
        size = struct.unpack_from(">I", data, p + 4)[0]
        if sig not in (b"CRID", b"@SFV", b"@SFA", b"@ALP", b"@SBT", b"@CUE"):
            break
        off = data[p + 9]
        pad = struct.unpack_from(">H", data, p + 10)[0]
        yield {"pos": p, "sig": sig, "size": size, "off": off, "pad": pad, "ch": data[p + 12],
               "type": data[p + 15] & 3, "time": struct.unpack_from(">I", data, p + 16)[0],
               "rate": struct.unpack_from(">I", data, p + 20)[0],
               "payload": (p + 8 + off, p + 8 + size - pad)}
        p += 8 + size


def info(head: bytes) -> dict:
    """Infos lues dans le début du fichier (les en-têtes suffisent)."""
    out = {"width": 0, "height": 0, "frames": 0, "fps": 0.0, "audio": []}
    for c in _chunks(head):
        if c["type"] == 0:
            break
        if c["type"] != 1:
            continue
        payload = head[c["payload"][0]:c["payload"][1]]
        if not payload.startswith(b"@UTF"):
            continue
        rows = read_utf(payload)
        if c["sig"] == b"@SFV" and rows:
            r = rows[0]
            out.update(width=r.get("width", 0), height=r.get("height", 0), frames=r.get("total_frames", 0),
                       fps=(r.get("framerate_n", 0) / (r.get("framerate_d") or 1)))
        elif c["sig"] == b"@SFA" and rows:
            r = rows[0]
            out["audio"].append({"channel": c["ch"], "codec": r.get("audio_codec"), "rate": r.get("sampling_rate"),
                                 "channels": r.get("num_channels"), "samples": r.get("total_samples")})
    out["duration"] = out["frames"] / out["fps"] if out["fps"] else 0
    return out


def extract_audio(data: bytes, channel: int = 0) -> bytes:
    """La piste audio (HCA ou ADX) d'un canal, telle quelle."""
    return b"".join(data[c["payload"][0]:c["payload"][1]] for c in _chunks(data)
                    if c["sig"] == b"@SFA" and c["ch"] == channel and c["type"] == 0)


def _split(audio: bytes) -> tuple[bytes, list[bytes], int, int, bytes]:
    """Découpe un HCA ou un ADX : (en-tête, trames, fréquence, échantillons par trame, fin de flux)."""
    if audio[:2] == b"\x80\x00":  # ADX
        data_start = struct.unpack_from(">H", audio, 2)[0] + 4
        block, channels = audio[5], audio[7]
        rate = struct.unpack_from(">I", audio, 8)[0]
        total = struct.unpack_from(">I", audio, 12)[0]
        frame = block * channels
        per = (block - 2) * 8 // 4  # 32 échantillons pour des blocs de 18 octets
        count = -(-total // per)
        body = audio[data_start:data_start + count * frame]
        frames = [body[i:i + frame] for i in range(0, len(body), frame)]
        return audio[:data_start], frames, rate, per, audio[data_start + count * frame:]
    header, frames, rate = _hca_split(audio)
    return header, frames, rate, 1024, b""


def _hca_split(hca: bytes) -> tuple[bytes, list[bytes], int]:
    """En-tête, trames (1024 échantillons chacune) et fréquence d'un HCA."""
    if hca[:4].rstrip(b"\0") not in (b"HCA", bytes([0xC8, 0xC3, 0xC1])):
        raise ValueError("Ce n'est pas un HCA.")
    header_size = struct.unpack_from(">H", hca, 6)[0]
    p, rate, frame_size = 8, 0, 0
    while p < header_size - 2:
        tag = bytes(x & 0x7F for x in hca[p:p + 4])
        if tag == b"fmt\0":
            rate = (hca[p + 5] << 16) | (hca[p + 6] << 8) | hca[p + 7]
            p += 16
        elif tag in (b"comp", b"dec\0"):
            frame_size = struct.unpack_from(">H", hca, p + 4)[0]
            p += 16 if tag == b"comp" else 12
        else:
            break
    if not frame_size:
        raise ValueError("HCA sans taille de trame.")
    body = hca[header_size:]
    frames = [body[i:i + frame_size] for i in range(0, len(body) - frame_size + 1, frame_size)]
    return hca[:header_size], frames, rate


def hca_frame_size(hca: bytes) -> int:
    header, frames, _ = _hca_split(hca)
    return len(frames[0]) if frames else 0


def replace_audio(data: bytes, new_audio: dict[int, bytes]) -> bytes:
    """Remplace l'audio des canaux donnés ({canal: HCA ou ADX}) ; tout le reste du fichier est recopié tel quel."""
    chunks = list(_chunks(data))
    plans = {}
    for ch, audio in new_audio.items():
        header, frames, rate, per, tail = _split(audio)
        slots = [c for c in chunks if c["sig"] == b"@SFA" and c["ch"] == ch and c["type"] == 0]
        if not slots:
            raise ValueError(f"Pas d'audio sur le canal {ch} dans la vidéo d'origine.")
        # On suit le découpage exact des blocs d'origine (évite les écarts d'unité de time/rate entre jeux).
        orig_hdr, orig_frames, _, _, _ = _split(extract_audio(data, ch))
        orig_fsize = len(orig_frames[0]) if orig_frames else (len(frames[0]) if frames else 1)
        hdr_left = len(orig_hdr)
        slot_counts = []
        for c in slots:
            sz = c["payload"][1] - c["payload"][0]
            take = min(sz, hdr_left)
            hdr_left -= take
            slot_counts.append(max(0, (sz - take) // orig_fsize))
        total_orig = sum(slot_counts) or 1
        payloads, k = [], 0
        for i, cnt in enumerate(slot_counts):
            part = [header] if i == 0 else []
            if i == len(slot_counts) - 1:
                part.extend(frames[k:])
                part.append(tail)
            else:
                target_k = min(len(frames), round(sum(slot_counts[:i + 1]) * len(frames) / total_orig))
                while k < target_k:
                    part.append(frames[k])
                    k += 1
            payloads.append(b"".join(part))
        plans[ch] = {id(c): p for c, p in zip(slots, payloads)}

    out = bytearray()
    for c in chunks:
        raw = data[c["pos"]:c["pos"] + 8 + c["size"]]
        plan = plans.get(c["ch"]) if c["sig"] == b"@SFA" and c["type"] == 0 else None
        if plan is None or id(c) not in plan:
            out += raw
            continue
        payload = plan[id(c)]
        head = bytearray(raw[:8 + c["off"]])
        pad = (-(c["off"] + len(payload))) % 4
        struct.pack_into(">I", head, 4, c["off"] + len(payload) + pad)
        struct.pack_into(">H", head, 10, pad)
        out += head + payload + bytes(pad)
    end = chunks[-1]["pos"] + 8 + chunks[-1]["size"] if chunks else 0
    out += data[end:]
    return bytes(out)
