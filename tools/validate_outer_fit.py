"""Verify the outer-sculpt seam against native player geometry on the GPU.

The model fixtures use the installed Fresh Animations player headwear/jacket
inflation and a rotated, vertically scaled leg. Their ray-depth oracle uses
only the authored model box and extrusion, independently of the shader.
"""

from __future__ import annotations

import argparse
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import numpy as np

import validate_shaders as gpu
from validate_projection_motion import rotation
from validate_voxel_extensions import extension_options, face_swap_options
from validate_voxel_half_steps import expect_color
from validate_voxel_materials import ADJACENT, CUT, LEGACY, fixture, model_points
from validate_voxel_motion import reference


DIMENSIONS = {'head': (8, 8, 8), 'body': (8, 12, 4), 'right_leg': (4, 12, 4)}
MODEL_PADS = {'vanilla': {'head': .5, 'body': .25},
              'fresh-player': {'head': .49, 'body': .24}}


def render_seam(context, output, part, pad, pose):
    skin, faces = fixture(part)
    extension_options(skin, part, mixed=True)
    face_swap_options(skin, [(part, 'top')])
    for face, rect in faces['outer'].items():
        skin.paste(ADJACENT if face == 'top' else CUT, rect)
    skin.paste((128, 32, LEGACY, 255), faces['base']['top'])
    return gpu.render_head(context, skin, output, part=part, outer_pad=pad,
                           view=(.23, .83, 1.34), bone_transform=pose,
                           normal_quantize=True)


def assert_seam(frame, part, pad, pose):
    dimensions = np.array(DIMENSIONS[part], dtype=float)
    half = dimensions / 2 + pad
    cap_y = half[1] + 2 * (dimensions[1] + 2 * pad) / dimensions[1]
    boxes = [(-half, half),
             ((-half[0], half[1], -half[2]), (half[0], cap_y, half[2]))]
    depth = frame.info['depth_array']
    expected = reference(frame.info['projection_matrix'], frame.info['modelview_matrix'],
                         pose, np.array(boxes) / 16, depth.shape[0])
    missing = np.count_nonzero((depth < 1) != (expected < 1))
    assert missing <= 8, (part, pad, 'silhouette pixels', missing)
    visible = (expected < 1) & (depth < 1)
    error = np.percentile(np.abs(depth[visible] - expected[visible]), 98)
    assert error < 2e-5, (part, pad, 'ray depth error', error)

    # Verify both colors and their physical surfaces at the stitched edge.
    # Depth must match closely enough to catch the former .01-pixel mismatch.
    local = (model_points(frame) - 16 * pose[:3, 3]) @ np.linalg.inv(pose[:3, :3]).T
    x, y, z = local.transpose(2, 0, 1)
    front = (abs(x) < half[0] - .1) & (abs(z - half[2]) < .003)
    cap = ((abs(x) < half[0] - .1) & (abs(z) < half[2] - .1) &
           (abs(y - cap_y) < .003))
    expect_color(frame, cap, 1, f'{part} fitted extrusion cap')
    expect_color(frame, front & (y > half[1] + .04) & (y < half[1] + .32), 1,
                 f'{part} fitted sculpt above seam')
    expect_color(frame, front & (y < half[1] - .04) & (y > half[1] - .32), 0,
                 f'{part} native layer below seam')
    print(f'{part}: native pad {pad:.2f}, {missing} silhouette differences, '
          f'98th-percentile depth error {error:.2g}', flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--assets', type=Path, default=gpu.ASSETS,
                        help='Assets directory from the selected model-fit resource pack.')
    parser.add_argument('--fit', choices=MODEL_PADS, default='vanilla')
    parser.add_argument('--previous-pack', type=Path,
                        help='Check that a pre-fix ZIP fails at the Fresh Animations seams.')
    args = parser.parse_args()
    if args.previous_pack and args.fit != 'fresh-player':
        parser.error('--previous-pack requires --fit fresh-player')
    fit_cases = [(part, pad, np.eye(4)) for part, pad in MODEL_PADS[args.fit].items()]
    # The two horizontal axes share a scale while the height has its own.
    pose = rotation('z', 8) @ rotation('x', -7) @ np.diag([1.28, .83, 1.28, 1.])
    cases = [*fit_cases, ('right_leg', .25, pose)]
    context = gpu.Context(256, 256)
    try:
        with TemporaryDirectory() as temp:
            output = Path(temp) / 'frame.png'
            gpu.ASSETS = args.assets.resolve()
            gpu.SHADERS = gpu.ASSETS / 'minecraft/shaders'
            for part, pad, pose in cases:
                assert_seam(render_seam(context, output, part, pad, pose), part, pad, pose)
            if args.previous_pack:
                with ZipFile(args.previous_pack) as previous:
                    previous.extractall(temp, [name for name in previous.namelist()
                                               if name.startswith('assets/')])
                gpu.ASSETS = Path(temp) / 'assets'
                gpu.SHADERS = gpu.ASSETS / 'minecraft/shaders'
                for part, pad, pose in fit_cases:
                    frame = render_seam(context, output, part, pad, pose)
                    try:
                        assert_seam(frame, part, pad, pose)
                    except AssertionError as error:
                        print(f'Previous-pack negative control caught {error}')
                    else:
                        raise AssertionError(f'Previous {part} unexpectedly fits the native layer')
        print(f'{context.renderer}: {args.fit} native outer-layer seams and nonuniform leg passed.')
    finally:
        context.close()


if __name__ == '__main__':
    main()
