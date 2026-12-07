"""Generate the requested torso-hollow, head-chiseled, bumpy-arms skin."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from PIL import Image

from make_test_skins import SELECTOR, RESERVED, layer_pixels, rect_pixels, skin_boxes, stamp


ROUTE = (56, 16)
PART_BITS = {"head": 0, "body": 1, "right_arm": 2, "right_leg": 3,
             "left_arm": 4, "left_leg": 5}


def create(source: Path, output: Path, slim: bool = False):
    source_bytes = source.read_bytes()
    source_hash = hashlib.sha256(source_bytes).hexdigest()
    with Image.open(source) as loaded:
        if loaded.size != (64, 64):
            raise ValueError("the proof of concept requires a 64x64 skin")
        original = loaded.convert("RGBA")
    boxes = skin_boxes(slim)
    base_pixels = layer_pixels(boxes, "base")
    outer_pixels = layer_pixels(boxes, "outer")
    reserved_pixels = set().union(*(rect_pixels(r) for r in RESERVED))
    assert not outer_pixels & reserved_pixels
    assert ROUTE not in base_pixels | outer_pixels | reserved_pixels

    im = original.copy()
    for point in outer_pixels:
        im.putpixel(point, (0, 0, 0, 0))

    # Flags 1 inversion | 2 voxel | 32 per-part routing, optionally 16 slim.
    flags = 35 | (16 if slim else 0)
    selector_rgba = (52, 68, flags * 4, 255)
    invert_mask = 1 << PART_BITS["body"]
    voxel_mask = sum(1 << PART_BITS[p] for p in ("head", "right_arm", "left_arm"))
    route_rgba = (invert_mask * 4, voxel_mask * 4, 208, 255)
    im.putpixel(SELECTOR, selector_rgba)
    im.putpixel(ROUTE, route_rgba)

    ops = []
    # A visible 2x2 recess patch on the face, plus side and crown recesses.
    for u in (2, 3):
        for v in (2, 3):
            ops.append(("head", "front", (u, v), "chisel", 1 + ((u + v) % 2)))
    ops += [("head", "right", (3, 3), "chisel", 1),
            ("head", "right", (3, 4), "chisel", 2),
            ("head", "top", (4, 4), "chisel", 2)]
    # Each arm gets front and outward-facing 2x2 bump patches. The U values
    # fit both three-pixel slim arms and four-pixel wide arms.
    for part, outward in (("right_arm", "right"), ("left_arm", "left")):
        for face in ("front", outward):
            for u in (1, 2):
                for v in (4, 5):
                    ops.append((part, face, (u, v), "extrude", 1 + ((u + v) % 2)))
    descriptors = [stamp(im, boxes, *op) for op in ops]

    # Only the selector and the new route are allowed outside ordinary overlay
    # faces; preserve base artwork, existing VESE programs, and expression data.
    allowed_changes = outer_pixels | {SELECTOR, ROUTE}
    for y in range(64):
        for x in range(64):
            p = (x, y)
            assert p in allowed_changes or im.getpixel(p) == original.getpixel(p)
    assert all(im.getpixel(p) == original.getpixel(p) for p in base_pixels)
    assert all(im.getpixel(p) == original.getpixel(p) for p in reserved_pixels if p != SELECTOR)
    assert all(im.getpixel(p)[3] == 0 for p in outer_pixels)
    assert all(d["part"] in ("head", "right_arm", "left_arm") for d in descriptors)

    output.mkdir(parents=True, exist_ok=True)
    destination = output / f"{source.stem}-custom.png"
    if destination.resolve() == source.resolve():
        raise ValueError("refusing to overwrite the source")
    im.save(destination, format="PNG", optimize=False)
    with Image.open(destination) as loaded:
        saved = loaded.convert("RGBA")
        assert saved.tobytes() == im.tobytes(), "zero-alpha RGB lost in PNG round trip"
        assert saved.getpixel(SELECTOR) == selector_rgba
        assert saved.getpixel(ROUTE) == route_rgba
        for descriptor in descriptors:
            expected = (64 if descriptor["operation"] == "chisel" else 128,
                        16 * descriptor["depth"], 196, 0)
            assert saved.getpixel(tuple(descriptor["outer_pixel"])) == expected
    assert source.read_bytes() == source_bytes, "the source file changed"
    manifest = {
        "file": destination.name,
        "source": str(source.resolve()),
        "source_sha256": source_hash,
        "source_unchanged": True,
        "sha256": hashlib.sha256(destination.read_bytes()).hexdigest(),
        "rgba_sha256": hashlib.sha256(im.tobytes()).hexdigest(),
        "slim": slim,
        "selector": {"pixel": list(SELECTOR), "rgba": list(selector_rgba), "flags": flags},
        "routing": {"pixel": list(ROUTE), "rgba": list(route_rgba),
                    "invert_mask": invert_mask, "voxel_mask": voxel_mask,
                    "part_bit_order": PART_BITS},
        "effects": {"body": "hollow", "head": "chisel", "right_arm": "extrude",
                    "left_arm": "extrude", "right_leg": "unchanged", "left_leg": "unchanged"},
        "descriptors": descriptors,
        "base_pixels_preserved": True,
        "vese_tables_preserved": True,
        "fresh_moves_data_preserved_except_selector": True,
        "transparent_outer_layer": True,
        "png_metadata_round_trip_exact": True,
        "changed_pixels": sum(im.getpixel((x, y)) != original.getpixel((x, y))
                              for y in range(64) for x in range(64)),
    }
    destination.with_suffix(".json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"file": str(destination), "slim": slim, "flags": flags,
                      "descriptors": len(descriptors), "changed_pixels": manifest["changed_pixels"],
                      "source_unchanged": True, "source_sha256": source_hash}, indent=2))
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=Path("WarpedStem.png"))
    parser.add_argument("--output", type=Path, default=Path("test-skins"))
    parser.add_argument("--slim", action="store_true")
    args = parser.parse_args()
    create(args.source, args.output, args.slim)


if __name__ == "__main__":
    main()
