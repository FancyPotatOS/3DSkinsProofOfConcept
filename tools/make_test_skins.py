"""Create exact RGBA metadata fixtures; never change the source skin.

Requires Pillow. PNG is saved without alpha premultiplication: zero-alpha RGB is
part of this proof of concept's data format, not disposable image information.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from PIL import Image

SELECTOR = (1, 0)
VESE_HEADER = (68, 113, 67, 255)
FLAGS = {"invert": 1, "voxel": 2, "slim": 16}
RESERVED = [(0, 0, 8, 8), (24, 0, 40, 8), (56, 0, 64, 8),
            (56, 32, 64, 40), (56, 40, 64, 48)]


def skin_boxes(slim: bool = False):
    """Canonical 64x64 skin nets; UV bounds do not include model inflation."""
    arm_width = 3 if slim else 4
    specs = [
        ("head", (0, 0), (32, 0), (8, 8, 8)),
        ("body", (16, 16), (16, 32), (8, 12, 4)),
        ("right_arm", (40, 16), (40, 32), (arm_width, 12, 4)),
        ("left_arm", (32, 48), (48, 48), (arm_width, 12, 4)),
        ("right_leg", (0, 16), (0, 32), (4, 12, 4)),
        ("left_leg", (16, 48), (0, 48), (4, 12, 4)),
    ]
    return {name: {"base": net(base, size), "outer": net(outer, size)}
            for name, base, outer, size in specs}


def net(origin, size):
    u, v = origin
    w, h, d = size
    return {
        "top": (u + d, v, u + d + w, v + d),
        "bottom": (u + d + w, v, u + d + 2 * w, v + d),
        "right": (u, v + d, u + d, v + d + h),
        "front": (u + d, v + d, u + d + w, v + d + h),
        "left": (u + d + w, v + d, u + 2 * d + w, v + d + h),
        "back": (u + 2 * d + w, v + d, u + 2 * (d + w), v + d + h),
    }


def rect_pixels(rect):
    x0, y0, x1, y1 = rect
    return {(x, y) for y in range(y0, y1) for x in range(x0, x1)}


def layer_pixels(boxes, layer):
    return set().union(*(rect_pixels(r) for b in boxes.values()
                         for r in b[layer].values()))


def stamp(im, boxes, part, face, uv, operation, depth=1):
    x0, y0, x1, y1 = boxes[part]["outer"][face]
    du, dv = uv
    if not (0 <= du < x1 - x0 and 0 <= dv < y1 - y0):
        raise ValueError(f"Marker outside {part}/{face}: {uv}")
    point = (x0 + du, y0 + dv)
    im.putpixel(point, (64 if operation == "chisel" else 128,
                        16 * depth, 196, 0))
    bx, by, _, _ = boxes[part]["base"][face]
    return {"part": part, "face": face, "local_pixel": list(uv),
            "outer_pixel": list(point), "base_pixel": [bx + du, by + dv],
            "operation": operation, "depth": depth}


def program_address(rgb):
    r, g, b = rgb[:3]
    return ((r & 2) << 4) | ((g & 2) << 3) | ((b & 2) << 2) | \
           ((r & 1) << 2) | ((g & 1) << 1) | (b & 1)


def encode_program(rgba, address):
    r, g, b, a = rgba
    return ((r & 252) | ((address >> 2) & 1) | ((address >> 4) & 2),
            (g & 252) | ((address >> 1) & 1) | ((address >> 3) & 2),
            (b & 252) | (address & 1) | ((address >> 2) & 2), a)


def combined_vese(im, base_pixels, outer_pixels):
    # Clear old addresses explicitly so source low bits cannot select unintended
    # programs after replacing the tables. Geometry descriptor pixels stay exact.
    for point in base_pixels:
        im.putpixel(point, encode_program(im.getpixel(point), 0))
    for y in range(32, 48):
        for x in range(56, 64):
            im.putpixel((x, y), (0, 0, 0, 0))
    im.putpixel((0, 0), VESE_HEADER)
    # Program address 1 at (57,32): type 3 = hue, speed 4. Palette address 0
    # means use the sampled base skin color. Address zero remains all zeroes.
    im.putpixel((57, 32), (0, 0, 52, 0))
    selected = []
    for y in range(9, 15):
        for x in range(9, 15):
            p = (x, y)
            im.putpixel(p, encode_program(im.getpixel(p), 1))
            selected.append(list(p))
    assert im.getpixel((56, 32)) == (0, 0, 0, 0)
    assert all(program_address(im.getpixel(tuple(p))) == 1 for p in selected)
    return selected


README = """# WarpedStem shader test skins

These are clones, not edits to `../WarpedStem.png`. `manifest.json` records hashes,
exact descriptor locations, changed-pixel counts and the chosen wide/slim layout.

1. Enable this proof-of-concept pack above VESE. It integrates the VESE evaluator;
   two separate resource-pack overrides of `entity.fsh` cannot stack themselves.
2. Load a fixture as your Minecraft skin using the matching wide/slim model.
   `hollow` flips all twelve cuboids; `chisel` creates recess markers; `extrude`
   creates raised markers; `mixed` contains both. `vese-combined` adds hue-shifting
   head pixels to the mixed geometry example.
3. For geometry fixtures, turn all skin layers on. Look at the front, sides and
   top in third person, then walk and crouch. Check first person separately.
   Enable Fresh Moves/EMF/ETF and compare animations and facial expressions.
4. Re-download the uploaded skin and compare its pixel RGBA bytes against the
   generated file. Some editors, services or skin loaders erase RGB beneath
   alpha zero; those channels contain the voxel descriptors, so their loss
   prevents chisel/extrude from working. A local PNG round trip is validated by
   the generator, but the online skin pipeline still requires this test.

The source already carries VESE's `(0,0)` DqC header; normal fixtures preserve
that and all original base skin colors/program bits. Only `vese-combined`
replaces the VESE program/palette tables and quantizes base RGB low bits to
select its explicit program. The source itself remains byte-for-byte intact.

Selector `(1,0)` is RGB `(52,68,flags*4)`, alpha 255. Fixture flags are 1 invert,
2 voxel and 16 slim. Fresh Moves uses this pixel for its top-position
1x3 simple-eye left eyelid, so this requested selector has a known conflict
with that expression variant. See `../research/fresh-moves-map.md`.

Voxel descriptors occupy the corresponding texel in an otherwise fully
transparent outer skin layer: `(64,16*depth,196,0)` for a chisel and
`(128,16*depth,196,0)` for extrusion. All other outer cuboid texels are zero RGBA.
Fresh Moves' expression regions and VESE's tables are preserved outside those
actual outer face rectangles. An outer layer texture cannot carry both visible
clothing and these voxel descriptors in this proof of concept.

Regenerate wide fixtures:

```powershell
python tools/make_test_skins.py --source WarpedStem.png --output test-skins
```

Create separate slim fixtures without overwriting the wide ones:

```powershell
python tools/make_test_skins.py --source WarpedStem.png --output test-skins/slim --slim
```

Requires Pillow. Use your installed Python interpreter if `python` is a Windows
Store alias. The generator rejects source dimensions other than 64x64.
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=Path("WarpedStem.png"))
    parser.add_argument("--output", type=Path, default=Path("test-skins"))
    parser.add_argument("--slim", action="store_true")
    args = parser.parse_args()
    source_bytes = args.source.read_bytes()
    source_hash = hashlib.sha256(source_bytes).hexdigest()
    with Image.open(args.source) as loaded:
        if loaded.size != (64, 64):
            parser.error("the proof of concept requires a 64x64 skin")
        original = loaded.convert("RGBA")
    boxes = skin_boxes(args.slim)
    base_pixels, outer_pixels = (layer_pixels(boxes, n) for n in ("base", "outer"))
    reserved = set().union(*(rect_pixels(r) for r in RESERVED))
    assert not outer_pixels & reserved, "layout overlaps a metadata reservation"
    assert len(boxes) * 2 * 6 == 72
    args.output.mkdir(parents=True, exist_ok=True)
    variants = {"hollow": 1, "chisel": 2, "extrude": 2, "mixed": 2, "vese-combined": 2}
    report = {"source": str(args.source.resolve()), "source_sha256": source_hash,
              "source_rgba_sha256": hashlib.sha256(original.tobytes()).hexdigest(),
              "source_vese_header": original.getpixel((0, 0)) == VESE_HEADER,
              "slim": args.slim, "face_layout": boxes, "variants": {}}
    cuts = [("head", "front", (2, 3), "chisel", 1),
            ("head", "front", (3, 3), "chisel", 2),
            ("head", "right", (3, 3), "chisel", 1),
            ("body", "front", (3, 5), "chisel", 2),
            ("left_leg", "front", (1, 5), "chisel", 1)]
    raised = [("head", "front", (5, 3), "extrude", 2),
              ("head", "top", (2, 2), "extrude", 2),
              ("body", "front", (5, 5), "extrude", 1),
              ("right_arm", "front", (1, 4), "extrude", 1),
              ("left_arm", "front", (1, 4), "extrude", 2)]
    for name, flags in variants.items():
        im = original.copy()
        flags |= FLAGS["slim"] if args.slim else 0
        im.putpixel(SELECTOR, (52, 68, flags * 4, 255))
        descriptors = []
        if flags & FLAGS["voxel"]:
            for point in outer_pixels:
                im.putpixel(point, (0, 0, 0, 0))
            operations = cuts if name == "chisel" else raised if name == "extrude" else cuts + raised
            descriptors = [stamp(im, boxes, *op) for op in operations]
            assert all(im.getpixel(p)[3] == 0 for p in outer_pixels)
        vese_pixels = combined_vese(im, base_pixels, outer_pixels) if name == "vese-combined" else []
        if name != "vese-combined":
            assert all(im.getpixel(p) == original.getpixel(p) for p in base_pixels)
            assert all(im.getpixel(p) == original.getpixel(p) for p in reserved if p != SELECTOR)
        destination = args.output / f"{args.source.stem}-{name}.png"
        if destination.resolve() == args.source.resolve():
            raise ValueError("refusing to overwrite the source")
        im.save(destination, format="PNG", optimize=False)
        with Image.open(destination) as reloaded:
            assert reloaded.convert("RGBA").tobytes() == im.tobytes(), "RGBA PNG round trip failed"
        changed = sum(original.getpixel((x, y)) != im.getpixel((x, y))
                      for y in range(64) for x in range(64))
        report["variants"][name] = {"file": destination.name, "flags": flags,
            "sha256": hashlib.sha256(destination.read_bytes()).hexdigest(),
            "rgba_sha256": hashlib.sha256(im.tobytes()).hexdigest(),
            "changed_pixels": changed, "descriptors": descriptors,
            "vese_program_1_base_pixels": vese_pixels}
    assert args.source.read_bytes() == source_bytes, "source file changed"
    report["source_unchanged"] = True
    (args.output / "manifest.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    (args.output / "README.md").write_text(README, encoding="utf-8")
    print(json.dumps({"source_sha256": source_hash, "source_unchanged": True,
                      "slim": args.slim, "variants": {n: r["changed_pixels"] for n, r in report["variants"].items()}}, indent=2))


if __name__ == "__main__":
    main()
