"""Tables @UTF de CRI (ACB, CPK…) : lecture ET réécriture, en gardant le schéma d'origine (types, constantes).

Sert à modifier un ACB (P5T) : on relit la table, on change quelques valeurs, on la réécrit.
"""
import struct
from dataclasses import dataclass, field

FMT = {0: ">B", 1: ">b", 2: ">H", 3: ">h", 4: ">I", 5: ">i", 6: ">Q", 7: ">q", 8: ">f", 9: ">d"}
ZERO, CONST, ROW = 0x10, 0x30, 0x50


@dataclass
class Column:
    name: str
    storage: int
    kind: int
    const: object = None


@dataclass
class Table:
    name: str
    columns: list[Column]
    rows: list[dict] = field(default_factory=list)
    version: int = 1

    def __getitem__(self, i):
        return self.rows[i]


def parse(data: bytes) -> Table:
    if data[:4] != b"@UTF":
        raise ValueError("Table @UTF introuvable (ou chiffrée)")
    base = 8
    version, rows_off, strings_off, data_off, name_off = struct.unpack_from(">HHIII", data, base)
    n_cols, row_width, n_rows = struct.unpack_from(">HHI", data, base + 16)
    rows_off += base
    strings_off += base
    data_off += base

    def string(off):
        start = strings_off + off
        return data[start:data.index(b"\0", start)].decode("utf-8", "replace")

    def value(kind, pos):
        if kind in FMT:
            return struct.unpack_from(FMT[kind], data, pos)[0], struct.calcsize(FMT[kind])
        if kind == 0xA:
            return string(struct.unpack_from(">I", data, pos)[0]), 4
        if kind == 0xB:
            off, ln = struct.unpack_from(">II", data, pos)
            return bytes(data[data_off + off:data_off + off + ln]), 8
        raise ValueError(f"Type de colonne inconnu {kind}")

    cols, pos = [], base + 24
    for _ in range(n_cols):
        flags = data[pos]
        name = string(struct.unpack_from(">I", data, pos + 1)[0])
        pos += 5
        col = Column(name, flags & 0xF0, flags & 0x0F)
        if col.storage == CONST:
            col.const, used = value(col.kind, pos)
            pos += used
        cols.append(col)

    rows = []
    for r in range(n_rows):
        p = rows_off + r * row_width
        row = {}
        for c in cols:
            if c.storage == ROW:
                row[c.name], used = value(c.kind, p)
                p += used
            elif c.storage == CONST:
                row[c.name] = c.const
            else:
                row[c.name] = None
        rows.append(row)
    return Table(string(name_off), cols, rows, version)


def serialize(t: Table) -> bytes:
    strings = bytearray(b"<NULL>\0")
    string_pos: dict[str, int] = {"<NULL>": 0}
    blobs = bytearray()

    def s(text: str) -> int:
        if text not in string_pos:
            string_pos[text] = len(strings)
            strings.extend(text.encode("utf-8") + b"\0")
        return string_pos[text]

    def blob(b: bytes) -> int:
        nonlocal blobs
        if not b:
            return 0
        pad = (-len(blobs)) % 32
        if pad:
            blobs.extend(bytes(pad))
        off = len(blobs)
        blobs.extend(b)
        return off

    def pack(kind, v) -> bytes:
        if kind in FMT:
            return struct.pack(FMT[kind], v)
        if kind == 0xA:
            return struct.pack(">I", s(v if v is not None else "<NULL>"))
        if kind == 0xB:
            v = v or b""
            return struct.pack(">II", blob(v), len(v))
        raise ValueError(kind)

    name_off = s(t.name)
    for c in t.columns:
        s(c.name)

    schema = bytearray()
    for c in t.columns:
        schema += bytes([c.storage | c.kind]) + struct.pack(">I", s(c.name))
        if c.storage == CONST:
            schema += pack(c.kind, c.const)

    row_cols = [c for c in t.columns if c.storage == ROW]
    width = sum(8 if c.kind == 0xB else 4 if c.kind == 0xA else struct.calcsize(FMT[c.kind]) for c in row_cols)
    rows = bytearray()
    for r in t.rows:
        for c in row_cols:
            rows += pack(c.kind, r.get(c.name))

    header_len = 24
    rows_off = header_len + len(schema)
    strings_off = rows_off + len(rows)
    data_off = strings_off + len(strings)
    pad = (-(8 + data_off)) % 32
    strings += bytes(pad)
    data_off += pad
    body = bytearray(struct.pack(">HHIII", t.version, rows_off, strings_off, data_off, name_off))
    body += struct.pack(">HHI", len(t.columns), width, len(t.rows))
    body += schema + rows + strings + blobs
    align = 32 if blobs else 8
    body += bytes((-(8 + len(body))) % align)
    return b"@UTF" + struct.pack(">I", len(body)) + bytes(body)
