"""Headless geometry and surface-picking checks for the desktop preview.

These use opaque synthetic artwork so layer visibility and accidental global
suppression cannot hide behind the supplied skin's transparent outer layer.
Run: python -m unittest editor.test_preview -v
"""
from __future__ import annotations

import unittest

from PIL import Image

from editor.model import Document, FACES, PARTS, face_rect, part_size, surface_pixel
from editor.preview import build_mesh, face_point, pick_surface, world_point


def opaque_document(slim=False):
    document = Document(Image.new("RGBA", (64, 64), (72, 108, 144, 255)))
    document.slim = slim
    # Every ordinary overlay is a distinct color. The preview must read that
    # layer rather than painting the base color twice.
    for part in PARTS:
        for face in FACES:
            document.rgba.paste((184, 132, 48, 255), face_rect(part, face, slim, True))
    return document


class PreviewMeshTests(unittest.TestCase):
    def test_all_layers_have_their_own_material_and_picking_marker(self):
        document = opaque_document()
        faces = build_mesh(document)
        self.assertEqual(len(faces), 3264)
        base = [face for face in faces if not face.outer]
        outer = [face for face in faces if face.outer]
        self.assertEqual(len(base), 1632)
        self.assertEqual(len(outer), 1632)
        self.assertTrue(all(face.rgba == (72, 108, 144, 255) for face in base))
        self.assertTrue(all(face.rgba == (184, 132, 48, 255) for face in outer))

    def test_voxels_consume_only_their_own_overlay(self):
        document = opaque_document()
        before = build_mesh(document)
        document.paint("left_arm", "front", 1, 4, "extrude", 2)
        after = build_mesh(document)
        for part in PARTS:
            with self.subTest(part=part):
                layer = [face for face in after if face.part == part and face.outer]
                if part == "left_arm":
                    self.assertEqual(layer, [])
                else:
                    self.assertEqual(layer, [face for face in before if face.part == part and face.outer])

    def test_mixed_outer_preview_hides_only_the_voxel_texel(self):
        document = opaque_document()
        before = [face for face in build_mesh(document) if face.part == 'head' and face.outer]
        document.set_mode('head', 'hollow_voxel')
        document.set_mixed_overlay('head', True)
        document.paint('head', 'front', 2, 3, 'extrude', 2)
        after = [face for face in build_mesh(document) if face.part == 'head' and face.outer]
        missing, = [face for face in before if face not in after]
        expected = {world_point((x, y, 0), 'head', inflation=.5) for x in (2, 3) for y in (3, 4)}
        self.assertEqual(set(missing.vertices), expected)
        self.assertEqual(len(after), len(before)-1)
        self.assertTrue(all(face.normal == face.light_normal for face in after))

    def test_swapped_face_sculpts_from_outer_cube_and_matches_adjacent_outer_art(self):
        document = opaque_document()
        document.set_mixed_overlay('head', True)
        document.set_swapped_face('head', 'top', True)
        document.paint('head', 'top', 2, 3, 'extrude', 2, animated=True, original_color=True)
        surfaces = [face for face in build_mesh(document) if face.part == 'head']
        outer_top = [face for face in surfaces if face.face == 'top' and face.outer]
        self.assertEqual(len(outer_top), 72)
        self.assertTrue(all(face.rgba == (184, 132, 48, 255) for face in outer_top))
        top_cap, = [face for face in outer_top if all(vertex[1] == 34.75 for vertex in face.vertices)]
        self.assertEqual(top_cap.normal, (0, 1, 0))
        self.assertTrue(any(all(vertex[1] == 32.5 for vertex in face.vertices) for face in outer_top))
        self.assertFalse(any(face.face == 'top' and not face.outer for face in surfaces))
        top_front_edge = {vertex for face in outer_top for vertex in face.vertices
                          if vertex[1:] == (32.5, 4.5)}
        front_top_edge = {vertex for face in surfaces if face.face == 'front' and face.outer
                          for vertex in face.vertices if vertex[1:] == (32.5, 4.5)}
        self.assertEqual(len(top_front_edge), 9)
        self.assertEqual(top_front_edge, front_top_edge)
        self.assertTrue(any(face.face == 'front' and face.outer for face in surfaces))
        self.assertTrue(any(face.face == 'front' and not face.outer for face in surfaces))

    def test_native_layer_artwork_swaps_color_without_moving_mesh_or_changing_winding(self):
        document = opaque_document(slim=True)
        document.set_hollow_layers('left_arm', False, True)
        before = build_mesh(document)
        document.set_layer_artwork('left_arm', 'base', True)
        document.set_layer_artwork('left_arm', 'outer', True)
        after = build_mesh(document)
        self.assertEqual(len(before), len(after))
        for old, new in zip(before, after):
            self.assertEqual(old.vertices, new.vertices)
            self.assertEqual(old.normal, new.normal)
            if old.part == 'left_arm':
                self.assertEqual(new.rgba, (72, 108, 144, 255) if new.outer else (184, 132, 48, 255))
                self.assertEqual(new.source_outer, not new.outer)
            else:
                self.assertEqual(old, new)

    def test_each_hollow_layer_combination_preserves_positions(self):
        for slim in (False, True):
            for part in PARTS:
                for invert_base, invert_outer in ((True, False), (False, True), (True, True)):
                    with self.subTest(slim=slim, part=part, base=invert_base, outer=invert_outer):
                        document = opaque_document(slim)
                        before = build_mesh(document)
                        document.set_hollow_layers(part, invert_base, invert_outer)
                        after = build_mesh(document)
                        self.assertEqual(len(before), len(after))
                        for original, changed in zip(before, after):
                            self.assertEqual(original.vertices, changed.vertices)
                            self.assertEqual(original.rgba, changed.rgba)
                            self.assertEqual(original.light_normal, changed.light_normal)
                            invert = changed.part == part and (invert_outer if changed.outer else invert_base)
                            expected = tuple(-component for component in original.normal) if invert else original.normal
                            self.assertEqual(changed.normal, expected)

    def test_dormant_voxel_edits_do_not_change_normal_or_hollow_shape(self):
        document = opaque_document()
        original = build_mesh(document)
        document.paint("head", "front", 2, 3, "extrude", 2)
        voxel_faces = [face for face in build_mesh(document) if face.part == "head"]
        # A two-cell pillar adds eight exposed sides to the 384 base faces.
        self.assertEqual(len(voxel_faces), 392)
        self.assertEqual(max(p[2] for face in voxel_faces for p in face.vertices), 6)
        document.set_mode("head", "normal")
        self.assertTrue(document.edits)
        self.assertEqual(build_mesh(document), original)
        document.set_hollow_layers("head", True, False)
        hollow_faces = [face for face in build_mesh(document) if face.part == "head"]
        self.assertEqual(len(hollow_faces), 768)
        self.assertEqual(max(p[2] for face in hollow_faces if not face.outer for p in face.vertices), 4)

    def test_chisel_exposes_interior_without_producing_an_extrusion(self):
        document = opaque_document()
        document.paint("head", "front", 2, 3, "chisel", 2)
        faces = [face for face in build_mesh(document) if face.part == "head"]
        self.assertEqual(len(faces), 392)
        self.assertFalse(any(face.outer for face in faces))
        self.assertEqual(max(p[2] for face in faces for p in face.vertices), 4)
        # The front-facing floor of the cut is two units behind the old skin.
        recess_floor = [face for face in faces if face.face == "front"
                        and all(p[2] == 2 for p in face.vertices)]
        self.assertEqual(len(recess_floor), 1)

    def test_chisel_wall_uses_the_selected_source_pixel(self):
        colors = {'side': (220, 0, 0, 255), 'adjacent': (0, 180, 0, 255),
                  'removed': (0, 0, 220, 255)}
        for option in (None, 'adjacent', 'removed'):
            with self.subTest(option=option):
                document = opaque_document()
                document.rgba.paste(colors['side'], face_rect('head', 'right'))
                document.rgba.putpixel((11, 11), colors['adjacent'])
                document.rgba.putpixel((10, 11), colors['removed'])
                document.paint('head', 'front', 2, 3, 'chisel', 2, option=option)
                # Interior wall of the solid cell to the right of the cut.
                expected = {world_point((3, y, z), 'head') for y in (3, 4) for z in (0, 1)}
                wall, = [face for face in build_mesh(document)
                         if face.part == 'head' and set(face.vertices) == expected]
                self.assertEqual(wall.rgba, colors[option or 'side'])

    def test_wrapped_edge_samples_each_outward_face(self):
        document = opaque_document()
        front, right = (240, 0, 0, 255), (0, 160, 0, 255)
        document.rgba.putpixel((8, 11), front)
        document.rgba.putpixel((7, 11), right)
        document.paint('head', 'front', 0, 3, 'extrude', option='wrap')
        document.paint('head', 'right', 7, 3, 'extrude', option='wrap')
        surfaces = [face for face in build_mesh(document) if face.part == 'head']
        expected = {world_point((x, y, -1), 'head') for x in (-1, 0) for y in (3, 4)}
        front_voxel, = [face for face in surfaces if set(face.vertices) == expected]
        self.assertEqual(front_voxel.rgba, front)
        expected = {world_point((-1, y, z), 'head') for y in (3, 4) for z in (-1, 0)}
        right_voxel, = [face for face in surfaces if set(face.vertices) == expected]
        self.assertEqual(right_voxel.rgba, right)

    def test_one_sided_reach_wall_keeps_its_source_or_samples_the_cube_side(self):
        source, side = (240, 0, 0, 255), (0, 160, 0, 255)
        for option, expected_color in (('reach', source), ('reach_adjacent', side)):
            with self.subTest(option=option):
                document = opaque_document()
                document.rgba.putpixel((8, 11), source)
                document.rgba.putpixel((7, 11), side)
                document.paint('head', 'front', 0, 3, 'extrude', 2, option=option)
                surfaces = [face for face in build_mesh(document) if face.part == 'head']
                expected_wall = {world_point((-2, y, z), 'head') for y in (3, 4) for z in (-2, -1)}
                wall, = [face for face in surfaces if set(face.vertices) == expected_wall]
                self.assertEqual(wall.rgba, expected_color)
                expected_cap = {world_point((x, y, -2), 'head') for x in (-2, -1) for y in (3, 4)}
                cap, = [face for face in surfaces if set(face.vertices) == expected_cap]
                self.assertEqual(cap.rgba, source)

    def test_half_height_edge_colors_and_cap_ownership(self):
        source, side = (220, 0, 0, 255), (0, 190, 0, 255)
        for option in (None, 'adjacent', 'wrap_adjacent'):
            with self.subTest(option=option):
                document = opaque_document()
                document.rgba.putpixel((10, 11), source)
                document.rgba.paste(side, face_rect('head', 'right'))
                document.paint('head', 'front', 2, 3, 'extrude', .5, option=option)
                surfaces = [face for face in build_mesh(document) if face.part == 'head']
                expected = {world_point((2, y, z), 'head') for y in (3, 3.5) for z in (-.5, 0)}
                wall, = [face for face in surfaces if set(face.vertices) == expected]
                self.assertEqual(wall.rgba, side if option else source)
                expected = {world_point((x, y, -.5), 'head') for x in (2, 2.5) for y in (3, 3.5)}
                cap, = [face for face in surfaces if set(face.vertices) == expected]
                self.assertEqual(cap.rgba, source)

    def test_floating_extrusion_distinguishes_three_side_colors_and_uses_source_on_caps(self):
        source, side, adjacent = (220, 0, 0, 255), (0, 190, 0, 255), (0, 0, 170, 255)
        for option, wall_color in ((None, source), ('adjacent', side), ('adjacent_pixel', adjacent),
                                   ('wrap_adjacent_pixel', adjacent)):
            with self.subTest(option=option):
                document = opaque_document()
                document.rgba.putpixel((10, 11), source)
                document.rgba.putpixel((9, 11), adjacent)
                document.rgba.paste(side, face_rect('head', 'right'))
                document.paint('head', 'front', 2, 3, 'extrude', 1, option=option, gap=1, animated=True)
                surfaces = [face for face in build_mesh(document) if face.part == 'head']
                expected = {world_point((2, y, z), 'head') for y in (3, 4) for z in (-2, -1)}
                wall, = [face for face in surfaces if set(face.vertices) == expected]
                self.assertEqual(wall.rgba, wall_color)
                for z in (-2, -1):
                    expected = {world_point((x, y, z), 'head') for x in (2, 3) for y in (3, 4)}
                    cap, = [face for face in surfaces if set(face.vertices) == expected]
                    self.assertEqual(cap.rgba, source)

    def test_hollow_voxel_preview_inverts_edited_surfaces(self):
        document = opaque_document()
        document.paint('head', 'front', 2, 3, 'extrude', 1.5)
        document.paint('head', 'back', 4, 3, 'chisel', .5)
        original = [face for face in build_mesh(document) if face.part == 'head']
        document.set_mode('head', 'hollow_voxel')
        hollow = [face for face in build_mesh(document) if face.part == 'head']
        self.assertEqual(len(original), len(hollow))
        self.assertEqual(max(p[2] for face in hollow for p in face.vertices), 5.5)
        self.assertFalse(any(face.outer for face in hollow))
        for a, b in zip(original, hollow):
            self.assertEqual(a.vertices, b.vertices)
            self.assertEqual(a.rgba, b.rgba)
            self.assertEqual(a.light_normal, b.light_normal)
            self.assertEqual(a.normal, tuple(-n for n in b.normal))

    def test_face_parameterization_matches_skin_uvs_in_both_arm_layouts(self):
        for slim in (False, True):
            for part in PARTS:
                size = part_size(part, slim)
                for face in FACES:
                    x0, y0, x1, y1 = face_rect(part, face, slim)
                    for u, v in ((.5, .5), (x1-x0-.5, y1-y0-.5)):
                        with self.subTest(slim=slim, part=part, face=face, u=u, v=v):
                            self.assertEqual(surface_pixel(face_point(size, face, u, v), size, face), (u, v))

    def test_slim_arms_remain_attached_to_the_torso(self):
        for slim, outside in ((False, 8), (True, 7)):
            width = 3 if slim else 4
            with self.subTest(slim=slim):
                self.assertEqual(world_point((0, 0, 0), "left_arm", slim)[0], 4)
                self.assertEqual(world_point((width, 0, 0), "left_arm", slim)[0], outside)
                self.assertEqual(world_point((width, 0, 0), "right_arm", slim)[0], -4)
                self.assertEqual(world_point((0, 0, 0), "right_arm", slim)[0], -outside)

    def test_picking_keeps_frontmost_outer_layer_and_ignores_misses(self):
        square = [(0, 0), (20, 0), (20, 20), (0, 20)]
        inset = [(4, 4), (16, 4), (16, 16), (4, 16)]
        painted = [(square, "head", "front", False, (0, 0, 20, 20)),
                   (inset, "head", "front", True, (4, 4, 16, 16))]
        self.assertEqual(pick_surface((10, 10), painted), ("head", "front", True))
        self.assertEqual(pick_surface((2, 2), painted), ("head", "front", False))
        self.assertIsNone(pick_surface((22, 10), painted))
        self.assertIsNone(pick_surface((10, 10), []))


if __name__ == "__main__":
    unittest.main()
