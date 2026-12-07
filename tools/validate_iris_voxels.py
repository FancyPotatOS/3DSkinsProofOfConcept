"""Render the packaged Iris adapter on the same skinned quads as the core shader tests."""

from __future__ import annotations

import argparse
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

import numpy as np

import validate_shaders as gpu
import validate_voxel_extensions as cases
from make_test_skins import VESE_HEADER, encode_program
from validate_voxel_base_vertex import offset_renderer

HEADER = """#version 450 compatibility
#extension GL_ARB_shader_draw_parameters : enable
#define IS_IRIS
#define tex Sampler0
#define viewWidth ScreenSize.x
#define viewHeight ScreenSize.y
#define frameTimeCounter (GameTime * 1200.0)
uniform sampler2D Sampler0;
"""

VERTEX = """
#define VERTEX_SHADER
layout(location=0) in vec3 Position;
layout(location=2) in vec2 UV0;
layout(location=5) in vec3 Normal;
out vec2 texCoord;
out vec3 normal;
#define gl_ModelViewMatrix ModelViewMat
#define gl_ProjectionMatrix ProjMat
#define gl_Vertex vec4(Position, 1.0)
#include "/lib/3dskins/adapter.glsl"
void main() {
    texCoord = UV0;
    normal = normalize(mat3(transpose(inverse(ModelViewMat))) * Normal);
    gl_Position = ProjMat * ModelViewMat * vec4(Position, 1.0);
    skinIrisVertex(texCoord, normal);
}
"""

FRAGMENT = """
#define FRAGMENT_SHADER
in vec2 texCoord;
in vec3 normal;
layout(location=0) out vec4 fragColor;
#include "/lib/3dskins/adapter.glsl"
void main() {
    if (!skinIrisFragment()) discard;
    fragColor = skinIrisColor();
    if (fragColor.a < ALPHA_CUTOUT) discard;
    fragColor.rgb *= skinShade;
}
"""


def sources(pack: ZipFile):
    """Resolve shaderpack includes and supply the render harness' uniform blocks."""
    backup = gpu.ROOT / 'backups/vanilla-26.3-shaders/include'
    uniforms = '\n'.join((backup / f'{name}.glsl').read_text(encoding='utf-8')
                         for name in ('projection', 'dynamictransforms', 'globals'))
    includes = re.compile(r'^\s*#include "(/[^"]+)"\s*$', re.M)

    def expand(source: str) -> str:
        return includes.sub(lambda match: expand(
            pack.read('shaders' + match[1]).decode('utf-8-sig').replace('\r', '')), source)

    return {'.vsh': expand(VERTEX), '.fsh': expand(FRAGMENT)}, uniforms


def check_vertex_offsets(context, output):
    skin, faces = cases.fixture()
    cases.stamp(skin, faces, 'front', (4, 3, 5, 5), 128, 32, cases.LEGACY)
    for mirror in (False, True):
        options = dict(outer=False, mirror=mirror, view=(.6, .3, 1.4))
        reference = gpu.render_head(context, skin, output, **options)
        for start in (1, 2, 3, 7):
            result = offset_renderer(start)(context, skin, output, **options)
            assert np.array_equal(result.info['depth_array'], reference.info['depth_array']), (start, mirror)
            assert np.array_equal(np.asarray(result), np.asarray(reference)), (start, mirror)


def check_vese_palette(context, output):
    skin, faces = cases.fixture()
    skin.putpixel((1, 0), (0, 0, 0, 0))
    skin.putpixel((0, 0), VESE_HEADER)
    skin.putpixel((57, 32), (1, 2, 0x57, 0))
    first = (192, 24, 32, 255)
    second = (32, 188, 56, 255)
    skin.putpixel((57, 40), first)
    skin.putpixel((58, 40), second)
    skin.paste(encode_program((100, 100, 100, 255), 1), faces['base']['front'])
    for tick, color in ((2, second), (15, first)):
        frame = gpu.render_head(context, skin, output, outer=False,
                                view=(0, 0, 1.4), game_time=tick / 24000.0)
        assert frame.getpixel((context.width // 2, context.height // 2)) == color, (tick, color)


def run(archive: Path) -> None:
    with ZipFile(archive) as pack, TemporaryDirectory() as scratch:
        stages, uniforms = sources(pack)

        def preprocess(path: Path, defines: dict) -> str:
            macros = '\n'.join(f'#define {name} {value}' for name, value in defines.items()
                               if name != 'NO_CARDINAL_LIGHTING')
            return f'{HEADER}\n{macros}\n{uniforms}\n{stages[path.suffix]}'

        context = gpu.Context(224, 224)
        try:
            output = Path(scratch) / 'frame.png'
            with patch.object(gpu, 'preprocess', preprocess):
                cases.check_mixed_overlay(context, output)
                cases.check_extended_geometry(context, output)
                cases.check_adjacent_pixel(context, output)
                cases.check_animated_depth(context, output)
                cases.check_original_color_animation(context, output)
                cases.check_layer_swap(context, output)
                cases.check_native_artwork_flip(context, output)
                cases.check_one_sided_wrap(context, output)
                cases.check_directional_wrap(context, output)
                check_vertex_offsets(context, output)
                check_vese_palette(context, output)
            print(f'{context.renderer}: Iris adapter passed the skin geometry and VESE fixtures.')
        finally:
            context.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive', type=Path, nargs='?',
                        default=gpu.ROOT / 'dist/3D-Skins-Iris-Reimagined-r5.9.3.zip')
    run(parser.parse_args().archive)
