"""Check voxel extensions, layer artwork routing and VESE animation on the GPU."""

from __future__ import annotations

from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

import validate_shaders as gpu
from make_test_skins import VESE_HEADER, encode_program
from validate_normal_layers import mesh_adapter
from validate_voxel_half_steps import (
    BASE_MAX,
    BASE_MIN,
    FACE_COLOR,
    check_shape,
    expect_color,
    head_cut_boxes,
    set_options,
    stamp,
)
from validate_voxel_materials import ADJACENT, CUBE, CUT, LEGACY, PARTS, REMOVED, WRAP, fixture, model_points


ADJACENT_PIXEL, WRAP_ADJACENT_PIXEL = 220, 224
REACH, SIDE_REACH, ADJACENT_REACH = 228, 232, 236
SHADER_FACES = ('front', 'back', 'right', 'left', 'top', 'bottom')
HEAD_OUTER_MIN, HEAD_OUTER_MAX = (-4.5, -4.5, -4.5), (4.5, 4.5, 4.5)


def extension_options(skin, part='head', *, mixed=False, extended=False):
    bit = 4 << PARTS.index(part)
    skin.putpixel((59, 16), (bit if mixed else 0, bit if extended else 0, 228, 255))


def face_swap_options(skin, swaps=()):
    masks = [0] * len(PARTS)
    for part, face in swaps:
        masks[PARTS.index(part)] |= 4 << SHADER_FACES.index(face)
    skin.putpixel((60, 16), (*masks[:3], 255))
    skin.putpixel((61, 16), (*masks[3:], 255))
    skin.putpixel((62, 16), (52, 68, 232, 255))


def check_mixed_overlay(context, output):
    for part, slim, mirror, front_pixel in [('head', False, False, 3), ('right_arm', True, True, 1)]:
        skin, faces = fixture(part, slim)
        for face in faces['outer']:
            skin.paste(ADJACENT, faces['outer'][face])
        # Same RGB as a voxel command, with nonzero alpha. It must remain
        # ordinary overlay artwork, even at the smallest possible opacity.
        x0, y0, _, _ = faces['outer']['front']
        skin.putpixel((x0 + front_pixel, y0 + 3), (128, 32, LEGACY, 1))
        native = skin.copy()
        native.putpixel((1, 0), (0, 0, 0, 0))
        stamp(native, faces, 'front', (front_pixel, 5, front_pixel + 1, 6), 0, 0, 0)
        extension_options(skin, part, mixed=True)
        stamp(skin, faces, 'front', (front_pixel, 5, front_pixel + 1, 6), 128, 32, LEGACY)
        part_model = part + '_slim' if slim else part
        defines = {'NO_CARDINAL_LIGHTING': '1', 'NO_OVERLAY': '1', 'EMISSIVE': '1', 'ALPHA_CUTOUT': '0.001'}
        for view in ((.63, .48, 1.35), (-.67, -.48, -1.35)):
            options = dict(part=part_model, mirror=mirror, view=view, only_outer=True, defines=defines)
            actual = gpu.render_head(context, skin, output, **options)
            expected = gpu.render_head(context, native, output, **options)
            assert np.array_equal(actual.info['depth_array'], expected.info['depth_array']), (part, view, 'outer depth')
            assert np.array_equal(np.asarray(actual), np.asarray(expected)), (part, view, 'outer color')
            if view[2] > 0:
                assert np.any(np.asarray(expected)[..., 3] == 1), (part, 'low-alpha artwork not visible')

        depth = 4 if part == 'head' else 2
        base_bounds = (BASE_MIN, BASE_MAX) if part == 'head' else ((-1.5, -6, -2), (1.5, 6, 2))
        left = base_bounds[0][0] + front_pixel
        lowest = base_bounds[1][1] - 6
        occupied = [base_bounds, ((left, lowest, depth), (left + 1, lowest + 1, depth + 2))]
        base = gpu.render_head(context, skin, output, part=part_model, mirror=mirror, outer=False)
        check_shape(base, occupied, (part, 'only alpha-zero pixel extrudes'), mirrored=mirror)

        combined = gpu.render_head(context, skin, output, part=part_model, mirror=mirror)
        xyz = model_points(combined, mirror)
        cap = abs(xyz[..., 2] - depth - 2) < .02
        expect_color(combined, cap, 2, (part, 'extrusion renders through overlay hole'))
        assert np.count_nonzero(np.asarray(combined)[..., 1] > 192) > 256, (part, 'visible overlay missing')


def check_extended_geometry(context, output):
    skin, faces = fixture()
    extension_options(skin, extended=True)
    set_options(skin, half=True)
    for gap, depth, view in ((.5, 3, (.54, .35, 1.33)), (1.5, 4, (.80, -.65, 1.2))):
        stamp(skin, faces, 'front', (3, 3, 4, 4), 128 + int(8 * gap), int(16 * depth), LEGACY)
        boxes = [(BASE_MIN, BASE_MAX), ((-1, 0, 4 + gap), (0, 1, 4 + gap + depth))]
        image = gpu.render_head(context, skin, output, outer=False, view=view)
        check_shape(image, boxes, ('detached column', gap, depth))

    # A conventional four-pixel recess must still open on the exterior.
    stamp(skin, faces, 'front', (3, 3, 4, 4), 64, 64, REMOVED)
    image = gpu.render_head(context, skin, output, outer=False, view=(.2, .15, 1.4))
    check_shape(image, head_cut_boxes('front', 4), 'four-pixel open recess')

    # The detached recess is enclosed. Compare exterior silhouette and the
    # first outgoing surface of the same solid after selecting its inverted mode.
    stamp(skin, faces, 'front', (3, 3, 4, 4), 76, 64, REMOVED)
    boxes = head_cut_boxes('front', 5.5) + [((-1, 0, 2.5), (0, 1, 4))]
    for inverted in (False, True):
        set_options(skin, half=True, inverted=inverted)
        image = gpu.render_head(context, skin, output, outer=False, view=(.05, .03, 1.4))
        check_shape(image, boxes, ('detached recess', inverted), inverted=inverted)

    # When all faces permit wrapping, the independent allowed spans along
    # each axis form their Cartesian product, including every outside corner.
    set_options(skin, half=True)
    for gap, spans in ((0, ((-8, 8),)), (1.5, ((-9.5, -5.5), (-4, 4), (5.5, 9.5)))):
        for face, (x0, y0, x1, y1) in faces['outer'].items():
            stamp(skin, faces, face, (0, 0, x1-x0, y1-y0), 128 + int(8 * gap), 64, WRAP)
        boxes = [(lo, hi) for lo, hi in (zip(*axes) for axes in product(spans, repeat=3))]
        image = gpu.render_head(context, skin, output, outer=False, view=(1.02, .82, 1.55))
        check_shape(image, boxes, ('three-axis wrap', gap))


def check_adjacent_pixel(context, output):
    skin, faces = fixture()
    fx, fy, _, _ = faces['base']['front']
    skin.paste(CUT, faces['base']['front'])
    skin.putpixel((fx + 4, fy + 3), ADJACENT)
    skin.putpixel((fx + 3, fy + 2), ADJACENT)

    for style, expected in ((LEGACY, 0), (FACE_COLOR, 2), (ADJACENT_PIXEL, 1)):
        stamp(skin, faces, 'front', (3, 3, 4, 4), 128, 32, style)
        image = gpu.render_head(context, skin, output, outer=False, view=(.63, .55, 1.25))
        x, y, z = model_points(image).transpose(2, 0, 1)
        margin = .03
        along_x = (x > -1 + margin) & (x < -margin)
        along_y = (y > margin) & (y < 1 - margin)
        walls = ((abs(y - 1) < margin) & along_x) | ((abs(x) < margin) & along_y)
        walls &= (z > 4 + margin) & (z < 6 - margin)
        expect_color(image, walls, expected, ('distinct extrusion wall material', style))
        expect_color(image, (abs(z - 6) < margin) & along_x & along_y, 0, ('extrusion cap', style))

    skin.putpixel((fx + 7, fy + 2), ADJACENT)
    stamp(skin, faces, 'front', (3, 3, 4, 4), 0, 0, 0)
    stamp(skin, faces, 'front', (7, 3, 8, 5), 128, 32, WRAP_ADJACENT_PIXEL)
    stamp(skin, faces, 'left', (0, 3, 1, 5), 128, 16, WRAP)
    image = gpu.render_head(context, skin, output, outer=False, view=(.75, .8, 1.3))
    boxes = [(BASE_MIN, BASE_MAX), ((3, -1, 4), (4, 1, 6)),
             ((4, -1, 3), (5, 1, 4)), ((4, -1, 4), (5, 1, 6))]
    check_shape(image, boxes, 'wrapped adjacent material preserves join geometry')
    x, y, z = model_points(image).transpose(2, 0, 1)
    edge_top = (x > 4.03) & (x < 4.97) & (z > 4.03) & (z < 5.97) & (abs(y - 1) < .03)
    expect_color(image, edge_top, 1, 'wrapped adjacent wall material')


def check_animated_depth(context, output):
    skin, faces = fixture()
    skin.putpixel((0, 0), VESE_HEADER)
    skin.putpixel((57, 32), (1, 2, 0x57, 0))  # A twenty-tick square wave.
    skin.putpixel((57, 40), (0, 55, 180, 255))
    skin.putpixel((58, 40), (255, 55, 180, 255))
    x, y, _, _ = faces['base']['front']
    skin.putpixel((x + 3, y + 3), encode_program(CUBE, 1))
    extension_options(skin, extended=True)
    for operation, style in ((64, REMOVED), (128, LEGACY)):
        stamp(skin, faces, 'front', (3, 3, 4, 4), operation, 64, style - 64)
        for ticks, depth in ((2, 4), (15, 0)):
            full = [(BASE_MIN, BASE_MAX)]
            boxes = full if depth == 0 else head_cut_boxes('front', depth) if operation == 64 else full + [
                ((-1, 0, 4), (0, 1, 4 + depth))]
            image = gpu.render_head(context, skin, output, view=(.18, .14, 1.4), outer=False,
                                    game_time=ticks / 24000)
            check_shape(image, boxes, ('animated operation', operation, ticks))

    skin.putpixel((0, 0), (0, 0, 0, 0))
    image = gpu.render_head(context, skin, output, outer=False, game_time=15 / 24000)
    check_shape(image, [(BASE_MIN, BASE_MAX), ((-1, 0, 4), (0, 1, 8))],
                'animated descriptor without a VESE program retains its painted depth')


def check_original_color_animation(context, output):
    skin, faces = fixture()
    face_swap_options(skin)
    extension_options(skin, extended=True)
    skin.putpixel((0, 0), VESE_HEADER)
    # Even a palette with alpha zero and Mix selected controls geometry only.
    skin.putpixel((57, 32), (1, 2, 0x57, 64))
    skin.putpixel((57, 40), (0, 0, 255, 0))
    skin.putpixel((58, 40), (255, 0, 255, 0))
    x, y, _, _ = faces['base']['front']
    skin.putpixel((x + 3, y + 3), encode_program(ADJACENT, 1))
    full = [(BASE_MIN, BASE_MAX)]
    for operation, style in ((64, REMOVED), (128, LEGACY)):
        stamp(skin, faces, 'front', (3, 3, 4, 4), operation, 64, style - 128)
        for ticks, depth in ((2, 4), (15, 0)):
            if depth == 0:
                boxes, surface = full, 4
            elif operation == 64:
                boxes, surface = head_cut_boxes('front', depth), 4 - depth
            else:
                surface = 4 + depth
                boxes = full + [((-1, 0, 4), (0, 1, surface))]
            frame = gpu.render_head(context, skin, output, view=(0, 0, 1.4), outer=False,
                                    game_time=ticks / 24000)
            label = ('VESE depth alone', operation, ticks)
            check_shape(frame, boxes, label)
            x, y, z = model_points(frame).transpose(2, 0, 1)
            surface_pixels = (x > -.97) & (x < -.03) & (y > .03) & (y < .97) & (abs(z - surface) < .03)
            expect_color(frame, surface_pixels, 1, label)

    face_swap_options(skin, [('head', 'front')])
    skin.paste(CUBE, faces['outer']['front'])
    x, y, _, _ = faces['outer']['front']
    skin.putpixel((x + 3, y + 3), encode_program(ADJACENT, 1))
    skin.paste((0, 0, 0, 255), faces['base']['front'])
    x, y, _, _ = faces['base']['front']
    skin.putpixel((x + 3, y + 3), (128, 64, LEGACY - 128, 255))
    for ticks, surface in ((2, 9), (15, 4.5)):
        boxes = [(HEAD_OUTER_MIN, HEAD_OUTER_MAX)]
        if surface > 4.5:
            boxes.append(((-1.125, 0, 4.5), (0, 1.125, surface)))
        frame = gpu.render_head(context, skin, output, view=(0, 0, 1.4), outer=False,
                                game_time=ticks / 24000)
        label = ('VESE reads the swapped artwork layer', ticks)
        check_shape(frame, boxes, label)
        x, y, z = model_points(frame).transpose(2, 0, 1)
        surface_pixels = (x > -1.095) & (x < -.03) & (y > .03) & (y < 1.095) & (abs(z - surface) < .03)
        expect_color(frame, surface_pixels, 1, label)


def check_layer_swap(context, output):
    skin, faces = fixture()
    face_swap_options(skin, [('head', 'top')])
    extension_options(skin, mixed=True)
    skin.paste(ADJACENT, faces['outer']['top'])
    for face, rect in faces['outer'].items():
        if face != 'top':
            skin.paste(CUT, rect)
    # Minecraft can force base alpha to 255. The face role determines how the
    # pixels are interpreted even after that normalization.
    skin.paste((128, 32, LEGACY, 255), faces['base']['top'])

    view = (.18, .7, 1.35)
    frame = gpu.render_head(context, skin, output, view=view)
    check_shape(frame, [(HEAD_OUTER_MIN, HEAD_OUTER_MAX), ((-4.5, 4.5, -4.5), (4.5, 6.75, 4.5))],
                'sculpted top meets the native helmet shell on its inflated chart')
    x, y, z = model_points(frame).transpose(2, 0, 1)
    top = (abs(x) < 4.4) & (abs(z) < 4.4) & (abs(y - 6.75) < .03)
    expect_color(frame, top, 1, 'swapped top shows outer art')
    front_at_seam = (abs(x) < 4.4) & (abs(z - 4.5) < .02)
    expect_color(frame, front_at_seam & (y > 4.55) & (y < 4.85), 1, 'raised top side above seam')
    expect_color(frame, front_at_seam & (y > 4.15) & (y < 4.45), 0, 'native helmet front below seam')

    native = skin.copy()
    native.putpixel((1, 0), (0, 0, 0, 0))
    native.paste((0, 0, 0, 0), faces['outer']['top'])
    frame = gpu.render_head(context, skin, output, view=view, only_outer=True)
    expected = gpu.render_head(context, native, output, view=view, only_outer=True)
    assert np.count_nonzero(expected.info['depth_array'] < 1) > 256
    assert np.array_equal(np.asarray(frame), np.asarray(expected)), 'only the swapped native face disappears'
    assert np.array_equal(frame.info['depth_array'], expected.info['depth_array'])

    # SkinLayers3D can supply a one-texel triangle instead of a head quad.
    # The swapped role still applies to the texel, even on trimmed geometry.
    for face in ('top', 'front'):
        x0, y0, _, _ = faces['outer'][face]
        draw = mesh_adapter(pixel=(x0 + 3, y0 + 3), trim_corner=0, pixel_geometry=True)
        options = {'view': (.28, .19, .43), 'only_outer': True}
        actual = draw(context, skin, output, **options)
        expected = draw(context, native, output, **options)
        assert np.array_equal(actual.info['depth_array'], expected.info['depth_array']), (face, 'trimmed depth')
        assert np.array_equal(np.asarray(actual), np.asarray(expected)), (face, 'trimmed color')
        assert bool(np.any(actual.info['depth_array'] < 1)) == (face == 'front')

    # Both grids can carry commands at once. The front extrusion remains
    # referenced to Base when an unrelated Top extrusion uses Outer.
    skin.putpixel((faces['outer']['front'][0] + 3, faces['outer']['front'][1] + 3),
                  (128, 32, LEGACY, 0))
    frame = gpu.render_head(context, skin, output, view=view)
    x, y, z = model_points(frame).transpose(2, 0, 1)
    cap = (x > -.97) & (x < -.03) & (y > .03) & (y < .97) & (abs(z - 6) < .03)
    expect_color(frame, cap, 2, 'base and outer commands use separate physical grids')

    # Check the second RGB mask record, with a mirrored slim arm. Its swapped
    # face is front and a non-swap face over it must keep ordinary base art.
    part = 'left_arm'
    skin, faces = fixture(part, slim=True)
    face_swap_options(skin, [(part, 'front')])
    skin.paste(ADJACENT, faces['outer']['front'])
    skin.paste((0, 0, 0, 255), faces['base']['front'])
    x0, y0, _, _ = faces['base']['front']
    skin.putpixel((x0 + 1, y0 + 5), (128, 16, LEGACY, 255))
    options = dict(part='left_arm_slim', mirror=True, outer=False)
    frame = gpu.render_head(context, skin, output, view=(0, 0, 1.4), **options)
    bounds = [((-1.75, -6.25, -2.25), (1.75, 6.25, 2.25)),
              ((-7 / 12, 0, 2.25), (7 / 12, 25 / 24, 3.375))]
    check_shape(frame, bounds, 'inflated swapped mirrored slim arm', mirrored=True)
    x, y, z = model_points(frame, mirrored=True).transpose(2, 0, 1)
    cap = (abs(x) < .54) & (y > .03) & (y < 1.01) & (abs(z - 3.375) < .03)
    expect_color(frame, cap, 1, 'swapped arm uses sleeve art for the cap')
    frame = gpu.render_head(context, skin, output, **options)
    x, y, z = model_points(frame, mirrored=True).transpose(2, 0, 1)
    top = (abs(x) < 1.4) & (abs(y - 6) < .03) & (abs(z) < 1.9)
    expect_color(frame, top, 2, 'the unswapped arm face keeps its base artwork')


def check_native_artwork_flip(context, output):
    # Physically unchanged meshes with pre-copied textures are the oracle.
    for part, slim, mirror in (('head', False, False), ('left_arm', True, True)):
        template, faces = fixture(part, slim)
        template.putpixel((56, 16), (0, 0, 208, 255))
        bit = 4 << PARTS.index(part)
        base_flags = 32 | (16 if slim else 0)
        template.putpixel((1, 0), (52, 68, 4 * base_flags, 255))
        template.putpixel((0, 0), VESE_HEADER)
        template.putpixel((57, 32), (1, 1, 0, 0))
        template.putpixel((57, 40), CUT)
        for face, rect in faces['outer'].items():
            template.paste(ADJACENT, rect)
            x, y = rect[:2]
            # VESE supplies opaque palette artwork even where its texture
            # pixel starts transparent. The flip must remap program bits too.
            template.putpixel((x + 1, y + 1), encode_program((*ADJACENT[:3], 0), 1))
            template.putpixel((x + 2, y + 1), (0, 0, 0, 0))

        part_model = part + '_slim' if slim else part
        kwargs = dict(part=part_model, mirror=mirror, view=(.18, .24, 1.4))
        for hollow, outer_on_base, base_on_outer in (
                (False, True, False), (False, False, True), (False, True, True),
                (True, True, True)):
            source = template.copy()
            source.putpixel((63, 16), (bit if outer_on_base else 0, bit if base_on_outer else 0, 236, 255))
            if hollow:
                source.putpixel((1, 0), (52, 68, 4 * (base_flags | 1), 255))
                source.putpixel((56, 16), (bit, 0, 208, 255))
                source.putpixel((57, 16), (bit, bit, 212, 255))
            native = source.copy()
            native.putpixel((63, 16), (0, 0, 0, 0))
            for outer_destination, flip in ((False, outer_on_base), (True, base_on_outer)):
                if not flip:
                    continue
                target = 'outer' if outer_destination else 'base'
                origin = 'base' if outer_destination else 'outer'
                for face, rect in faces[target].items():
                    native.paste(source.crop(faces[origin][face]), rect)

            for options in ({'outer': False}, {'only_outer': True}):
                actual = gpu.render_head(context, source, output, **options, **kwargs)
                expected = gpu.render_head(context, native, output, **options, **kwargs)
                label = (part, hollow, outer_on_base, base_on_outer, options)
                depths = actual.info['depth_array']
                assert np.count_nonzero(depths < 1) > 128, (label, 'missing surface')
                assert np.array_equal(depths, expected.info['depth_array']), (label, 'flip moved a layer')
                assert np.array_equal(np.asarray(actual), np.asarray(expected)), (label, 'wrong source artwork')

        if part != 'head':
            continue
        retired = template.copy()
        retired.putpixel((1, 0), (52, 68, 4 * (base_flags | 12), 255))
        actual = gpu.render_head(context, retired, output, **kwargs)
        expected = gpu.render_head(context, template, output, **kwargs)
        assert np.array_equal(actual.info['depth_array'], expected.info['depth_array'])
        assert np.array_equal(np.asarray(actual), np.asarray(expected)), 'retired global effects draw normally'

        source = template.copy()
        source.putpixel((63, 16), (0, bit, 236, 255))
        native = template.copy()
        for face, rect in faces['outer'].items():
            native.paste(source.crop(faces['base'][face]), rect)
        x, y = faces['outer']['front'][:2]
        draw = mesh_adapter(pixel=(x + 1, y + 1), trim_corner=0, pixel_geometry=True)
        options = {'view': (.28, .19, .43), 'only_outer': True}
        actual = draw(context, source, output, **options)
        expected = draw(context, native, output, **options)
        assert np.count_nonzero(actual.info['depth_array'] < 1) > 128
        assert np.array_equal(actual.info['depth_array'], expected.info['depth_array'])
        assert np.array_equal(np.asarray(actual), np.asarray(expected)), 'trimmed outer remaps its own texel'


def check_one_sided_wrap(context, output):
    skin, faces = fixture()
    face_swap_options(skin)
    fx, fy, _, _ = faces['base']['front']
    skin.paste(CUT, faces['base']['front'])
    skin.putpixel((fx + 7, fy + 2), ADJACENT)
    view = (.75, .82, 1.4)
    full = [(BASE_MIN, BASE_MAX)]

    stamp(skin, faces, 'front', (7, 3, 8, 4), 128, 32, WRAP)
    frame = gpu.render_head(context, skin, output, outer=False, view=view)
    check_shape(frame, full + [((3, 0, 4), (4, 1, 6))], 'joined wrap needs both faces')
    for style, channel in ((REACH, 0), (SIDE_REACH, 2), (ADJACENT_REACH, 1)):
        stamp(skin, faces, 'front', (7, 3, 8, 4), 128, 32, style)
        frame = gpu.render_head(context, skin, output, outer=False, view=view)
        check_shape(frame, full + [((3, 0, 4), (6, 1, 6))], ('one-sided edge reach', style))
        x, y, z = model_points(frame).transpose(2, 0, 1)
        top_wall = (x > 4.03) & (x < 5.97) & (z > 4.03) & (z < 5.97) & (abs(y - 1) < .03)
        expect_color(frame, top_wall, channel, ('one-sided edge wall material', style))

    stamp(skin, faces, 'front', (7, 3, 8, 4), 0, 0, 0)
    set_options(skin, half=True)
    extension_options(skin, extended=True)
    stamp(skin, faces, 'front', (7, 0, 8, 1), 132, 24, REACH)
    frame = gpu.render_head(context, skin, output, outer=False, view=view)
    check_shape(frame, full + [((3, 3, 4.5), (5.5, 5.5, 6))], 'detached one-sided corner reach')


def check_directional_wrap(context, output):
    # The front and top charts point the texture's vertical axis along
    # different world coordinates. All seven masks have independent volumes.
    border = (3, 4)
    overhang = (4, 6)
    for face, pixel, z_outward in (('front', (7, 0), True), ('top', (7, 7), False)):
        skin, faces = fixture()
        face_swap_options(skin)
        u, v = pixel
        for mask in range(1, 8):
            stamp(skin, faces, face, (u, v, u + 1, v + 1), 128 + 16 * mask, 32, REACH)
            spans = [(border, border)]
            spans.extend(tangent for bit, tangent in ((1, (overhang, border)), (2, (border, overhang)),
                                                      (4, (overhang, overhang))) if mask & bit)
            boxes = [(BASE_MIN, BASE_MAX)]
            for horizontal, vertical in spans:
                axes = (horizontal, vertical, overhang) if z_outward else (horizontal, overhang, vertical)
                low, high = map(tuple, zip(*axes))
                boxes.append((low, high))
            frame = gpu.render_head(context, skin, output, outer=False, view=(.82, .85, 1.45))
            check_shape(frame, boxes, ('independent reach mask', face, mask))

    # A diagonal-only choice can't grow an isolated, non-corner border texel.
    skin, faces = fixture()
    face_swap_options(skin)
    stamp(skin, faces, 'front', (7, 3, 8, 4), 128 + 16 * 4, 32, REACH)
    frame = gpu.render_head(context, skin, output, outer=False, view=(.75, .6, 1.4))
    check_shape(frame, [(BASE_MIN, BASE_MAX), ((3, 0, 4), (4, 1, 6))],
                'diagonal-only does not grow a straight edge')


def main():
    context = gpu.Context(224, 224)
    try:
        with TemporaryDirectory() as temp:
            output = Path(temp) / 'frame.png'
            check_mixed_overlay(context, output)
            check_extended_geometry(context, output)
            check_adjacent_pixel(context, output)
            check_animated_depth(context, output)
            check_original_color_animation(context, output)
            check_layer_swap(context, output)
            check_native_artwork_flip(context, output)
            check_one_sided_wrap(context, output)
            check_directional_wrap(context, output)
        print(f'{context.renderer}: mixed outer layers, extended and detached voxels, '
              'adjacent materials, animated depths, inflated outer sculpting, layer artwork flips '
              'and directional wrapping passed.')
    finally:
        context.close()


if __name__ == '__main__':
    main()
