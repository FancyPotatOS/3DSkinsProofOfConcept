"""Check that batching a voxel head at different buffer offsets preserves it."""

from __future__ import annotations

import argparse
import inspect
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np
from PIL import Image

import validate_shaders as gpu
from validate_extrusion_sampling import fixture as arm_fixture
from validate_voxel_motion import fixture


def offset_renderer(base_vertex):
    """Exercise a real indexed draw with padding before the model vertices."""
    source = inspect.getsource(gpu.render_head)
    vertices = '    vertex_array = np.array(vertices, dtype=dtype)'
    draw = "    draw = context.fn('glDrawElements', None, C.c_uint, C.c_int, C.c_uint, C.c_void_p)"
    assert source.count(vertices) == 1 and source.count(draw) == 1
    source = source.replace(vertices, vertices + f'''
    vertex_array = np.concatenate((np.zeros({base_vertex}, dtype=dtype), vertex_array))''')
    source = source.replace(draw, f'''
    base_draw = context.fn('glDrawElementsBaseVertex', None, C.c_uint, C.c_int,
                           C.c_uint, C.c_void_p, C.c_int)
    def draw(mode, count, index_type, index_offset):
        base_draw(mode, count, index_type, index_offset, {base_vertex})'''.lstrip('\n'))
    namespace = dict(gpu.__dict__)
    exec(compile(source, '<voxel-base-vertex-mesh>', 'exec'), namespace)
    return namespace['render_head']


def run(cases):
    context = gpu.Context(128, 128)
    render = [offset_renderer(index) for index in range(8)]
    failures = []
    count = 0
    defines = {'NO_CARDINAL_LIGHTING': '1', 'NO_OVERLAY': '1', 'EMISSIVE': '1',
               'ALPHA_CUTOUT': '0.1', 'RENDERPEARL_INSTANCE_INDEX_INCLUDES_BASE_INSTANCE': '1'}
    try:
        with TemporaryDirectory() as tmp:
            target = Path(tmp) / 'frame.png'
            for label, part, skin in cases:
                for view in [(0, 0, 1.3), (.9, .65, 1.3), (-2.7, 1.95, 3.9)]:
                    for mirror in (False, True):
                        options = {'part': part, 'view': view, 'mirror': mirror, 'outer': False,
                                   'normal_quantize': True, 'defines': defines}
                        reference = gpu.render_head(context, skin, target, **options)
                        depth = reference.info['depth_array']
                        assert np.count_nonzero(depth < 1) > 100, f'No baseline part for {options}'
                        for base_vertex, draw in enumerate(render):
                            frame = draw(context, skin, target, **options)
                            changed_depth = np.count_nonzero(frame.info['depth_array'] != depth)
                            changed_rgba = np.count_nonzero(np.any(np.asarray(frame) != np.asarray(reference), axis=2))
                            if changed_depth or changed_rgba:
                                failures.append((label, view, mirror, base_vertex,
                                                 int(changed_depth), int(changed_rgba)))
                            count += 1
    finally:
        context.close()
    print(f'{context.renderer}: {count - len(failures)}/{count} base-vertex comparisons match exactly.')
    if failures:
        print('First differences as (fixture, view, mirrored, offset, depth pixels, RGBA pixels):')
        for failure in failures[:12]:
            print(failure)
        for label, _, _ in cases:
            selected = [failure for failure in failures if failure[0] == label]
            if selected:
                print(f'{label}: {len(selected)} mismatches, up to {max(row[-1] for row in selected)} RGBA pixels changed.')
    return failures


def old_indexing(preprocess):
    def transform(path, *args, **kwargs):
        source = preprocess(path, *args, **kwargs)
        if Path(path).name == 'entity.vsh':
            source, count = re.subn(r'vertexInDraw\s*-=\s*gl_BaseVertexARB;', '', source)
            assert count == 1, 'Could not restore the old absolute vertex-index calculation'
        return source
    return transform


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--skin', type=Path, help='Optional 64x64 voxel head PNG to use as the fixture')
    args = parser.parse_args()
    if args.skin:
        with Image.open(args.skin) as image:
            skin = image.convert('RGBA')
    else:
        skin, _ = fixture()
    cases = [(args.skin.name if args.skin else 'extruded head', 'head', skin),
             ('classic arm', 'right_arm', arm_fixture()),
             ('slim arm', 'left_arm_slim', arm_fixture(slim=True))]
    print('Draw-relative vertex indexing:')
    failures = run(cases)
    print('Previous absolute vertex indexing (required negative control):')
    with patch.object(gpu, 'preprocess', old_indexing(gpu.preprocess)):
        old_failures = run(cases[:1])
    if failures or len(old_failures) != 36 or any(case[3] % 4 == 0 for case in old_failures):
        raise SystemExit(1)


if __name__ == '__main__':
    main()
