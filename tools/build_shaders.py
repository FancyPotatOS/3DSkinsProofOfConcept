"""Rebuild the two entrypoints from the retained vanilla/VESE sources."""
from pathlib import Path
import json

ROOT = Path(__file__).resolve().parents[1]
def build():
    vsh = (ROOT/'backups/vanilla-26.3-shaders/core/entity.vsh').read_text()
    # RenderPearl compiles to SPIR-V before emitting GLSL 330 for OpenGL.
    # shaderc exposes BaseVertex through this extension at GLSL 450.
    vsh = vsh.replace('#version 330', '''#version 450
#ifdef RENDERPEARL_INSTANCE_INDEX_INCLUDES_BASE_INSTANCE
#extension GL_ARB_shader_draw_parameters : require
#endif''', 1)
    vsh = vsh.replace('void main() {', '''#include <skins3d:metadata.glsl>
uniform sampler2D Sampler0;
#include <skins3d:proxy.glsl>
layout(location = 8) out vec3 skinOriginalView;
layout(location = 9) out vec3 skinOriginalNormal;
layout(location = 10) out vec2 skinProxyUV;
layout(location = 11) noperspective out vec2 skinScreenNDC;
layout(location = 12) flat out mat4 skinProjectionInverse;
layout(location = 16) flat out mat4 skinViewInverse;
layout(location = 20) flat out ivec3 skinEffectMetadata;

void main() {''')
    vsh = vsh.replace('    sphericalVertexDistance =', '''    skinOriginalView = (ModelViewMat * vec4(Position, 1.0)).xyz;
    int flags = skinEffects(Sampler0);
    ivec2 routing = skinRouting(Sampler0,flags);
    // Keep all metadata in the existing three-component varying. In .z the
    // low 13 bits store the hollow layer masks plus one (zero is absent).
    skinEffectMetadata = ivec3(flags,skinPackMasks(routing),
        (skinPackMasks(skinHollowRouting(Sampler0,flags,routing))+1) |
        (skinArtworkOptions(Sampler0,flags) << 13));
    skinProjectionInverse = mat4(1.0);
    skinViewInverse = mat4(1.0);
    skinOriginalNormal = Normal;
    // The shared vertex buffer can start a draw at any vertex offset.
    // Use the same draw-parameters capability flag as RenderPearl's backend.
    int vertexInDraw = gl_VertexIndex;
    #ifdef RENDERPEARL_INSTANCE_INDEX_INCLUDES_BASE_INSTANCE
    vertexInDraw -= gl_BaseVertexARB;
    #endif
    int corner = vertexInDraw & 3;
    skinProxyUV = corner == 0 ? vec2(0,0) : corner == 1 ? vec2(1,0) : corner == 2 ? vec2(1,1) : vec2(0,1);
    // A voxel-only skin expands one cube face per edited part.
    // Everything else keeps native rasterization, including trimmed clothing
    // triangles. Hollow retains the existing proxy path for culled pipelines.
    int extraVoxels = skinExtraVoxelOptions(Sampler0,flags,routing);
    if (routing.x>=0) skinEffectMetadata.y |= extraVoxels << 12;
    int proxyMode = (flags & 1)!=0 ? 13 : skinVoxelProxyPart(UV0*64.0,corner,flags,routing,extraVoxels & 63)+1;
    skinEffectMetadata.x |= (proxyMode << 6) | (skinVoxelOptions(Sampler0,flags,routing) << 10);
    if (skinFaceOptionsPresent(Sampler0,flags,routing)) skinEffectMetadata.x |= 1 << 22;
    if (proxyMode != 0) {
        // Matrix inversions and metadata reads run per vertex, not per pixel.
        skinProjectionInverse = inverse(ProjMat);
        skinViewInverse = inverse(ModelViewMat);
        skinOriginalNormal = transpose(mat3(skinViewInverse)) * Normal;
        // Rasterize only a conservative screen bound, not the entire viewport.
        int extendedMask = extraVoxels >> 6;
        bool extended = proxyMode==13 ? extendedMask!=0 : (extendedMask & (1 << (proxyMode-1)))!=0;
        gl_Position = skinBoundedProxy(skinOriginalView,skinProxyUV,extended);
    }
    skinScreenNDC = gl_Position.xy/gl_Position.w;

    sphericalVertexDistance =''', 1)
    fsh = (ROOT/'research/vese/assets/minecraft/shaders/core/entity.fsh').read_text()
    fsh = fsh.replace('#include <minecraft:oit.glsl>', 'float skinDeviceDepth;\n#include <skins3d:oit.glsl>')
    fsh = fsh.replace('texCoord0', 'skinUV')
    fsh = fsh.replace('layout(location = 6) in vec2 skinUV;', 'layout(location = 6) in vec2 texCoord0;')
    fsh = fsh.replace('// Prototype for Vanilla Shader', '#include <skins3d:geometry.glsl>\n\n// Prototype for Vanilla Shader')
    fsh = fsh.replace('void vanilla(vec4 startColor, bool forceEmissive);', '''vec4 shadeEntityColor(vec4 startColor, bool forceEmissive);
void vanilla(vec4 startColor, bool forceEmissive);''')
    fsh = fsh.replace('void main() {', 'void evaluateVESE() {', 1)
    # Actual texture dimensions/header remain VESE controlled. Do not alter
    # surface low bits: they are its six-bit program addresses.
    fsh = fsh.replace('rgbFloatToInt(texture(Sampler0, vec2(0, 0)))', 'ivec4(round(texelFetch(Sampler0, ivec2(0), 0) * 255.0))')
    fsh = fsh.replace('vec4 calculateFinalColor(vec4 color)', 'vec4 calculateFinalColor(vec4 color, bool forceEmissive)')
    fsh = fsh.replace('color *= lightMapColor;', 'if (!forceEmissive) color *= lightMapColor;')
    fsh = fsh.replace('sphericalVertexDistance, cylindricalVertexDistance, FogEnvironmentalStart', 'skinUsesProxy ? fog_spherical_distance(skinHitPosition) : sphericalVertexDistance, skinUsesProxy ? fog_cylindrical_distance(skinHitPosition) : cylindricalVertexDistance, FogEnvironmentalStart')
    fsh = fsh.replace('texture(GlintSampler, texCoordGlint)', 'texture(GlintSampler, skinUsesProxy ? (TextureMat * vec4(skinUV, 0.0, 1.0)).xy : texCoordGlint)')
    fsh = fsh.replace('startColor *= faceVertexColor * ColorModulator;', '''if (forceEmissive) faceVertexColor.rgb = vec3(1.0);
    else faceVertexColor.rgb *= skinLightCorrection;
    startColor *= faceVertexColor * ColorModulator;
    startColor.rgb *= skinShade;''')
    fsh = fsh.replace('executeAlphaOnlyPhase(gl_FragCoord.z, startColor.a)', 'executeAlphaOnlyPhase(skinDeviceDepth, startColor.a)')
    fsh = fsh.replace('calculateFinalColor(startColor)', 'calculateFinalColor(startColor, forceEmissive)')
    # Shade VESE's two palette samples into local values. Reading the output
    # to save and restore it here fed an undefined value into the GL linker.
    palette_start = fsh.index('    vec4 tmp = fragColor;')
    palette_end = fsh.index('    // Switch based on program', palette_start)
    fsh = fsh[:palette_start] + '''    vec4 primaryColor = shadeEntityColor(
        texture(Sampler0, coordIntToFloat(primaryPos, textureSize)), (programData.r & 128) > 0);
    vec4 secondaryColor = shadeEntityColor(
        texture(Sampler0, coordIntToFloat(secondaryPos, textureSize)), (programData.g & 128) > 0);

''' + fsh[palette_end:]
    fsh = fsh.replace('void vanilla(vec4 startColor, bool forceEmissive) {',
                      'vec4 shadeEntityColor(vec4 startColor, bool forceEmissive) {')
    fsh = fsh.replace('''    #ifdef OIT_ALPHA_ONLY
    executeAlphaOnlyPhase(skinDeviceDepth, startColor.a);
    #else
    fragColor = calculateFinalColor(startColor, forceEmissive);
    #endif
}''', '''    #ifdef OIT_ALPHA_ONLY
    return startColor;
    #else
    return calculateFinalColor(startColor, forceEmissive);
    #endif
}

void vanilla(vec4 startColor, bool forceEmissive) {
    vec4 color = shadeEntityColor(startColor, forceEmissive);
    #ifdef OIT_ALPHA_ONLY
    executeAlphaOnlyPhase(skinDeviceDepth, color.a);
    #else
    fragColor = color;
    #endif
}''')
    fsh += '''
// Geometry selects the artwork texel before VESE runs. Metadata goes to the
// geometry decoder while the sampled artwork retains its VESE program bits.
void main() {
    skinUV = texCoord0;
    gl_FragDepth = gl_FragCoord.z;
    skinDeviceDepth = gl_FragCoord.z;
    int flags = skinEffectMetadata.x & 63;
    if (!skinGeometry(Sampler0, flags)) discard;
    if (skinKeepOriginalColor) vanilla(texture(Sampler0, skinUV), false);
    else evaluateVESE();
}
'''
    target = ROOT/'assets/minecraft/shaders/core'
    target.mkdir(parents=True, exist_ok=True)
    (target/'entity.vsh').write_text(vsh, encoding='utf-8')
    (target/'entity.fsh').write_text(fsh, encoding='utf-8')
    (ROOT/'pack.mcmeta').write_text(json.dumps({'pack': {
        'description':'3D Skins proof of concept - VESE 26.3 integration',
        'min_format':[97,1], 'max_format':[97,1]}}, indent=2)+'\n')
    print('Rebuilt entity.vsh, entity.fsh, pack.mcmeta')

if __name__ == '__main__':
    build()
