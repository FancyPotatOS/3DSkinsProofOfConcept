"""Check half-pixel depths, extrusion wall colors and inverted voxel surfaces on the GPU."""

from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

import validate_shaders as gpu
from validate_voxel_materials import (
    ADJACENT,
    CUBE,
    CUT,
    LEGACY,
    PARTS,
    REMOVED,
    WRAP,
    fixture,
    model_points,
)
from validate_voxel_motion import reference


FACE_COLOR, FACE_COLOR_WRAP = 212, 216
BASE_MIN, BASE_MAX = (-4, -4, -4), (4, 4, 4)


def set_options(skin, part='head', *, half=False, inverted=False):
    bit = 4 << PARTS.index(part)
    skin.putpixel((58, 16), (bit if inverted else 0, bit if half else 0, 224, 255))


def stamp(skin, faces, face, rect, operation, depth_byte, style):
    x, y, _, _ = faces['outer'][face]
    u0, v0, u1, v1 = rect
    skin.paste((operation, depth_byte, style, 0), (x + u0, y + v0, x + u1, y + v1))


def head_cut_boxes(face, depth):
    """Five rectangular solids around a 1x1 recess, in model pixel units."""
    x0, x1 = (-1, 0) if face == 'front' else (0, 1)
    z0 = -4 + depth if face == 'back' else -4
    z1 = 4 - depth if face == 'front' else 4
    return [((-4, -4, -4), (x0, 4, 4)), ((x1, -4, -4), (4, 4, 4)),
            ((x0, -4, -4), (x1, 0, 4)), ((x0, 1, -4), (x1, 4, 4)),
            ((x0, 0, z0), (x1, 1, z1))]


def exiting_depth(projection, view, model, boxes, size):
    """Analytic first exit from a box union, independent of the shader's voxel walk."""
    matrix = projection.astype(float) @ view @ model
    inv = np.linalg.inv(matrix)
    y, x = np.mgrid[:size, :size]
    ndc_x = (x + .5) * 2 / size - 1
    ndc_y = 1 - (y + .5) * 2 / size

    def unproject(depth):
        p = np.stack((ndc_x, ndc_y, np.full(x.shape, depth), np.ones(x.shape)), axis=-1) @ inv.T
        return p[..., :3] / p[..., 3:]

    start = unproject(-1)
    direction = unproject(0) - start
    intervals = []
    first = np.full(x.shape, np.inf)
    for lo, hi in boxes:
        with np.errstate(divide='ignore', invalid='ignore'):
            a, b = (lo - start) / direction, (hi - start) / direction
        entry = np.minimum(a, b).max(axis=-1)
        exit = np.maximum(a, b).min(axis=-1)
        valid = (exit > entry) & (exit > 0)
        first = np.minimum(first, np.where(valid, np.maximum(entry, 0), np.inf))
        intervals.append((entry, exit, valid))

    # Grow only the first connected component on the ray. Joined boxes must
    # not introduce invisible seams where their intervals meet exactly.
    last = np.where(np.isfinite(first), first, 0)
    for _ in intervals:
        for entry, exit, valid in intervals:
            joins = np.isfinite(first) & valid & (entry <= last + 1e-12)
            last = np.where(joins, np.maximum(last, exit), last)
    hit = np.isfinite(first)
    points = start[hit] + direction[hit] * last[hit, None]
    clip = points @ matrix[:, :3].T + matrix[:, 3]
    depth = np.ones(x.shape)
    depth[hit] = np.clip(.5 + .5 * clip[:, 2] / clip[:, 3], 0, 1)
    return depth


def check_shape(frame, boxes, label, *, mirrored=False, inverted=False):
    model = np.diag([-1. if mirrored else 1., 1., 1., 1.])
    oracle = exiting_depth if inverted else reference
    depth = frame.info['depth_array']
    wanted = oracle(frame.info['projection_matrix'], frame.info['modelview_matrix'],
                    model, np.array(boxes) / 16, depth.shape[0])
    wrong = np.count_nonzero((abs(depth - wanted) > .001) | ((depth < 1) != (wanted < 1)))
    assert wrong <= 8, (label, wrong)


def expect_color(image, mask, channel, label):
    rgb = np.asarray(image)[mask, :3]
    assert len(rgb) > 6, (label, 'fixture did not show the intended surface', len(rgb))
    assert np.all(rgb.argmax(axis=-1) == channel), (label, np.unique(rgb, axis=0).tolist())


def check_depths(context, output):
    checks = 0
    # The old decoder accepted noncanonical bytes. Check identical bytes with
    # and without the fractional flag, as well as both whole-pixel depths.
    for depth_byte, fractional, depth in [(8, False, 1), (24, False, 2), (8, True, .5),
                                         (16, True, 1), (24, True, 1.5), (32, True, 2)]:
        for operation in (64, 128):
            skin, faces = fixture()
            set_options(skin, half=fractional)
            style = REMOVED if operation == 64 else LEGACY
            stamp(skin, faces, 'front', (3, 3, 4, 4), operation, depth_byte, style)
            boxes = head_cut_boxes('front', depth) if operation == 64 else [
                (BASE_MIN, BASE_MAX), ((-1, 0, 4), (0, 1, 4 + depth))]
            for view, mirror in [((.62, .5, 1.24), False), ((-.62, -.42, 1.47), True)]:
                image = gpu.render_head(context, skin, output, outer=False, view=view, mirror=mirror)
                check_shape(image, boxes, (depth_byte, fractional, operation, mirror), mirrored=mirror)
                checks += 1
    return checks


def check_edge_colors(context, output):
    checks = 0
    for depth in (.5, 1.5):
        skin, faces = fixture()
        set_options(skin, half=True)
        skin.paste(CUT, faces['base']['front'])
        skin.paste(ADJACENT, faces['base']['left'])
        skin.paste(ADJACENT, faces['base']['top'])
        for marker, color in [(LEGACY, 0), (FACE_COLOR, 1)]:
            stamp(skin, faces, 'front', (3, 3, 4, 4), 128, int(depth * 16), marker)
            image = gpu.render_head(context, skin, output, outer=False, view=(.65, .5, 1.3))
            x, y, z = model_points(image).transpose(2, 0, 1)
            margin = .025
            along_x = (x > -1 + margin) & (x < -margin)
            along_y = (y > margin) & (y < 1 - margin)
            wall = ((abs(y - 1) < margin) & along_x) | ((abs(x) < margin) & along_y)
            wall &= (z > 4 + margin) & (z < 4 + depth - margin)
            cap = along_x & along_y & (abs(z - 4 - depth) < margin)
            expect_color(image, wall, color, ('edge color', depth, marker))
            expect_color(image, cap, 0, ('cap color', depth, marker))
            checks += 2

    # A wrapped two-axis extension has an exposed third side. Its color is
    # taken from that adjacent face when the originating extrusion requests it.
    skin, faces = fixture()
    set_options(skin, half=True)
    skin.paste(CUT, faces['base']['front'])
    skin.paste(ADJACENT, faces['base']['top'])
    stamp(skin, faces, 'left', (0, 3, 1, 5), 128, 8, WRAP)
    for marker, color in [(WRAP, 0), (FACE_COLOR_WRAP, 1)]:
        stamp(skin, faces, 'front', (7, 3, 8, 5), 128, 24, marker)
        image = gpu.render_head(context, skin, output, outer=False, view=(.75, .8, 1.3))
        boxes = [(BASE_MIN, BASE_MAX), ((3, -1, 4), (4, 1, 5.5)),
                 ((4, -1, 3), (4.5, 1, 4)), ((4, -1, 4), (4.5, 1, 5.5))]
        check_shape(image, boxes, ('mixed half-step wrap', marker))
        x, y, z = model_points(image).transpose(2, 0, 1)
        edge_top = (x > 4.02) & (x < 4.48) & (z > 4.02) & (z < 5.48) & (abs(y - 1) < .02)
        expect_color(image, edge_top, color, ('wrapped edge color', marker))
        checks += 2
    return checks


def check_hollow(context, output):
    checks = 0
    for operation in (0, 64, 128):
        skin, faces = fixture()
        set_options(skin, half=True, inverted=True)
        skin.paste(CUT, faces['base']['back'])
        boxes = [(BASE_MIN, BASE_MAX)]
        if operation:
            stamp(skin, faces, 'back', (3, 3, 4, 4), operation, 24, LEGACY)
            if operation == 64:
                boxes = head_cut_boxes('back', 1.5)
            else:
                boxes.append(((0, 0, -5.5), (1, 1, -4)))
        for view in [(0, 0, 1.35), (.42, .38, 1.35)]:
            image = gpu.render_head(context, skin, output, outer=False, view=view)
            check_shape(image, boxes, ('inverted outgoing surface', operation, view), inverted=True)
            checks += 1
            if view[0] == 0:
                x, y, z = model_points(image).transpose(2, 0, 1)
                back = (abs(z + 4) < .02) & (x < -.1) & (x > -3.9) & (abs(y) < 3.9)
                expect_color(image, back, 0, ('inverted back wall', operation))
                checks += 1
    return checks


def main():
    context = gpu.Context(224, 224)
    try:
        with TemporaryDirectory() as temp:
            output = Path(temp) / 'frame.png'
            counts = check_depths(context, output), check_edge_colors(context, output), check_hollow(context, output)
            print(f'{context.renderer}: {counts[0]} depth cases, {counts[1]} extrusion material/wrap checks, '
                  f'and {counts[2]} inverted voxel checks passed.')
    finally:
        context.close()


if __name__ == '__main__':
    main()
