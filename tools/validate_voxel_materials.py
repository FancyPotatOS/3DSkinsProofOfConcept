"""Exercise chisel color selection and extrusion joins on the actual GPU."""

from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from PIL import Image

import validate_shaders as gpu
from make_test_skins import VESE_HEADER, encode_program, skin_boxes
from validate_voxel_motion import reference


LEGACY, AGAINST, REMOVED, WRAP = 196, 200, 204, 208
PARTS = ('head', 'body', 'right_arm', 'right_leg', 'left_arm', 'left_leg')
CUBE = (24, 44, 224, 255)
ADJACENT = (24, 224, 44, 255)
CUT = (224, 24, 44, 255)


def fixture(part='head', slim=False):
    skin = Image.new('RGBA', (64, 64))
    faces = skin_boxes(slim)[part]
    for rect in faces['base'].values():
        skin.paste(CUBE, rect)
    flags = 34 | (16 if slim else 0)
    skin.putpixel((1, 0), (52, 68, flags * 4, 255))
    skin.putpixel((56, 16), (0, 4 << PARTS.index(part), 208, 255))
    return skin, faces


def paint(skin, faces, face, operation, depth, marker, region=None):
    x1, y1, x2, y2 = faces['outer'][face]
    if region is not None:
        u1, v1, u2, v2 = region
        assert 0 <= u1 < u2 <= x2 - x1 and 0 <= v1 < v2 <= y2 - y1
        x1, y1, x2, y2 = x1 + u1, y1 + v1, x1 + u2, y1 + v2
    skin.paste((operation, 16 * depth, marker, 0), (x1, y1, x2, y2))


def model_points(frame, mirrored=False):
    """Reconstruct model points from the returned depth buffer for test masks."""
    depth = frame.info['depth_array']
    height, width = depth.shape
    y, x = np.mgrid[:height, :width]
    ndc = np.stack(((x + .5) * 2 / width - 1, 1 - (y + .5) * 2 / height,
                    2 * depth - 1, np.ones(depth.shape)), axis=-1)
    matrix = frame.info['projection_matrix'].astype(float) @ frame.info['modelview_matrix']
    world = ndc @ np.linalg.inv(matrix).T
    xyz = world[..., :3] * (16 / world[..., 3:])
    if mirrored:
        xyz[..., 0] *= -1
    return xyz


def chisel_fixture(vese):
    skin, faces = fixture()
    if not vese:
        skin.paste(ADJACENT, faces['base']['front'])
        skin.putpixel((11, 11), CUT)
        return skin, faces

    # The source pixels are gray apart from their program addresses. The
    # expected color can only come from the selected source's VESE palette.
    skin.putpixel((0, 0), VESE_HEADER)
    gray = (96, 96, 96, 255)
    for slot, color in enumerate((CUBE, ADJACENT, CUT), 1):
        skin.putpixel((56 + slot, 32), (slot, 0, 0, 0))
        skin.putpixel((56 + slot, 40), color)
    for rect in faces['base'].values():
        skin.paste(encode_program(gray, 1), rect)
    skin.paste(encode_program(gray, 2), faces['base']['front'])
    skin.putpixel((11, 11), encode_program(gray, 3))
    return skin, faces


def check_chisel_case(context, output, depth, mirror, view, vese):
    skin, faces = chisel_fixture(vese)
    results = []
    for marker in (LEGACY, AGAINST, REMOVED):
        paint(skin, faces, 'front', 64, depth, marker, (3, 3, 4, 4))
        results.append(gpu.render_head(context, skin, output, outer=False,
                                       mirror=mirror, view=view))
    legacy, against, removed = results
    original_depth = legacy.info['depth_array']
    for image in (against, removed):
        assert np.array_equal(original_depth, image.info['depth_array']), (
            'Chisel material changed the geometry', depth, mirror, vese)
    # The front cut occupies x in [-1,0], y in [0,1], z in [4-depth,4].
    # Exclude edges so a floating-point tie cannot assign a pixel to a
    # different face, and exclude the floor to test the selected wall.
    x, y, z = model_points(legacy, mirror).transpose(2, 0, 1)
    margin = .025
    vertical = ((abs(x + 1) < margin) | (abs(x) < margin)) & (y > margin) & (y < 1 - margin)
    horizontal = ((abs(y) < margin) | (abs(y - 1) < margin)) & (x > -1 + margin) & (x < -margin)
    cut_depth = (z > 4 - depth + margin) & (z < 4 - margin)
    wall = (vertical | horizontal) & cut_depth & (original_depth < 1)
    assert np.count_nonzero(wall) > 15, ('No exposed chisel wall in fixture', depth, mirror, vese)
    for image, channel in [(legacy, 2), (against, 1), (removed, 0)]:
        wall_rgb = np.asarray(image)[wall, :3]
        assert np.all(wall_rgb.argmax(axis=-1) == channel), (
            'Wrong chisel wall source', depth, mirror, vese, channel, np.unique(wall_rgb, axis=0).tolist())


def check_chisel(context, output):
    checks = 0
    for vese in (False, True):
        for depth in (1, 2):
            for mirror, view in [(False, (.65, .4, 1.3)), (True, (-.65, -.4, 1.3))]:
                check_chisel_case(context, output, depth, mirror, view, vese)
                checks += 1
    return checks


def slab(low, high, axis, direction, depth):
    lo, hi = list(low), list(high)
    if direction > 0:
        lo[axis], hi[axis] = high[axis], high[axis] + depth
    else:
        lo[axis], hi[axis] = low[axis] - depth, low[axis]
    return tuple(lo), tuple(hi)


def wrap_fixtures():
    h = (-4, -4, -4), (4, 4, 4)
    side_axes = {'front': (2, 1), 'back': (2, -1), 'left': (0, 1),
                 'right': (0, -1), 'top': (1, 1), 'bottom': (1, -1)}
    for part, slim, half_width, half_height, half_depth in [('head', False, 4, 4, 4),
                                                             ('left_arm', True, 1.5, 6, 2)]:
        skin, faces = fixture(part, slim)
        for face in side_axes:
            paint(skin, faces, face, 128, 2, WRAP)
        high = (half_width + 2, half_height + 2, half_depth + 2)
        yield f'{part} larger cube', skin, part, slim, [((-high[0], -high[1], -high[2]), high)]

    skin, faces = fixture()
    for face in side_axes:
        paint(skin, faces, face, 128, 2, LEGACY)
    yield 'legacy unwrapped', skin, 'head', False, [h] + [slab(*h, axis, sign, 2) for axis, sign in side_axes.values()]

    for top_wrap in (True, False):
        skin, faces = fixture()
        paint(skin, faces, 'left', 128, 1, WRAP)
        paint(skin, faces, 'front', 128, 2, WRAP)
        paint(skin, faces, 'top', 128, 2, WRAP if top_wrap else LEGACY)
        if top_wrap:
            bounds = [((-4, -4, -4), (5, 6, 6))]
        else:
            # Top still extrudes normally. Only the front/left pair wraps.
            bounds = [((-4, -4, -4), (5, 4, 6)), ((-4, 4, -4), (4, 6, 4))]
        yield f'mixed depths, top wrap {top_wrap}', skin, 'head', False, bounds

    skin, faces = fixture()
    paint(skin, faces, 'front', 128, 2, WRAP, (7, 2, 8, 6))
    paint(skin, faces, 'left', 128, 1, WRAP, (0, 3, 1, 7))
    front_strip = ((3, -2, 4), (4, 2, 6))
    left_strip = ((4, -3, 3), (5, 1, 4))
    edge = ((4, -2, 4), (5, 1, 6))
    yield 'only overlapping edge texels wrap', skin, 'head', False, [h, front_strip, left_strip, edge]


def check_wrap(context, output):
    checks = 0
    for label, skin, part, slim, raw_bounds in wrap_fixtures():
        bounds = np.array(raw_bounds, dtype=float) / 16
        for mirror, view in [(False, (.94, .76, 1.3)), (False, (-.92, .55, -.97)),
                             (True, (-.94, .76, 1.3)), (True, (.92, .55, -.97))]:
            mesh = part + '_slim' if slim else part
            frame = gpu.render_head(context, skin, output, outer=False, mirror=mirror, view=view, part=mesh)
            model = np.diag([-1.0 if mirror else 1.0, 1.0, 1.0, 1.0])
            expected = reference(frame.info['projection_matrix'], frame.info['modelview_matrix'],
                                 model, bounds, context.width)
            depth = frame.info['depth_array']
            wrong = np.count_nonzero((abs(depth - expected) > .001) | ((depth < 1) != (expected < 1)))
            # The independent oracle and float shader can differ at a handful
            # of exact silhouette ties. Empty seams differ at many more pixels.
            assert wrong <= 8, ('Incorrect extrusion coverage or depth', label, view, mirror, wrong)
            checks += 1
    return checks


def check_wrap_color(context, output):
    skin, faces = fixture()
    skin.paste(ADJACENT, faces['base']['front'])
    skin.paste(CUT, faces['base']['left'])
    paint(skin, faces, 'front', 128, 2, WRAP, (7, 2, 8, 6))
    paint(skin, faces, 'left', 128, 1, WRAP, (0, 3, 1, 7))
    frame = gpu.render_head(context, skin, output, outer=False, view=(.94, .5, 1.3))
    x, y, z = model_points(frame).transpose(2, 0, 1)
    inside_edge = (y > -1.98) & (y < .98) & (frame.info['depth_array'] < 1)
    front = inside_edge & (x > 4.02) & (x < 4.98) & (abs(z - 6) < .02)
    left = inside_edge & (z > 4.02) & (z < 5.98) & (abs(x - 5) < .02)
    for mask, channel in [(front, 1), (left, 0)]:
        assert np.count_nonzero(mask) > 12, ('No visible wrapped face in fixture', channel)
        assert np.all(np.asarray(frame)[mask, :3].argmax(axis=-1) == channel), (
            'Wrapped texels should use the exposed face', channel)
    return 2


def main():
    context = gpu.Context(192, 192)
    try:
        with TemporaryDirectory() as temp:
            output = Path(temp) / 'voxel.png'
            chisel = check_chisel(context, output)
            wrap = check_wrap(context, output)
            wrap_color = check_wrap_color(context, output)
            print(f'{context.renderer}: {chisel} chisel color comparisons, {wrap} extrusion wrap views '
                  f'and {wrap_color} wrapped color checks passed.')
    finally:
        context.close()


if __name__ == '__main__':
    main()
