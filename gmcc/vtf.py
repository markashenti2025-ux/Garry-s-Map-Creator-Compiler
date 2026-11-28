"""Your own pictures (Map Creator's Assets tab) -> Source textures (.vtf + .vmt).

Writes an uncompressed VTF 7.2 with a full mipmap chain, which every Source
game (Garry's Mod included) can read.
"""
import struct

from PIL import Image

FMT_BGRA8888 = 12
FMT_BGR888 = 3
FLAG_EIGHTBITALPHA = 0x2000
FLAG_CLAMPS, FLAG_CLAMPT = 0x0004, 0x0008


def _pow2_at_most(n, cap):
    p = 1
    while p * 2 <= min(n, cap):
        p *= 2
    return max(p, 4)


def image_to_vtf(src_path, dst_path, max_size=1024):
    """Converts a picture. Returns (width, height) of the texture."""
    im = Image.open(src_path)
    has_alpha = im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info)
    im = im.convert("RGBA")
    if has_alpha:
        has_alpha = im.getchannel("A").getextrema()[0] < 255
    w, h = _pow2_at_most(im.width, max_size), _pow2_at_most(im.height, max_size)
    im = im.resize((w, h), Image.LANCZOS)

    mips = []
    mw, mh = w, h
    cur = im
    while True:
        mips.append(cur)
        if mw == 1 and mh == 1:
            break
        mw, mh = max(1, mw // 2), max(1, mh // 2)
        cur = im.resize((mw, mh), Image.LANCZOS)

    fmt = FMT_BGRA8888 if has_alpha else FMT_BGR888
    flags = (FLAG_EIGHTBITALPHA if has_alpha else 0) | FLAG_CLAMPS | FLAG_CLAMPT
    # average colour (used by the lighting compiler for bounce light)
    avg = im.resize((1, 1), Image.LANCZOS).getpixel((0, 0))
    refl = tuple((c / 255.0) ** 2.2 for c in avg[:3])

    header = struct.pack("<4sII", b"VTF\0", 7, 2)
    header += struct.pack("<I", 80)                       # header size
    header += struct.pack("<HHIHH", w, h, flags, 1, 0)    # width, height, flags, frames, first frame
    header += b"\0" * 4
    header += struct.pack("<fff", *refl)
    header += b"\0" * 4
    header += struct.pack("<f", 1.0)                      # bumpmap scale
    header += struct.pack("<I", fmt)
    header += struct.pack("<B", len(mips))
    header += struct.pack("<I", 0xFFFFFFFF)               # no low-res thumbnail
    header += struct.pack("<BB", 0, 0)
    header += struct.pack("<H", 1)                        # depth (7.2)
    header += b"\0" * (80 - len(header))

    body = b""
    for m in reversed(mips):  # smallest first
        r, g, b, a = m.split()
        if has_alpha:
            body += Image.merge("RGBA", (b, g, r, a)).tobytes()
        else:
            body += Image.merge("RGB", (b, g, r)).tobytes()
    with open(dst_path, "wb") as fh:
        fh.write(header + body)
    return w, h


def write_vmt(dst_path, texture_name, alpha=False):
    lines = ['"LightmappedGeneric"', "{", '\t"$basetexture" "%s"' % texture_name]
    if alpha:
        lines.append('\t"$translucent" "1"')
    lines.append("}")
    with open(dst_path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
