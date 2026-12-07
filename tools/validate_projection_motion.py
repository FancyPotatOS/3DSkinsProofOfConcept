"""GPU regression for camera bob embedded in Minecraft's projection matrix.

GameRenderer.renderLevel multiplies P by the walking bob's T*Rz*Rx. Moving
that same affine transform from P into ModelView leaves the physical scene
unchanged. This independently checks that ray geometry agrees for both matrix
representations, including chisel, hollow, and extrusion effects.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

import validate_shaders as gpu


def rotation(axis, degrees):
    a = np.deg2rad(degrees)
    c, s = np.cos(a), np.sin(a)
    m = np.eye(4, dtype=np.float32)
    first, second = {'x': (1, 2), 'y': (2, 0), 'z': (0, 1)}[axis]
    m[first, first] = m[second, second] = c
    m[first, second], m[second, first] = -s, s
    return m


def walking_bob(phase, amplitude=.12):
    """Match the actual bobView translation/rotation order in 26.3 bytecode."""
    s, c = np.sin(phase*np.pi), np.cos(phase*np.pi)
    translate = np.eye(4, dtype=np.float32)
    translate[:3, 3] = (s*amplitude*.5, -abs(c*amplitude), 0)
    return translate @ rotation('z', s*amplitude*3) @ rotation(
        'x', abs(np.cos(phase*np.pi-.2)*amplitude)*5)


def perspective(width, height, kind):
    near, far = .1, 10.
    f = 1/np.tan(np.deg2rad(40)/2)
    p = np.zeros((4, 4), dtype=np.float32)
    p[0, 0], p[1, 1], p[3, 2] = f*height/width, f, -1
    if kind == 'zero-to-one':
        p[2, 2], p[2, 3] = far/(near-far), far*near/(near-far)
    elif kind == 'reversed-zero-to-one':
        p[2, 2], p[2, 3] = near/(far-near), far*near/(far-near)
    elif kind == 'infinite-reversed-zero-to-one':
        p[2, 2], p[2, 3] = 0, near
    else:
        p[2, 2], p[2, 3] = -(far+near)/(far-near), -2*far*near/(far-near)
    return p


def compare(a, b):
    da, db = a.info['depth_array'], b.info['depth_array']
    covered_a, covered_b = da < 1, db < 1
    covered = covered_a & covered_b
    depth_error = np.abs(da-db)
    coverage_error = int(np.count_nonzero(covered_a != covered_b))
    depth_error_pixels = int(np.count_nonzero((depth_error > 2.e-5) & covered))
    rgba_error = int(np.count_nonzero(np.any(np.asarray(a) != np.asarray(b), axis=2)))
    # Subpixel raster/derivative roundoff may change a few texel-edge samples;
    # the old camera-origin bug changes hundreds/thousands of interior pixels.
    return {'coverage_difference_pixels': coverage_error,
            'significant_depth_difference_pixels': depth_error_pixels,
            'maximum_depth_error': float(np.max(depth_error[covered])) if np.any(covered) else 0,
            'rgba_difference_pixels': rgba_error,
            'passed': coverage_error <= 12 and depth_error_pixels <= 24 and rgba_error <= 96}


def render(context, assets, skin, destination, **kwargs):
    gpu.ASSETS, gpu.SHADERS = assets, assets/'minecraft/shaders'
    return gpu.render_head(context, skin, destination, **kwargs)


def check(context, assets, skin, output, *, phase, part, slim=False,
          projection='opengl', view=(.9, .65, 1.3), transform=None):
    motion = walking_bob(phase) if transform is None else transform
    defines = {'NO_CARDINAL_LIGHTING': '1', 'NO_OVERLAY': '1',
               'EMISSIVE': '1', 'ALPHA_CUTOUT': '0.1'}
    orthographic = projection == 'orthographic'
    if 'zero-to-one' in projection:
        defines['RENDERPEARL_DEPTH_IS_ZERO_TO_ONE'] = '1'
    kwargs = {'part': part+'_slim' if slim and part.endswith('_arm') else part,
              'mirror': part.startswith('left_'), 'model_scale': .9375,
              'view': view, 'defines': defines, 'orthographic': orthographic}
    if not orthographic:
        kwargs['projection_override'] = perspective(context.width, context.height, projection)
    a = render(context, assets, skin, output/'in-projection.png',
               projection_transform=motion, **kwargs)
    b = render(context, assets, skin, output/'in-modelview.png',
               modelview_transform=motion, **kwargs)
    result = {'part': part, 'slim': slim, 'phase': phase, 'projection': projection,
              **compare(a, b)}
    return result, a, b


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--assets', type=Path, default=Path('assets'))
    parser.add_argument('--baseline', type=Path, default=Path('backups/pre-motion-assets'))
    parser.add_argument('--output', type=Path, default=Path('tests/output/projection-motion'))
    parser.add_argument('--negative-only', action='store_true')
    args = parser.parse_args()
    assets, baseline, output = (gpu.ROOT/path for path in (args.assets, args.baseline, args.output))
    output.mkdir(parents=True, exist_ok=True)
    context = gpu.Context()
    cases = []
    try:
        negative = []
        wide = Image.open(gpu.ROOT/'test-skins/WarpedStem-custom.png').convert('RGBA')
        if baseline.exists():
            for part in ('head', 'body', 'right_arm'):
                row, a, b = check(context, baseline, wide, output, phase=.25, part=part)
                negative.append(row)
                a.save(output/f'old-{part}-in-projection.png')
                b.save(output/f'old-{part}-in-modelview.png')
        if not args.negative_only:
            for slim in (False, True):
                skin = Image.open(gpu.ROOT/('test-skins/slim/WarpedStem-custom.png'
                                          if slim else 'test-skins/WarpedStem-custom.png')).convert('RGBA')
                for part in ('head', 'body', 'right_arm', 'left_arm'):
                    for phase in np.arange(0., 2., .25):
                        row, a, b = check(context, assets, skin, output, phase=float(phase),
                                          part=part, slim=slim)
                        cases.append(row)
                        if not row['passed']:
                            stem = f'{"slim" if slim else "wide"}-{part}-{phase:.2f}'
                            a.save(output/f'{stem}-projection.png')
                            b.save(output/f'{stem}-modelview.png')
            # Extra conventions and a Z-translated camera: P[3][3]==0 is not a
            # general perspective test once affine camera effects are embedded.
            for projection in ('orthographic', 'zero-to-one', 'reversed-zero-to-one',
                               'infinite-reversed-zero-to-one'):
                for part in ('head', 'body', 'right_arm'):
                    row, a, b = check(context, assets, wide, output, phase=.25,
                                      part=part, projection=projection)
                    cases.append(row)
                    if not row['passed']:
                        a.save(output/f'{part}-{projection}-projection.png')
                        b.save(output/f'{part}-{projection}-modelview.png')
            translated = walking_bob(.25)
            translated[2, 3] = .08
            for part in ('head', 'body', 'right_arm'):
                row, a, b = check(context, assets, wide, output, phase=.25,
                                  part=part, transform=translated)
                row['z_translation'] = .08
                cases.append(row)
        report = {'renderer': context.renderer, 'tested': len(cases),
                  'passed': sum(row['passed'] for row in cases),
                  'failures': [row for row in cases if not row['passed']],
                  'negative_control': negative,
                  'negative_control_reproduced': bool(negative) and all(not row['passed'] for row in negative),
                  'cases': cases}
        (output/'validation.json').write_text(json.dumps(report, indent=2)+'\n')
        print(json.dumps({key:value for key,value in report.items() if key!='cases'}, indent=2))
        return bool(report['failures']) or not report['negative_control_reproduced']
    finally:
        context.close()
        gpu.ASSETS, gpu.SHADERS = gpu.ROOT/'assets', gpu.ROOT/'assets/minecraft/shaders'


if __name__ == '__main__':
    raise SystemExit(main())
