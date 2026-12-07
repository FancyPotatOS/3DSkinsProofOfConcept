"""Data-loss and shader-contract checks for the desktop editor.

Run from the pack folder: python -m unittest editor.test_model -v
All written test files live in temporary subdirectories of tests/output/editor.
The supplied skins are opened read-only and are never regenerated here.
"""
from __future__ import annotations

import base64
import copy
import hashlib
import io
import itertools
import json
from pathlib import Path
import sys
import tempfile
import unittest

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from editor.model import (ARTWORK_ROUTE, Document, EXTENSION_ROUTE, FACE_ROUTES, FACE_ROUTE_SIGNATURE, FACE_ROUTE_TAG,
                          FACES, PARTS, PROJECT_VERSION, REACH_DIAGONAL, REACH_U, REACH_V, VOXEL_ROUTE,
                          face_rect, face_size, part_size)


def png_bytes(image):
    stream = io.BytesIO()
    image.save(stream, format="PNG")
    return stream.getvalue()


def patterned_image(vese=False):
    """Include opaque artwork and nonzero RGB beneath fully transparent pixels."""
    image = Image.new("RGBA", (64, 64))
    for y in range(64):
        for x in range(64):
            image.putpixel((x, y), ((x*7+y*3)%256, (x*11+y*5)%256,
                                    (x*13+y*17)%256, 0 if (x+y)%3 else 255))
    image.putpixel((1, 0), (11, 22, 33, 44))  # Deliberately unmarked.
    image.putpixel((0, 0), (68, 113, 67, 255) if vese else (21, 32, 43, 255))
    return image


def document(vese=False):
    return Document.from_png_bytes(png_bytes(patterned_image(vese)), "fixture.png")


def rect_pixels(rect):
    x0, y0, x1, y1 = rect
    return {(x, y) for y in range(y0, y1) for x in range(x0, x1)}


def layer_pixels(slim, outer):
    return set().union(*(rect_pixels(face_rect(part, face, slim, outer=outer))
                         for part in PARTS for face in FACES))


def part_layer_pixels(part, slim=False, outer=True):
    return set().union(*(rect_pixels(face_rect(part, face, slim, outer=outer)) for face in FACES))


def v1_project(doc, import_signature):
    """Produce the old persisted schema, including its original hash format."""
    result = doc.to_project()
    result["version"] = 1
    result.pop("hollow_layers")
    result["initial_settings"].pop("hollow_layers")
    result["import_signature"] = import_signature
    return result


def base_cells(size):
    return set(itertools.product(*(range(n) for n in size)))


def physical_column(face, u, v, depth, size, extrude):
    """Independent model-space specification of each surface column.

    This does not use the editor's UV-to-cell or occupancy implementation.
    Local axes run right, down, inward from the original front surface.
    """
    w, h, d = size
    if face == "front":
        return {(u, v, -1-i if extrude else i) for i in range(depth)}
    if face == "back":
        return {(w-1-u, v, d+i if extrude else d-1-i) for i in range(depth)}
    if face == "right":
        return {(-1-i if extrude else i, v, d-1-u) for i in range(depth)}
    if face == "left":
        return {(w+i if extrude else w-1-i, v, u) for i in range(depth)}
    if face == "top":
        return {(u, -1-i if extrude else i, d-1-v) for i in range(depth)}
    if face == "bottom":
        return {(u, h+i if extrude else h-1-i, v) for i in range(depth)}
    raise AssertionError(face)


class EditorModelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.output = ROOT/"tests/output/editor"
        cls.output.mkdir(parents=True, exist_ok=True)

    def temporary(self):
        temporary = tempfile.TemporaryDirectory(prefix="model-", dir=self.output)
        self.addCleanup(temporary.cleanup)
        return Path(temporary.name)

    def test_shader_atlas_known_coordinates_and_slim_arms(self):
        self.assertEqual(tuple(PARTS), ("head", "body", "right_arm", "right_leg", "left_arm", "left_leg"))
        self.assertEqual(face_rect("head", "front", False), (8, 8, 16, 16))
        self.assertEqual(face_rect("head", "front", False, outer=True), (40, 8, 48, 16))
        self.assertEqual(face_rect("body", "front", False), (20, 20, 28, 32))
        self.assertEqual(face_rect("body", "front", False, outer=True), (20, 36, 28, 48))
        self.assertEqual(face_rect("right_arm", "front", False), (44, 20, 48, 32))
        self.assertEqual(face_rect("right_arm", "front", True), (44, 20, 47, 32))
        self.assertEqual(face_rect("left_arm", "back", True), (43, 52, 46, 64))
        self.assertEqual(part_size("right_arm", True), (3, 12, 4))
        self.assertEqual(part_size("left_leg", True), (4, 12, 4))

    def test_unmarked_no_edit_export_keeps_every_rgba_byte(self):
        image = patterned_image()
        doc = Document.from_png_bytes(png_bytes(image), "unmarked.png")
        self.assertEqual(doc.export_rgba().tobytes(), image.tobytes())
        self.assertTrue(all(mode == "normal" for mode in doc.modes.values()))

    def test_no_edit_vese_skin_keeps_invisible_rgb_and_tables(self):
        image = patterned_image(vese=True)
        doc = Document.from_png_bytes(png_bytes(image), "vese.png")
        self.assertTrue(doc.has_vese)
        self.assertEqual(doc.export_rgba().tobytes(), image.tobytes())

    def test_voxel_export_preserves_base_artwork_and_reserved_metadata(self):
        doc = document(vese=True)
        before = doc.rgba.copy()
        doc.paint("head", "front", 2, 3, "chisel", 2)
        result = doc.export_rgba()
        for point in layer_pixels(False, False):
            self.assertEqual(result.getpixel(point), before.getpixel(point), point)
        reservations = ((0, 0, 8, 8), (24, 0, 40, 8), (56, 0, 64, 8),
                        (56, 32, 64, 40), (56, 40, 64, 48))
        for rect in reservations:
            for point in rect_pixels(rect)-{(1, 0)}:
                self.assertEqual(result.getpixel(point), before.getpixel(point), point)
        outer = part_layer_pixels("head")
        self.assertTrue(all(result.getpixel(point)[3] == 0 for point in outer))
        self.assertEqual(result.getpixel((42, 11)), (64, 32, 196, 0))
        self.assertEqual(sum(result.getpixel(p) != (0, 0, 0, 0) for p in outer), 1)
        for part in PARTS[1:]:
            for point in part_layer_pixels(part):
                self.assertEqual(result.getpixel(point), before.getpixel(point), point)

    def test_voxel_options_round_trip_as_transparent_edit_data(self):
        doc = document(vese=True)
        expected = ((None, 'chisel', (64, 32, 196, 0)),
                    ('adjacent', 'chisel', (64, 32, 200, 0)),
                    ('removed', 'chisel', (64, 32, 204, 0)),
                    ('wrap', 'extrude', (128, 32, 208, 0)))
        for x, (option, operation, _) in enumerate(expected):
            doc.paint('head', 'front', x, 0, operation, 2, option=option)
        result = doc.export_rgba()
        for x, (_, _, rgba) in enumerate(expected):
            self.assertEqual(result.getpixel((40+x, 8)), rgba)
        imported = Document.from_png_bytes(png_bytes(result))
        self.assertEqual(imported.edits, doc.edits)
        restored = Document.from_project(json.loads(json.dumps(imported.to_project())))
        self.assertEqual(restored.edits, doc.edits)
        self.assertEqual(restored.export_rgba().tobytes(), result.tobytes())
        with self.assertRaises(ValueError):
            doc.paint('head', 'front', 0, 1, 'chisel', option='wrap')

    def test_fractional_and_hollow_voxel_metadata_round_trip(self):
        doc = document(vese=True)
        doc.set_mode('head', 'hollow_voxel')
        doc.paint('head', 'front', 0, 0, 'extrude', 0.5, option='adjacent')
        doc.paint('head', 'front', 1, 0, 'extrude', 1.5, option='wrap_adjacent')
        doc.paint('head', 'front', 2, 0, 'chisel', 1.5, option='removed')
        doc.paint('right_arm', 'front', 0, 0, 'extrude', 1)
        image = doc.export_rgba()
        self.assertEqual(image.getpixel((1, 0)), (52, 68, 136, 255))
        self.assertEqual(image.getpixel(VOXEL_ROUTE), (4, 4, 224, 255))
        self.assertEqual(image.getpixel((40, 8)), (128, 8, 212, 0))
        self.assertEqual(image.getpixel((41, 8)), (128, 24, 216, 0))
        self.assertEqual(image.getpixel((42, 8)), (64, 24, 204, 0))
        imported = Document.from_png_bytes(png_bytes(image))
        restored = Document.from_project(json.loads(json.dumps(imported.to_project())))
        self.assertEqual(restored.modes, doc.modes)
        self.assertEqual(restored.edits, doc.edits)
        self.assertEqual(restored.export_rgba().tobytes(), image.tobytes())
        self.assertEqual(restored.counts('head')['inactive'], 0)
        with self.assertRaisesRegex(ValueError, 'outer layer stores voxel'):
            restored.paint_color('head', 'front', 0, 0, '#003366', outer=True)

    def test_extended_depth_gap_and_animation_metadata_round_trip(self):
        doc = Document.blank()
        doc.paint('head', 'front', 0, 0, 'extrude', 4, option='wrap_adjacent_pixel', gap=1.5, animated=True)
        doc.paint('head', 'front', 1, 0, 'chisel', 3.5, option='adjacent', gap=.5)
        doc.paint('body', 'front', 0, 0, 'chisel', 3, animated=True)
        doc.paint('right_arm', 'front', 0, 0, 'extrude', 2, option='adjacent_pixel')
        image = doc.export_rgba()
        self.assertEqual(image.getpixel(EXTENSION_ROUTE), (0, 12, 228, 255))
        self.assertEqual(image.getpixel(VOXEL_ROUTE), (0, 4, 224, 255))
        self.assertEqual(image.getpixel((40, 8)), (140, 64, 160, 0))
        self.assertEqual(image.getpixel((41, 8)), (68, 56, 200, 0))
        self.assertEqual(image.getpixel((20, 36)), (64, 48, 132, 0))
        self.assertEqual(image.getpixel((44, 36)), (128, 32, 220, 0))
        imported = Document.from_png_bytes(png_bytes(image))
        restored = Document.from_project(json.loads(json.dumps(imported.to_project())))
        self.assertEqual(imported.edits, doc.edits)
        self.assertEqual(restored.edits, doc.edits)
        self.assertEqual(restored.export_rgba().tobytes(), image.tobytes())
        for part, face, x, y in tuple(restored.edits):
            if part != 'right_arm':
                restored.paint(part, face, x, y, 'erase')
        self.assertEqual(restored.export_rgba().getpixel(EXTENSION_ROUTE), (0, 0, 228, 255))

    def test_gaps_intersect_only_where_wrapped_bands_overlap_and_chisel_clips(self):
        doc = Document.blank()
        doc.paint('head', 'front', 0, 3, 'extrude', 4, option='wrap', gap=1.5)
        doc.paint('head', 'right', 7, 3, 'extrude', 1, option='wrap_adjacent_pixel', gap=.5)
        occupied = doc.occupancy('head')
        self.assertTrue({(0, 6, z) for z in range(-11, -3)} <= occupied)
        self.assertNotIn((0, 6, -12), occupied)
        self.assertIn((-2, 6, -4), occupied)
        self.assertIn((-3, 7, -11), occupied)
        self.assertNotIn((-1, 6, -4), occupied)
        self.assertNotIn((-2, 6, -3), occupied)

        doc.paint('body', 'front', 2, 3, 'chisel', 4, gap=1.5)
        occupied, cuts = doc.voxel_shape('body')
        self.assertTrue({(4, 6, z) for z in range(3)} <= occupied)
        self.assertTrue({(4, 6, z) for z in range(3, 8)} <= cuts.keys())
        self.assertNotIn((4, 6, 8), cuts)

    def test_enabling_fractional_depth_preserves_legacy_noncanonical_edits(self):
        doc = document()
        doc.paint('head', 'front', 2, 3, 'extrude', 2)
        doc.paint('right_arm', 'front', 0, 0, 'chisel', 2)
        image = doc.export_rgba()
        image.putpixel((42, 11), (128, 24, 196, 0))
        arm = face_rect('right_arm', 'front', outer=True)[:2]
        image.putpixel(arm, (64, 24, 196, 0))
        imported = Document.from_png_bytes(png_bytes(image))
        imported.paint('head', 'front', 2, 4, 'chisel', .5)
        converted = imported.export_rgba()
        self.assertEqual(converted.getpixel(VOXEL_ROUTE), (0, 4, 224, 255))
        self.assertEqual(converted.getpixel((42, 11)), (128, 32, 196, 0))
        self.assertEqual(converted.getpixel(arm), (64, 24, 196, 0))
        reloaded = Document.from_png_bytes(png_bytes(converted))
        reloaded.paint('head', 'front', 2, 4, 'erase')
        self.assertEqual(reloaded.export_rgba().getpixel(VOXEL_ROUTE), (0, 0, 224, 255))

    def test_fractional_columns_and_wrapped_edge_use_same_grid(self):
        doc = document()
        doc.paint('head', 'front', 0, 3, 'extrude', 1.5, option='wrap_adjacent')
        doc.paint('head', 'right', 7, 3, 'extrude', .5, option='wrap')
        doc.paint('head', 'back', 2, 4, 'chisel', 1.5)
        self.assertEqual(doc.voxel_subdivision('head'), 2)
        occupied, cuts = doc.voxel_shape('head')
        self.assertIn((-1, 6, -3), occupied)
        self.assertIn((-1, 7, -3), occupied)
        self.assertNotIn((-2, 6, -3), occupied)
        self.assertNotIn((-1, 6, -4), occupied)
        self.assertTrue({(x, y, z) for x in (10, 11) for y in (8, 9) for z in (13, 14, 15)} <= cuts.keys())
        self.assertIn((10, 8, 12), occupied)

    def test_per_part_route_matches_shader_custom_example(self):
        doc = document()
        doc.set_mode("body", "hollow")
        for part in ("head", "right_arm", "left_arm"):
            doc.set_mode(part, "voxel")
        image = doc.export_rgba()
        self.assertEqual(image.getpixel((1, 0)), (52, 68, 140, 255))
        self.assertEqual(image.getpixel((56, 16)), (8, 84, 208, 255))
        self.assertEqual(image.getpixel((57, 16)), (8, 8, 212, 255))
        loaded = Document.from_png_bytes(png_bytes(image), "roundtrip.png")
        self.assertEqual(loaded.modes, doc.modes)
        self.assertFalse(loaded.slim)
        doc.slim = True
        self.assertEqual(doc.export_rgba().getpixel((1, 0)), (52, 68, 204, 255))

    def test_import_legacy_global_flags_and_invalid_route_fallback(self):
        for flags, expected in ((1|4|8, "hollow"), (1|2|32, "voxel")):
            with self.subTest(flags=flags):
                image = patterned_image()
                image.putpixel((1, 0), (52, 68, flags*4, 255))
                image.putpixel((56, 16), (8, 84, 207, 255))  # Invalid route signature.
                loaded = Document.from_png_bytes(png_bytes(image), "legacy.png")
                self.assertTrue(all(mode == expected for mode in loaded.modes.values()))
                self.assertEqual(loaded.checker, bool(flags & 4))
                self.assertEqual(loaded.pulse, bool(flags & 8))
                self.assertEqual(loaded.hollow_layers, {part: (True, True) for part in PARTS})

    def test_hollow_layer_selector_round_trips_all_three_choices(self):
        for base, outer in ((True, False), (False, True), (True, True)):
            with self.subTest(base=base, outer=outer):
                doc = document()
                self.assertTrue(doc.set_hollow_layers("body", base, outer))
                self.assertFalse(doc.set_hollow_layers("body", base, outer))
                image = doc.export_rgba()
                self.assertEqual(image.getpixel((1, 0)), (52, 68, 132, 255))
                self.assertEqual(image.getpixel((56, 16)), (8, 0, 208, 255))
                self.assertEqual(image.getpixel((57, 16)), (8 if base else 0, 8 if outer else 0, 212, 255))
                loaded = Document.from_png_bytes(png_bytes(image), "layers.png")
                self.assertEqual(loaded.modes, doc.modes)
                self.assertEqual(loaded.hollow_layers["body"], (base, outer))
                self.assertEqual(loaded.export_rgba().tobytes(), image.tobytes())

    def test_hollow_preferences_survive_mode_changes_and_project_json(self):
        doc = document()
        doc.set_hollow_layers("body", False, True)
        for mode in ("normal", "voxel", "hollow"):
            doc.set_mode("body", mode)
            self.assertEqual(doc.hollow_layers["body"], (False, True))
        doc.set_mode("body", "normal")
        restored = Document.from_project(json.loads(json.dumps(doc.to_project())))
        self.assertEqual(restored.hollow_layers["body"], (False, True))
        restored.set_mode("body", "hollow")
        self.assertEqual(restored.hollow_layers["body"], (False, True))
        restored.set_hollow_layers("body", False, False)
        self.assertEqual(restored.modes["body"], "normal")
        self.assertTrue(restored.set_mode("body", "hollow"))
        self.assertEqual(restored.hollow_layers["body"], (True, True))

    def test_layer_route_requires_valid_main_route_and_signature(self):
        for flags, route, layer, expected in (
                (33, (8, 0, 208, 255), (8, 0, 212, 255), (True, False)),
                (33, (8, 0, 208, 255), (8, 0, 211, 255), (True, True)),
                (33, (8, 0, 208, 255), (9, 0, 212, 255), (True, True)),
                (33, (8, 0, 207, 255), (8, 0, 212, 255), (True, True)),
                (1, (8, 0, 208, 255), (8, 0, 212, 255), (True, True))):
            with self.subTest(flags=flags, route=route, layer=layer):
                image = patterned_image()
                image.putpixel((1, 0), (52, 68, flags*4, 255))
                image.putpixel((56, 16), route)
                image.putpixel((57, 16), layer)
                doc = Document.from_png_bytes(png_bytes(image))
                self.assertEqual(doc.hollow_layers["body"], expected)
                self.assertEqual(doc.export_rgba().tobytes(), image.tobytes())

    def test_legacy_hollow_route_without_layer_record_keeps_both_layers(self):
        image = patterned_image()
        image.putpixel((1, 0), (52, 68, 132, 255))
        image.putpixel((56, 16), (8, 0, 208, 255))
        image.putpixel((57, 16), (0, 0, 0, 0))
        doc = Document.from_png_bytes(png_bytes(image))
        self.assertEqual(doc.modes["body"], "hollow")
        self.assertEqual(doc.hollow_layers["body"], (True, True))
        self.assertEqual(doc.export_rgba().tobytes(), image.tobytes())
        doc.paint_color("body", "front", 1, 2, (170, 50, 90))
        self.assertEqual(doc.export_rgba().getpixel((57, 16)), (0, 0, 0, 0))

    def test_voxel_part_preserves_other_normal_and_hollow_layer_rgba(self):
        image = patterned_image(vese=True)
        image.putpixel((1, 0), (52, 68, 132, 255))
        image.putpixel((56, 16), (8, 0, 208, 255))
        image.putpixel((57, 16), (0, 8, 212, 255))
        # Recognizable hidden descriptor bytes in an ordinary layer must also
        # remain intact when a different part consumes its own outer layer.
        image.putpixel((4, 36), (128, 24, 196, 0))
        doc = Document.from_png_bytes(png_bytes(image))
        doc.paint("head", "front", 1, 2, "extrude", 2)
        exported = doc.export_rgba()
        for part in PARTS[1:]:
            for point in part_layer_pixels(part):
                self.assertEqual(exported.getpixel(point), image.getpixel(point), (part, point))
        self.assertEqual(exported.getpixel((57, 16)), (0, 8, 212, 255))

    def test_partial_selector_is_not_misread_as_geometry(self):
        image = patterned_image()
        image.putpixel((1, 0), (52, 68, 5, 255))
        loaded = Document.from_png_bytes(png_bytes(image), "ordinary.png")
        self.assertTrue(all(mode == "normal" for mode in loaded.modes.values()))
        self.assertEqual(loaded.export_rgba().tobytes(), image.tobytes())

    def test_all_surface_edits_occupy_the_correct_physical_columns(self):
        for slim in (False, True):
            for part in ("head", "body", "right_arm", "left_arm"):
                size = part_size(part, slim)
                for face, depth, operation in itertools.product(FACES, (1, 2), ("chisel", "extrude")):
                    with self.subTest(slim=slim, part=part, face=face, depth=depth, operation=operation):
                        doc = document()
                        doc.slim = slim
                        # Interior coordinates keep this column distinct from adjoining faces.
                        doc.paint(part, face, 1, 2, operation, depth)
                        column = physical_column(face, 1, 2, depth, size, operation == "extrude")
                        expected = base_cells(size)
                        expected = expected | column if operation == "extrude" else expected-column
                        self.assertEqual(set(doc.occupancy(part)), expected)

    def test_wrapping_requires_matching_edge_pixels_and_depths(self):
        doc = Document.blank()
        doc.paint('head', 'front', 0, 0, 'extrude', 2, option='wrap')
        doc.paint('head', 'right', 7, 0, 'extrude', 1)
        self.assertNotIn((-1, 0, -2), doc.occupancy('head'))
        doc.paint('head', 'right', 7, 0, 'extrude', 1, option='wrap')
        edge = doc.occupancy('head')
        self.assertIn((-1, 0, -2), edge)
        self.assertNotIn((-2, 0, -2), edge)
        self.assertNotIn((-1, -1, -2), edge)
        doc.paint('head', 'top', 0, 7, 'extrude', 2, option='wrap')
        corner = doc.occupancy('head')
        self.assertIn((-1, -2, -2), corner)
        self.assertNotIn((-2, -2, -2), corner)
        self.assertNotIn((-1, 1, -2), corner)

    def test_wrapping_all_faces_makes_a_larger_solid_cuboid(self):
        for part, slim in (('head', False), ('left_arm', True)):
            with self.subTest(part=part, slim=slim):
                doc = Document.blank(slim=slim)
                for face in FACES:
                    width, height = face_size(part, face, slim)
                    for u in range(width):
                        for v in range(height):
                            doc.paint(part, face, u, v, 'extrude', 2, option='wrap')
                w, h, d = part_size(part, slim)
                expected = {(x, y, z) for x in range(-2, w+2) for y in range(-2, h+2) for z in range(-2, d+2)}
                self.assertEqual(doc.occupancy(part), expected)

    def test_erasing_operation_restores_solid_cells(self):
        doc = document()
        doc.paint("head", "front", 1, 2, "chisel", 2)
        self.assertNotEqual(set(doc.occupancy("head")), base_cells((8, 8, 8)))
        doc.paint("head", "front", 1, 2, "erase", 1)
        self.assertEqual(set(doc.occupancy("head")), base_cells((8, 8, 8)))
        self.assertNotIn(("head", "front", 1, 2), doc.edits)

    def test_switching_slim_layout_keeps_wide_only_edits_for_later(self):
        doc = document()
        doc.paint("right_arm", "front", 3, 4, "extrude", 2)
        doc.slim = True
        # It cannot leak into a neighbouring slim-arm face on export.
        small = doc.export_rgba()
        front = face_rect("right_arm", "front", True, outer=True)
        self.assertTrue(all(small.getpixel(p) == (0, 0, 0, 0) for p in rect_pixels(front)))
        self.assertIn(("right_arm", "front", 3, 4), doc.edits)
        doc.slim = False
        wide = doc.export_rgba()
        self.assertEqual(wide.getpixel((47, 40)), (128, 32, 196, 0))

    def test_png_round_trip_preserves_zero_alpha_operation_rgb(self):
        directory = self.temporary()
        doc = document(vese=True)
        doc.paint("head", "front", 2, 3, "extrude", 2)
        destination = directory/"export.png"
        doc.export_png(destination)
        with Image.open(destination) as saved:
            saved = saved.convert("RGBA")
            self.assertEqual(saved.getpixel((42, 11)), (128, 32, 196, 0))
            self.assertEqual(saved.tobytes(), doc.export_rgba().tobytes())
        imported = Document.load_png(destination)
        self.assertEqual(imported.edits[("head", "front", 2, 3)], ("extrude", 2))

    def test_valid_noncanonical_descriptor_bytes_round_trip(self):
        image = patterned_image()
        image.putpixel((1, 0), (52, 68, 8, 255))
        # G=24 maps to two cells in the shader; it is valid even though brushes
        # write the canonical depth*16 value. Import/export must not erase it.
        for point in layer_pixels(False, True):
            image.putpixel(point, (0, 0, 0, 0))
        image.putpixel((42, 11), (128, 24, 196, 0))
        doc = Document.from_png_bytes(png_bytes(image), "noncanonical.png")
        self.assertEqual(doc.edits[("head", "front", 2, 3)], ("extrude", 2))
        self.assertEqual(doc.export_rgba().getpixel((42, 11)), (128, 24, 196, 0))

    def test_vese_color_paint_preserves_program_bits_and_alpha(self):
        doc = document(vese=True)
        doc.rgba.putpixel((10, 11), (67, 130, 253, 173))
        doc.paint_color("head", "front", 2, 3, (205, 10, 80), preserve_vese_bits=True)
        self.assertEqual(doc.rgba.getpixel((10, 11)), (207, 10, 81, 173))
        self.assertEqual(doc.export_rgba().getpixel((0, 0)), (68, 113, 67, 255))

    def test_unmarked_color_paint_uses_exact_requested_color(self):
        doc = document()
        alpha = doc.rgba.getpixel((10, 11))[3]
        doc.paint_color("head", "front", 2, 3, (205, 10, 80), preserve_vese_bits=True)
        self.assertEqual(doc.rgba.getpixel((10, 11)), (205, 10, 80, alpha))

    def test_outer_artwork_paint_opacity_erase_and_vese_bits_round_trip(self):
        doc = document(vese=True)
        point = (22, 39)
        doc.rgba.putpixel(point, (67, 130, 253, 0))
        self.assertTrue(doc.paint_color("body", "front", 2, 3, (205, 10, 80), outer=True))
        self.assertEqual(doc.rgba.getpixel(point), (207, 10, 81, 255))
        doc.paint_color("body", "front", 2, 3, "#3C5064", outer=True, opacity=91)
        self.assertEqual(doc.rgba.getpixel(point), (63, 82, 101, 91))
        doc.set_hollow_layers("body", False, True)
        doc.paint("head", "front", 2, 3, "extrude", 1)
        loaded = Document.from_png_bytes(doc.export_png_bytes())
        self.assertEqual(loaded.rgba.getpixel(point), (63, 82, 101, 91))
        self.assertEqual(loaded.hollow_layers["body"], (False, True))
        self.assertTrue(loaded.erase_color("body", "front", 2, 3))
        self.assertEqual(loaded.rgba.getpixel(point), (63, 82, 101, 0))
        self.assertFalse(loaded.erase_color("body", "front", 2, 3))
        reloaded = Document.from_png_bytes(loaded.export_png_bytes())
        self.assertEqual(reloaded.rgba.getpixel(point), (63, 82, 101, 0))
        self.assertEqual(reloaded.rgba.getpixel((0, 0)), (68, 113, 67, 255))

    def test_voxel_outer_art_paint_is_rejected_without_losing_operations(self):
        doc = document()
        doc.paint("head", "front", 2, 3, "extrude", 2)
        before = copy.deepcopy(doc.to_project())
        for operation in (lambda: doc.paint_color("head", "front", 2, 3, (0, 0, 0), outer=True),
                          lambda: doc.erase_color("head", "front", 2, 3, outer=True)):
            with self.assertRaisesRegex(ValueError, "outer layer stores voxel"):
                operation()
            self.assertEqual(doc.to_project(), before)
        doc.paint_color("head", "front", 2, 3, (20, 40, 60))
        self.assertEqual(doc.operation("head", "front", 2, 3), ("extrude", 2))
        for opacity in (-1, 256, 0.5, True):
            with self.subTest(opacity=opacity), self.assertRaises(ValueError):
                doc.paint_color("body", "front", 2, 3, (20, 40, 60), outer=True, opacity=opacity)

    def test_mixed_outer_artwork_and_markers_share_a_voxel_part(self):
        doc = Document.blank()
        doc.set_mode('head', 'hollow_voxel')
        self.assertTrue(doc.set_mixed_overlay('head', True))
        self.assertFalse(doc.set_mixed_overlay('head', True))
        doc.set_mixed_overlay('body', True)
        doc.paint_color('head', 'front', 0, 0, (128, 16, 196), outer=True, opacity=19)
        doc.paint_color('head', 'front', 1, 0, (24, 48, 72), outer=True)
        doc.paint('head', 'front', 1, 0, 'extrude')
        image = doc.export_rgba()
        self.assertEqual(image.getpixel(EXTENSION_ROUTE), (4, 0, 228, 255))
        self.assertEqual(image.getpixel((40, 8)), (128, 16, 196, 19))
        self.assertEqual(image.getpixel((41, 8)), (128, 16, 196, 0))
        self.assertEqual(doc.rgba.getpixel((41, 8)), (24, 48, 72, 255))
        imported = Document.from_png_bytes(png_bytes(image))
        self.assertEqual(imported.mixed_overlays, {'head'})
        self.assertEqual(imported.edits, doc.edits)
        self.assertEqual(imported.export_rgba().tobytes(), image.tobytes())
        restored = Document.from_project(json.loads(json.dumps(doc.to_project())))
        self.assertEqual(restored.mixed_overlays, {'head', 'body'})
        self.assertTrue(restored.paint_color('head', 'front', 1, 0, (24, 48, 72), outer=True))
        self.assertIsNone(restored.operation('head', 'front', 1, 0))
        self.assertEqual(restored.export_rgba().getpixel((41, 8)), (24, 48, 72, 255))
        self.assertTrue(imported.set_mixed_overlay('head', False))
        self.assertEqual(imported.export_rgba().getpixel(EXTENSION_ROUTE), (0, 0, 228, 255))

    def test_swapped_faces_store_geometry_beneath_outer_artwork(self):
        doc = Document.blank()
        doc.set_mixed_overlay('head', True)
        self.assertTrue(doc.set_swapped_face('head', 'top', True))
        self.assertFalse(doc.set_swapped_face('head', 'top', True))
        self.assertTrue(doc.set_swapped_face('left_leg', 'front', True))
        self.assertEqual(doc.modes['head'], 'voxel')
        doc.paint('head', 'top', 2, 3, 'extrude', 2)
        doc.paint_color('head', 'top', 2, 3, (24, 48, 72), outer=True)
        doc.paint_color('head', 'front', 2, 3, (80, 120, 180), outer=True)
        doc.paint('head', 'back', 2, 3, 'chisel')
        image = doc.export_rgba()
        self.assertEqual(image.getpixel(FACE_ROUTE_TAG), FACE_ROUTE_SIGNATURE)
        self.assertEqual(image.getpixel(FACE_ROUTES[0]), (64, 0, 0, 255))
        self.assertEqual(image.getpixel(FACE_ROUTES[1]), (0, 0, 4, 255))
        self.assertEqual(image.getpixel((10, 3)), (128, 32, 196, 0))
        self.assertEqual(image.getpixel((42, 3)), (24, 48, 72, 255))
        self.assertEqual(image.getpixel((42, 11)), (80, 120, 180, 255))
        self.assertEqual(image.getpixel((58, 11)), (64, 16, 196, 0))
        for point in rect_pixels(face_rect('head', 'top')) - {(10, 3)}:
            self.assertEqual(image.getpixel(point), (0, 0, 0, 0))
        imported = Document.from_png_bytes(png_bytes(image))
        self.assertEqual(imported.swapped_faces, doc.swapped_faces)
        self.assertEqual(imported.edits, doc.edits)
        self.assertEqual(imported.rgba.getpixel((42, 3)), (24, 48, 72, 255))
        self.assertEqual(imported.export_rgba().tobytes(), image.tobytes())
        restored = Document.from_project(json.loads(json.dumps(doc.to_project())))
        restored.set_swapped_face('head', 'top', False)
        restored.set_mode('left_leg', 'normal')
        standard = restored.export_rgba()
        self.assertEqual(standard.getpixel((10, 3)), (102, 120, 143, 255))
        self.assertEqual(standard.getpixel((42, 3)), (128, 32, 196, 0))
        self.assertEqual(standard.getpixel(FACE_ROUTE_TAG), (0, 0, 0, 0))
        self.assertIn(('left_leg', 'front'), restored.swapped_faces)

    def test_swapped_base_metadata_accepts_client_normalized_alpha(self):
        doc = Document.blank()
        doc.set_swapped_face('head', 'front', True)
        doc.paint('head', 'front', 0, 0, 'extrude', 2)
        image = doc.export_rgba()
        for point in rect_pixels(face_rect('head', 'front')):
            color = image.getpixel(point)
            image.putpixel(point, (*color[:3], 255))
        opaque = Document.from_png_bytes(png_bytes(image))
        self.assertEqual(opaque.edits, doc.edits)
        restored = Document.from_project(json.loads(json.dumps(opaque.to_project())))
        self.assertEqual(restored.export_rgba().tobytes(), doc.export_rgba().tobytes())
        restored.paint('head', 'front', 1, 0, 'extrude', 2)
        updated = restored.export_rgba()
        self.assertTrue(all(updated.getpixel(point)[3] == 0 for point in rect_pixels(face_rect('head', 'front'))))
        self.assertEqual(updated.getpixel((8, 8)), (128, 32, 196, 0))

    def test_depth_only_and_reach_marker_preserve_old_animation_encoding(self):
        doc = document(vese=True)
        for x, original_color in enumerate((False, True)):
            doc.paint('head', 'front', x, 0, 'extrude', 4, option='reach_neighbor',
                      gap=1.5, animated=True, original_color=original_color)
        image = doc.export_rgba()
        self.assertEqual(image.getpixel(FACE_ROUTE_TAG), FACE_ROUTE_SIGNATURE)
        self.assertTrue(all(image.getpixel(point) == (0, 0, 0, 255) for point in FACE_ROUTES))
        self.assertEqual(image.getpixel((40, 8)), (140, 64, 172, 0))
        self.assertEqual(image.getpixel((41, 8)), (140, 64, 108, 0))
        imported = Document.from_png_bytes(png_bytes(image))
        restored = Document.from_project(json.loads(json.dumps(imported.to_project())))
        self.assertEqual(restored.edits, doc.edits)
        self.assertEqual(restored.export_rgba().tobytes(), image.tobytes())
        for x in range(2):
            self.assertTrue(imported.paint('head', 'front', x, 0, 'erase'))
        self.assertEqual(imported.export_rgba().getpixel(FACE_ROUTE_TAG), (0, 0, 0, 0))

    def test_one_sided_edit_upgrades_a_legacy_unrouted_voxel_header(self):
        image = Document.blank().export_rgba()
        image.putpixel((1, 0), (52, 68, 8, 255))
        image.putpixel((40, 8), (128, 16, 196, 0))
        doc = Document.from_png_bytes(png_bytes(image))
        self.assertEqual(doc.operation('head', 'front', 0, 0), ('extrude', 1))
        doc.paint('head', 'front', 0, 0, 'extrude', option='reach')
        exported = doc.export_rgba()
        self.assertEqual(exported.getpixel((1, 0)), (52, 68, 136, 255))
        self.assertEqual(exported.getpixel((56, 16)), (0, 252, 208, 255))
        self.assertEqual(exported.getpixel(FACE_ROUTE_TAG), FACE_ROUTE_SIGNATURE)
        self.assertEqual(Document.from_png_bytes(png_bytes(exported)).edits, doc.edits)

    def test_one_sided_reach_extends_from_edges_and_respects_gap_and_join(self):
        doc = Document.blank()
        doc.paint('head', 'front', 0, 0, 'extrude', 1.5, option='reach', gap=.5)
        doc.paint('head', 'front', 4, 2, 'extrude', 2, option='reach')
        occupied = doc.occupancy('head')
        self.assertIn((-3, -3, -4), occupied)
        self.assertNotIn((-4, -3, -4), occupied)
        self.assertNotIn((-1, -1, -1), occupied)
        self.assertNotIn((7, 4, -2), occupied)
        self.assertIn((8, 4, -2), occupied)
        doc = Document.blank()
        doc.paint('head', 'front', 0, 3, 'extrude', 1, option='reach')
        self.assertIn((-1, 3, -1), doc.occupancy('head'))
        self.assertNotIn((-2, 3, -1), doc.occupancy('head'))
        doc.paint('head', 'right', 7, 3, 'extrude', 2, option='wrap')
        self.assertIn((-2, 3, -1), doc.occupancy('head'))

    def test_reach_can_select_each_atlas_axis_and_diagonal_independently(self):
        expected_cells = {REACH_U: (-2, 0, -2), REACH_V: (0, -2, -2), REACH_DIAGONAL: (-2, -2, -2)}
        for mask in range(1, 8):
            with self.subTest(mask=mask):
                doc = Document.blank()
                doc.paint('head', 'front', 0, 0, 'extrude', 2, option='reach', reach_axes=mask)
                shape = doc.occupancy('head')
                self.assertIn((0, 0, -2), shape)
                for bit, cell in expected_cells.items():
                    self.assertEqual(cell in shape, bool(mask & bit))
                image = doc.export_rgba()
                self.assertEqual(image.getpixel((40, 8)), (128 if mask == 7 else 128+16*mask, 32, 228, 0))
                reopened = Document.from_png_bytes(png_bytes(image))
                restored = Document.from_project(json.loads(json.dumps(reopened.to_project())))
                self.assertEqual(restored.edits, doc.edits)
                self.assertEqual(restored.occupancy('head'), shape)
        # On the top chart, V is the depth axis rather than vertical.
        top = Document.blank()
        top.paint('head', 'top', 0, 0, 'extrude', 2.5, option='reach_neighbor',
                  gap=.5, animated=True, original_color=True, reach_axes=REACH_V)
        shape = top.occupancy('head')
        self.assertIn((0, -6, 20), shape)
        self.assertNotIn((-1, -6, 20), shape)
        self.assertNotIn((-1, -6, 15), shape)
        self.assertEqual(top.export_rgba().getpixel((40, 0)), (164, 40, 108, 0))

    def test_directional_reach_does_not_join_an_excluded_axis(self):
        doc = Document.blank()
        doc.paint('head', 'front', 0, 3, 'extrude', 2, option='reach', reach_axes=REACH_V)
        doc.paint('head', 'right', 7, 3, 'extrude', 2, option='wrap')
        self.assertNotIn((-1, 3, -1), doc.occupancy('head'))

    def test_swapped_edits_use_separate_sculpture_grids(self):
        doc = Document.blank()
        doc.set_swapped_face('head', 'front', True)
        doc.paint('head', 'front', 2, 3, 'extrude', 2)
        doc.paint('head', 'left', 2, 3, 'chisel', 2)
        base, base_cuts = doc.voxel_shape('head')
        outer, outer_cuts = doc.voxel_shape('head', outer=True)
        self.assertIn((2, 3, -2), outer)
        self.assertNotIn((2, 3, -2), base)
        self.assertNotIn((7, 3, 2), base)
        self.assertIn((7, 3, 2), outer)
        self.assertEqual(base_cuts[(7, 3, 2)], ('left', None))
        self.assertEqual(outer_cuts, {})

    def test_layer_artwork_flags_are_independent_and_preserve_png_artwork(self):
        doc = document(vese=True)
        doc.paint_color('body', 'front', 3, 4, (3, 43, 83), preserve_vese_bits=False)
        doc.paint_color('body', 'front', 3, 4, (55, 95, 155), preserve_vese_bits=False, outer=True)
        base_point = (23, 24)
        outer_point = (23, 40)
        self.assertTrue(doc.set_layer_artwork('body', 'base', True))
        self.assertFalse(doc.set_layer_artwork('body', 'base', True))
        self.assertTrue(doc.set_layer_artwork('head', 'outer', True))
        self.assertTrue(doc.layer_artwork_source_is_outer('body'))
        self.assertTrue(doc.layer_artwork_source_is_outer('body', outer=True))
        self.assertFalse(doc.layer_artwork_source_is_outer('head', outer=True))
        image = doc.export_rgba()
        self.assertEqual(image.getpixel(ARTWORK_ROUTE), (8, 4, 236, 255))
        self.assertEqual(image.getpixel(base_point)[:3], (3, 43, 83))
        self.assertEqual(image.getpixel(outer_point)[:3], (55, 95, 155))
        self.assertEqual(image.getpixel((0, 0)), doc.rgba.getpixel((0, 0)))
        imported = Document.from_png_bytes(png_bytes(image))
        restored = Document.from_project(json.loads(json.dumps(imported.to_project())))
        self.assertEqual(restored.outer_on_base, {'body'})
        self.assertEqual(restored.base_on_outer, {'head'})
        restored.set_mode('body', 'voxel')
        self.assertFalse(restored.layer_artwork_source_is_outer('body'))
        self.assertEqual(restored.export_rgba().getpixel(ARTWORK_ROUTE), (8, 4, 236, 255))
        restored.set_hollow_layers('body', True, False)
        self.assertTrue(restored.layer_artwork_source_is_outer('body'))
        restored.set_layer_artwork('body', 'base', False)
        restored.set_layer_artwork('head', 'outer', False)
        self.assertEqual(restored.export_rgba().getpixel(ARTWORK_ROUTE), (0, 0, 0, 0))

    def test_legacy_header_does_not_interpret_an_unused_artwork_route_texel(self):
        image = Document.blank().export_rgba()
        image.putpixel((1, 0), (52, 68, 0, 255))
        image.putpixel(ARTWORK_ROUTE, (4, 4, 236, 255))
        imported = Document.from_png_bytes(png_bytes(image))
        self.assertFalse(imported.outer_on_base or imported.base_on_outer)
        self.assertEqual(imported.export_rgba().getpixel(ARTWORK_ROUTE), (4, 4, 236, 255))
        imported.set_mode('body', 'hollow')
        updated = Document.from_png_bytes(imported.export_png_bytes())
        self.assertFalse(updated.outer_on_base or updated.base_on_outer)

    def test_import_export_real_custom_skin_preserves_base_and_reservations(self):
        path = ROOT/"test-skins/WarpedStem-custom.png"
        original_bytes = path.read_bytes()
        original = Image.open(io.BytesIO(original_bytes)).convert("RGBA")
        doc = Document.load_png(path)
        result = doc.export_rgba()
        for point in layer_pixels(doc.slim, False):
            self.assertEqual(result.getpixel(point), original.getpixel(point), point)
        for y in range(32, 48):
            for x in range(56, 64):
                self.assertEqual(result.getpixel((x, y)), original.getpixel((x, y)))
        self.assertEqual(path.read_bytes(), original_bytes)

    def test_file_export_never_changes_import_source(self):
        directory = self.temporary()
        source = directory/"source.png"
        source.write_bytes(png_bytes(patterned_image()))
        original = source.read_bytes()
        doc = Document.load_png(source)
        doc.paint("head", "front", 1, 2, "chisel", 1)
        doc.export_png(directory/"copy.png")
        self.assertEqual(source.read_bytes(), original)
        with self.assertRaises((ValueError, OSError)):
            doc.export_png(source)
        self.assertEqual(source.read_bytes(), original)

    def test_project_round_trip_embeds_image_and_all_edits(self):
        directory = self.temporary()
        doc = document(vese=True)
        before_original = bytes(doc.original_rgba)
        doc.paint("head", "top", 2, 3, "chisel", 2)
        doc.set_mode("body", "hollow")
        doc.set_hollow_layers("body", False, True)
        doc.set_hollow_layers("left_leg", True, False)
        doc.set_mode("left_leg", "normal")
        doc.checker, doc.pulse = True, True
        doc.paint_color("head", "front", 2, 3, (80, 160, 200))
        expected = doc.export_rgba().tobytes()
        path = directory/"work.skin3d"
        doc.save_project(path)
        restored = Document.load_project(path)
        self.assertEqual(restored.export_rgba().tobytes(), expected)
        self.assertEqual(restored.edits, doc.edits)
        self.assertEqual(restored.modes, doc.modes)
        self.assertEqual(restored.hollow_layers, doc.hollow_layers)
        self.assertEqual(bytes(restored.original_rgba), before_original)
        self.assertTrue(restored.checker and restored.pulse)
        # JSON snapshots are detached, suitable for undo/redo and autosave.
        snapshot = doc.to_project()
        clone = Document.from_project(copy.deepcopy(snapshot))
        clone.paint("head", "top", 2, 3, "erase", 1)
        self.assertNotEqual(clone.edits, doc.edits)
        self.assertEqual(Document.from_project(snapshot).edits, doc.edits)

    def test_v1_project_migration_preserves_unchanged_original_rgba_and_hash(self):
        image = patterned_image(vese=True)
        image.putpixel((1, 0), (52, 68, 132, 255))
        image.putpixel((56, 16), (8, 0, 208, 255))
        image.putpixel((57, 16), (11, 22, 33, 44))
        # v1 normalized recognized descriptors even in inactive parts. The
        # unchanged export must still use the embedded, exact original bytes.
        image.putpixel((4, 36), (128, 24, 196, 0))
        doc = Document.from_png_bytes(png_bytes(image))
        doc.rgba.putpixel((4, 36), (0, 0, 0, 0))
        signature = doc._signature(legacy=True)
        old = v1_project(doc, signature)
        restored = Document.from_project(json.loads(json.dumps(old)))
        self.assertEqual(restored.to_project()["version"], PROJECT_VERSION)
        self.assertEqual(restored.hollow_layers, {part: (True, True) for part in PARTS})
        self.assertEqual(restored.export_rgba().tobytes(), image.tobytes())
        self.assertEqual(hashlib.sha256(restored.export_rgba().tobytes()).hexdigest(),
                         hashlib.sha256(image.tobytes()).hexdigest())
        restored_v2 = Document.from_project(json.loads(json.dumps(restored.to_project())))
        self.assertEqual(restored_v2.export_rgba().tobytes(), image.tobytes())

    def test_v1_project_migration_keeps_existing_edits_and_base_artwork(self):
        doc = document(vese=True)
        signature = doc._signature(legacy=True)
        doc.paint("head", "front", 2, 3, "chisel", 2)
        doc.set_mode("body", "hollow")
        doc.paint_color("body", "front", 1, 2, (100, 40, 180))
        old = v1_project(doc, signature)
        restored = Document.from_project(json.loads(json.dumps(old)))
        self.assertEqual(restored.edits, doc.edits)
        self.assertEqual(restored.modes, doc.modes)
        self.assertEqual(restored.rgba.tobytes(), doc.rgba.tobytes())
        self.assertEqual(restored.original_rgba, doc.original_rgba)
        self.assertEqual(restored.export_rgba().tobytes(), doc.export_rgba().tobytes())

    def test_v2_project_loads_default_voxel_options(self):
        doc = document()
        doc.paint("head", "front", 2, 3, "extrude", 2)
        imported = Document.from_png_bytes(doc.export_png_bytes())
        old_project = imported.to_project()
        old_project["version"] = 2
        restored = Document.from_project(json.loads(json.dumps(old_project)))
        self.assertEqual(restored.operation("head", "front", 2, 3), ("extrude", 2))
        self.assertEqual(restored.export_rgba().tobytes(), imported.original_rgba)

    def test_v4_project_keeps_fractional_and_old_extrusion_side_markers(self):
        doc = Document.blank()
        doc.paint("head", "front", 2, 3, "extrude", 1.5, option="wrap_adjacent")
        imported = Document.from_png_bytes(doc.export_png_bytes())
        old_project = imported.to_project()
        old_project["version"] = 4
        old_project.pop("mixed_overlays")
        old_project["initial_settings"].pop("mixed_overlays")
        restored = Document.from_project(json.loads(json.dumps(old_project)))
        self.assertEqual(restored.operation("head", "front", 2, 3), ("extrude", 1.5, "wrap_adjacent"))
        self.assertEqual(restored.mixed_overlays, set())
        self.assertEqual(restored.export_rgba().tobytes(), imported.original_rgba)

    def test_export_does_not_mutate_the_editor_source_state(self):
        doc = document(vese=True)
        doc.paint("head", "front", 1, 2, "extrude", 2)
        pixels = doc.rgba.tobytes()
        snapshot = copy.deepcopy(doc.to_project())
        doc.export_rgba()
        self.assertEqual(doc.rgba.tobytes(), pixels)
        self.assertEqual(doc.to_project(), snapshot)

    def test_invalid_images_and_paint_operations_are_rejected(self):
        for size in ((32, 32), (64, 32), (128, 128)):
            with self.subTest(size=size), self.assertRaises(ValueError):
                Document.from_png_bytes(png_bytes(Image.new("RGBA", size)), "bad.png")
        with self.assertRaises((ValueError, OSError)):
            Document.from_png_bytes(b"not a png", "bad.png")
        doc = document()
        for args in (("head", "front", -1, 0, "chisel", 1),
                     ("head", "front", 8, 0, "chisel", 1),
                     ("head", "front", 1, 1, "unknown", 1),
                     ("head", "front", 1, 1, "chisel", 4.5)):
            with self.subTest(args=args), self.assertRaises((ValueError, KeyError)):
                doc.paint(*args)
        with self.assertRaises((ValueError, KeyError)):
            doc.set_mode("head", "unknown")
        for kwargs in ({"gap": 2}, {"gap": True}, {"animated": 1}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                doc.paint("head", "front", 1, 1, "extrude", **kwargs)

    def test_malformed_projects_are_rejected(self):
        with self.assertRaises((ValueError, TypeError, KeyError)):
            Document.from_project({"version": 999})
        # A JSON document which lacks the embedded source must not be accepted
        # with a blank image, as that would silently replace the user's skin.
        with self.assertRaises((ValueError, TypeError, KeyError)):
            Document.from_project({})
        for layers in (None, {}, {part: [True, 1] for part in PARTS}):
            bad = document().to_project()
            bad["hollow_layers"] = layers
            with self.subTest(layers=layers), self.assertRaises(ValueError):
                Document.from_project(bad)


if __name__ == "__main__":
    unittest.main()
