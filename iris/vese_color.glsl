#ifndef SKINS3D_VESE_COLOR
#define SKINS3D_VESE_COLOR

// VESE metadata and animation formulas derived from DqwertyC's MIT-licensed
// entity shader. Shade the albedo here; Complementary supplies scene lighting.
#include "/lib/3dskins/vese_hue.glsl"
#include "/lib/3dskins/vese_fluid.glsl"

mat2 mat2_rotate_z(float angle) {
    float c = cos(angle), s = sin(angle);
    return mat2(c, -s, s, c);
}

#include "/lib/3dskins/vese_portal.glsl"

float skinVeseGlow = 0.0;
bool skinVeseApplied = false;

float skinVeseWave(int effect, float phase) {
    if (effect == 4) return impulseMask(phase);
    if (effect == 5) return squareMask(phase);
    if (effect == 6) return sineMask(phase);
    if (effect == 7) return sawtoothMask(phase);
    return heartMask(phase);
}

ivec2 skinVeseAddress(int address) {
    return ivec2(address & 7, address >> 3);
}

vec4 skinVeseColor(sampler2D skin, vec2 uv, bool keepOriginal, out float glow) {
    glow = 0.0;
    if (keepOriginal || textureSize(skin, 0) != ivec2(64)) return texture(skin, uv);
    ivec4 header = ivec4(round(texelFetch(skin, ivec2(0), 0) * 255.0));
    if (header != ivec4(68, 113, 67, 255)) return texture(skin, uv);

    ivec2 cell = clamp(ivec2(floor(uv * 64.0)), ivec2(0), ivec2(63));
    vec4 base = texelFetch(skin, cell, 0);
    ivec3 rgb = ivec3(round(base.rgb * 255.0));
    int addr = ((rgb.r & 1) << 2) | ((rgb.g & 1) << 1) | (rgb.b & 1)
             | ((rgb.r & 2) << 4) | ((rgb.g & 2) << 3) | ((rgb.b & 2) << 2);
    if (addr == 0) return base;
    skinVeseApplied = true;

    ivec4 program = ivec4(round(texelFetch(skin, ivec2(56, 32) + skinVeseAddress(addr), 0) * 255.0));
    int a = program.r & 63, b = program.g & 63;
    vec4 first = a == 0 ? base : texelFetch(skin, ivec2(56, 40) + skinVeseAddress(a), 0);
    vec4 second = b == 0 ? base : texelFetch(skin, ivec2(56, 40) + skinVeseAddress(b), 0);
    float firstGlow = (program.r & 128) != 0 ? 1.0 : 0.0;
    float secondGlow = (program.g & 128) != 0 ? 1.0 : 0.0;
    int effect = program.b >> 4, speed = program.b & 7;
    bool invert = (program.a & 128) != 0;
    bool combine = (program.a & 64) != 0;
    int pause = (program.a >> 4) & 3;
    int offset = program.a & 15;
    float ticks = frameTimeCounter * 20.0;
    float cycle = float(8 - speed) * 20.0;
    float amount = 0.0;

    if (effect == 1) {
        float portalTime = frameTimeCounter / 1200.0 * float(speed) / 4.0;
        portalTime *= portalTime;
        vec3 color = invert ? first.rgb : vec3(0.0);
        for (int layer = 0; layer <= offset; ++layer) {
            vec2 p = (gl_FragCoord * end_portal_layer(float(layer + 1), portalTime)).xy;
            float stars = voidMask(p, max(vec2(viewWidth, viewHeight), vec2(1.0)), portalTime);
            color = mix(color, combine ? second.rgb : VOID_COLORS[layer], stars);
        }
        second = vec4(color, 1.0);
        amount = 1.0;
    } else if (effect == 2) {
        vec2 dir = pause == 0 ? vec2(0, 1) : pause == 1 ? vec2(0, -1)
                 : pause == 3 ? vec2(-1, 0) : vec2(1, 0);
        amount = fluidMask(uv, ivec2(invert ? 128 : 64), dir, offset, combine, speed, ticks);
    } else if (effect == 3) {
        float progress = fract(ticks / (4.0 * cycle));
        second = shiftHue(first, invert ? 1.0 - progress : progress);
        secondGlow = firstGlow;
        amount = 1.0;
    } else if (effect >= 4 && effect <= 8) {
        float period = cycle * float(1 + pause);
        float phase = mod(period + ticks - cycle / 16.0 * float(offset), period) / cycle;
        amount = skinVeseWave(effect, phase);
        if (invert) amount = 1.0 - amount;
        if (combine) {
            secondGlow = mix(firstGlow, secondGlow, second.a);
            second = vec4(mix(first.rgb, second.rgb, second.a), first.a);
        }
    } else if (effect == 9) {
        float period = cycle * (combine ? 2.0 : 1.0);
        float phase = mod(period + ticks - cycle / 32.0 * float(offset), period) / cycle;
        amount = invert ? 1.0 - heartMask(phase) : heartMask(phase);
    }
    glow = mix(firstGlow, secondGlow, amount);
    return mix(first, second, amount);
}

#endif
