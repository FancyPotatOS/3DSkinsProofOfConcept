"""Lossless 64x64 skin data and the 3dskins shader's geometry protocol.

RGBA bytes beneath alpha zero are data. This module never sends a skin through
an alpha-premultiplied canvas and never writes an imported source implicitly.
"""
from __future__ import annotations

import base64
import copy
import hashlib
import io
import json
import os
from pathlib import Path
import tempfile
from typing import Iterable

from PIL import Image

PARTS = ("head", "body", "right_arm", "right_leg", "left_arm", "left_leg")
FACES = ("front", "back", "right", "left", "top", "bottom")
PART_LABELS = {"head": "Head", "body": "Torso", "right_arm": "Right arm",
               "left_arm": "Left arm", "right_leg": "Right leg", "left_leg": "Left leg"}
FACE_LABELS = {name: name.title() for name in FACES}
FACE_NORMALS = {"front": (0, 0, -1), "back": (0, 0, 1),
                "right": (-1, 0, 0), "left": (1, 0, 0),
                "top": (0, -1, 0), "bottom": (0, 1, 0)}
VOXEL_MODES = ("voxel", "hollow_voxel")
MODES = ("normal", "hollow", *VOXEL_MODES)
SELECTOR = (1, 0)
ROUTE = (56, 16)
LAYER_ROUTE = (57, 16)
VOXEL_ROUTE = (58, 16)
EXTENSION_ROUTE = (59, 16)
FACE_ROUTES = ((60, 16), (61, 16))
FACE_ROUTE_TAG = (62, 16)
FACE_ROUTE_SIGNATURE = (52, 68, 232, 255)
ARTWORK_ROUTE = (63, 16)
ARTWORK_ROUTE_TAG = 236
VESE_HEADER = (68, 113, 67, 255)
BASE_ORIGINS = {"head": (0, 0), "body": (16, 16), "right_arm": (40, 16),
                "right_leg": (0, 16), "left_arm": (32, 48), "left_leg": (16, 48)}
OUTER_ORIGINS = {"head": (32, 0), "body": (16, 32), "right_arm": (40, 32),
                 "right_leg": (0, 32), "left_arm": (48, 48), "left_leg": (0, 48)}
PROJECT_FORMAT = "3dskins-editor"
PROJECT_VERSION = 7
RGBA_LENGTH = 64 * 64 * 4
DEPTHS = (0.5, 1, 1.5, 2, 2.5, 3, 3.5, 4)
GAPS = (0, 0.5, 1, 1.5)
EDIT_MARKERS = {("chisel", None): (64, 196),
                ("chisel", "adjacent"): (64, 200),
                ("chisel", "removed"): (64, 204),
                ("extrude", None): (128, 196),
                ("extrude", "wrap"): (128, 208),
                ("extrude", "adjacent"): (128, 212),
                ("extrude", "wrap_adjacent"): (128, 216),
                ("extrude", "adjacent_pixel"): (128, 220),
                ("extrude", "wrap_adjacent_pixel"): (128, 224),
                ("extrude", "reach"): (128, 228),
                ("extrude", "reach_adjacent"): (128, 232),
                ("extrude", "reach_neighbor"): (128, 236)}
MARKER_EDITS = {marker: edit for edit, marker in EDIT_MARKERS.items()}
REACH_OPTIONS = {"reach", "reach_adjacent", "reach_neighbor"}
WRAP_OPTIONS = {"wrap", "wrap_adjacent", "wrap_adjacent_pixel"} | REACH_OPTIONS
ADJACENT_EXTRUDE_OPTIONS = {"adjacent", "wrap_adjacent", "reach_adjacent"}
ADJACENT_PIXEL_OPTIONS = {"adjacent_pixel", "wrap_adjacent_pixel", "reach_neighbor"}
REACH_U, REACH_V, REACH_DIAGONAL = 1, 2, 4
REACH_ALL = REACH_U | REACH_V | REACH_DIAGONAL
# Atlas U increases along one of these axes, possibly with reversed sign.
FACE_U_AXES = dict(zip(FACES, (0, 0, 2, 2, 0, 0)))
FACE_AXES = {face: next(i for i, axis in enumerate(FACE_NORMALS[face]) if axis)
             for face in FACES}

VoxelDepth = int | float
VoxelEdit = (tuple[str, VoxelDepth] | tuple[str, VoxelDepth, str] |
             tuple[str, VoxelDepth, str | None, VoxelDepth, bool] |
             tuple[str, VoxelDepth, str | None, VoxelDepth, bool, bool] |
             tuple[str, VoxelDepth, str, VoxelDepth, bool, bool, int])
VoxelCell = tuple[int, int, int]


def _part(part: str) -> str:
    if part not in PARTS:
        raise ValueError(f"Unknown body part: {part!r}")
    return part


def _face(face: str | int) -> str:
    if isinstance(face, int) and 0 <= face < len(FACES):
        return FACES[face]
    if face not in FACES:
        raise ValueError(f"Unknown face: {face!r}")
    return face


def part_size(part: str, slim: bool = False) -> tuple[int, int, int]:
    _part(part)
    if part == "head":
        return 8, 8, 8
    if part == "body":
        return 8, 12, 4
    return (3 if slim and part.endswith("_arm") else 4), 12, 4


def face_rect(part: str, face: str | int, slim: bool = False,
              outer: bool = False) -> tuple[int, int, int, int]:
    """Return half-open PNG bounds (x0,y0,x1,y1) for a body-part face."""
    face = _face(face)
    w, h, d = part_size(part, slim)
    u, v = (OUTER_ORIGINS if outer else BASE_ORIGINS)[part]
    offsets = {
        "front": (d, d, w, h), "back": (2*d+w, d, w, h),
        "right": (0, d, d, h), "left": (d+w, d, d, h),
        "top": (d, 0, w, d), "bottom": (d+w, 0, w, d),
    }
    x, y, width, height = offsets[face]
    return u+x, v+y, u+x+width, v+y+height


def face_size(part: str, face: str | int, slim: bool = False) -> tuple[int, int]:
    x0, y0, x1, y1 = face_rect(part, face, slim)
    return x1-x0, y1-y0


def layer_pixels(slim: bool = False, outer: bool = False) -> set[tuple[int, int]]:
    return {(x, y) for part in PARTS for face in FACES
            for x0, y0, x1, y1 in [face_rect(part, face, slim, outer)]
            for y in range(y0, y1) for x in range(x0, x1)}


def surface_pixel(point: Iterable[float], size: Iterable[int],
                  face: str | int) -> tuple[float, float]:
    """The shader's local axes are right, down, and into the front face."""
    x, y, z = point
    w, h, d = size
    face = _face(face)
    return {"front": (x, y), "back": (w-x, y), "right": (d-z, y),
            "left": (z, y), "top": (x, d-z), "bottom": (x, z)}[face]


def uv_to_face(x: int, y: int, slim: bool = False,
               outer: bool = False) -> tuple[str, str, int, int] | None:
    for part in PARTS:
        for face in FACES:
            x0, y0, x1, y1 = face_rect(part, face, slim, outer)
            if x0 <= x < x1 and y0 <= y < y1:
                return part, face, x-x0, y-y0
    return None


def _edit(operation: str, depth: VoxelDepth, option: str | None, gap: VoxelDepth,
          animated: bool, original_color: bool = False, reach_axes: int = REACH_ALL) -> VoxelEdit:
    depth = int(depth) if depth % 1 == 0 else depth
    gap = int(gap) if gap % 1 == 0 else gap
    if reach_axes != REACH_ALL:
        return operation, depth, option, gap, animated, original_color, reach_axes
    if original_color:
        return operation, depth, option, gap, animated, original_color
    if gap or animated:
        return operation, depth, option, gap, animated
    return (operation, depth) if option is None else (operation, depth, option)


def _edit_parameters(edit: VoxelEdit) -> tuple[str | None, VoxelDepth, bool, bool, int]:
    if len(edit) >= 5:
        return edit[2], edit[3], edit[4], len(edit) >= 6 and edit[5], edit[6] if len(edit) == 7 else REACH_ALL
    return (edit[2] if len(edit) == 3 else None), 0, False, False, REACH_ALL


def _decode_edit(rgba, fractional: bool = False, extended: bool = False, *,
                 face_routing: bool = False, swapped: bool = False) -> VoxelEdit | None:
    r, g, b, a = rgba
    if (a != 0 and not swapped) or not 8 <= g <= (64 if extended else 32):
        return None
    original_color = face_routing and b < 132
    animated = b < 196
    style = b+(128 if original_color else 64 if animated else 0)
    kind = 128 if r >= 128 else 64
    marker = MARKER_EDITS.get((kind, style))
    if marker is None:
        return None
    operation, option = marker
    reach_axes = REACH_ALL
    gap_bits = r-kind
    if option in REACH_OPTIONS:
        if not face_routing:
            return None
        reach_axes = (gap_bits >> 4) or REACH_ALL
        gap_bits &= 15
    if gap_bits not in ((0, 4, 8, 12) if extended else (0,)):
        return None
    depth = ((g+4)//8)/2 if fractional else (g+8)//16
    gap = gap_bits/8 if fractional else gap_bits//8
    return _edit(operation, depth, option, gap, animated, original_color, reach_axes)


def _routing_masks(image: Image.Image, point, marker) -> tuple[int, int] | None:
    red, green, blue, alpha = image.getpixel(point)
    if blue != marker or alpha != 255 or ((red | green) & 3):
        return None
    return red//4, green//4


def _voxel_part_route(image: Image.Image) -> tuple[int, int] | None:
    r, g, b, a = image.getpixel(SELECTOR)
    if (r, g, a) != (52, 68, 255) or b & 3 or ((b >> 2) & 34) != 34:
        return None
    return _routing_masks(image, ROUTE, 208)


def _active_voxel_route(image: Image.Image) -> tuple[int, int, int, int]:
    """Read hollow, fractional, mixed-overlay, and extended voxel part masks."""
    routing = _voxel_part_route(image)
    if routing is None:
        return 0, 0, 0, 0
    hollow, fractional = _routing_masks(image, VOXEL_ROUTE, 224) or (0, 0)
    mixed, extended = _routing_masks(image, EXTENSION_ROUTE, 228) or (0, 0)
    active_mask = routing[1]
    return hollow & active_mask, fractional & active_mask, mixed & active_mask, extended & active_mask


def _face_route_masks(image: Image.Image) -> tuple[int, ...] | None:
    if image.getpixel(FACE_ROUTE_TAG) != FACE_ROUTE_SIGNATURE:
        return None
    records = [image.getpixel(point) for point in FACE_ROUTES]
    return tuple(channel//4 if record[3] == 255 and channel & 3 == 0 else 0
                 for record in records for channel in record[:3])


def outside_faces(cell: VoxelCell, size: VoxelCell) -> tuple[str, ...]:
    x, y, z = cell
    w, h, d = size
    outside = (z < 0, z >= d, x < 0, x >= w, y < 0, y >= h)
    return tuple(face for face, active in zip(FACES, outside) if active)


def voxel_face_pixel(cell: VoxelCell, size: VoxelCell, face: str, subdivision: int) -> tuple[int, int]:
    """Project a grid cell onto the nearest base texel of the given face."""
    pixel_size = tuple(span//subdivision for span in size)
    w, h, d = pixel_size
    width, height = ((d, h) if face in ("left", "right") else
                     (w, d) if face in ("top", "bottom") else (w, h))
    center = tuple((coordinate+.5)/subdivision for coordinate in cell)
    u, v = surface_pixel(center, pixel_size, face)
    return max(0, min(int(u), width-1)), max(0, min(int(v), height-1))


def _atomic_write(path: str | Path, data: bytes) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(prefix="."+path.name+".", suffix=".tmp",
                                         dir=path.parent, delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        temporary = None
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


class Document:
    """Working artwork, independent geometry edits, and embedded source pixels."""

    def __init__(self, rgba: Image.Image, source_name: str = "Untitled.png",
                 source_path: str | Path | None = None):
        if rgba.size != (64, 64):
            raise ValueError("Open a 64×64 Minecraft skin PNG.")
        self.rgba = rgba.convert("RGBA").copy()
        self.original_rgba = self.rgba.tobytes()
        self.source_name = str(source_name or "Untitled.png")
        self.source_path = Path(source_path).resolve() if source_path else None
        self.project_path: Path | None = None
        self.slim = False
        self.checker = False
        self.pulse = False
        self.modes = {part: "normal" for part in PARTS}
        self.hollow_layers = {part: (True, True) for part in PARTS}
        self.mixed_overlays: set[str] = set()
        self.swapped_faces: set[tuple[str, str]] = set()
        self.outer_on_base: set[str] = set()
        self.base_on_outer: set[str] = set()
        self.edits: dict[tuple[str, str, int, int], VoxelEdit] = {}
        self._raw_edits: dict[tuple[str, str, int, int], tuple[int, int, int, int]] = {}
        self._raw_semantics: dict[tuple[str, str, int, int], VoxelEdit] = {}
        self._loaded_flags: int | None = None
        self._parse_metadata()
        self._initial_settings = self._settings()
        self._import_signature = self._signature()

    @classmethod
    def blank(cls, slim: bool = False) -> "Document":
        image = Image.new("RGBA", (64, 64))
        for point in layer_pixels(slim):
            image.putpixel(point, (102, 120, 143, 255))
        result = cls(image)
        result.slim = bool(slim)
        result._initial_settings = result._settings()
        result._import_signature = result._signature()
        return result

    @classmethod
    def load_png(cls, path: str | Path) -> "Document":
        path = Path(path)
        result = cls.from_png_bytes(path.read_bytes(), path.name)
        result.source_path = path.resolve()
        return result

    @classmethod
    def from_png_bytes(cls, data: bytes, name: str = "Untitled.png") -> "Document":
        try:
            with Image.open(io.BytesIO(data)) as image:
                if image.format != "PNG":
                    raise ValueError("Open a PNG image.")
                if image.size != (64, 64):
                    raise ValueError("Open a 64×64 Minecraft skin PNG.")
                image.load()
                return cls(image, name)
        except (OSError, Image.DecompressionBombError) as error:
            raise ValueError("This file is not a readable skin PNG.") from error

    @property
    def has_vese(self) -> bool:
        return self.rgba.getpixel((0, 0)) == VESE_HEADER

    @property
    def has_geometry_metadata(self) -> bool:
        return self._loaded_flags is not None

    @property
    def has_voxel_parts(self) -> bool:
        return any(mode in VOXEL_MODES for mode in self.modes.values())

    def _parse_metadata(self) -> None:
        r, g, b, a = self.rgba.getpixel(SELECTOR)
        if (r, g, a) != (52, 68, 255) or b & 3:
            return
        flags = self._loaded_flags = b >> 2
        self.slim = bool(flags & 16)
        self.checker, self.pulse = bool(flags & 4), bool(flags & 8)
        inverse_mask = 63 if flags & 1 else 0
        voxel_mask = 63 if flags & 2 else 0
        rr, rg, rb, ra = self.rgba.getpixel(ROUTE)
        valid_route = bool(flags & 32 and rb == 208 and ra == 255 and not (rr & 3 or rg & 3))
        if valid_route:
            inverse_mask &= rr >> 2
            voxel_mask &= rg >> 2
            br, og, lb, la = self.rgba.getpixel(LAYER_ROUTE)
            if lb == 212 and la == 255 and not (br & 3 or og & 3):
                for index, part in enumerate(PARTS):
                    if inverse_mask & (1 << index):
                        self.hollow_layers[part] = bool(br & (4 << index)), bool(og & (4 << index))
                inverse_mask &= (br | og) >> 2
        hollow_voxel_mask, fractional_mask, mixed_mask, extended_mask = _active_voxel_route(self.rgba)
        face_masks = _face_route_masks(self.rgba) if valid_route else None
        artwork_masks = _routing_masks(self.rgba, ARTWORK_ROUTE, ARTWORK_ROUTE_TAG) if flags & 32 else None
        outer_on_base, base_on_outer = artwork_masks or (0, 0)
        for index, part in enumerate(PARTS):
            bit = 1 << index
            if outer_on_base & bit:
                self.outer_on_base.add(part)
            if base_on_outer & bit:
                self.base_on_outer.add(part)
            if voxel_mask & bit:
                self.modes[part] = "hollow_voxel" if hollow_voxel_mask & bit else "voxel"
                if mixed_mask & bit:
                    self.mixed_overlays.add(part)
                if face_masks is not None:
                    self.swapped_faces.update((part, face) for i, face in enumerate(FACES) if face_masks[index] & (1 << i))
            elif inverse_mask & bit:
                self.modes[part] = "hollow"
        # Recognized descriptors become independent edits. The original image
        # remains embedded, and raw bytes are reused for unchanged operations.
        for index, part in enumerate(PARTS):
            bit = 1 << index
            fractional, extended = bool(fractional_mask & bit), bool(extended_mask & bit)
            for face in FACES:
                swapped = (part, face) in self.swapped_faces
                rect = x0, y0, x1, y1 = face_rect(part, face, self.slim, not swapped)
                for y in range(y1-y0):
                    for x in range(x1-x0):
                        rgba = self.rgba.getpixel((x0+x, y0+y))
                        operation = _decode_edit(rgba, fractional, extended, face_routing=face_masks is not None, swapped=swapped)
                        if operation:
                            key = part, face, x, y
                            self.edits[key] = self._raw_semantics[key] = operation
                            self._raw_edits[key] = rgba
                            if self.modes[part] in VOXEL_MODES:
                                self.rgba.putpixel((x0+x, y0+y), (0, 0, 0, 0))
                if swapped:
                    self.rgba.paste((0, 0, 0, 0), rect)

    def _settings(self) -> dict:
        return {"slim": bool(self.slim), "checker": bool(self.checker),
                "pulse": bool(self.pulse), "modes": dict(self.modes),
                "hollow_layers": dict(self.hollow_layers),
                "mixed_overlays": [part for part in PARTS if part in self.mixed_overlays],
                "swapped_faces": [list(pair) for pair in sorted(self.swapped_faces)],
                "outer_on_base": [part for part in PARTS if part in self.outer_on_base],
                "base_on_outer": [part for part in PARTS if part in self.base_on_outer]}

    def _signature(self, *, legacy: bool = False) -> str:
        settings = self._settings()
        for name in ("mixed_overlays", "swapped_faces", "outer_on_base", "base_on_outer"):
            if not settings[name]:
                settings.pop(name)
        if legacy:
            settings.pop("hollow_layers")
        payload = {**settings, "rgba": base64.b64encode(self.rgba.tobytes()).decode(),
                   "edits": [[*key, *value] for key, value in sorted(self.edits.items())]}
        return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()

    def _valid_pixel(self, part, face, x, y) -> tuple[str, str, int, int]:
        part, face = _part(part), _face(face)
        if not isinstance(x, int) or not isinstance(y, int):
            raise ValueError("Pixel coordinates must be integers.")
        width, height = face_size(part, face, self.slim)
        if not (0 <= x < width and 0 <= y < height):
            raise ValueError("That pixel is outside the selected face.")
        return part, face, x, y

    def set_mode(self, part: str, mode: str) -> bool:
        _part(part)
        if mode not in MODES:
            raise ValueError("Choose normal, hollow, voxel, or hollow voxel mode.")
        changed = self.modes[part] != mode
        self.modes[part] = mode
        if mode == "hollow" and not any(self.hollow_layers[part]):
            self.hollow_layers[part] = True, True
            changed = True
        return changed

    def set_hollow_layers(self, part: str, base: bool, outer: bool) -> bool:
        _part(part)
        if type(base) is not bool or type(outer) is not bool:
            raise ValueError("Choose whether the base and outer layers are hollow.")
        layers = base, outer
        mode = "hollow" if any(layers) else "normal"
        changed = self.hollow_layers[part] != layers or self.modes[part] != mode
        self.hollow_layers[part], self.modes[part] = layers, mode
        return changed

    def set_mixed_overlay(self, part: str, enabled: bool) -> bool:
        _part(part)
        if type(enabled) is not bool:
            raise ValueError("Choose whether this part shows outer artwork alongside voxel edits.")
        changed = (part in self.mixed_overlays) != enabled
        if enabled:
            self.mixed_overlays.add(part)
        else:
            self.mixed_overlays.discard(part)
        return changed

    def is_swapped_face(self, part: str, face: str) -> bool:
        return self.modes[part] in VOXEL_MODES and (part, face) in self.swapped_faces

    def set_swapped_face(self, part: str, face: str, enabled: bool) -> bool:
        key = _part(part), _face(face)
        if type(enabled) is not bool:
            raise ValueError("Choose whether this face uses its outer artwork for voxel geometry.")
        changed = (key in self.swapped_faces) != enabled
        if enabled:
            self.swapped_faces.add(key)
            if self.modes[part] not in VOXEL_MODES:
                changed = self.set_mode(part, "voxel") or changed
        else:
            self.swapped_faces.discard(key)
        return changed

    def set_layer_artwork(self, part: str, destination: str, enabled: bool) -> bool:
        _part(part)
        if destination not in ("base", "outer") or type(enabled) is not bool:
            raise ValueError("Choose whether the base or outer layer will use the opposite layer's artwork.")
        routed = self.outer_on_base if destination == "base" else self.base_on_outer
        changed = (part in routed) != enabled
        if enabled:
            routed.add(part)
        else:
            routed.discard(part)
        return changed

    def layer_artwork_source_is_outer(self, part: str, *, outer: bool = False) -> bool:
        if self.modes[part] in VOXEL_MODES:
            return outer
        return part not in self.base_on_outer if outer else part in self.outer_on_base

    def operation(self, part, face, x, y) -> VoxelEdit | None:
        return self.edits.get((part, _face(face), int(x), int(y)))

    def paint(self, part, face, x, y, operation: str, depth: VoxelDepth = 1, *,
              option: str | None = None, gap: VoxelDepth = 0, animated: bool = False,
              original_color: bool = False, reach_axes: int = REACH_ALL) -> bool:
        key = self._valid_pixel(part, face, x, y)
        if operation in ("erase", "none", "normal"):
            return self.edits.pop(key, None) is not None
        if operation not in ("chisel", "extrude"):
            raise ValueError("Choose chisel, extrude, or erase.")
        if type(depth) not in (int, float) or depth not in DEPTHS:
            raise ValueError("Choose a depth from 0.5 to 4 pixels in half-pixel steps.")
        if type(gap) not in (int, float) or gap not in GAPS:
            raise ValueError("Choose a gap from 0 to 1.5 pixels in half-pixel steps.")
        if type(animated) is not bool or type(original_color) is not bool:
            raise ValueError("Choose whether to animate the depth with VESE.")
        if original_color and not animated:
            raise ValueError("Keeping the original color applies to VESE depth animation.")
        if (option is not None and not isinstance(option, str)) or (operation, option) not in EDIT_MARKERS:
            raise ValueError("Choose a supported option for the selected tool.")
        if type(reach_axes) is not int or not 1 <= reach_axes <= REACH_ALL or (
                reach_axes != REACH_ALL and option not in REACH_OPTIONS):
            raise ValueError("Choose at least one reach direction for a one-sided wrap.")
        changed = self.set_mode(part, "voxel") if self.modes[part] not in VOXEL_MODES else False
        value = _edit(operation, depth, option, gap, animated, original_color, reach_axes)
        changed = self.edits.get(key) != value or changed
        self.edits[key] = value
        return changed

    def paint_color(self, part, face, x, y, rgb, preserve_vese_bits: bool = True,
                    outer: bool = False, opacity: int | None = None) -> bool:
        part, face, x, y = self._valid_pixel(part, face, x, y)
        swapped = self.is_swapped_face(part, face)
        mixed = outer and not swapped and part in self.mixed_overlays and self.modes[part] in VOXEL_MODES
        if swapped and not outer:
            raise ValueError("This face's base layer stores voxel edits. Paint its outer artwork.")
        if outer and self.modes[part] in VOXEL_MODES and not (swapped or mixed):
            raise ValueError("This part's outer layer stores voxel edits. Enable mixed outer artwork to paint it.")
        if opacity is not None and (type(opacity) is not int or not 0 <= opacity <= 255):
            raise ValueError("Opacity must be an integer from 0 to 255.")
        if isinstance(rgb, str):
            text = rgb.lstrip("#")
            if len(text) != 6:
                raise ValueError("Use a six-digit RGB color.")
            try:
                rgb = tuple(int(text[i:i+2], 16) for i in (0, 2, 4))
            except ValueError as error:
                raise ValueError("Use a six-digit RGB color.") from error
        if len(rgb) != 3 or any(not isinstance(v, int) or not 0 <= v <= 255 for v in rgb):
            raise ValueError("RGB channels must be integers from 0 to 255.")
        x0, y0, _, _ = face_rect(part, face, self.slim, outer)
        old = self.rgba.getpixel((x0+x, y0+y))
        if preserve_vese_bits and self.has_vese:
            rgb = tuple((new & 252) | (old[index] & 3) for index, new in enumerate(rgb))
        alpha = (255 if outer else old[3]) if opacity is None else opacity
        color = *rgb, alpha
        replaced_edit = mixed and alpha > 0 and self.edits.pop((part, face, x, y), None) is not None
        self.rgba.putpixel((x0+x, y0+y), color)
        return color != old or replaced_edit

    def erase_color(self, part, face, x, y, outer: bool = True) -> bool:
        part, face, x, y = self._valid_pixel(part, face, x, y)
        swapped = self.is_swapped_face(part, face)
        if swapped and not outer:
            raise ValueError("This face's base layer stores voxel edits. Erase its outer artwork.")
        if outer and self.modes[part] in VOXEL_MODES and not swapped and part not in self.mixed_overlays:
            raise ValueError("This part's outer layer stores voxel edits. Enable mixed outer artwork to erase it.")
        x0, y0, _, _ = face_rect(part, face, self.slim, outer)
        old = self.rgba.getpixel((x0+x, y0+y))
        self.rgba.putpixel((x0+x, y0+y), (*old[:3], 0))
        return old[3] != 0

    def valid_edits(self, part: str | None = None):
        for key, value in self.edits.items():
            p, face, x, y = key
            if part is not None and p != part:
                continue
            width, height = face_size(p, face, self.slim)
            if 0 <= x < width and 0 <= y < height:
                yield key, value

    def counts(self, part: str | None = None) -> dict[str, int]:
        edits = [(key, value) for key, value in self.edits.items()
                 if part is None or key[0] == part]
        valid = dict(self.valid_edits(part))
        return {"chisel": sum(value[0] == "chisel" for _, value in edits),
                "extrude": sum(value[0] == "extrude" for _, value in edits),
                "total": len(edits), "out_of_bounds": len(edits)-len(valid),
                "inactive": sum(self.modes[key[0]] not in VOXEL_MODES for key, _ in edits)}

    def export_rgba(self) -> Image.Image:
        if set(self.modes) != set(PARTS) or any(mode not in MODES for mode in self.modes.values()):
            raise ValueError("The document contains invalid body-part modes.")
        if (set(self.hollow_layers) != set(PARTS) or
                any(not isinstance(layers, (list, tuple)) or len(layers) != 2 or
                    any(type(value) is not bool for value in layers)
                    for layers in self.hollow_layers.values())):
            raise ValueError("The document contains invalid hollow layer selections.")
        if not self.mixed_overlays.issubset(PARTS):
            raise ValueError("The document contains invalid mixed outer selections.")
        if not self.swapped_faces.issubset({(part, face) for part in PARTS for face in FACES}):
            raise ValueError("The document contains invalid voxel face layer selections.")
        if not self.outer_on_base.issubset(PARTS) or not self.base_on_outer.issubset(PARTS):
            raise ValueError("The document contains invalid layer artwork selections.")
        original = Image.frombytes("RGBA", (64, 64), self.original_rgba)
        # Keep unedited exports lossless unless a client forced opacity on
        # swapped metadata faces. Their authored PNG storage is transparent.
        if self._signature() == self._import_signature:
            if not any(original.crop(face_rect(part, face, self.slim)).getchannel("A").getbbox()
                       for part, face in self.swapped_faces if self.is_swapped_face(part, face)):
                return original
        image = self.rgba.copy()
        base_mask = sum(1 << i for i, p in enumerate(PARTS)
                        if self.modes[p] == "hollow" and self.hollow_layers[p][0])
        outer_mask = sum(1 << i for i, p in enumerate(PARTS)
                         if self.modes[p] == "hollow" and self.hollow_layers[p][1])
        inverse_mask = base_mask | outer_mask
        voxel_mask = sum(1 << i for i, p in enumerate(PARTS) if self.modes[p] in VOXEL_MODES)
        hollow_voxel_mask = sum(1 << i for i, p in enumerate(PARTS) if self.modes[p] == "hollow_voxel")
        mixed_mask = sum(1 << i for i, p in enumerate(PARTS) if p in self.mixed_overlays) & voxel_mask
        artwork_route = tuple(sum(1 << i for i, part in enumerate(PARTS) if part in selection)
                              for selection in (self.outer_on_base, self.base_on_outer))
        active_edits = [(key, edit) for key, edit in self.valid_edits() if self.modes[key[0]] in VOXEL_MODES]
        face_masks = tuple(sum(1 << i for i, face in enumerate(FACES) if self.is_swapped_face(part, face)) for part in PARTS)
        face_routing = any(face_masks) or any(_edit_parameters(edit)[3] or _edit_parameters(edit)[0] in REACH_OPTIONS
                                               for _, edit in active_edits)
        previous_faces = _face_route_masks(original)
        fractional_parts = {key[0] for key, edit in active_edits if edit[1] % 1 or _edit_parameters(edit)[1] % 1}
        extended_parts = {key[0] for key, edit in active_edits if edit[1] > 2 or _edit_parameters(edit)[1] > 0}
        fractional_mask = sum(1 << i for i, part in enumerate(PARTS) if part in fractional_parts)
        extended_mask = sum(1 << i for i, part in enumerate(PARTS) if part in extended_parts)
        route = hollow_voxel_mask, fractional_mask, mixed_mask, extended_mask
        if voxel_mask:
            for part in PARTS:
                if self.modes[part] in VOXEL_MODES:
                    for face in FACES:
                        swapped = self.is_swapped_face(part, face)
                        rect = x0, y0, x1, y1 = face_rect(part, face, self.slim, not swapped)
                        if swapped or part not in self.mixed_overlays:
                            image.paste((0, 0, 0, 0), rect)
                            continue
                        for y in range(y0, y1):
                            for x in range(x0, x1):
                                # Clear old hidden descriptors before writing the
                                # working edits on a shared artwork layer.
                                if _decode_edit(image.getpixel((x, y)), fractional=True, extended=True,
                                                face_routing=previous_faces is not None):
                                    image.putpixel((x, y), (0, 0, 0, 0))
            for key, edit in active_edits:
                part, face, x, y = key
                swapped = self.is_swapped_face(part, face)
                x0, y0, _, _ = face_rect(part, face, self.slim, not swapped)
                operation, depth = edit[:2]
                option, gap, animated, original_color, reach_axes = _edit_parameters(edit)
                r, b = EDIT_MARKERS[operation, option]
                if reach_axes != REACH_ALL:
                    r += reach_axes*16
                rgba = (r+int(gap*8), int(depth*16), b-(128 if original_color else 64 if animated else 0), 0)
                raw = self._raw_edits.get(key)
                if raw is not None and _decode_edit((*raw[:3], 0), part in fractional_parts, part in extended_parts,
                                                    face_routing=face_routing) == edit:
                    rgba = (*raw[:3], 0)
                image.putpixel((x0+x, y0+y), rgba)
        # A descriptor in an ordinary layer remains hidden artwork data. Only
        # the active voxel part consumes its overlay, and explicit edit removal
        # must not resurrect a descriptor which the user erased.
        for key, rgba in self._raw_edits.items():
            part, face, x, y = key
            width, height = face_size(part, face, self.slim)
            from_base = previous_faces is not None and previous_faces[PARTS.index(part)] & (1 << FACES.index(face))
            if (not from_base and self.modes[part] not in VOXEL_MODES and self.edits.get(key) == self._raw_semantics[key]
                    and 0 <= x < width and 0 <= y < height):
                x0, y0, _, _ = face_rect(part, face, self.slim, True)
                if image.getpixel((x0+x, y0+y)) == (0, 0, 0, 0):
                    image.putpixel((x0+x, y0+y), rgba)
        if face_routing:
            for index, point in enumerate(FACE_ROUTES):
                image.putpixel(point, (*(mask*4 for mask in face_masks[index*3:index*3+3]), 255))
            image.putpixel(FACE_ROUTE_TAG, FACE_ROUTE_SIGNATURE)
        elif previous_faces is not None:
            for point in (*FACE_ROUTES, FACE_ROUTE_TAG):
                image.putpixel(point, (0, 0, 0, 0))
        previous_route = _active_voxel_route(original)
        if (self._settings() == self._initial_settings and self._loaded_flags is not None and route == previous_route
                and (not face_routing or _voxel_part_route(original) is not None)):
            # Color and operation edits need not rewrite a valid legacy header.
            return image
        flags = (1 if inverse_mask else 0) | (2 if voxel_mask else 0)
        flags |= (4 if self.checker else 0) | (8 if self.pulse else 0) | (16 if self.slim else 0)
        if inverse_mask or voxel_mask or any(artwork_route) or self.checker or self.pulse or self.has_geometry_metadata:
            flags |= 32
            image.putpixel(SELECTOR, (52, 68, flags*4, 255))
            image.putpixel(ROUTE, (inverse_mask*4, voxel_mask*4, 208, 255))
            image.putpixel(LAYER_ROUTE, (base_mask*4, outer_mask*4, 212, 255))
            if any(artwork_route):
                image.putpixel(ARTWORK_ROUTE, (artwork_route[0]*4, artwork_route[1]*4, ARTWORK_ROUTE_TAG, 255))
            elif _routing_masks(image, ARTWORK_ROUTE, ARTWORK_ROUTE_TAG) is not None:
                image.putpixel(ARTWORK_ROUTE, (0, 0, 0, 0))
            if any(route[:2]) or (voxel_mask and _routing_masks(image, VOXEL_ROUTE, 224) is not None):
                image.putpixel(VOXEL_ROUTE, (hollow_voxel_mask*4, fractional_mask*4, 224, 255))
            if any(route[2:]) or any(previous_route[2:]):
                image.putpixel(EXTENSION_ROUTE, (mixed_mask*4, extended_mask*4, 228, 255))
        return image

    def export_png_bytes(self) -> bytes:
        stream = io.BytesIO()
        self.export_rgba().save(stream, format="PNG", optimize=False)
        return stream.getvalue()

    def _check_source_destination(self, path, allow_source_overwrite=False):
        if self.source_path and Path(path).resolve() == self.source_path.resolve() and not allow_source_overwrite:
            raise ValueError("Choose a new filename so the imported skin stays untouched.")

    def export_png(self, path: str | Path, *, allow_source_overwrite=False) -> None:
        self._check_source_destination(path, allow_source_overwrite)
        _atomic_write(path, self.export_png_bytes())

    def occupancy(self, part: str, *, outer: bool = False) -> set[VoxelCell]:
        return self.voxel_shape(part, outer=outer)[0]

    def voxel_subdivision(self, part: str) -> int:
        if self.modes[part] in VOXEL_MODES and any(
                edit[1] % 1 or _edit_parameters(edit)[1] % 1 for _, edit in self.valid_edits(part)):
            return 2
        return 1

    def extrusion_contributors(self, part: str, cell: VoxelCell, size: VoxelCell,
                               subdivision: int, sides: tuple[str, ...], *, outer: bool = False) -> tuple[str, ...]:
        """Find the sources that actually occupy an exterior edge or corner."""
        if len(sides) < 2:
            return sides
        x, y, z = cell
        w, h, d = size
        distances = dict(zip(FACES, (-z, z-d+1, -x, x-w+1, -y, y-h+1)))
        joined, reaches = [], []
        for face in sides:
            if self.is_swapped_face(part, face) != outer:
                continue
            edit = self.operation(part, face, *voxel_face_pixel(cell, size, face, subdivision))
            if not edit or edit[0] != "extrude":
                continue
            option, gap, _, _, reach_axes = _edit_parameters(edit)
            if option not in WRAP_OPTIONS:
                continue
            start, thickness = int(gap*subdivision), int(edit[1]*subdivision)
            if not start < distances[face] <= start+thickness:
                continue
            tangents = tuple(side for side in sides if side != face)
            if option in REACH_OPTIONS:
                direction = (REACH_DIAGONAL if len(tangents) == 2 else
                             REACH_U if FACE_AXES[tangents[0]] == FACE_U_AXES[face] else REACH_V)
                if not reach_axes & direction:
                    continue
                if all(distances[side] <= thickness for side in tangents):
                    reaches.append(face)
            joined.append(face)
        return tuple(joined if len(joined) == len(sides) else reaches)

    def voxel_shape(self, part: str, *, outer: bool = False) -> tuple[set[VoxelCell], dict[VoxelCell, tuple[str, str | None]]]:
        """Return solid cells and cut ownership in the part's voxel grid."""
        subdivision = self.voxel_subdivision(part)
        size = w, h, d = tuple(span*subdivision for span in part_size(part, self.slim))
        cells = {(x, y, z) for x in range(w) for y in range(h) for z in range(d)}
        if self.modes[part] not in VOXEL_MODES:
            return cells, {}
        additions = set()
        removals = {}
        reach = 0
        face_depths = dict(zip(FACES, (d, d, w, w, h, h)))
        for (_, face, u, v), edit in sorted(self.valid_edits(part), key=lambda item: FACES.index(item[0][1])):
            if self.is_swapped_face(part, face) != outer:
                continue
            operation, depth = edit[:2]
            option, gap, _, _, _ = _edit_parameters(edit)
            start, end = int(gap*subdivision), int((gap+depth)*subdivision)
            if option in WRAP_OPTIONS:
                reach = max(reach, end)
            if operation == "chisel":
                end = min(end, face_depths[face])
            for step in range(start, end):
                layer = step if operation == "chisel" else -1-step
                for col in range(u*subdivision, (u+1)*subdivision):
                    for row in range(v*subdivision, (v+1)*subdivision):
                        cell = {"front": (col, row, layer), "back": (w-1-col, row, d-1-layer),
                                "right": (layer, row, d-1-col), "left": (w-1-layer, row, col),
                                "top": (col, layer, d-1-row), "bottom": (col, h-1-layer, row)}[face]
                        if operation == "chisel":
                            removals.setdefault(cell, (face, option))
                        else:
                            additions.add(cell)
        if reach:
            for x in range(-reach, w+reach):
                for y in range(-reach, h+reach):
                    for z in range(-reach, d+reach):
                        cell = (x, y, z)
                        sides = outside_faces(cell, size)
                        if len(sides) >= 2 and self.extrusion_contributors(
                                part, cell, size, subdivision, sides, outer=outer):
                            additions.add(cell)
        cells.difference_update(removals)
        cells.update(additions)
        return cells, removals

    def to_project(self) -> dict:
        return {"format": PROJECT_FORMAT, "version": PROJECT_VERSION,
                "source_name": self.source_name,
                "source_path": str(self.source_path) if self.source_path else None,
                "rgba": base64.b64encode(self.rgba.tobytes()).decode(),
                "original_rgba": base64.b64encode(self.original_rgba).decode(),
                **self._settings(),
                "edits": [[*key, *value] for key, value in sorted(self.edits.items())],
                "raw_edits": [[*key, *rgba, *self._raw_semantics[key]]
                              for key, rgba in sorted(self._raw_edits.items())],
                "loaded_flags": self._loaded_flags,
                "initial_settings": copy.deepcopy(self._initial_settings),
                "import_signature": self._import_signature}

    @classmethod
    def from_project(cls, data: dict) -> "Document":
        if (not isinstance(data, dict) or data.get("format") != PROJECT_FORMAT or
                type(data.get("version")) is not int or not 1 <= data["version"] <= PROJECT_VERSION):
            raise ValueError("This is not a supported 3dskins editor project.")
        version = data["version"]
        def rgba_bytes(name):
            try:
                result = base64.b64decode(data[name], validate=True)
            except (KeyError, ValueError, TypeError) as error:
                raise ValueError(f"Project {name} data is invalid.") from error
            if len(result) != RGBA_LENGTH:
                raise ValueError(f"Project {name} data must contain a 64×64 RGBA image.")
            return result
        original, working = rgba_bytes("original_rgba"), rgba_bytes("rgba")
        original_image = Image.frombytes("RGBA", (64, 64), original)
        result = cls(original_image,
                     str(data.get("source_name") or "Untitled.png"), data.get("source_path"))
        original_signature = result._import_signature
        original_swaps = result.swapped_faces
        original_face_routing = version >= 6 and _face_route_masks(original_image) is not None
        result.rgba = Image.frombytes("RGBA", (64, 64), working)
        result.original_rgba = original
        for name in ("slim", "checker", "pulse"):
            if not isinstance(data.get(name), bool):
                raise ValueError(f"Project {name} setting is invalid.")
            setattr(result, name, data[name])
        modes = data.get("modes")
        if not isinstance(modes, dict) or set(modes) != set(PARTS) or any(v not in MODES for v in modes.values()):
            raise ValueError("Project body-part modes are invalid.")
        result.modes = dict(modes)
        def hollow_layers(values):
            if (not isinstance(values, dict) or set(values) != set(PARTS) or
                    any(not isinstance(pair, (list, tuple)) or len(pair) != 2 or
                        any(type(value) is not bool for value in pair) for pair in values.values())):
                raise ValueError("Project hollow layer selections are invalid.")
            return {part: tuple(values[part]) for part in PARTS}
        result.hollow_layers = (hollow_layers(data.get("hollow_layers")) if version >= 2 else
                                {part: (True, True) for part in PARTS})
        def mixed_overlays(values):
            if (not isinstance(values, (list, tuple)) or any(part not in PARTS for part in values)
                    or len(set(values)) != len(values)):
                raise ValueError("Project mixed outer selections are invalid.")
            return set(values)
        result.mixed_overlays = mixed_overlays(data.get("mixed_overlays")) if version >= 5 else set()
        def artwork_layers(settings, name):
            if version < 7:
                return set()
            values = settings.get(name)
            if (not isinstance(values, (list, tuple)) or any(part not in PARTS for part in values)
                    or len(set(values)) != len(values)):
                raise ValueError("Project layer artwork selections are invalid.")
            return set(values)
        result.outer_on_base = artwork_layers(data, "outer_on_base")
        result.base_on_outer = artwork_layers(data, "base_on_outer")
        def swapped_faces(values):
            if (not isinstance(values, (list, tuple)) or
                    any(not isinstance(pair, (list, tuple)) or len(pair) != 2 or
                        pair[0] not in PARTS or pair[1] not in FACES for pair in values)):
                raise ValueError("Project voxel face layer selections are invalid.")
            selected = {tuple(pair) for pair in values}
            if len(selected) != len(values):
                raise ValueError("Project voxel face layer selections are invalid.")
            return selected
        result.swapped_faces = swapped_faces(data.get("swapped_faces")) if version >= 6 else set()
        result.edits = {}
        def edit_key(values):
            if len(values) < 4:
                raise ValueError("Project edit record is invalid.")
            part, face, x, y = values[:4]
            _part(part); _face(face)
            # Wide dimensions retain dormant U=3 pixels in slim projects.
            width, height = face_size(part, face, False)
            if type(x) is not int or type(y) is not int or not (0 <= x < width and 0 <= y < height):
                raise ValueError("Project edit coordinates are invalid.")
            return part, face, x, y
        edit_lengths = (6, 7, 9) if version >= 5 else (6, 7) if version >= 3 else (6,)
        if version >= 6:
            edit_lengths += (10,)
        if version >= 7:
            edit_lengths += (11,)
        supported_depths = DEPTHS if version >= 5 else DEPTHS[:4] if version >= 4 else (1, 2)
        supported_depth_types = (int, float) if version >= 4 else (int,)
        for record in data.get("edits", []):
            if not isinstance(record, (list, tuple)) or len(record) not in edit_lengths:
                raise ValueError("Project edit record is invalid.")
            key = edit_key(record)
            operation, depth = record[4:6]
            option = record[6] if len(record) >= 7 else None
            gap, animated = record[7:9] if len(record) >= 9 else (0, False)
            original_color = record[9] if len(record) >= 10 else False
            reach_axes = record[10] if len(record) == 11 else REACH_ALL
            if (not isinstance(operation, str) or type(depth) not in supported_depth_types or depth not in supported_depths
                    or (option is not None and not isinstance(option, str)) or (len(record) == 7 and option is None)
                    or (operation, option) not in EDIT_MARKERS or type(gap) not in (int, float)
                    or gap not in GAPS or type(animated) is not bool or type(original_color) is not bool
                    or (original_color and not animated) or (len(record) == 10 and not original_color)
                    or (len(record) == 11 and (option not in REACH_OPTIONS or
                                               type(reach_axes) is not int or not 1 <= reach_axes < REACH_ALL))
                    or (version < 6 and option in REACH_OPTIONS)):
                raise ValueError("Project edit operation is invalid.")
            result.edits[key] = _edit(operation, depth, option, gap, animated, original_color, reach_axes)
        result._raw_edits, result._raw_semantics = {}, {}
        raw_lengths = tuple(length+4 for length in edit_lengths)
        _, original_fractional_mask, _, original_extended_mask = _active_voxel_route(original_image)
        if version < 4:
            original_fractional_mask = 0
        if version < 5:
            original_extended_mask = 0
        for record in data.get("raw_edits", []):
            if not isinstance(record, (list, tuple)) or len(record) not in raw_lengths:
                raise ValueError("Project original edit record is invalid.")
            key = edit_key(record)
            rgba, semantic = tuple(record[4:8]), tuple(record[8:])
            bit = 1 << PARTS.index(key[0])
            fractional, extended = bool(original_fractional_mask & bit), bool(original_extended_mask & bit)
            if (any(type(v) is not int or not 0 <= v <= 255 for v in rgba)
                    or _decode_edit(rgba, fractional, extended, face_routing=original_face_routing,
                                    swapped=key[:2] in original_swaps) != semantic):
                raise ValueError("Project original edit pixels are invalid.")
            result._raw_edits[key], result._raw_semantics[key] = rgba, semantic
        loaded_flags = data.get("loaded_flags")
        if loaded_flags is not None and (type(loaded_flags) is not int or not 0 <= loaded_flags <= 63):
            raise ValueError("Project original selector is invalid.")
        result._loaded_flags = loaded_flags
        initial = data.get("initial_settings")
        if (not isinstance(initial, dict) or
                any(type(initial.get(name)) is not bool for name in ("slim", "checker", "pulse")) or
                not isinstance(initial.get("modes"), dict) or set(initial["modes"]) != set(PARTS) or
                any(mode not in MODES for mode in initial["modes"].values())):
            raise ValueError("Project original settings are invalid.")
        result._initial_settings = copy.deepcopy(initial)
        result._initial_settings["hollow_layers"] = (hollow_layers(initial.get("hollow_layers"))
                                                     if version >= 2 else
                                                     {part: (True, True) for part in PARTS})
        initial_overlays = mixed_overlays(initial.get("mixed_overlays")) if version >= 5 else set()
        result._initial_settings["mixed_overlays"] = [part for part in PARTS if part in initial_overlays]
        initial_swaps = swapped_faces(initial.get("swapped_faces")) if version >= 6 else set()
        result._initial_settings["swapped_faces"] = [list(pair) for pair in sorted(initial_swaps)]
        for name in ("outer_on_base", "base_on_outer"):
            initial_artwork = artwork_layers(initial, name)
            result._initial_settings[name] = [part for part in PARTS if part in initial_artwork]
        signature = data.get("import_signature")
        if not isinstance(signature, str) or len(signature) != 64 or any(c not in "0123456789abcdef" for c in signature):
            raise ValueError("Project original image signature is invalid.")
        if version == 1:
            # The v1 hash did not include layer preferences. Rebase an unchanged
            # snapshot onto its v2 hash so lossless PNG export still returns the
            # embedded original. Edited snapshots retain the original baseline.
            result._import_signature = (result._signature() if result._signature(legacy=True) == signature
                                         else original_signature)
        else:
            result._import_signature = signature
        return result

    def save_project(self, path: str | Path) -> None:
        self._check_source_destination(path)
        payload = json.dumps(self.to_project(), indent=2, ensure_ascii=False).encode("utf-8") + b"\n"
        _atomic_write(path, payload)
        self.project_path = Path(path).resolve()

    @classmethod
    def load_project(cls, path: str | Path) -> "Document":
        path = Path(path)
        if path.stat().st_size > 2_000_000:
            raise ValueError("This project is too large to be a 64×64 skin project.")
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise ValueError("This project file is not readable JSON.") from error
        result = cls.from_project(data)
        result.project_path = path.resolve()
        return result
