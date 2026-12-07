"""GPU validation for the routed WarpedStem head/torso/arm proof of concept.

Each routed part is compared to an independently selected legacy mode using
the same skin pixels. The normal legs are compared against the normal raster
path. Requires Pillow/numpy plus Windows OpenGL, as in validate_shaders.py.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from validate_shaders import Context, ROOT, render_head

PARTS = [
    ('head', 'Head: chiseled', 2),
    ('body', 'Torso: hollow', 1),
    ('right_arm', 'Right arm: raised pixels', 2),
    ('left_arm', 'Left arm: raised pixels', 2),
    ('right_leg', 'Right leg: standard', 0),
    ('left_leg', 'Left leg: standard', 0),
]


def legacy(image, flags, slim):
    result = image.copy()
    result.putpixel((1, 0), (52, 68, (flags | (16 if slim else 0))*4, 255))
    return result


def validate(context, source, slim, output):
    skin = Image.open(source).convert('RGBA')
    selector = skin.getpixel((1, 0))
    routing = skin.getpixel((56, 16))
    assert selector == (52, 68, (35 | (16 if slim else 0))*4, 255), selector
    assert routing == (8, 84, 208, 255), routing
    output.mkdir(parents=True, exist_ok=True)
    contact = Image.new('RGB', (context.width*3, (context.height+28)*2), '#10171e')
    labels = ImageDraw.Draw(contact)
    report = []
    for index, (part, label, mode) in enumerate(PARTS):
        render_part = part + '_slim' if slim and part.endswith('_arm') else part
        kwargs = {'part': render_part, 'mirror': part.startswith('left_'),
                  'model_scale': .9375}
        actual = render_head(context, skin, output/f'{part}-custom.png', **kwargs)
        reference = render_head(context, legacy(skin, mode, slim),
                                output/f'{part}-legacy-reference.png', **kwargs)
        plain = render_head(context, legacy(skin, 0, slim),
                            output/f'{part}-plain-reference.png', **kwargs)
        actual_depth, reference_depth, plain_depth = (
            image.info['depth_array'] for image in (actual, reference, plain))
        actual_mask, reference_mask = actual_depth < 1, reference_depth < 1
        both = actual_mask & reference_mask
        depth_error = float(np.max(np.abs(actual_depth[both]-reference_depth[both]))) if np.any(both) else 1
        coverage_error = int(np.count_nonzero(actual_mask != reference_mask))
        rgba_error = int(np.count_nonzero(np.any(np.array(actual) != np.array(reference), axis=2)))
        # Raster-vs-ray plane arithmetic may affect a handful of boundary
        # samples; selected legacy proxy modes must match exactly throughout.
        depth_tolerance = 5e-6 if mode == 0 else 1e-7
        passed = depth_error < depth_tolerance and coverage_error <= 4 and (rgba_error <= 4 if mode == 0 else rgba_error == 0)
        geometry_delta = actual_depth-plain_depth
        plain_mask = plain_depth < 1
        # Background depth is 1, not a recessed surface. Compare surface depth
        # only where both renders cover the pixel, and check lost coverage
        # independently so silhouette errors cannot pass as ordinary roundoff.
        deeper = int(np.count_nonzero((geometry_delta > .00001) & plain_mask & actual_mask))
        nearer = int(np.count_nonzero(geometry_delta < -.00001))
        native_removed = int(np.count_nonzero(plain_mask & ~actual_mask))
        if part == 'body':
            passed &= deeper > 0
        elif part == 'head':
            passed &= deeper > 0 and nearer == 0
        elif part.endswith('_arm'):
            passed &= nearer > 0 and deeper == 0 and native_removed <= 8
        else:
            passed &= deeper == 0 and nearer == 0
        report.append({'part': part, 'expected_legacy_mode': mode,
                       'max_depth_error': depth_error,
                       'coverage_difference_pixels': coverage_error,
                       'rgba_difference_pixels': rgba_error,
                       'deeper_pixels_than_plain': deeper,
                       'nearer_pixels_than_plain': nearer,
                       'native_base_coverage_removed_pixels': native_removed,
                       'passed': bool(passed)})
        x, y = (index % 3)*context.width, (index // 3)*(context.height+28)
        contact.paste(actual.convert('RGB'), (x, y))
        labels.text((x+10, y+context.height+6), label, fill='white')
    contact.save(output/'WarpedStem-custom-parts.png')
    # Routing bytes have no meaning when the routing flag is absent. This
    # directly checks that the original global hollow behavior still works.
    original_hollow = legacy(skin, 1, slim)
    mutated_route = original_hollow.copy()
    mutated_route.putpixel((56, 16), (252, 252, 208, 255))
    a = render_head(context, original_hollow, output/'legacy-hollow.png', part='body')
    b = render_head(context, mutated_route, output/'legacy-hollow-route-ignored.png', part='body')
    legacy_unchanged = bool(np.array_equal(np.array(a), np.array(b)) and
                            np.array_equal(a.info['depth_array'], b.info['depth_array']))
    result = {'skin': str(source.relative_to(ROOT)), 'slim': slim,
              'selector': list(selector), 'routing': list(routing),
              'parts': report, 'legacy_hollow_ignores_routing': legacy_unchanged,
              'preview': str((output/'WarpedStem-custom-parts.png').relative_to(ROOT)),
              'passed': bool(all(item['passed'] for item in report) and legacy_unchanged)}
    (output/'validation.json').write_text(json.dumps(result, indent=2)+'\n')
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--wide', default='test-skins/WarpedStem-custom.png')
    parser.add_argument('--slim', default='test-skins/slim/WarpedStem-custom.png')
    parser.add_argument('--output', default='tests/output/custom')
    args = parser.parse_args()
    for filename in (args.wide, args.slim):
        if not (ROOT/filename).exists():
            parser.error(f'Generate custom fixture first: {filename}')
    context = Context()
    try:
        report = {'renderer': context.renderer, 'opengl': context.version,
                  'wide': validate(context, ROOT/args.wide, False, ROOT/args.output/'wide'),
                  'slim': validate(context, ROOT/args.slim, True, ROOT/args.output/'slim')}
    finally:
        context.close()
    (ROOT/args.output/'validation.json').write_text(json.dumps(report, indent=2)+'\n')
    print(json.dumps(report, indent=2))
    if not (report['wide']['passed'] and report['slim']['passed']):
        raise SystemExit(1)


if __name__ == '__main__':
    main()
