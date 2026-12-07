#version 450
#ifdef RENDERPEARL_INSTANCE_INDEX_INCLUDES_BASE_INSTANCE
#extension GL_ARB_shader_draw_parameters : require
#endif
#extension GL_ARB_separate_shader_objects : require

#if defined(PER_FACE_LIGHTING) || !defined(NO_CARDINAL_LIGHTING)
#include <minecraft:light.glsl>
#endif
#include <minecraft:fog.glsl>
#include <minecraft:dynamictransforms.glsl>
#include <minecraft:projection.glsl>
#include <minecraft:sample_lightmap.glsl>

layout(location = 0) in vec3 Position;
layout(location = 1) in vec4 Color;
layout(location = 2) in vec2 UV0;
layout(location = 3) in ivec2 UV1;
layout(location = 4) in ivec2 UV2;
layout(location = 5) in vec3 Normal;

#if !defined(NO_OVERLAY) && !defined(OIT_ALPHA_ONLY)
uniform sampler2D Sampler1;
#endif

#if !defined(EMISSIVE) && !defined(OIT_ALPHA_ONLY)
uniform sampler2D Sampler2;
#endif

layout(location = 0) out float sphericalVertexDistance;
layout(location = 1) out float cylindricalVertexDistance;

#ifdef PER_FACE_LIGHTING
layout(location = 2) out vec4 vertexPerFaceColorBack;
layout(location = 3) out vec4 vertexPerFaceColorFront;
#else
layout(location = 2) out vec4 vertexColor;
#endif

#ifndef EMISSIVE
layout(location = 4) out vec4 lightMapColor;
#endif

#ifndef NO_OVERLAY
layout(location = 5) out vec4 overlayColor;
#endif

layout(location = 6) out vec2 texCoord0;
#ifdef GLINT
layout(location = 7) out vec2 texCoordGlint;
#endif

#include <skins3d:metadata.glsl>
uniform sampler2D Sampler0;
#include <skins3d:proxy.glsl>
layout(location = 8) out vec3 skinOriginalView;
layout(location = 9) out vec3 skinOriginalNormal;
layout(location = 10) out vec2 skinProxyUV;
layout(location = 11) noperspective out vec2 skinScreenNDC;
layout(location = 12) flat out mat4 skinProjectionInverse;
layout(location = 16) flat out mat4 skinViewInverse;
layout(location = 20) flat out ivec3 skinEffectMetadata;

void main() {
    gl_Position = ProjMat * ModelViewMat * vec4(Position, 1.0);

    skinOriginalView = (ModelViewMat * vec4(Position, 1.0)).xyz;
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

    sphericalVertexDistance = fog_spherical_distance(Position);
    cylindricalVertexDistance = fog_cylindrical_distance(Position);

#ifdef PER_FACE_LIGHTING
    vec2 light = minecraft_compute_light(Light0_Direction, Light1_Direction, Normal);
    vertexPerFaceColorBack = minecraft_mix_light_separate(-light, Color);
    vertexPerFaceColorFront = minecraft_mix_light_separate(light, Color);
#elif defined(NO_CARDINAL_LIGHTING)
    vertexColor = Color;
#else
    vertexColor = minecraft_mix_light(Light0_Direction, Light1_Direction, Normal, Color);
#endif

#if !defined(EMISSIVE) && !defined(OIT_ALPHA_ONLY)
    lightMapColor = sample_lightmap(Sampler2, UV2);
#endif

#if !defined(NO_OVERLAY) && !defined(OIT_ALPHA_ONLY)
    overlayColor = texelFetch(Sampler1, UV1, 0);
#endif

    texCoord0 = UV0;

#ifdef APPLY_TEXTURE_MATRIX
    texCoord0 = (TextureMat * vec4(UV0, 0.0, 1.0)).xy;
#endif

#ifdef GLINT
    texCoordGlint = (TextureMat * vec4(UV0, 0.0, 1.0)).xy;
#endif
}
