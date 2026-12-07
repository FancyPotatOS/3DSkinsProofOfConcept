#ifndef SKINS3D_IRIS_ADAPTER
#define SKINS3D_IRIS_ADAPTER

#include "/lib/3dskins/metadata.glsl"

#ifdef VERTEX_SHADER
    #define SKIN_IRIS_VARYING out
#else
    #define SKIN_IRIS_VARYING in
#endif

SKIN_IRIS_VARYING vec3 skinOriginalView;
SKIN_IRIS_VARYING vec3 skinOriginalNormal;
SKIN_IRIS_VARYING vec2 skinProxyUV;
noperspective SKIN_IRIS_VARYING vec2 skinScreenNDC;
flat SKIN_IRIS_VARYING mat4 skinProjectionInverse;
flat SKIN_IRIS_VARYING vec4 skinIrisDepthRow;
flat SKIN_IRIS_VARYING vec4 skinIrisWRow;
flat SKIN_IRIS_VARYING ivec3 skinEffectMetadata;

#undef SKIN_IRIS_VARYING

#ifdef VERTEX_SHADER

mat4 skinIrisProjection;
#define ProjMat skinIrisProjection
#define ModelViewMat gl_ModelViewMatrix
#include "/lib/3dskins/proxy.glsl"
#undef ModelViewMat
#undef ProjMat

void skinIrisVertex(vec2 uv, vec3 viewNormal) {
    int flags = skinEffects(tex);
    ivec2 routing = skinRouting(tex, flags);
    int extraVoxels = skinExtraVoxelOptions(tex, flags, routing);
    skinEffectMetadata = ivec3(flags, skinPackMasks(routing),
        (skinPackMasks(skinHollowRouting(tex, flags, routing))+1) |
        (skinArtworkOptions(tex, flags)<<13));
    if (routing.x>=0) skinEffectMetadata.y |= extraVoxels<<12;
    if (skinFaceOptionsPresent(tex, flags, routing)) skinEffectMetadata.x |= 1<<22;

    int vertexInDraw = gl_VertexID;
    #if defined(MC_GL_ARB_shader_draw_parameters) || defined(GL_ARB_shader_draw_parameters)
        vertexInDraw -= gl_BaseVertexARB;
    #endif
    int corner = vertexInDraw & 3;
    skinProxyUV = corner==0 ? vec2(0,0) : corner==1 ? vec2(1,0)
                : corner==2 ? vec2(1,1) : vec2(0,1);
    skinOriginalView = (gl_ModelViewMatrix*gl_Vertex).xyz;
    skinOriginalNormal = viewNormal;

    int proxyMode = (flags & 1)!=0 ? 13
        : skinVoxelProxyPart(uv*64.0, corner, flags, routing, extraVoxels & 63)+1;
    skinEffectMetadata.x |= (proxyMode<<6) | (skinVoxelOptions(tex, flags, routing)<<10);
    if (proxyMode!=0) {
        // Resolve from the per-draw projection Iris uses for ftransform.
        // Keep Complementary's hand swaying, a uniform addition in clip space.
        skinIrisProjection = gl_ProjectionMatrix;
        #ifdef GBUFFERS_ENTITIES_GLOWING
            if (glColor.a>0.99) {
                skinIrisProjection[0].z *= 0.01;
                skinIrisProjection[1].z *= 0.01;
                skinIrisProjection[2].z *= 0.01;
                skinIrisProjection[3].z *= 0.01;
            }
        #endif
        skinIrisProjection[3] += gl_Position-skinIrisProjection*vec4(skinOriginalView, 1.0);
        skinProjectionInverse = inverse(skinIrisProjection);
        skinIrisDepthRow = vec4(skinIrisProjection[0].z, skinIrisProjection[1].z,
                               skinIrisProjection[2].z, skinIrisProjection[3].z);
        skinIrisWRow = vec4(skinIrisProjection[0].w, skinIrisProjection[1].w,
                           skinIrisProjection[2].w, skinIrisProjection[3].w);
        int extendedMask = extraVoxels>>6;
        bool extended = proxyMode==13 ? extendedMask!=0 : (extendedMask & (1<<(proxyMode-1)))!=0;
        gl_Position = skinBoundedProxy(skinOriginalView, skinProxyUV, extended);
    } else {
        skinProjectionInverse = mat4(1.0);
        skinIrisDepthRow = vec4(0.0);
        skinIrisWRow = vec4(0.0);
    }
    skinScreenNDC = gl_Position.xy/gl_Position.w;
}

#else

float skinDeviceDepth;
vec3 skinIrisLocalNormal = vec3(0.0);
vec3 skinIrisNormal;

#include "/lib/3dskins/vese_waveforms.glsl"
#include "/lib/3dskins/outer-fit.glsl"
#define texCoord0 texCoord
#define GameTime (frameTimeCounter/1200.0)
#ifndef NO_CARDINAL_LIGHTING
    #define SKINS3D_IRIS_SKIP_CARDINAL_LIGHT
    #define NO_CARDINAL_LIGHTING
#endif
#include "/lib/3dskins/geometry.glsl"
#ifdef SKINS3D_IRIS_SKIP_CARDINAL_LIGHT
    #undef SKINS3D_IRIS_SKIP_CARDINAL_LIGHT
    #undef NO_CARDINAL_LIGHTING
#endif
#undef GameTime
#undef texCoord0
#include "/lib/3dskins/vese_color.glsl"

bool skinIrisFragment() {
    skinUV = texCoord;
    skinHitView = skinOriginalView;
    skinIrisNormal = normal;
    gl_FragDepth = gl_FragCoord.z;
    skinDeviceDepth = gl_FragCoord.z;
    return skinGeometry(tex, skinEffectMetadata.x & 63);
}

vec4 skinIrisColor() {
    return skinVeseColor(tex, skinUV, skinKeepOriginalColor, skinVeseGlow);
}

#endif
#endif
