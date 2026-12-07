"""Extract exact layer padding from canonical EMF player models in a ZIP."""

from __future__ import annotations

import json
import math
from pathlib import Path
from zipfile import ZipFile


MODEL_ROOT = "assets/minecraft/emf/cem"
# Match skinBoxOrigin's atlas-part order.
PARTS = (
    ("head", "headwear", (0, 0), (32, 0), (8, 8, 8)),
    ("body", "jacket", (16, 16), (16, 32), (8, 12, 4)),
    ("right_arm", "right_sleeve", (40, 16), (40, 32), (4, 12, 4)),
    ("right_leg", "right_pants", (0, 16), (0, 32), (4, 12, 4)),
    ("left_arm", "left_sleeve", (32, 48), (48, 48), (4, 12, 4)),
    ("left_leg", "left_pants", (16, 48), (0, 48), (4, 12, 4)),
)


def cuboid(models: list, part: str, uv: tuple[int, int], size: tuple[int, int, int]) -> tuple[dict, dict]:
    matches = [model for model in models if isinstance(model, dict)
               and model.get("part") == model.get("id") == part]
    if len(matches) != 1 or matches[0].get("model"):
        raise ValueError(f"Expected one explicit cuboid model for {part}")
    match = matches[0]
    boxes = match.get("boxes")
    if not isinstance(boxes, list) or len(boxes) != 1 or not isinstance(boxes[0], dict):
        raise ValueError(f"Expected one box for {part}")
    box = boxes[0]
    coordinates = box.get("coordinates")
    if box.get("textureOffset") != list(uv) or not isinstance(coordinates, list) or len(coordinates) != 6:
        raise ValueError(f"Unsupported texture chart or box coordinates for {part}")
    if coordinates[3:] != list(size) or any(key.startswith("uv") for key in box):
        raise ValueError(f"Expected standard atlas dimensions for {part}")
    return match, box


def model_padding(document: dict, *, slim: bool) -> tuple[float, ...]:
    if not isinstance(document, dict) or document.get("textureSize") != [64, 64]:
        raise ValueError("Expected a 64x64 EMF player model")
    models = document.get("models")
    if not isinstance(models, list):
        raise ValueError("Missing the model's part list")
    pads = []
    for base_name, outer_name, base_uv, outer_uv, size in PARTS:
        if slim and base_name.endswith("_arm"):
            size = (3, *size[1:])
        base, base_box = cuboid(models, base_name, base_uv, size)
        outer, outer_box = cuboid(models, outer_name, outer_uv, size)
        transform_fields = ("translate", "rotate", "scale", "invertAxis", "mirrorTexture")
        if base_box.get("sizeAdd", 0) != 0 or base_box["coordinates"] != outer_box["coordinates"]:
            raise ValueError(f"{outer_name} must be concentric with the uninflated {base_name} box")
        if any(base.get(key) != outer.get(key) for key in transform_fields):
            raise ValueError(f"{outer_name} and {base_name} disagree on their static local frame")
        pad = outer_box.get("sizeAdd", 0)
        if type(pad) not in (int, float) or not math.isfinite(pad) or 2 * pad <= -min(size):
            raise ValueError(f"Invalid sizeAdd for {outer_name}")
        pads.append(float(pad))
    return tuple(pads)


def read_outer_padding(archive: Path) -> tuple[float, ...]:
    """Read matching padding values from the root wide and slim EMF models."""
    with ZipFile(archive) as source:
        pads = []
        for model, slim in (("player", False), ("player_slim", True)):
            name = f"{MODEL_ROOT}/{model}.jem"
            matches = [entry for entry in source.namelist() if entry == name or entry.endswith("/" + name)]
            if matches != [name]:
                raise ValueError(f"Expected exactly one root {name}")
            try:
                document = json.loads(source.read(name).decode("utf-8-sig"))
                pads.append(model_padding(document, slim=slim))
            except ValueError as error:
                raise ValueError(f"{name}: {error}") from error
    if pads[0] != pads[1]:
        raise ValueError("The wide and slim models have different outer padding")
    return pads[0]


def outer_fit_glsl(pads: tuple[float, ...]) -> bytes:
    values = ", ".join(repr(pad) for pad in pads)
    return f"""#ifndef SKINS3D_OUTER_FIT
#define SKINS3D_OUTER_FIT

// Generated from matching 64x64 EMF player models.
float skinOuterPad(int part) {{
    const float pads[6] = float[6]({values});
    return pads[part];
}}

#endif
""".encode("ascii")
