"""Verify near-plane clipping and foreground depth for an extruded head."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import numpy as np
from PIL import Image

import validate_shaders as gpu


def main():
    skin = Image.new('RGBA', (64, 64), (144, 176, 216, 255))
    skin.putpixel((1, 0), (52, 68, 136, 255))
    skin.putpixel((56, 16), (0, 4, 208, 255))
    skin.paste((128, 32, 196, 0), (40, 8, 48, 16))
    context = gpu.Context(128, 128)
    failures = []
    try:
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / 'frame.png'
            for distance in (.64, .52, .48, .46, .44, .42, .35, .30):
                base = gpu.render_head(context, skin, path, view=(0, 0, distance), outer=False)
                depth = base.info['depth_array']
                # At the center the front is 0.375 units out. If that face
                # is clipped, the back of the solid is still in the frustum.
                expected_surface = .375 if distance - .375 >= .1 else -.25
                view_z = expected_surface - distance
                clip = base.info['projection_matrix'] @ np.array([0, 0, view_z, 1])
                expected_depth = (clip[2] / clip[3] + 1) / 2
                if abs(depth[64, 64] - expected_depth) > 2e-5:
                    failures.append(f'{distance}: center depth {depth[64, 64]:.6f}, expected {expected_depth:.6f}')

                for foreground in (.45, .84, .97):
                    rect = (53, 25, 47, 81, foreground)
                    occluded = gpu.render_head(context, skin, path, view=(0, 0, distance), outer=False,
                                               depth_occluder=rect)
                    expected = depth.copy()
                    x, y, w, h, _ = rect
                    region = np.s_[context.height-y-h:context.height-y, x:x+w]
                    expected[region] = np.minimum(expected[region], foreground)
                    if not np.allclose(occluded.info['depth_array'], expected, atol=2e-6, rtol=0):
                        failures.append(f'{distance}, {foreground}: foreground depth mismatch')
    finally:
        context.close()
    if failures:
        print('\n'.join(failures))
        sys.exit(1)
    print('8 near-plane checks and 24 foreground-depth checks passed.')


if __name__ == '__main__':
    main()
