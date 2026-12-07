"""Compile the shipped shaders with Minecraft 26.3's own shaderc DLL.

Unlike the OpenGL render harness, this retains gl_VertexIndex and uses the
Vulkan/SPIR-V frontend options from RenderPearl GlslCompiler. No downloads,
Java launcher, GPU context, or third party Python modules are required.
"""
from __future__ import annotations

import argparse
import ast
import ctypes as C
import hashlib
import json
import os
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
META = Path(os.environ.get('APPDATA', '')) / 'ModrinthApp/meta'
DEFAULT_DLL = META / 'natives/26.3-0.20.1/lwjgl/shaderc.dll'


def preprocess(path: Path, stack=()):
    """Resolve resource-pack includes, falling back to the retained vanilla.

    Compilation itself, including conditional preprocessing and macros, is
    handled by the unmodified shaderc frontend. Built-in identifiers are never
    renamed here.
    """
    if path in stack:
        raise ValueError(f'Recursive include: {path}')
    source = path.read_text(encoding='utf-8-sig')
    def include(match):
        name = match.group(1)
        namespace, name = name.split(':', 1) if ':' in name else ('minecraft', name)
        include_path = ROOT / 'assets' / namespace / 'shaders/include' / name
        if not include_path.exists() and namespace == 'minecraft':
            include_path = ROOT / 'backups/vanilla-26.3-shaders/include' / name
        return '\n' + preprocess(include_path, stack+(path,)) + '\n'
    return re.sub(r'^\s*#(?:moj_import|include)\s+<([^>]+)>\s*$', include,
                  source, flags=re.M)


def render_variants():
    """Share the OpenGL harness's declarative matrix without importing WGL."""
    tree = ast.parse((ROOT / 'tools/validate_shaders.py').read_text())
    function = next(n for n in tree.body if isinstance(n, ast.FunctionDef)
                    and n.name == 'compile_variants')
    assignment = next(n for n in function.body if isinstance(n, ast.Assign)
                      and any(isinstance(t, ast.Name) and t.id == 'variants'
                              for t in n.targets))
    variants = ast.literal_eval(assignment.value)
    variants['nonzero-base-vertex'] = {'RENDERPEARL_INSTANCE_INDEX_INCLUDES_BASE_INSTANCE': '1'}
    return variants


class Compiler:
    def __init__(self, path):
        self.dll = C.CDLL(str(path))
        def bind(name, result, *args):
            fn = getattr(self.dll, 'shaderc_'+name)
            fn.restype, fn.argtypes = result, args
            setattr(self, name, fn)
        pointer, size = C.c_void_p, C.c_size_t
        bind('compiler_initialize', pointer)
        bind('compiler_release', None, pointer)
        bind('compile_options_initialize', pointer)
        bind('compile_options_release', None, pointer)
        bind('compile_options_set_target_env', None, pointer, C.c_int, C.c_uint32)
        bind('compile_options_set_auto_bind_uniforms', None, pointer, C.c_bool)
        bind('compile_options_set_preserve_bindings', None, pointer, C.c_bool)
        bind('compile_options_set_generate_debug_info', None, pointer)
        bind('compile_options_set_optimization_level', None, pointer, C.c_int)
        bind('compile_options_add_macro_definition', None, pointer, C.c_char_p,
             size, C.c_char_p, size)
        bind('compile_into_spv', pointer, pointer, C.c_char_p, size, C.c_int,
             C.c_char_p, C.c_char_p, pointer)
        bind('result_get_compilation_status', C.c_int, pointer)
        bind('result_get_error_message', C.c_char_p, pointer)
        bind('result_get_length', size, pointer)
        bind('result_get_bytes', pointer, pointer)
        bind('result_release', None, pointer)
        self.compiler = self.compiler_initialize()
        if not self.compiler:
            raise RuntimeError('shaderc compiler initialization failed')

    def compile(self, source, stage, defines, source_name):
        options = self.compile_options_initialize()
        result = None
        try:
            # Exact calls from Minecraft 26.3 GlslCompiler.createBaseShaderOptions:
            self.compile_options_set_target_env(options, 0, 4202496)  # Vulkan1.2
            self.compile_options_set_auto_bind_uniforms(options, True)
            self.compile_options_set_preserve_bindings(options, False)
            self.compile_options_set_generate_debug_info(options)
            self.compile_options_set_optimization_level(options, 0)
            for key, value in defines.items():
                key, value = key.encode(), str(value).encode()
                self.compile_options_add_macro_definition(options, key, len(key),
                                                           value, len(value))
            data = source.encode('utf-8')
            result = self.compile_into_spv(self.compiler, data, len(data), stage,
                                           source_name.encode(), b'main', options)
            if not result:
                raise RuntimeError('shaderc returned no compilation result')
            status = self.result_get_compilation_status(result)
            message = self.result_get_error_message(result).decode('utf-8', 'replace')
            length = self.result_get_length(result)
            if status:
                return {'status': 'failed', 'compiler_status': status, 'message': message}
            spirv = C.string_at(self.result_get_bytes(result), length)
            assert spirv[:4] == b'\x03\x02\x23\x07', 'Invalid SPIR-V magic'
            return {'status': 'passed', 'spirv_bytes': length,
                    'spirv_sha256': hashlib.sha256(spirv).hexdigest(), 'message': message}
        finally:
            if result:
                self.result_release(result)
            self.compile_options_release(options)

    def close(self):
        self.compiler_release(self.compiler)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--shaderc', type=Path, default=DEFAULT_DLL)
    parser.add_argument('--report', type=Path, default=ROOT/'tests/output/spirv-validation.json')
    args = parser.parse_args()
    variants = render_variants()
    # Exercise every OIT coefficient attachment layout and the backend flags.
    variants.update({
        'oit-4-coefficients': {'OIT':'1', 'OIT_ACCUMULATE':'1',
                             'OIT_COEFF_COUNT':'4','OIT_WAVELET_RANK':'1',
                             'OIT_COEFF_ATTACHMENT_COUNT':'1'},
        'oit-16-coefficients': {'OIT':'1', 'OIT_ACCUMULATE':'1',
                              'OIT_COEFF_COUNT':'16','OIT_WAVELET_RANK':'3',
                              'OIT_COEFF_ATTACHMENT_COUNT':'4'},
        'all-backend-flags': {'RENDERPEARL_DEPTH_IS_ZERO_TO_ONE':'',
                             'RENDERPEARL_EXPLICIT_DEPTH_INVARIANCE':'',
                             'RENDERPEARL_INSTANCE_INDEX_INCLUDES_BASE_INSTANCE':''},
    })
    sources = {stage:preprocess(ROOT/f'assets/minecraft/shaders/core/entity.{suffix}')
               for stage,suffix in [(0,'vsh'),(1,'fsh')]}
    compiler = Compiler(args.shaderc)
    report = {
        'compiler': str(args.shaderc),
        'compiler_sha256': hashlib.sha256(args.shaderc.read_bytes()).hexdigest(),
        'options': {'target_env':'vulkan', 'vulkan_version':'1.2',
                    'auto_bind_uniforms':True, 'preserve_bindings':False,
                    'generate_debug_info':True, 'optimization_level':0},
        'source_sha256': {str(stage):hashlib.sha256(source.encode()).hexdigest()
                          for stage,source in sources.items()},
        'variants': {},
    }
    try:
        # This negative control reproduces the user's error and guards against
        # accidentally turning the SPIR-V check into another OpenGL-only check.
        bad_source = sources[0].replace('gl_VertexIndex', 'gl_VertexID')
        bad = compiler.compile(bad_source, 0, {}, 'regression/gl_VertexID')
        report['rejects_opengl_vertex_id'] = (
            bad['status']=='failed' and 'gl_VertexID' in bad['message'])
        report['vertex_id_regression_message'] = bad['message']
        for name, defines in variants.items():
            defines = dict(defines)
            if 'OIT' in defines:
                defines.setdefault('OIT_COEFF_COUNT','8')
                defines.setdefault('OIT_WAVELET_RANK','2')
                defines.setdefault('OIT_COEFF_ATTACHMENT_COUNT','2')
            result = {'defines':defines}
            for stage,label in [(0,'vertex'),(1,'fragment')]:
                result[label] = compiler.compile(sources[stage],stage,defines,
                                                 f'minecraft:core/entity.{label}')
            report['variants'][name] = result
    finally:
        compiler.close()
    failures = [f'{name}/{stage}: {entry[stage]["message"]}'
                for name,entry in report['variants'].items()
                for stage in ['vertex','fragment'] if entry[stage]['status']!='passed']
    if not report['rejects_opengl_vertex_id']:
        failures.append('SPIR-V regression negative control did not reject gl_VertexID')
    report['summary'] = {'variants':len(variants), 'compiled_stages':len(variants)*2,
                         'failed_stages':len(failures), 'passed':not failures}
    args.report.parent.mkdir(parents=True,exist_ok=True)
    args.report.write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report['summary'],indent=2))
    for failure in failures:
        print(failure)
    return bool(failures)


if __name__=='__main__':
    sys.exit(main())
