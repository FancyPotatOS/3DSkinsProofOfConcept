"""Exercise the non-emissive voxel shader with a real sampled lightmap."""
import argparse
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from PIL import Image

import validate_shaders as gpu


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--skin', type=Path, help='Additional extruded head PNG to check')
    args = parser.parse_args()
    context = gpu.Context(128, 128)
    checks = 0
    failures = []
    try:
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / 'frame.png'
            cases = [('head', gpu.ROOT/'test-skins/WarpedStem-extrude.png'),
                     ('left_arm', gpu.ROOT/'test-skins/WarpedStem-custom.png')]
            if args.skin:
                cases.append(('head', args.skin))
            for part, file in cases:
                with Image.open(file) as image:
                    skin = image.convert('RGBA')
                for view in [(.9, .65, 1.3), (2.7, 1.95, 3.9), (5.1, 3.3, 6.4)]:
                    kwargs = dict(part=part, view=view, mirror=part.startswith('left_'), outer=False,
                                  defines={'ALPHA_CUTOUT':'.1','NO_CARDINAL_LIGHTING':'1','NO_OVERLAY':'1'})
                    reference = gpu.render_head(context, skin, path, sky_light=15, **kwargs)
                    depth = reference.info['depth_array']
                    assert np.any(depth < 1), (part, view)
                    for level in [15, 11, 6, 0]:
                        actual = gpu.render_head(context, skin, path, sky_light=level, **kwargs)
                        different = np.count_nonzero(depth != actual.info['depth_array'])
                        if different:
                            failures.append((file.name, part, view, level, different))
                        checks += 1
                        if level == 0:
                            assert np.mean(np.asarray(actual)[depth < 1,:3]) < np.mean(np.asarray(reference)[depth < 1,:3])
    finally:
        context.close()
    print(f'{checks - len(failures)}/{checks} lightmap coverage and depth checks passed.')
    if failures:
        for row in failures:
            print(row)
        raise SystemExit(1)


if __name__=='__main__':
    main()
