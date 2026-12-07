"""Render Minecraft core shaders on the installed Windows OpenGL driver.

No third party OpenGL bindings or visible window are needed. Pillow/numpy are
used only for the optional render probes. Run from any directory.
Minecraft's production compiler uses SPIR-V and gl_VertexIndex. This OpenGL
preview translates that builtin only; it is not a substitute for SPIR-V checks.
"""
from __future__ import annotations

import argparse
import ctypes as C
from ctypes import wintypes as W
import json
from pathlib import Path
import re
import struct

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / 'assets'
SHADERS = ASSETS / 'minecraft/shaders'
GL = C.WinDLL('opengl32.dll')
U32 = C.WinDLL('user32.dll')
GDI = C.WinDLL('gdi32.dll')
BYTE, DWORD, WORD = C.c_ubyte, W.DWORD, W.WORD


class PFD(C.Structure):
    _fields_ = [('nSize', WORD), ('nVersion', WORD), ('dwFlags', DWORD),
               ('iPixelType', BYTE), ('cColorBits', BYTE), ('cRedBits', BYTE),
               ('cRedShift', BYTE), ('cGreenBits', BYTE), ('cGreenShift', BYTE),
               ('cBlueBits', BYTE), ('cBlueShift', BYTE), ('cAlphaBits', BYTE),
               ('cAlphaShift', BYTE), ('cAccumBits', BYTE), ('cAccumRedBits', BYTE),
               ('cAccumGreenBits', BYTE), ('cAccumBlueBits', BYTE),
               ('cAccumAlphaBits', BYTE), ('cDepthBits', BYTE), ('cStencilBits', BYTE),
               ('cAuxBuffers', BYTE), ('iLayerType', BYTE), ('bReserved', BYTE),
               ('dwLayerMask', DWORD), ('dwVisibleMask', DWORD), ('dwDamageMask', DWORD)]


class Context:
    def __init__(self, width=256, height=256):
        self.width, self.height = width, height
        U32.CreateWindowExW.argtypes = [DWORD, W.LPCWSTR, W.LPCWSTR, DWORD,
                                      C.c_int, C.c_int, C.c_int, C.c_int,
                                      W.HWND, W.HMENU, W.HINSTANCE, W.LPVOID]
        U32.CreateWindowExW.restype = W.HWND
        U32.GetDC.argtypes = [W.HWND]
        U32.GetDC.restype = W.HDC
        self.hwnd = U32.CreateWindowExW(0, 'STATIC', 'Shader validation (hidden)',
                                      0, 0, 0, width, height, None, None, None, None)
        if not self.hwnd:
            raise C.WinError()
        self.hdc = U32.GetDC(self.hwnd)
        pfd = PFD(nSize=C.sizeof(PFD), nVersion=1, dwFlags=0x04 | 0x20,
                  iPixelType=0, cColorBits=32, cAlphaBits=8,
                  cDepthBits=24, iLayerType=0)
        GDI.ChoosePixelFormat.argtypes = [W.HDC, C.POINTER(PFD)]
        GDI.SetPixelFormat.argtypes = [W.HDC, C.c_int, C.POINTER(PFD)]
        pixel_format = GDI.ChoosePixelFormat(self.hdc, C.byref(pfd))
        if not pixel_format or not GDI.SetPixelFormat(self.hdc, pixel_format, C.byref(pfd)):
            raise C.WinError()
        GL.wglCreateContext.argtypes = [W.HDC]
        GL.wglCreateContext.restype = W.HANDLE
        GL.wglMakeCurrent.argtypes = [W.HDC, W.HANDLE]
        self.hglrc = GL.wglCreateContext(self.hdc)
        if not self.hglrc or not GL.wglMakeCurrent(self.hdc, self.hglrc):
            raise C.WinError()
        GL.wglGetProcAddress.argtypes = [C.c_char_p]
        GL.wglGetProcAddress.restype = C.c_void_p
        self.get_string = self.fn('glGetString', C.c_char_p, C.c_uint)
        self.vendor = self.get_string(0x1F00).decode()
        self.renderer = self.get_string(0x1F01).decode()
        self.version = self.get_string(0x1F02).decode()

    def fn(self, name, restype, *argtypes):
        pointer = GL.wglGetProcAddress(name.encode())
        if pointer and pointer not in (1, 2, 3, -1, 0xffffffffffffffff):
            return C.WINFUNCTYPE(restype, *argtypes)(pointer)
        fn = getattr(GL, name)
        fn.restype, fn.argtypes = restype, list(argtypes)
        return fn

    def compile(self, source, shader_type):
        shader = self.fn('glCreateShader', C.c_uint, C.c_uint)(shader_type)
        encoded = source.encode()
        pointer = C.c_char_p(encoded)
        self.fn('glShaderSource', None, C.c_uint, C.c_int,
                C.POINTER(C.c_char_p), C.POINTER(C.c_int))(shader, 1, C.byref(pointer), None)
        self.fn('glCompileShader', None, C.c_uint)(shader)
        okay = C.c_int()
        self.fn('glGetShaderiv', None, C.c_uint, C.c_uint, C.POINTER(C.c_int))(
            shader, 0x8B81, C.byref(okay))
        if not okay.value:
            log = C.create_string_buffer(65536)
            self.fn('glGetShaderInfoLog', None, C.c_uint, C.c_int,
                    C.POINTER(C.c_int), C.c_void_p)(shader, len(log), None, log)
            raise RuntimeError(log.value.decode())
        return shader

    def program(self, vertex, fragment):
        vs, fs = self.compile(vertex, 0x8B31), self.compile(fragment, 0x8B30)
        program = self.fn('glCreateProgram', C.c_uint)()
        attach = self.fn('glAttachShader', None, C.c_uint, C.c_uint)
        attach(program, vs)
        attach(program, fs)
        self.fn('glLinkProgram', None, C.c_uint)(program)
        okay = C.c_int()
        self.fn('glGetProgramiv', None, C.c_uint, C.c_uint, C.POINTER(C.c_int))(
            program, 0x8B82, C.byref(okay))
        if not okay.value:
            log = C.create_string_buffer(65536)
            self.fn('glGetProgramInfoLog', None, C.c_uint, C.c_int,
                    C.POINTER(C.c_int), C.c_void_p)(program, len(log), None, log)
            raise RuntimeError(log.value.decode())
        self.fn('glDeleteShader', None, C.c_uint)(vs)
        self.fn('glDeleteShader', None, C.c_uint)(fs)
        return program

    def close(self):
        GL.wglMakeCurrent(self.hdc, None)
        GL.wglDeleteContext.argtypes = [W.HANDLE]
        GL.wglDeleteContext(self.hglrc)
        U32.ReleaseDC.argtypes = [W.HWND, W.HDC]
        U32.ReleaseDC(self.hwnd, self.hdc)
        U32.DestroyWindow.argtypes = [W.HWND]
        U32.DestroyWindow(self.hwnd)


def preprocess(path, defines=None, stack=()):
    path = Path(path)
    if path in stack:
        raise ValueError(f'Recursive shader include: {path}')
    source = path.read_text(encoding='utf-8-sig')
    pattern = re.compile(r'^\s*#(?:moj_import|include)\s+<([^>]+)>\s*$', re.M)

    def include(match):
        name = match.group(1)
        namespace, name = name.split(':', 1) if ':' in name else ('minecraft', name)
        if namespace != 'minecraft':
            include_path = ASSETS / namespace / 'shaders/include' / name
        else:
            include_path = SHADERS / 'include' / name
            if not include_path.exists():
                include_path = ROOT / 'backups/vanilla-26.3-shaders/include' / name
        return '\n' + preprocess(include_path, stack=stack + (path,)) + '\n'

    source = pattern.sub(include, source)
    # Production sources use RenderPearl's SPIR-V builtin. Only translate inside
    # this OpenGL preview harness, never in resource-pack files.
    source = re.sub(r'\bgl_VertexIndex\b', 'gl_VertexID', source)
    # RenderPearl also emits GLSL 330 when its Vulkan frontend used 450.
    source = re.sub(r'^#version 450\b', '#version 330', source)
    if defines:
        version_line, rest = source.split('\n', 1)
        source = version_line + '\n' + '\n'.join(
            f'#define {key} {value}' for key, value in defines.items()) + '\n' + rest
    return source


def compile_variants(context):
    variants = {
        'player-cutout': {'ALPHA_CUTOUT': '0.1'},
        'player-translucent': {},
        'player-no-overlay': {'NO_OVERLAY': '1', 'ALPHA_CUTOUT': '0.1'},
        'emissive': {'EMISSIVE': '1', 'NO_OVERLAY': '1', 'NO_CARDINAL_LIGHTING': '1'},
        'per-face-lighting': {'PER_FACE_LIGHTING': '1'},
        'texture-matrix': {'APPLY_TEXTURE_MATRIX': '1'},
        'glint': {'GLINT': '1'},
        'dissolve': {'DISSOLVE': '1'},
        'oit-depth-bounds': {'OIT': '1', 'OIT_ALPHA_ONLY': '1', 'OIT_DEPTH_BOUNDS': '1'},
        'oit-transmittance': {'OIT': '1', 'OIT_ALPHA_ONLY': '1', 'OIT_TRANSMITTANCE': '1'},
        'oit-accumulate': {'OIT': '1', 'OIT_ACCUMULATE': '1'},
        'oit-additive': {'OIT': '1', 'OIT_ADDITIVE': '1', 'OIT_ACCUMULATE': '1'},
        'zero-to-one-depth': {'RENDERPEARL_DEPTH_IS_ZERO_TO_ONE': '1'},
        'explicit-depth': {'RENDERPEARL_EXPLICIT_DEPTH_INVARIANCE': '1'},
        'oit-zero-to-one-explicit-depth': {'OIT': '1', 'OIT_ACCUMULATE': '1',
            'RENDERPEARL_DEPTH_IS_ZERO_TO_ONE': '1', 'RENDERPEARL_EXPLICIT_DEPTH_INVARIANCE': '1'},
    }
    result = {}
    for name, defines in variants.items():
        if 'OIT' in defines:
            defines = dict(defines, OIT_COEFF_COUNT='8', OIT_WAVELET_RANK='2',
                           OIT_COEFF_ATTACHMENT_COUNT='2')
        try:
            program = context.program(preprocess(SHADERS / 'core/entity.vsh', defines),
                                      preprocess(SHADERS / 'core/entity.fsh', defines))
            context.fn('glDeleteProgram', None, C.c_uint)(program)
            result[name] = 'passed'
        except Exception as error:
            result[name] = {'error': str(error)}
    return result


def render_head(context, skin, destination, defines=None, view=(0.9, 0.65, 1.3),
                outer=True, mirror=False, shader_root=None, part='head', only_outer=False,
                model_scale=1.0, benchmark_samples=0, benchmark_warmup=2,
                orthographic=False, projection_transform=None, modelview_transform=None,
                bone_transform=None, projection_override=None, normal_quantize=False,
                depth_occluder=None, sky_light=None, game_time=.25, outer_pad=None):
    """Render the actual entity shader on a vanilla head with culling enabled.

    The texture has Minecraft's top-down file coordinates, copied directly into
    GL rows (matching the game's skin upload convention). The model consists of
    six independent four-vertex quads using ModelPart.Polygon's UV corner order.

    Optional transforms use conventional numpy row-major 4x4 matrices operating
    on column vectors. ``projection_transform`` postmultiplies the projection,
    so passing T @ R models Minecraft camera bob in P @ T @ R. The model-view
    transform premultiplies the camera view; a bone transform acts on positions
    and inverse-transpose normals before the camera view. ``projection_override``
    replaces the canonical projection before its optional post-transform.
    ``normal_quantize`` emulates Minecraft's signed-byte vertex normal packing:
    clamp to [-1,1], multiply by 127, truncate toward zero, then normalized-byte
    decoding. It runs after the CPU bone pose and before the GPU model-view.
    ``outer_pad`` overrides the native model's outer inflation in skin texels.
    """
    import numpy as np
    from PIL import Image

    def matrix4(value, name):
        result = np.asarray(value, dtype=np.float32)
        if result.shape != (4, 4) or not np.all(np.isfinite(result)):
            raise ValueError(f'{name} must be a finite 4x4 matrix')
        return result

    bone_matrix = matrix4(bone_transform, 'bone_transform') if bone_transform is not None else None
    bone_normal_matrix = np.linalg.inv(bone_matrix[:3,:3]).T if bone_matrix is not None else None
    defines = defines or {'NO_CARDINAL_LIGHTING': '1', 'NO_OVERLAY': '1', 'EMISSIVE': '1', 'ALPHA_CUTOUT': '0.1'}
    shader_root = shader_root or SHADERS
    vertex_path = shader_root / 'core/entity.vsh'
    if not vertex_path.exists():
        vertex_path = ROOT / 'backups/vanilla-26.3-shaders/core/entity.vsh'
    program = context.program(preprocess(vertex_path, defines),
                              preprocess(shader_root / 'core/entity.fsh', defines))
    context.fn('glUseProgram', None, C.c_uint)(program)

    def new_id(function):
        value = C.c_uint()
        context.fn(function, None, C.c_int, C.POINTER(C.c_uint))(1, C.byref(value))
        return value.value

    def buffer(target, data):
        value = new_id('glGenBuffers')
        context.fn('glBindBuffer', None, C.c_uint, C.c_uint)(target, value)
        pointer = C.create_string_buffer(data)
        context.fn('glBufferData', None, C.c_uint, C.c_ssize_t, C.c_void_p,
                   C.c_uint)(target, len(data), pointer, 0x88E4)
        return value

    def ubo(name, binding, data):
        index = context.fn('glGetUniformBlockIndex', C.c_uint, C.c_uint, C.c_char_p)(program, name.encode())
        if index == 0xffffffff:
            return
        value = buffer(0x8A11, data)
        context.fn('glUniformBlockBinding', None, C.c_uint, C.c_uint, C.c_uint)(program, index, binding)
        context.fn('glBindBufferBase', None, C.c_uint, C.c_uint, C.c_uint)(0x8A11, binding, value)

    eye = np.array(view, dtype=np.float32)
    forward = -eye / np.linalg.norm(eye)
    up_reference = [0, 0, 1] if abs(forward[1]) > .99999 else [0, 1, 0]
    side = np.cross(forward, up_reference)
    side /= np.linalg.norm(side)
    up = np.cross(side, forward)
    modelview = np.eye(4, dtype=np.float32)
    modelview[:3, :3] = [side, up, -forward]
    modelview[:3, 3] = -modelview[:3, :3] @ eye
    if modelview_transform is not None:
        modelview = matrix4(modelview_transform, 'modelview_transform') @ modelview
    projection = np.zeros((4, 4), dtype=np.float32)
    f = 1.0 / np.tan(np.deg2rad(40) / 2)
    if orthographic:
        projection[0, 0] = 2.0 * context.height/context.width
        projection[1, 1] = 2.0
        projection[2, 2] = -2.0/(10-.1)
        projection[2, 3] = -(10+.1)/(10-.1)
        projection[3, 3] = 1.0
    else:
        projection[0, 0] = f * context.height/context.width
        projection[1, 1] = f
        projection[2, 2] = -(10 + 0.1) / (10 - 0.1)
        projection[2, 3] = -(2 * 10 * 0.1) / (10 - 0.1)
        projection[3, 2] = -1
    if projection_override is not None:
        projection = matrix4(projection_override, 'projection_override')
    if projection_transform is not None:
        projection = projection @ matrix4(projection_transform, 'projection_transform')
    identity = np.eye(4, dtype=np.float32)
    ubo('DynamicTransforms', 0, modelview.T.tobytes() + identity.T.tobytes()
        + struct.pack('8f', 1, 1, 1, 1, 0, 0, 0, 0))
    ubo('Projection', 1, projection.T.tobytes())
    ubo('Fog', 2, struct.pack('12f', 0.02, 0.02, 0.02, 1, 100, 200, 100, 200, 200, 200, 0, 0))
    ubo('Globals', 3, struct.pack('3if3ff2f2i', 0, 0, 0, 0, 0, 0, 0, game_time,
                                context.width, context.height, 0, 0))

    image = Image.open(skin).convert('RGBA') if isinstance(skin, (str, Path)) else skin.convert('RGBA')
    texture = new_id('glGenTextures')
    context.fn('glActiveTexture', None, C.c_uint)(0x84C0)
    context.fn('glBindTexture', None, C.c_uint, C.c_uint)(0x0DE1, texture)
    for key, value in [(0x2801, 0x2600), (0x2800, 0x2600), (0x2802, 0x812F), (0x2803, 0x812F)]:
        context.fn('glTexParameteri', None, C.c_uint, C.c_uint, C.c_int)(0x0DE1, key, value)
    pixel_data = C.create_string_buffer(image.tobytes())
    context.fn('glTexImage2D', None, C.c_uint, C.c_int, C.c_int, C.c_int,
               C.c_int, C.c_int, C.c_uint, C.c_uint, C.c_void_p)(
                   0x0DE1, 0, 0x8058, image.width, image.height, 0, 0x1908, 0x1401, pixel_data)
    location = context.fn('glGetUniformLocation', C.c_int, C.c_uint, C.c_char_p)(program, b'Sampler0')
    context.fn('glUniform1i', None, C.c_int, C.c_int)(location, 0)
    if sky_light is not None:
        active = context.fn('glActiveTexture', None, C.c_uint)
        bind = context.fn('glBindTexture', None, C.c_uint, C.c_uint)
        tex_parameter = context.fn('glTexParameteri', None, C.c_uint, C.c_uint, C.c_int)
        active(0x84C2)
        bind(0x0DE1, new_id('glGenTextures'))
        for key, value in [(0x2801, 0x2601), (0x2800, 0x2601), (0x2802, 0x812F), (0x2803, 0x812F)]:
            tex_parameter(0x0DE1, key, value)
        # RGB changes by sky-light level. Alpha is 1, as in the game lightmap.
        pixels = bytes(channel for y in range(16) for x in range(16)
                       for channel in (24 + 15*y, 28 + 15*y, 30 + 15*y, 255))
        data = C.create_string_buffer(pixels)
        context.fn('glTexImage2D', None, C.c_uint, C.c_int, C.c_int, C.c_int,
                   C.c_int, C.c_int, C.c_uint, C.c_uint, C.c_void_p)(
                       0x0DE1, 0, 0x8058, 16, 16, 0, 0x1908, 0x1401, data)
        location = context.fn('glGetUniformLocation', C.c_int, C.c_uint, C.c_char_p)(program, b'Sampler2')
        context.fn('glUniform1i', None, C.c_int, C.c_int)(location, 2)
        active(0x84C0)

    # Vanilla cube net: (texture origin, outer texture origin, width,height,depth).
    part_specs = {
        'head': ((0, 0), (32, 0), (8, 8, 8)),
        'body': ((16, 16), (16, 32), (8, 12, 4)),
        'right_arm': ((40, 16), (40, 32), (4, 12, 4)),
        'left_arm': ((32, 48), (48, 48), (4, 12, 4)),
        'right_leg': ((0, 16), (0, 32), (4, 12, 4)),
        'left_leg': ((16, 48), (0, 48), (4, 12, 4)),
        'right_arm_slim': ((40, 16), (40, 32), (3, 12, 4)),
        'left_arm_slim': ((32, 48), (48, 48), (3, 12, 4)),
    }
    texture_origin, outer_origin, dimensions = part_specs[part]
    w, h, d = dimensions

    def net_rect(face, origin):
        tu, tv = origin
        offsets = [
            (d+w, d, d+w+d, d+h), (0, d, d, d+h),
            (d+w, 0, d+w+w, d), (d, 0, d+w, d),
            (d+w+d, d, d+w+d+w, d+h), (d, d, d+w, d+h),
        ]
        x1, y1, x2, y2 = offsets[face]
        return tu+x1, tv+y1, tu+x2, tv+y2

    # (normal, U tangent, V tangent) with U x V = -normal.
    faces = [
        ([1, 0, 0], [0, 0, -1], [0, -1, 0]),
        ([-1, 0, 0], [0, 0, 1], [0, -1, 0]),
        ([0, -1, 0], [1, 0, 0], [0, 0, -1]),
        ([0, 1, 0], [1, 0, 0], [0, 0, 1]),
        ([0, 0, -1], [-1, 0, 0], [0, -1, 0]),
        ([0, 0, 1], [1, 0, 0], [0, -1, 0]),
    ]
    dtype = np.dtype([('p', 'f4', 3), ('c', 'f4', 4), ('uv', 'f4', 2),
                      ('uv1', 'i4', 2), ('uv2', 'i4', 2), ('n', 'f4', 3)])
    vertices, indices = [], []
    if outer_pad is None:
        outer_pad = .5 if part == 'head' else .25
    for layer in ([1] if only_outer else range(2 if outer else 1)):
        dilation = outer_pad / 16 if layer else 0
        radii = np.array(dimensions, dtype=np.float32) / 32 + dilation
        for face_index, (normal, tangent_u, tangent_v) in enumerate(faces):
            normal, tangent_u, tangent_v = map(lambda a: np.array(a, dtype=np.float32),
                                              (normal, tangent_u, tangent_v))
            u1, v1, u2, v2 = net_rect(face_index, outer_origin if layer else texture_origin)
            corners = [(1, 0), (0, 0), (0, 1), (1, 1)]
            if mirror:
                corners = list(reversed(corners))
            start = len(vertices)
            for a, b in corners:
                position = (normal + tangent_u * (a - .5) * 2 + tangent_v * (b - .5) * 2) * radii * model_scale
                vertex_normal = normal.copy()
                if mirror:
                    position[0] *= -1
                    vertex_normal[0] *= -1
                if bone_matrix is not None:
                    position4 = bone_matrix @ np.append(position, 1.0)
                    position = position4[:3]/position4[3]
                    vertex_normal = bone_normal_matrix @ vertex_normal
                    vertex_normal /= np.linalg.norm(vertex_normal)
                if normal_quantize:
                    vertex_normal = np.trunc(np.clip(vertex_normal, -1, 1)
                                             * np.float32(127))/np.float32(127)
                vertices.append((position, [1, 1, 1, 1],
                                 [(u1 + (u2-u1) * a) / 64, (v1 + (v2-v1) * b) / 64],
                                 [0, 0], [0, 0 if sky_light is None else sky_light*16], vertex_normal))
            indices += [start, start+1, start+2, start, start+2, start+3]
    vertex_array = np.array(vertices, dtype=dtype)
    vao = new_id('glGenVertexArrays')
    context.fn('glBindVertexArray', None, C.c_uint)(vao)
    buffer(0x8892, vertex_array.tobytes())
    buffer(0x8893, np.array(indices, dtype='u4').tobytes())
    for index, field in enumerate(dtype.names):
        field_dtype, offset = dtype.fields[field]
        count = field_dtype.shape[0]
        context.fn('glEnableVertexAttribArray', None, C.c_uint)(index)
        if field.startswith('uv') and field != 'uv':
            context.fn('glVertexAttribIPointer', None, C.c_uint, C.c_int, C.c_uint,
                       C.c_int, C.c_void_p)(index, count, 0x1404, dtype.itemsize, C.c_void_p(offset))
        else:
            context.fn('glVertexAttribPointer', None, C.c_uint, C.c_int, C.c_uint,
                       BYTE, C.c_int, C.c_void_p)(index, count, 0x1406, 0, dtype.itemsize, C.c_void_p(offset))
    framebuffer = new_id('glGenFramebuffers')
    context.fn('glBindFramebuffer', None, C.c_uint, C.c_uint)(0x8D40, framebuffer)
    target_texture = new_id('glGenTextures')
    context.fn('glBindTexture', None, C.c_uint, C.c_uint)(0x0DE1, target_texture)
    context.fn('glTexImage2D', None, C.c_uint, C.c_int, C.c_int, C.c_int,
               C.c_int, C.c_int, C.c_uint, C.c_uint, C.c_void_p)(
                   0x0DE1, 0, 0x8058, context.width, context.height, 0, 0x1908, 0x1401, None)
    context.fn('glFramebufferTexture2D', None, C.c_uint, C.c_uint, C.c_uint,
               C.c_uint, C.c_int)(0x8D40, 0x8CE0, 0x0DE1, target_texture, 0)
    depth_buffer = new_id('glGenRenderbuffers')
    context.fn('glBindRenderbuffer', None, C.c_uint, C.c_uint)(0x8D41, depth_buffer)
    context.fn('glRenderbufferStorage', None, C.c_uint, C.c_uint, C.c_int,
               C.c_int)(0x8D41, 0x81A6, context.width, context.height)
    context.fn('glFramebufferRenderbuffer', None, C.c_uint, C.c_uint, C.c_uint,
               C.c_uint)(0x8D40, 0x8D00, 0x8D41, depth_buffer)
    status = context.fn('glCheckFramebufferStatus', C.c_uint, C.c_uint)(0x8D40)
    if status != 0x8CD5:
        raise RuntimeError(f'Framebuffer incomplete: 0x{status:04x}')
    context.fn('glBindTexture', None, C.c_uint, C.c_uint)(0x0DE1, texture)
    context.fn('glViewport', None, C.c_int, C.c_int, C.c_int, C.c_int)(0, 0, context.width, context.height)
    context.fn('glEnable', None, C.c_uint)(0x0B44)  # Back face culling.
    context.fn('glCullFace', None, C.c_uint)(0x0405)
    context.fn('glFrontFace', None, C.c_uint)(0x0901)
    context.fn('glEnable', None, C.c_uint)(0x0B71)
    context.fn('glDepthFunc', None, C.c_uint)(0x0201)
    context.fn('glClearColor', None, C.c_float, C.c_float, C.c_float, C.c_float)(.025, .035, .05, 1)
    clear = context.fn('glClear', None, C.c_uint)
    draw = context.fn('glDrawElements', None, C.c_uint, C.c_int, C.c_uint, C.c_void_p)
    timings = []
    if benchmark_samples:
        # Queries enclose draw calls only: excludes upload, compilation, clears,
        # CPU scheduling, synchronization, PNG output and pixel readbacks.
        for _ in range(benchmark_warmup):
            clear(0x4000 | 0x0100)
            draw(4, len(indices), 0x1405, None)
        context.fn('glFinish', None)()
        query = new_id('glGenQueries')
        begin = context.fn('glBeginQuery', None, C.c_uint, C.c_uint)
        end = context.fn('glEndQuery', None, C.c_uint)
        result_query = context.fn('glGetQueryObjectui64v', None, C.c_uint, C.c_uint, C.POINTER(C.c_uint64))
        for _ in range(benchmark_samples):
            clear(0x4000 | 0x0100)
            begin(0x88BF, query)  # GL_TIME_ELAPSED
            draw(4, len(indices), 0x1405, None)
            end(0x88BF)
            elapsed = C.c_uint64()
            result_query(query, 0x8866, C.byref(elapsed))
            timings.append(elapsed.value/1e6)
        query_value = C.c_uint(query)
        context.fn('glDeleteQueries', None, C.c_int, C.POINTER(C.c_uint))(1, C.byref(query_value))
    else:
        clear(0x4000 | 0x0100)
        if depth_occluder is not None:
            x, y, width, height, depth = depth_occluder
            context.fn('glEnable', None, C.c_uint)(0x0C11)  # Scissor the test depth plane.
            context.fn('glScissor', None, *([C.c_int]*4))(x, y, width, height)
            clear_depth = context.fn('glClearDepth', None, C.c_double)
            clear_depth(depth)
            clear(0x0100)
            clear_depth(1.0)
            context.fn('glDisable', None, C.c_uint)(0x0C11)
        draw(4, len(indices), 0x1405, None)
    context.fn('glFinish', None)()
    pixels = C.create_string_buffer(context.width * context.height * 4)
    context.fn('glReadPixels', None, C.c_int, C.c_int, C.c_int, C.c_int,
               C.c_uint, C.c_uint, C.c_void_p)(0, 0, context.width, context.height, 0x1908, 0x1401, pixels)
    result = Image.frombytes('RGBA', (context.width, context.height), pixels.raw).transpose(Image.Transpose.FLIP_TOP_BOTTOM)
    depth_pixels = C.create_string_buffer(context.width * context.height * 4)
    context.fn('glReadPixels', None, C.c_int, C.c_int, C.c_int, C.c_int,
               C.c_uint, C.c_uint, C.c_void_p)(0, 0, context.width, context.height, 0x1902, 0x1406, depth_pixels)
    depth_array = np.frombuffer(depth_pixels.raw, dtype='f4').reshape(context.height, context.width)[::-1].copy()
    result.info['depth_array'] = depth_array
    result.info['projection_matrix'] = projection.copy()
    result.info['modelview_matrix'] = modelview.copy()
    result.info['normal_quantized'] = bool(normal_quantize)
    if timings:
        result.info['gpu_draw_ms'] = timings
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    result.save(destination)
    context.fn('glBindFramebuffer', None, C.c_uint, C.c_uint)(0x8D40, 0)
    context.fn('glDeleteProgram', None, C.c_uint)(program)
    error = context.fn('glGetError', C.c_uint)()
    if error:
        raise RuntimeError(f'OpenGL error after draw: 0x{error:04x}')
    return result


def render_proofs(context):
    """Render diagnostic fixtures and compare ordinary skins with vanilla.

    These checks validate real shader execution, depth, and coverage; compilation
    alone cannot detect missing walls or a shader that discards every fragment.
    """
    import numpy as np
    from PIL import Image
    global SHADERS
    output = ROOT / 'tests/output'
    fixtures = ROOT / 'tests/fixtures'
    fixtures.mkdir(parents=True, exist_ok=True)
    original = Image.open(ROOT / 'WarpedStem.png').convert('RGBA')
    marked = original.copy()
    marked.putpixel((1, 0), (52, 68, 4, 255))
    diagnostic = Image.new('RGBA', (64, 64), (0, 0, 0, 0))
    face_colors = [
        ((16, 8, 24, 16), (220, 40, 40, 255)),
        ((0, 8, 8, 16), (40, 220, 220, 255)),
        ((16, 0, 24, 8), (40, 40, 220, 255)),
        ((8, 0, 16, 8), (220, 220, 40, 255)),
        ((24, 8, 32, 16), (220, 40, 220, 255)),
        ((8, 8, 16, 16), (40, 220, 40, 255)),
    ]
    for rectangle, color in face_colors:
        diagnostic.paste(color, rectangle)
    diagnostic.save(fixtures / 'diagnostic.png')
    inverse = diagnostic.copy()
    inverse.putpixel((1, 0), (52, 68, 4, 255))
    inverse.save(fixtures / 'diagnostic-inverse.png')
    chisel = diagnostic.copy()
    chisel.putpixel((1, 0), (52, 68, 8, 255))
    # A 2x2 recess in front center, with a one-skin-pixel depth.
    for x in (11, 12):
        for y in (11, 12):
            chisel.putpixel((x + 32, y), (64, 16, 196, 0))
    chisel.save(fixtures / 'diagnostic-chisel.png')
    extrusion = diagnostic.copy()
    extrusion.putpixel((1, 0), (52, 68, 8, 255))
    # All front pixels extend by a pixel, testing silhouette expansion.
    for x in range(8, 16):
        for y in range(8, 16):
            extrusion.putpixel((x + 32, y), (128, 16, 196, 0))
    extrusion.save(fixtures / 'diagnostic-extrude.png')
    saved_root = SHADERS
    vanilla_root = ROOT / 'backups/vanilla-26.3-shaders'
    SHADERS = vanilla_root
    try:
        vanilla = render_head(context, diagnostic, output / 'vanilla-head.png', shader_root=vanilla_root)
    finally:
        SHADERS = saved_root
    fallback = render_head(context, diagnostic, output / 'fallback-head.png')
    normal = render_head(context, diagnostic, output / 'diagnostic-normal.png')
    inside = render_head(context, inverse, output / 'diagnostic-inverse.png')
    recessed = render_head(context, chisel, output / 'diagnostic-chisel.png')
    extruded = render_head(context, extrusion, output / 'diagnostic-extrude.png')
    straight_normal = render_head(context, diagnostic, output / 'diagnostic-normal-front.png',
                                  view=(0, 0, 1.3))
    straight_inside = render_head(context, inverse, output / 'diagnostic-inverse-front.png',
                                  view=(0, 0, 1.3))
    mirrored = render_head(context, inverse, output / 'diagnostic-inverse-mirrored.png', mirror=True)
    arrays = list(map(np.array, [normal, inside, recessed, extruded, straight_normal, straight_inside]))
    normal_a, inside_a, recessed_a, extruded_a, front_a, inside_front_a = arrays
    center = (context.height // 2, context.width // 2)
    report = {
        'fallback_pixel_identical_to_vanilla': bool(np.array_equal(np.array(vanilla), np.array(fallback))),
        'inverse_changes_pixels': int(np.count_nonzero(np.any(normal_a != inside_a, axis=2))),
        'chisel_changes_pixels': int(np.count_nonzero(np.any(normal_a != recessed_a, axis=2))),
        'extrude_changes_pixels': int(np.count_nonzero(np.any(normal_a != extruded_a, axis=2))),
        'normal_front_center_rgb': front_a[center][:3].tolist(),
        'inverse_front_center_rgb': inside_front_a[center][:3].tolist(),
        'normal_covered_pixels': int(np.count_nonzero(normal.info['depth_array'] < 1)),
        'inverse_covered_pixels': int(np.count_nonzero(inside.info['depth_array'] < 1)),
        'extrusion_increases_silhouette_pixels': int(np.count_nonzero(
            (extruded.info['depth_array'] < 1) & (normal.info['depth_array'] >= 1))),
        'chisel_has_deeper_pixels': int(np.count_nonzero(
            (recessed.info['depth_array'] > normal.info['depth_array'] + 0.00001)
            & (normal.info['depth_array'] < 1))),
        'extrusion_has_nearer_pixels': int(np.count_nonzero(
            extruded.info['depth_array'] < normal.info['depth_array'] - 0.00001)),
    }
    upstream_root = ROOT / 'research/vese/assets/minecraft/shaders'
    if upstream_root.exists():
        upstream = render_head(context, original, output / 'upstream-vese-head.png', shader_root=upstream_root)
        integrated = render_head(context, original, output / 'integrated-vese-head.png')
        report['existing_vese_skin_pixel_identical_to_upstream'] = bool(
            np.array_equal(np.array(upstream), np.array(integrated)))
    contact = Image.new('RGBA', (context.width * 3, context.height * 2))
    for i, rendered in enumerate([normal, inside, recessed, extruded, fallback, mirrored]):
        contact.paste(rendered, ((i % 3) * context.width, (i // 3) * context.height))
    contact.save(output / 'gpu-contact-sheet.png')
    return report


def all_face_proofs(context):
    """Verify all 72 wide-model faces and 24 additional slim-arm faces.

    Looking straight at a face, the hollow wall must write farther depth than
    the ordinary exterior. This catches axis/depth errors for non-cubic limbs
    and for the inflated second layer, even if a diagonal screenshot looks fine.
    """
    import numpy as np
    from PIL import Image
    from make_test_skins import skin_boxes
    output = ROOT / 'tests/output'
    views = {'front': (0, 0, 1.3), 'back': (0, 0, -1.3),
             'left': (-1.3, 0, .0001), 'right': (1.3, 0, .0001),
             'top': (.0001, 1.3, 0), 'bottom': (.0001, -1.3, 0)}
    colors = {'front': (40, 220, 40, 255), 'back': (220, 40, 220, 255),
              'left': (40, 220, 220, 255), 'right': (220, 40, 40, 255),
              'top': (220, 220, 40, 255), 'bottom': (40, 40, 220, 255)}
    parts = ['head', 'body', 'right_arm', 'left_arm', 'right_leg', 'left_leg',
             'right_arm_slim', 'left_arm_slim']
    report = []
    contact = Image.new('RGBA', (context.width * len(parts), context.height * 2))
    for part_index, part in enumerate(parts):
        slim = part.endswith('_slim')
        boxes = skin_boxes(slim)
        image = Image.new('RGBA', (64, 64))
        for box in boxes.values():
            for layer_rectangles in box.values():
                for side, rect in layer_rectangles.items():
                    image.paste(colors[side], rect)
        image.putpixel((1, 0), (52, 68, 64 if slim else 0, 255))
        inverse = image.copy()
        inverse.putpixel((1, 0), (52, 68, 68 if slim else 4, 255))
        for layer_index, layer in enumerate(('base', 'outer')):
            kwargs = {'outer': False, 'only_outer': layer == 'outer', 'part': part,
                      'mirror': part.startswith('left_')}
            for side, view in views.items():
                base = render_head(context, image, output / 'probe-normal.png', view=view, **kwargs)
                hollow = render_head(context, inverse, output / 'probe-inverse.png', view=view, **kwargs)
                point = (context.height // 2, context.width // 2)
                normal_depth = float(base.info['depth_array'][point])
                hollow_depth = float(hollow.info['depth_array'][point])
                okay = bool(normal_depth < hollow_depth < 1)
                report.append({'part': part, 'layer': layer, 'view': side,
                               'normal_depth': normal_depth, 'hollow_depth': hollow_depth,
                               'passed': okay})
            shot = render_head(context, inverse, output / 'probe-inverse.png', **kwargs)
            contact.paste(shot, (part_index * context.width, layer_index * context.height))
    contact.save(output / 'all-cuboids-inverted.png')
    # Vanilla PlayerRenderer applies a 0.9375 scale. Geometry effects must track
    # it instead of assuming Position is always in unscaled sixteenths.
    for part in parts:
        slim = part.endswith('_slim')
        image = Image.new('RGBA', (64, 64))
        for box in skin_boxes(slim).values():
            for layer_rectangles in box.values():
                for side, rect in layer_rectangles.items():
                    image.paste(colors[side], rect)
        image.putpixel((1, 0), (52, 68, 64 if slim else 0, 255))
        inverse = image.copy()
        inverse.putpixel((1, 0), (52, 68, 68 if slim else 4, 255))
        for outer in (False, True):
            kwargs = {'outer': False, 'only_outer': outer, 'part': part,
                      'mirror': part.startswith('left_'), 'model_scale': .9375,
                      'view': (0, 0, 1.3)}
            base = render_head(context, image, output / 'probe-scaled-normal.png', **kwargs)
            hollow = render_head(context, inverse, output / 'probe-scaled-inverse.png', **kwargs)
            point = (context.height // 2, context.width // 2)
            normal_depth = float(base.info['depth_array'][point])
            hollow_depth = float(hollow.info['depth_array'][point])
            report.append({'part': part, 'layer': 'outer' if outer else 'base',
                           'view': 'scaled-front', 'scale': .9375,
                           'normal_depth': normal_depth, 'hollow_depth': hollow_depth,
                           'passed': bool(normal_depth < hollow_depth < 1)})
    (output / 'all-face-proofs.json').write_text(json.dumps(report, indent=2) + '\n')
    return {'tested_faces': len(report), 'passed': sum(item['passed'] for item in report),
            'failures': [item for item in report if not item['passed']]}


def voxel_face_proofs(context):
    """Locate asymmetric texels by a vanilla render, then test edited depth.

    This tests metadata orientation independently of the shader's own mapping:
    a bright marker on the ordinary UV mesh identifies where the edit MUST occur.
    Testing every side catches a mirrored bottom/top or left/right descriptor.
    """
    import numpy as np
    from PIL import Image
    from make_test_skins import skin_boxes
    output = ROOT / 'tests/output'
    views = {'front': (0, 0, 1.3), 'back': (0, 0, -1.3),
             'right': (-1.3, 0, .0001), 'left': (1.3, 0, .0001),
             'top': (.0001, 1.3, 0), 'bottom': (.0001, -1.3, 0)}
    report = []
    for part in ('head', 'left_arm', 'left_arm_slim'):
        slim = part.endswith('_slim')
        boxes = skin_boxes(slim)
        part_key = part.removesuffix('_slim')
        for face, view in views.items():
            if part.startswith('left_'):
                view = (-view[0], view[1], view[2])
            normal = Image.new('RGBA', (64, 64))
            for box in boxes.values():
                for rectangle in box['base'].values():
                    normal.paste((64, 64, 64, 255), rectangle)
            x, y, x2, y2 = boxes[part_key]['base'][face]
            # Local (1,2) is deliberately asymmetric; for slim sides use (1,1).
            du, dv = 1, min(2, y2-y-1)
            normal.putpixel((x+du, y+dv), (244, 28, 28, 255))
            normal.putpixel((1, 0), (52, 68, 64 if slim else 0, 255))
            voxel = normal.copy()
            voxel.putpixel((1, 0), (52, 68, 72 if slim else 8, 255))
            kwargs = {'part': part, 'outer': False, 'mirror': part.startswith('left_'),
                      'view': view, 'model_scale': .9375}
            reference = render_head(context, normal, output/'voxel-reference.png', **kwargs)
            reference_a = np.array(reference)
            mask = (reference_a[:, :, 0] > 150) & (reference_a[:, :, 1] < 80)
            # Use central pixels only: a true perpendicular ray should hit the
            # recess floor, rather than its edge walls at perspective angles.
            ys, xs = np.where(mask)
            if len(xs):
                mask &= (np.indices(mask.shape)[1] > np.min(xs)+2) & (np.indices(mask.shape)[1] < np.max(xs)-2)
                mask &= (np.indices(mask.shape)[0] > np.min(ys)+2) & (np.indices(mask.shape)[0] < np.max(ys)-2)
            ox, oy, _, _ = boxes[part_key]['outer'][face]
            for operation in ('chisel', 'extrude'):
                edited = voxel.copy()
                edited.putpixel((ox+du, oy+dv), (64 if operation=='chisel' else 128, 16, 196, 0))
                rendered = render_head(context, edited, output/f'voxel-{part}-{face}-{operation}.png', **kwargs)
                delta = rendered.info['depth_array'] - reference.info['depth_array']
                changed = delta > .00001 if operation=='chisel' else delta < -.00001
                hit = int(np.count_nonzero(changed & mask))
                report.append({'part': part, 'face': face, 'operation': operation,
                               'local_pixel': [du,dv], 'expected_pixels': int(np.count_nonzero(mask)),
                               'correct_depth_pixels': hit, 'passed': bool(hit)})
    (output/'voxel-face-proofs.json').write_text(json.dumps(report, indent=2)+'\n')
    return {'tested_edits': len(report), 'passed': sum(item['passed'] for item in report),
            'failures': [item for item in report if not item['passed']]}


def render_actual_test_skins(context):
    from PIL import Image, ImageDraw
    source = ROOT / 'test-skins'
    skins = sorted(source.glob('WarpedStem-*.png'))
    cell_width, cell_height = context.width, context.height + 28
    sheet = Image.new('RGB', (cell_width*4, cell_height*2), '#10171e')
    draw = ImageDraw.Draw(sheet)
    for index, skin in enumerate(skins):
        shot = render_head(context, skin, ROOT/'tests/output'/f'{skin.stem}-preview.png')
        x, y = (index%4)*cell_width, (index//4)*cell_height
        sheet.paste(shot.convert('RGB'), (x, y))
        draw.text((x+10,y+context.height+6), skin.stem.removeprefix('WarpedStem-'), fill='white')
    sheet.save(ROOT/'tests/output/WarpedStem-previews.png')
    return {'rendered_skins': [skin.name for skin in skins],
            'contact_sheet': 'tests/output/WarpedStem-previews.png'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report', default='tests/output/shader-validation.json')
    parser.add_argument('--render-skin', help='Render head with this skin using real GPU')
    parser.add_argument('--render-output', default='tests/output/head.png')
    parser.add_argument('--proofs', action='store_true', help='Render diagnostic effect and fallback proofs')
    parser.add_argument('--all-faces', action='store_true', help='Render every wide/slim cuboid face with depth probes')
    parser.add_argument('--voxel-faces', action='store_true', help='Verify per-texel chisels/extrusions on all six sides')
    parser.add_argument('--test-skin-previews', action='store_true', help='Render generated WarpedStem test skins')
    args = parser.parse_args()
    context = Context()
    try:
        report = {'vendor': context.vendor, 'renderer': context.renderer,
                  'opengl': context.version, 'variants': compile_variants(context)}
        if args.render_skin:
            render_head(context, ROOT / args.render_skin, ROOT / args.render_output)
            report['render'] = args.render_output
        if args.proofs:
            report['render_proofs'] = render_proofs(context)
        if args.all_faces:
            report['all_face_proofs'] = all_face_proofs(context)
        if args.voxel_faces:
            report['voxel_face_proofs'] = voxel_face_proofs(context)
        if args.test_skin_previews:
            report['test_skin_previews'] = render_actual_test_skins(context)
    finally:
        context.close()
    report_path = ROOT / args.report
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report, indent=2))
    failures = [f'compile/link: {name}' for name, value in report['variants'].items() if value != 'passed']
    if args.proofs:
        proof = report['render_proofs']
        required = ['fallback_pixel_identical_to_vanilla',
                    'existing_vese_skin_pixel_identical_to_upstream',
                    'inverse_changes_pixels', 'chisel_has_deeper_pixels',
                    'extrusion_increases_silhouette_pixels', 'extrusion_has_nearer_pixels']
        failures += [f'render proof: {key}' for key in required if key in proof and not proof[key]]
        red, green, blue = proof['normal_front_center_rgb']
        if not green > max(red, blue):
            failures.append('render proof: normal front must show green front face')
        red, green, blue = proof['inverse_front_center_rgb']
        if not min(red, blue) > green:
            failures.append('render proof: inverted front must show magenta back wall')
    if args.all_faces and report['all_face_proofs']['failures']:
        failures.append('render proof: failed cuboid faces')
    if args.voxel_faces and report['voxel_face_proofs']['failures']:
        failures.append('render proof: failed voxel edit orientation')
    if failures:
        print('FAILED: ' + '; '.join(failures))
        raise SystemExit(1)


if __name__ == '__main__':
    main()
