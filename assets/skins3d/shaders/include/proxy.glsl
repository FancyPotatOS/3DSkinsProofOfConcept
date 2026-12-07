#ifndef SKINS3D_PROXY
#define SKINS3D_PROXY

// Maximum distance from an original corner to an edited point, in model units.
// 1.25 covers ordinary player cuboids (including both layers), uniform scale
// 1/.9375, and the supported two-pixel extrusion. Increase for enlarged models.
#ifndef SKINS3D_PROXY_RADIUS
#define SKINS3D_PROXY_RADIUS 1.25
#endif
#ifndef SKINS3D_FULLSCREEN_PROXY
#define SKINS3D_FULLSCREEN_PROXY 0
#endif

vec4 skinBoundedProxy(vec3 viewPosition, vec2 corner, bool extended) {
    vec2 signCorner = corner*2.0-1.0;
    #if SKINS3D_FULLSCREEN_PROXY
    return vec4(signCorner,0.0,1.0);
    #else
    float modelScale = max(max(length(ModelViewMat[0].xyz),length(ModelViewMat[1].xyz)),
                           length(ModelViewMat[2].xyz));
    // The larger envelope covers a 4-pixel brush after a 1.5-pixel gap.
    float bound = (extended ? max(SKINS3D_PROXY_RADIUS,1.75) : SKINS3D_PROXY_RADIUS)*modelScale;
    vec4 clip = ProjMat*vec4(viewPosition,1.0);
    vec3 rowX = vec3(ProjMat[0][0],ProjMat[1][0],ProjMat[2][0]);
    vec3 rowY = vec3(ProjMat[0][1],ProjMat[1][1],ProjMat[2][1]);
    vec3 rowW = vec3(ProjMat[0][3],ProjMat[1][3],ProjMat[2][3]);
    float wRadius = bound*length(rowW);
    // Bound the full homogeneous projection, including camera bob/hurt affine
    // transforms. It reduces to the usual screen bound for plain projections.
    if (clip.w<=wRadius+0.00001) return vec4(signCorner,0.0,1.0);
    vec2 ndc = clip.xy/clip.w;
    vec2 radius = bound*vec2(length(rowX-ndc.x*rowW),length(rowY-ndc.y*rowW))
                /(clip.w-wRadius);
    // Each corner's bound contains the entire edited cuboid. Choosing its
    // corresponding rectangle corner encloses it without reading other vertices.
    return vec4(clamp(ndc+signCorner*radius,vec2(-1.0),vec2(1.0)),0.0,1.0);
    #endif
}
#endif
