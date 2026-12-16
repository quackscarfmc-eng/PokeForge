# PokeForge — sprite import pipeline (roadmap F1.1)
#
# Pure-stdlib PNG tooling (zlib + struct) plus the import orchestration that
# turns a user-supplied PNG into real, in-game visible art:
#
#   decode_png            -> RGBA pixel array (RGB / RGBA / gray / indexed)
#   encode_png_indexed    -> indexed 8-bit PNG (<=16 colors, PLTE + tRNS)
#   quantize              -> transparency-aware median-cut palette (<=16)
#   write_jasc_pal        -> the .pal text format gbagfx consumes
#   import_species_sprite -> full slot pipeline (see below)
#
# The import pipeline for one slot:
#   1. validate hard constraints (dimensions per slot, <=16 colors after
#      quantisation, transparency for sprite slots);
#   2. back up any existing file before overwriting (overwrite safety);
#   3. write graphics/pokemon/<folder>/{front,back,icon,footprint}.png and
#      normal.pal / shiny.pal (shiny = deterministic hue rotation);
#   4. append marker-wrapped symbol declarations to src/data/graphics/pokemon.h
#      (gMonFrontPic_<X>, gMonPalette_<X>, ..., via the INCGFX_* macros the
#      checkout already uses) and the icon palette entry to the
#      gMonIconPalettes table in src/graphics.c;
#   5. repoint the species' DB graphics fields at the new symbols (widths
#      from the actual PNG dimensions) and re-apply the generated species
#      entry so .frontPic / MON_COORDS_SIZE / .iconPalIndex match;
#   6. record everything in graphics_assets for the Sprite Studio badges.
#
# The expansion's generic make rules (png -> 4bpp/1bpp/gbapal/smol/rlfast)
# handle binary conversion at build time - no external tooling needed.

from __future__ import annotations

import hashlib
import os
import re
import struct
import zlib
from typing import Any, Dict, List, Optional, Tuple

from . import apply_engine
from .apply_engine import MARKER_BEGIN, MARKER_END

GRAPHICS_H = "src/data/graphics/pokemon.h"
GRAPHICS_C = "src/graphics.c"
PAL_TABLE_ANCHOR = "gMonIconPalettes"

# slot -> (exact/allowed dimensions, requires transparency)
SLOT_SPECS = {
    "front":     {"max": 64, "mult": 8, "transparent": True,
                  "label": "front sprite", "png": "front.png"},
    "back":      {"max": 64, "mult": 8, "transparent": True,
                  "label": "back sprite", "png": "back.png"},
    "icon":      {"exact": (32, 32), "transparent": True,
                  "label": "icon", "png": "icon.png"},
    "footprint": {"exact": (16, 16), "transparent": True,
                  "label": "footprint", "png": "footprint.png",
                  "two_colors": True},
    "overworld": {"exact": (64, 64), "transparent": True,
                  "label": "overworld sheet", "png": "overworld.png"},
}
MAX_COLORS = 16


class SpriteError(ValueError):
    """Import rejected with a precise reason (F1.2 acceptance)."""


# ---------------------------------------------------------------------------
# PNG decode
# ---------------------------------------------------------------------------

_PNG_SIG = b"\x89PNG\r\n\x1a\n"


def _paeth(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


def decode_png(data: bytes) -> Dict[str, Any]:
    """Decode a PNG into {width, height, rgba: bytearray (RGBA, w*h*4)}.

    Supports color types 0 (gray), 2 (RGB), 3 (indexed), 6 (RGBA) with
    bit depth 1/2/4/8, non-interlaced. Anything else raises SpriteError."""
    if not data.startswith(_PNG_SIG):
        raise SpriteError("not a PNG file")
    pos = 8
    width = height = bit_depth = color_type = interlace = 0
    palette: List[Tuple[int, int, int]] = []
    trns: List[int] = []
    idat = bytearray()
    while pos + 8 <= len(data):
        length, ctype = struct.unpack(">I4s", data[pos:pos + 8])
        pos += 8
        chunk = data[pos:pos + length]
        pos += length + 4  # skip CRC
        if ctype == b"IHDR":
            width, height, bit_depth, color_type, _comp, _filt, interlace = \
                struct.unpack(">IIBBBBB", chunk)
        elif ctype == b"PLTE":
            palette = [(chunk[i], chunk[i + 1], chunk[i + 2])
                       for i in range(0, len(chunk), 3)]
        elif ctype == b"tRNS":
            trns = list(chunk[:len(chunk)])
        elif ctype == b"IDAT":
            idat.extend(chunk)
        elif ctype == b"IEND":
            break
    if interlace != 0:
        raise SpriteError("interlaced PNGs are not supported - re-save the "
                          "image with interlacing disabled")
    if color_type == 4:
        raise SpriteError("grayscale+alpha PNGs are not supported - use RGB, "
                          "RGBA or indexed color")
    if bit_depth not in (1, 2, 4, 8):
        raise SpriteError("unsupported bit depth %d" % bit_depth)
    channels = {0: 1, 2: 3, 3: 1, 6: 4}[color_type]
    bpp = max(1, channels * bit_depth // 8)
    stride = (width * channels * bit_depth + 7) // 8
    try:
        raw = zlib.decompress(bytes(idat))
    except zlib.error as e:
        raise SpriteError("corrupt PNG data: %s" % e)
    px = bytearray(width * height * 4)
    prev = bytearray(stride)
    pos = 0
    for y in range(height):
        if pos + 1 + stride > len(raw):
            raise SpriteError("truncated PNG pixel data")
        ftype = raw[pos]
        pos += 1
        line = bytearray(raw[pos:pos + stride])
        pos += stride
        if ftype == 1:
            for i in range(bpp, stride):
                line[i] = (line[i] + line[i - bpp]) & 0xFF
        elif ftype == 2:
            for i in range(stride):
                line[i] = (line[i] + prev[i]) & 0xFF
        elif ftype == 3:
            for i in range(stride):
                left = line[i - bpp] if i >= bpp else 0
                line[i] = (line[i] + ((left + prev[i]) >> 1)) & 0xFF
        elif ftype == 4:
            for i in range(stride):
                left = line[i - bpp] if i >= bpp else 0
                up = prev[i]
                ul = prev[i - bpp] if i >= bpp else 0
                line[i] = (line[i] + _paeth(left, up, ul)) & 0xFF
        elif ftype != 0:
            raise SpriteError("unsupported PNG filter %d" % ftype)
        prev = line
        _row_to_rgba(line, y, width, bit_depth, color_type, palette, trns, px)
    return {"width": width, "height": height, "rgba": bytes(px)}


def _row_to_rgba(line: bytearray, y: int, width: int, bit_depth: int,
                 color_type: int, palette, trns, px: bytearray) -> None:
    base = y * width * 4
    if color_type == 3:  # indexed
        for x in range(width):
            idx = _sample(line, x, bit_depth)
            if idx >= len(palette):
                r = g = b = 0
            else:
                r, g, b = palette[idx]
            a = trns[idx] if idx < len(trns) else 255
            o = base + x * 4
            px[o:o + 4] = bytes((r, g, b, a))
    elif color_type == 0:  # grayscale
        for x in range(width):
            v = _sample(line, x, bit_depth) * 255 // (2 ** bit_depth - 1)
            o = base + x * 4
            px[o:o + 4] = bytes((v, v, v, 255))
    elif color_type == 2:  # RGB
        for x in range(width):
            o4 = base + x * 4
            o3 = x * 3
            px[o4:o4 + 3] = line[o3:o3 + 3]
            px[o4 + 3] = 255
    elif color_type == 6:  # RGBA
        px[base:base + width * 4] = line[:width * 4]


def _sample(line: bytearray, x: int, bit_depth: int) -> int:
    if bit_depth == 8:
        return line[x]
    per_byte = 8 // bit_depth
    b = line[x // per_byte]
    shift = 8 - bit_depth * (x % per_byte + 1)
    return (b >> shift) & ((1 << bit_depth) - 1)


# ---------------------------------------------------------------------------
# Quantise + encode
# ---------------------------------------------------------------------------

def quantize(img: Dict[str, Any], max_colors: int = MAX_COLORS,
             two_colors: bool = False) -> Tuple[List[Tuple[int, int, int]],
                                                List[int]]:
    """Transparency-aware quantisation: index 0 is transparent when the
    image has any alpha < 128; the remaining colors come from a median-cut
    over the opaque pixels. Returns (palette, indexes)."""
    w, h, rgba = img["width"], img["height"], img["rgba"]
    has_alpha = any(rgba[i] < 128 for i in range(3, len(rgba), 4))
    opaque: List[Tuple[int, int, int]] = []
    for i in range(0, len(rgba), 4):
        if rgba[i + 3] >= 128:
            opaque.append((rgba[i], rgba[i + 1], rgba[i + 2]))
    opaque = list(dict.fromkeys(opaque))  # unique, order-preserving
    if two_colors:
        colors = [(15, 15, 15)]
        if opaque and opaque[0] != colors[0]:
            colors = [opaque[0]]
    else:
        colors = _median_cut(opaque, max_colors - (1 if has_alpha else 0)) \
            if has_alpha else _median_cut(opaque, max_colors - 1)
        colors = colors or [(255, 0, 255)]
    palette: List[Tuple[int, int, int]] = [(0, 0, 0)]
    if not has_alpha:
        palette = [colors.pop(0)]  # index 0 opaque (e.g. palettes only)
    palette.extend(colors)
    # if there is alpha, index 0 stays transparent; opaque colors start at 1
    indexes = [0] * (w * h)
    lookup = {c: i for i, c in enumerate(palette)}
    for p, i in enumerate(range(0, len(rgba), 4)):
        if rgba[i + 3] < 128:
            indexes[p] = 0
            continue
        c = (rgba[i], rgba[i + 1], rgba[i + 2])
        idx = lookup.get(c)
        if idx is None:  # nearest palette entry (quantise overflow)
            idx = min(range(len(palette)),
                      key=lambda k: _dist2(c, palette[k]))
            lookup[c] = idx
        if idx == 0 and has_alpha:
            idx = 1 if len(palette) > 1 else 0
        indexes[p] = idx
    return palette, indexes


def _dist2(a, b) -> int:
    return (a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2


def _median_cut(colors: List[Tuple[int, int, int]], k: int) -> List[Tuple[int, int, int]]:
    if not colors:
        return []
    if k <= 0:
        k = 1
    buckets = [colors]
    while len(buckets) < k:
        # split the bucket with the largest channel spread
        best, best_range, best_ch = None, -1, 0
        for b in buckets:
            if len(b) < 2:
                continue
            for ch in range(3):
                vals = [c[ch] for c in b]
                rng = max(vals) - min(vals)
                if rng > best_range:
                    best, best_range, best_ch = b, rng, ch
        if best is None:
            break
        best.sort(key=lambda c: c[best_ch])
        mid = len(best) // 2
        buckets = [x for x in buckets if x is not best] + [best[:mid], best[mid:]]
    out = []
    for b in buckets:
        if not b:
            continue
        r = sum(c[0] for c in b) // len(b)
        g = sum(c[1] for c in b) // len(b)
        bl = sum(c[2] for c in b) // len(b)
        out.append((r, g, bl))
    return out


def encode_png_indexed(width: int, height: int, palette: List[Tuple[int, int, int]],
                       indexes: List[int]) -> bytes:
    """Indexed 8-bit PNG (PLTE + tRNS) that gbagfx converts to 4bpp."""
    palette = list(palette)
    # PNG requirement: every used index must exist in the palette
    while len(palette) <= max(indexes or [0]):
        palette.append((0, 0, 0))

    def chunk(ctype: bytes, payload: bytes) -> bytes:
        out = struct.pack(">I", len(payload)) + ctype + payload
        return out + struct.pack(">I", zlib.crc32(ctype + payload) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 3, 0, 0, 0)
    plte = b"".join(bytes(c) for c in palette)
    trns = bytes([0] + [255] * (len(palette) - 1))  # index 0 transparent
    raw = bytearray()
    for y in range(height):
        raw.append(0)  # filter none
        row = indexes[y * width:(y + 1) * width]
        raw.extend(bytes(row))
    return (_PNG_SIG + chunk(b"IHDR", ihdr) + chunk(b"PLTE", plte)
            + chunk(b"tRNS", trns) + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
            + chunk(b"IEND", b""))


def write_jasc_pal(path: str, palette: List[Tuple[int, int, int]]) -> None:
    """GBA .pal in the JASC-PAL text format gbagfx parses (16 entries,
    RGB 0-255 per line)."""
    entries = list(palette)[:16]
    while len(entries) < 16:
        entries.append((0, 0, 0))
    lines = ["JASC-PAL", "0100", "16"]
    for r, g, b in entries:
        lines.append("%d %d %d" % (r, g, b))
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def hue_shift(palette: List[Tuple[int, int, int]], degrees: float = 40.0) -> List[Tuple[int, int, int]]:
    """Deterministic shiny palette: hue rotation around the color wheel."""
    import colorsys
    out = []
    for r, g, b in palette:
        h, l, s = colorsys.rgb_to_hls(r / 255.0, g / 255.0, b / 255.0)
        r2, g2, b2 = colorsys.hls_to_rgb((h + degrees / 360.0) % 1.0, l, s)
        out.append((int(r2 * 255), int(g2 * 255), int(b2 * 255)))
    return out


# ---------------------------------------------------------------------------
# Checkout-side patching
# ---------------------------------------------------------------------------

_GFX_HEADER_TEMPLATE = """// Imported by PokeForge (sprite import) - art lives in graphics/pokemon/{folder}/
const u32 gMonFrontPic_{pascal}[] = INCGFX_U32("graphics/pokemon/{folder}/front.png", ".4bpp.smol");
const u16 gMonPalette_{pascal}[] = INCGFX_U16("graphics/pokemon/{folder}/normal.pal", ".gbapal");
const u32 gMonBackPic_{pascal}[] = INCGFX_U32("graphics/pokemon/{folder}/back.png", ".4bpp.smol");
const u16 gMonShinyPalette_{pascal}[] = INCGFX_U16("graphics/pokemon/{folder}/shiny.pal", ".gbapal");
const u8 gMonIcon_{pascal}[] = INCGFX_U8("graphics/pokemon/{folder}/icon.png", ".4bpp.rlfast");
#if P_FOOTPRINTS
const u8 gMonFootprint_{pascal}[] = INCGFX_U8("graphics/pokemon/{folder}/footprint.png", ".1bpp");
#endif //P_FOOTPRINTS
#if OW_POKEMON_OBJECT_EVENTS
const u32 gObjectEventPic_{pascal}[] = INCGFX_COMP("graphics/pokemon/{folder}/overworld.png", ".4bpp", "-mwidth 4 -mheight 4");
#if OW_PKMN_OBJECTS_SHARE_PALETTES == FALSE
const u16 gOverworldPalette_{pascal}[] = INCGFX_U16("graphics/pokemon/{folder}/overworld_normal.pal", ".gbapal");
const u16 gShinyOverworldPalette_{pascal}[] = INCGFX_U16("graphics/pokemon/{folder}/overworld_shiny.pal", ".gbapal");
#endif //OW_PKMN_OBJECTS_SHARE_PALETTES
#endif //OW_POKEMON_OBJECT_EVENTS"""

_ICON_PAL_ENTRY = ('    INCGFX_U16("graphics/pokemon/{folder}/icon_palette.pal", ".gbapal"),')


def _pascal_of(constant: str) -> str:
    from ..codegen import to_pascal_case
    return to_pascal_case(re.sub(r"^SPECIES_", "", constant))


def folder_of(constant: str) -> str:
    from ..codegen import constant_to_folder
    return constant_to_folder(constant)


def _icon_palette_index(graphics_c_text: str, pascal: str) -> int:
    """Index our entry will occupy in gMonIconPalettes: the number of
    INCGFX/INCBIN entries before our marker block."""
    begin = MARKER_BEGIN.format(constant="gfx-icon-palette-" + pascal)
    end = MARKER_END.format(constant="gfx-icon-palette-" + pascal)
    start = graphics_c_text.find(begin)
    search_in = graphics_c_text[:start] if start != -1 else graphics_c_text
    m = re.search(r"const\s+u16\s+%s\s*\[\s*\](?:\[\s*\d+\s*\])?\s*=?"
                  % PAL_TABLE_ANCHOR, search_in)
    if not m:
        return 0
    block = search_in[m.end():]
    close = block.find("};")
    if close == -1:
        return 0
    entries = re.findall(r"INCGFX_U16\(|INCBIN_U16\(", block[:close])
    return len(entries)


def _patch_graphics_header(tx, base_path: str, pascal: str, folder: str,
                           include_overworld: bool) -> List[str]:
    """Marker-wrapped symbol declarations appended to pokemon.h (staged
    into the transaction — no direct writes)."""
    from .patch_text import make_block
    rel = GRAPHICS_H
    path = os.path.join(base_path, rel)
    tx.require_file(rel, "graphics symbol header")
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        text = f.read()
    block_id = "gfx-" + pascal
    text, _ = apply_engine.remove_block(text, block_id)
    content = _GFX_HEADER_TEMPLATE.format(pascal=pascal, folder=folder)
    if not include_overworld:
        content = "\n".join(l for l in content.split("\n")
                            if "Overworld" not in l and "overworld" not in l)
    text = apply_engine._append_block(text, make_block(block_id, content))
    tx.stage_write(rel, text, required=True)
    return [rel]


def _patch_icon_palette(tx, base_path: str, pascal: str,
                       folder: str) -> Tuple[List[str], int]:
    """Append our icon palette entry to gMonIconPalettes (marker-wrapped,
    comments are legal inside an initializer list) and return its index."""
    from .patch_text import make_block
    rel = GRAPHICS_C
    path = os.path.join(base_path, rel)
    tx.require_file(rel, "graphics.c icon palettes")
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        text = f.read()
    block_id = "gfx-icon-palette-" + pascal
    text, _ = apply_engine.remove_block(text, block_id)
    idx = _icon_palette_index(text, pascal)
    m = re.search(r"const\s+u16\s+%s\s*\[\s*\](?:\[\s*\d+\s*\])?\s*=?"
                  % PAL_TABLE_ANCHOR, text)
    if m:
        close = text.find("};", m.end())
        if close != -1:
            block = make_block(
                block_id, _ICON_PAL_ENTRY.format(folder=folder))
            text = text[:close] + block + "\n" + text[close:]
    tx.stage_write(rel, text, required=True)
    return [rel], idx


def _write_checked(path: str, text: str) -> None:
    with open(path, "w", encoding="utf-8", errors="replace") as f:
        f.write(text)


# ---------------------------------------------------------------------------
# The import pipeline
# ---------------------------------------------------------------------------

def validate_slot(slot: str, width: int, height: int, has_alpha: bool,
                  n_colors: int) -> None:
    spec = SLOT_SPECS.get(slot)
    if not spec:
        raise SpriteError("unknown slot %s (known: %s)"
                          % (slot, ", ".join(SLOT_SPECS)))
    if "exact" in spec:
        if (width, height) != spec["exact"]:
            raise SpriteError("%s must be exactly %dx%d pixels (got %dx%d)"
                              % (spec["label"], spec["exact"][0],
                                 spec["exact"][1], width, height))
    else:
        if width > spec["max"] or height > spec["max"]:
            raise SpriteError("%s must be at most %dx%d pixels (got %dx%d)"
                              % (spec["label"], spec["max"], spec["max"],
                                 width, height))
        if width % spec["mult"] or height % spec["mult"]:
            raise SpriteError("%s dimensions must be multiples of %d "
                              "(got %dx%d)" % (spec["label"], spec["mult"],
                                               width, height))
    if spec.get("transparent") and not has_alpha:
        raise SpriteError("%s needs transparency - the background must be "
                          "transparent, not a solid color" % spec["label"])
    if n_colors > MAX_COLORS:
        raise SpriteError("image has more than %d distinct colors after "
                          "quantisation (%d)" % (MAX_COLORS, n_colors))


def import_species_sprite(db, project_id: str, base_path: str,
                          species_constant: str, slot: str,
                          png_bytes: bytes,
                          source_path: str = "") -> Dict[str, Any]:
    """Full pipeline for one slot. Returns a result dict with the written
    files, palette and any DB updates applied.

    Every file modification runs through the central transaction manager
    (stage -> validate -> atomic replace): a failed import leaves the
    checkout byte-identical."""
    from ..compat import IncompatibleExpansion, ensure_supported
    from ..db import row_to_camel
    from . import generated_checks, transactions

    ensure_supported(base_path, "graphics")

    pascal = _pascal_of(species_constant)
    folder = folder_of(species_constant)
    gfx_dir = os.path.join(base_path, "graphics", "pokemon", folder)
    os.makedirs(gfx_dir, exist_ok=True)

    img = decode_png(png_bytes)
    w, h, rgba = img["width"], img["height"], img["rgba"]
    has_alpha = any(rgba[i] < 128 for i in range(3, len(rgba), 4))
    spec = SLOT_SPECS.get(slot)
    if spec is None:
        raise SpriteError("unknown slot %s" % slot)

    palette, indexes = quantize(img, two_colors=spec.get("two_colors", False))
    n_colors = len({i for i in indexes if i > 0 or not has_alpha})
    validate_slot(slot, w, h, has_alpha, n_colors + (1 if has_alpha else 0))

    # checksum + backup of anything already there (overwrite safety)
    checksum = hashlib.sha1(png_bytes).hexdigest()
    backups: List[str] = []
    for name in os.listdir(gfx_dir):
        full = os.path.join(gfx_dir, name)
        if os.path.isfile(full) and name.endswith((".png", ".pal")):
            with open(full, "rb") as f:
                backups.append("%s=%s" % (name, hashlib.sha1(f.read()).hexdigest()[:12]))

    tx = transactions.Transaction(
        db, project_id, base_path,
        "import %s sprite (%s)" % (species_constant, slot), category="graphics")

    written: List[str] = []
    png_out = encode_png_indexed(w, h, list(palette), indexes)
    png_name = spec["png"]
    png_rel = "graphics/pokemon/%s/%s" % (folder, png_name)
    tx.stage_write(png_rel, png_out, required=False)
    written.append(png_rel)

    pal_files: List[Tuple[str, Any]] = []
    if slot in ("front", "back", "icon", "overworld"):
        pal_name = ("normal" if slot == "front" else
                    "shiny" if slot == "back" else
                    "icon_palette" if slot == "icon" else "overworld_normal")
        pal_files.append(("graphics/pokemon/%s/%s.pal" % (folder, pal_name),
                          write_jasc_pal_bytes(palette)))
        if slot == "front":
            pal_files.append(("graphics/pokemon/%s/shiny.pal" % folder,
                              write_jasc_pal_bytes(hue_shift(palette))))
        if slot == "overworld":
            pal_files.append(("graphics/pokemon/%s/overworld_shiny.pal" % folder,
                              write_jasc_pal_bytes(hue_shift(palette))))
    for rel, data in pal_files:
        tx.stage_write(rel, data, required=False)
        written.append(rel)

    # patch the checkout headers (marker-wrapped, idempotent) — staged
    files: List[str] = []
    include_ow = True
    files += _patch_graphics_header(tx, base_path, pascal, folder, include_ow)
    icon_pal_idx = None
    if slot == "icon":
        files_p, icon_pal_idx = _patch_icon_palette(tx, base_path, pascal, folder)
        files += files_p
    tx.add_validator(generated_checks.staged_files_validator(tx),
                     "graphics output validation")

    # DB updates: species repoint + asset record + species entry re-apply
    tx.add_db_op(db.record_graphics_asset, project_id, "species",
                 species_constant, slot, source_path,
                 [list(c) for c in palette], checksum)
    updates: Dict[str, Any] = {}
    if slot == "front":
        updates.update({"front_pic_symbol": "gMonFrontPic_" + pascal,
                        "front_pic_width": w, "front_pic_height": h})
    elif slot == "back":
        updates.update({"back_pic_symbol": "gMonBackPic_" + pascal,
                        "back_pic_width": w, "back_pic_height": h})
    elif slot == "icon":
        updates.update({"icon_symbol": "gMonIcon_" + pascal})
        if icon_pal_idx is not None:
            updates["icon_pal_index"] = icon_pal_idx
    elif slot == "footprint":
        updates.update({"footprint_symbol": pascal})
    elif slot == "overworld":
        pass  # declared unconditionally; the species entry does not change
    if updates:
        row = db.find_by_constant("species", species_constant, project_id)
        if row:
            before_fields = {k: row.get(k) for k in updates}
            try:
                # repoint BEFORE staging the species-entry regeneration, so
                # the staged entry references the new symbols; on failure
                # the fields are restored below
                db.update_entity("species", row["id"], updates)
                project = db.get_project(project_id) or {}
                apply_engine._patch_files_for_plan(
                    db, {"entity_type": "species", "mode": "update",
                         "entity_constant": species_constant,
                         "project_id": project_id},
                    base_path, project, tx=tx)
                commit = tx.commit()
            except transactions.TransactionError:
                db.update_entity("species", row["id"], before_fields)
                raise
        else:
            commit = tx.commit()
    else:
        commit = tx.commit()
    return {
        "ok": True, "slot": slot, "species": species_constant,
        "pascal": pascal, "folder": folder, "size": (w, h),
        "colors": len(palette), "files": written, "backups": backups,
        "icon_pal_index": icon_pal_idx, "checksum": checksum,
        "transaction": commit["id"],
    }


def write_jasc_pal_bytes(palette) -> bytes:
    """The JASC-PAL text format gbagfx consumes, as bytes."""
    import io
    buf = io.StringIO()
    buf.write("JASC-PAL\r\n0100\r\n%d\r\n" % len(palette))
    for c in palette:
        buf.write("%d %d %d\r\n" % (c[0], c[1], c[2]))
    return buf.getvalue().encode("ascii")


def remove_species_slot(db, project_id: str, base_path: str,
                        species_constant: str, slot: str) -> Dict[str, Any]:
    """Complete, transactional asset REMOVAL for one slot (the restore side
    of the import pipeline): deletes the imported files, strips the
    marker-wrapped declarations, clears the species' graphics fields and
    re-applies the generated species entry. Reversible, audited, and a
    failure changes nothing."""
    from ..compat import IncompatibleExpansion, ensure_supported
    from . import generated_checks, transactions

    ensure_supported(base_path, "graphics")
    pascal = _pascal_of(species_constant)
    folder = folder_of(species_constant)
    spec = SLOT_SPECS.get(slot)
    if spec is None:
        raise SpriteError("unknown slot %s" % slot)

    tx = transactions.Transaction(
        db, project_id, base_path,
        "remove %s sprite (%s)" % (species_constant, slot), category="graphics")
    removed: List[str] = []

    # 1. the imported files (created by us — required=False)
    png_rel = "graphics/pokemon/%s/%s" % (folder, spec["png"])
    if tx.stage_delete(png_rel):
        removed.append(png_rel)
    for pal in ({"front": ("normal", "shiny"), "back": ("shiny",),
                "icon": ("icon_palette",), "overworld": (
                    "overworld_normal", "overworld_shiny"),
                "footprint": ()}.get(slot, ())):
        rel = "graphics/pokemon/%s/%s.pal" % (folder, pal)
        if tx.stage_delete(rel):
            removed.append(rel)

    # 2. symbol declarations in the graphics headers
    for rel in (GRAPHICS_H, GRAPHICS_C):
        if os.path.isfile(os.path.join(base_path, rel)):
            with open(os.path.join(base_path, rel), "r",
                      encoding="utf-8", errors="replace") as f:
                text = f.read()
            for block_id in ("gfx-" + pascal, "gfx-icon-palette-" + pascal):
                text, changed = apply_engine.remove_block(text, block_id)
                if changed:
                    tx.stage_write(rel, text, required=True)
                    removed.append(rel)
    tx.add_validator(generated_checks.staged_files_validator(tx),
                     "graphics output validation")

    # 3. DB: clear the species graphics fields, drop the asset record
    row = db.find_by_constant("species", species_constant, project_id)
    before_fields = None

    def _drop_asset():
        db.conn.execute(
            "DELETE FROM graphics_assets WHERE project_id = ? AND"
            " entity_kind = 'species' AND entity_constant = ? AND slot = ?",
            (project_id, species_constant, slot))
        db._commit()
    try:
        if row:
            clear = {"front": {"front_pic_symbol": None, "front_pic_width": 64,
                                "front_pic_height": 64},
                     "back": {"back_pic_symbol": None, "back_pic_width": 64,
                              "back_pic_height": 64},
                     "icon": {"icon_symbol": None},
                     "footprint": {"footprint_symbol": None},
                     "overworld": {}}.get(slot, {})
            before_fields = {k: row.get(k) for k in clear} or None
            if clear:
                db.update_entity("species", row["id"], clear)
            # regenerate the species entry without the removed symbols —
            # staged into the SAME transaction
            project = db.get_project(project_id) or {}
            apply_engine._patch_files_for_plan(
                db, {"entity_type": "species", "mode": "update",
                     "entity_constant": species_constant,
                     "project_id": project_id},
                base_path, project, tx=tx)
        tx.add_db_op(_drop_asset)
        commit = tx.commit()
    except transactions.TransactionError:
        if row and before_fields:
            db.update_entity("species", row["id"], before_fields)
        raise
    del row
    return {"ok": True, "slot": slot, "species": species_constant,
            "removed": removed, "transaction": commit["id"]}


def slot_status(db, project_id: str, base_path: str,
                species_constant: str) -> Dict[str, Dict[str, Any]]:
    """Per-slot badge data for the Sprite Studio."""
    pascal = _pascal_of(species_constant)
    folder = folder_of(species_constant)
    out: Dict[str, Dict[str, Any]] = {}
    for slot, spec in SLOT_SPECS.items():
        rel = "graphics/pokemon/%s/%s" % (folder, spec["png"])
        full = os.path.join(base_path, rel)
        exists = os.path.isfile(full)
        declared = False
        hdr = os.path.join(base_path, GRAPHICS_H)
        if exists and os.path.isfile(hdr):
            with open(hdr, "r", encoding="utf-8", errors="replace") as f:
                declared = ("gMonFrontPic_%s" % pascal) in f.read() \
                    if slot == "front" else \
                    ("graphics/pokemon/%s/%s" % (folder, spec["png"])) in f.read()
        out[slot] = {"exists": exists, "declared": declared, "path": rel,
                     "label": spec["label"]}
    return out
