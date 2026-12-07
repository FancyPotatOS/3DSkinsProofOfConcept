"""Measure core-shader GPU draw time with OpenGL timer queries.

This is an isolated resource-pack benchmark, not a Minecraft FPS measurement.
One scene sums six independently drawn body parts (72 ordinary skin quads).
Shader compilation, uploads, clears, synchronization and readbacks are excluded
from GPU query intervals. The same skin, scene and GPU are used for comparison.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import statistics

from PIL import Image

import validate_shaders as gpu

PARTS = ('head', 'body', 'right_arm', 'left_arm', 'right_leg', 'left_leg')
VIEWS = {'near': (.9, .65, 1.3), 'far': (2.7, 1.95, 3.9)}


def run(assets, resolutions, samples, output, label, skin_source=None):
    gpu.ASSETS = assets
    gpu.SHADERS = assets/'minecraft/shaders'
    skin_source = skin_source or gpu.ROOT/'test-skins/WarpedStem-custom.png'
    fixture = Image.open(skin_source).convert('RGBA')
    plain = fixture.copy()
    plain.putpixel((1, 0), (52, 68, 0, 255))
    output.mkdir(parents=True, exist_ok=True)
    source_hash = hashlib.sha256()
    for path in sorted(assets.rglob('*')):
        if path.is_file():
            source_hash.update(str(path.relative_to(assets)).encode())
            source_hash.update(path.read_bytes())
    report = {'label': label, 'assets': str(assets), 'asset_sha256': source_hash.hexdigest(),
              'skin_source':str(skin_source), 'skin_sha256':hashlib.sha256(Path(skin_source).read_bytes()).hexdigest(),
              'method': 'GL_TIME_ELAPSED around glDrawElements only; sum of six part medians',
              'warmup_draws': 2, 'samples_per_part': samples, 'scenes': []}
    for width, height in resolutions:
        context = gpu.Context(width, height)
        report['renderer'] = context.renderer
        report['opengl'] = context.version
        try:
            for view_name, view in VIEWS.items():
                for skin_name, skin in (('plain', plain), ('custom', fixture)):
                    parts = []
                    for part in PARTS:
                        rendered = gpu.render_head(context, skin, output/'last-benchmark-frame.png',
                                                   part=part, mirror=part.startswith('left_'),
                                                   view=view, model_scale=.9375,
                                                   benchmark_samples=samples)
                        times = rendered.info['gpu_draw_ms']
                        parts.append({'part': part, 'samples_ms': times,
                                      'median_ms': statistics.median(times),
                                      'minimum_ms': min(times), 'maximum_ms': max(times)})
                    scene = {'resolution': [width,height], 'view': view_name,
                             'skin': skin_name, 'parts': parts,
                             'total_gpu_draw_ms': sum(part['median_ms'] for part in parts)}
                    report['scenes'].append(scene)
                    print(f'{label} {width}x{height} {view_name} {skin_name}: '
                          f'{scene["total_gpu_draw_ms"]:.3f} ms GPU', flush=True)
        finally:
            context.close()
        (output/f'{label}.json').write_text(json.dumps(report, indent=2)+'\n')
    return report


def comparison(before_path, after_report, destination):
    before = json.loads(before_path.read_text())
    key = lambda row: (tuple(row['resolution']), row['view'], row['skin'])
    lookup = {key(row): row for row in before['scenes']}
    rows = []
    for after in after_report['scenes']:
        old = lookup.get(key(after))
        if not old:
            continue
        rows.append({'resolution': after['resolution'], 'view': after['view'], 'skin': after['skin'],
                     'before_ms': old['total_gpu_draw_ms'], 'after_ms': after['total_gpu_draw_ms'],
                     'speedup': old['total_gpu_draw_ms']/after['total_gpu_draw_ms']})
    result = {'renderer': after_report['renderer'], 'before_source_sha256': before['asset_sha256'],
              'after_source_sha256': after_report['asset_sha256'], 'scenes': rows}
    destination.write_text(json.dumps(result, indent=2)+'\n')
    print(json.dumps(result, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--assets', type=Path, default=Path('assets'))
    parser.add_argument('--label', default='after')
    parser.add_argument('--resolution', nargs='+', default=['256x256', '1280x720'])
    parser.add_argument('--samples', type=int, default=5)
    parser.add_argument('--output', type=Path, default=Path('tests/output/performance'))
    parser.add_argument('--compare', type=Path)
    parser.add_argument('--skin', type=Path, help='Optional read-only skin fixture')
    args = parser.parse_args()
    assets = (gpu.ROOT/args.assets).resolve()
    resolutions = [tuple(map(int, size.lower().split('x'))) for size in args.resolution]
    output = gpu.ROOT/args.output
    report = run(assets, resolutions, args.samples, output, args.label,
                 (gpu.ROOT/args.skin).resolve() if args.skin else None)
    if args.compare:
        comparison(gpu.ROOT/args.compare, report, output/'comparison.json')


if __name__ == '__main__':
    main()
