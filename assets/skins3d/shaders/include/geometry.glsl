#ifndef SKINS3D_GEOMETRY
#define SKINS3D_GEOMETRY
#include <skins3d:metadata.glsl>
#include <skins3d:outer-fit.glsl>
#include <minecraft:projection.glsl>
#if defined(PER_FACE_LIGHTING) || !defined(NO_CARDINAL_LIGHTING)
#include <minecraft:light.glsl>
#endif

layout(location = 8) in vec3 skinOriginalView;
layout(location = 9) in vec3 skinOriginalNormal;
layout(location = 10) in vec2 skinProxyUV;
layout(location = 11) noperspective in vec2 skinScreenNDC;
layout(location = 12) flat in mat4 skinProjectionInverse;
layout(location = 16) flat in mat4 skinViewInverse;
layout(location = 20) flat in ivec3 skinEffectMetadata;

// Globals read by the integrated VESE evaluator.
vec2 skinUV;
float skinShade = 1.0;
float skinLightCorrection = 1.0;
vec3 skinHitView;
vec3 skinHitPosition;
bool skinUsesProxy = false;
bool skinLongVoxels = false;
bool skinFaceOptions = false;
bool skinKeepOriginalColor = false;
int skinSwappedFaces = 0;
bool skinOuterTrace = false;

int skinFindFace(vec2 lo, vec2 size, int flags, out int face, out bool wholeFace) {
    // Atlas bins identify a candidate in constant time. Containment associates
    // subdivided outer meshes with their layer; only exact full faces may
    // reconstruct a voxel cuboid. Unused expression-data UVs match neither.
    vec2 center = lo + size*0.5;
    int part;
    if (center.y < 16.0) part = center.x < 32.0 ? 0 : 6;
    else if (center.y < 32.0) part = center.x < 16.0 ? 3 : center.x < 40.0 ? 1 : 2;
    else if (center.y < 48.0) part = center.x < 16.0 ? 9 : center.x < 40.0 ? 7 : 8;
    else part = center.x < 16.0 ? 11 : center.x < 32.0 ? 5 : center.x < 48.0 ? 4 : 10;
    vec2 local = center - vec2(skinBoxOrigin(part));
    ivec3 box = skinBoxSize(part,flags);
    if (local.y < float(box.z)) face = local.x < float(box.z+box.x) ? 4 : 5;
    else face = local.x < float(box.z) ? 2 : local.x < float(box.z+box.x) ? 0 :
                local.x < float(2*box.z+box.x) ? 3 : 1;
    ivec4 rect = skinFaceRect(part,face,flags);
    wholeFace = all(lessThan(abs(lo-vec2(rect.xy)),vec2(0.025))) &&
                all(lessThan(abs(size-vec2(rect.zw)),vec2(0.025)));
    if (wholeFace || (all(greaterThanEqual(lo,vec2(rect.xy)-0.025)) &&
        all(lessThanEqual(lo+size,vec2(rect.xy+rect.zw)+0.025)))) return part;
    face = -1;
    return -1;
}

bool skinPerspectiveCamera() {
    // Camera effects are multiplied INTO ProjMat by Minecraft. In particular,
    // walking bob translates its camera center; ProjMat[3][3] is not a reliable
    // projection classifier once those affine transforms have been composed.
    return abs(skinProjectionInverse[2].w)>0.000001;
}

vec3 skinCameraEye() {
    vec4 eye = skinProjectionInverse[2];
    return eye.xyz/eye.w;
}

vec3 skinOrthographicDirection() {
    vec3 direction = skinProjectionInverse[2].xyz;
    // View space looks along -Z. This also handles reversed depth conventions
    // without flipping the direction of orthographic GUI camera rays.
    return normalize(direction.z>0.0 ? -direction : direction);
}

void skinRay(out vec3 ro, out vec3 rd, out float nearT) {
    vec2 ndc = skinScreenNDC;
    bool perspective = skinPerspectiveCamera();
    #ifdef RENDERPEARL_DEPTH_IS_ZERO_TO_ONE
    float nearDepth = 0.0;
    #else
    float nearDepth = -1.0;
    #endif
    // The inverse's depth column identifies the reversed near endpoint even
    // when the projection includes camera bob or an infinite far plane.
    if (perspective ? skinProjectionInverse[2].w>0.0 : skinProjectionInverse[2].z>0.0) nearDepth=1.0;
    vec4 nearPoint = skinProjectionInverse*vec4(ndc,nearDepth,1.0);
    vec3 nearView = nearPoint.xyz/nearPoint.w;
    if (perspective) {
        ro = skinCameraEye();
        vec3 toNear = nearView-ro;
        nearT = length(toNear);
        rd = toNear/nearT;
    } else {
        rd = skinOrthographicDirection();
        ro = nearView;
        nearT = 0.0;
    }
}

// Convert a point on a cuboid to the vanilla unwrap coordinates. The local
// axes run right, down, and away from the original front face.
vec2 skinSurfacePixel(vec3 p, ivec3 size, int face) {
    if (face == 0) return p.xy;
    if (face == 1) return vec2(float(size.x)-p.x, p.y);
    if (face == 2) return vec2(float(size.z)-p.z, p.y);
    if (face == 3) return p.zy;
    if (face == 4) return vec2(p.x, float(size.z)-p.z);
    return vec2(p.x, p.z);
}

int skinNormalFace(vec3 normal) {
    if (normal.z < -0.5) return 0;
    if (normal.z > 0.5) return 1;
    if (normal.x < -0.5) return 2;
    if (normal.x > 0.5) return 3;
    if (normal.y < -0.5) return 4;
    return 5;
}

bool skinInside(ivec3 cell, ivec3 size) {
    return all(greaterThanEqual(cell, ivec3(0))) && all(lessThan(cell, size));
}

// Time-only VESE programs have the same result in every render pass and can
// be sampled during a ray march. The palette red channel controls thickness.
ivec4 skinBytes(sampler2D skin, ivec2 pixel) {
    return ivec4(round(texelFetch(skin,pixel,0)*255.0));
}

float skinAnimatedAmount(sampler2D skin, ivec2 source, bool keepColor) {
    if (skinBytes(skin,ivec2(0)) != ivec4(68,113,67,255)) return 1.0;
    ivec4 base = skinBytes(skin,source);
    ivec2 code = ivec2(((base.r & 1)<<2) + ((base.g & 1)<<1) + (base.b & 1),
                      ((base.r & 2)<<1) + (base.g & 2) + ((base.b & 2)>>1));
    if (code==ivec2(0)) return 1.0;
    ivec4 program = skinBytes(skin,ivec2(56,32)+code);
    int wave = program.b >> 4;
    if (wave<4 || wave>8) return 1.0;
    float cycle = float(8-(program.b & 7))*20.0;
    float period = cycle*float(1+((program.a>>4)&3));
    float progress = mod(period+GameTime*24000.0-cycle/16.0*float(program.a&15),period)/cycle;
    float amount;
    if (wave==4) amount=impulseMask(progress);
    else if (wave==5) amount=squareMask(progress);
    else if (wave==6) amount=sineMask(progress);
    else if (wave==7) amount=sawtoothMask(progress);
    else amount=heartMask(progress);
    if ((program.a & 128)!=0) amount=1.0-amount;
    int a = program.r & 63;
    int b = program.g & 63;
    ivec4 primary = a==0 ? base : skinBytes(skin,ivec2(56+(a&7),40+(a>>3)));
    ivec4 secondary = b==0 ? base : skinBytes(skin,ivec2(56+(b&7),40+(b>>3)));
    if (!keepColor && (program.a & 64)!=0) amount*=float(secondary.a)/255.0;
    return clamp(mix(float(primary.r),float(secondary.r),amount)/255.0,0.0,1.0);
}

bool skinSwapped(int face) {
    return face>=0 && (skinSwappedFaces & (1 << face))!=0;
}

// The selected face uses one layer for artwork and the other for commands.
ivec4 skinCommand(sampler2D skin, int part, int face, inout ivec2 pixel, int flags) {
    ivec4 rect = skinFaceRect(skinSwapped(face) ? part : part+6,face,flags);
    pixel = clamp(pixel,ivec2(0),rect.zw-1);
    return skinBytes(skin,rect.xy+pixel);
}

bool skinCommandStyle(ivec4 data, int face, int kind, out int style, out int gapSteps) {
    style = data.b;
    gapSteps = data.r-kind;
    // Minecraft can force base-layer alpha to 255 on swapped metadata faces.
    if ((!skinSwapped(face) && data.a!=0) || gapSteps<0 ||
        uint(data.g-8)>uint(skinLongVoxels ? 56 : 24)) return false;
    bool animated = style<SKIN_EDIT_DEFAULT;
    bool keepColor = skinFaceOptions && style<SKIN_EDIT_DEFAULT-64;
    if (animated) style+=keepColor ? 128 : 64;
    if (kind==64 && style!=SKIN_EDIT_DEFAULT && style!=SKIN_CHISEL_ADJACENT && style!=SKIN_CHISEL_REMOVED) return false;
    int lastStyle = skinFaceOptions ? SKIN_EXTRUDE_REACH_NEIGHBOR : SKIN_EXTRUDE_WRAP_NEIGHBOR;
    if (kind==128 && style!=SKIN_EDIT_DEFAULT && (style<SKIN_EXTRUDE_WRAP || style>lastStyle || (style & 3)!=0)) return false;
    if (kind==128 && style>=SKIN_EXTRUDE_REACH) {
        int directions = gapSteps >> 4;
        gapSteps &= 15;
        style |= (directions==0 ? 7 : directions) << 9;
    }
    if (gapSteps>(skinLongVoxels ? 12 : 0) || (gapSteps & 3)!=0) return false;
    if (keepColor) style|=SKIN_EDIT_KEEP_COLOR;
    return true;
}

bool skinEdit(sampler2D skin, int part, int face, ivec2 pixel, int flags, int grid,
              int kind, out int depth, out int style, out int gap) {
    gap = 0;
    depth = 0;
    style = SKIN_EDIT_DEFAULT;
    if (skinSwapped(face)!=skinOuterTrace) return false;
    ivec4 data = skinCommand(skin,part,face,pixel,flags);
    int gapSteps;
    if (!skinCommandStyle(data,face,kind,style,gapSteps)) return false;
    gap = gapSteps*grid/8;
    depth = grid==2 ? (data.g+4)/8 : (data.g+8)/16;
    if (data.b<SKIN_EDIT_DEFAULT) {
        ivec2 source = skinFaceRect(skinSwapped(face) ? part+6 : part,face,flags).xy+pixel;
        depth = int(floor(float(depth)*skinAnimatedAmount(skin,source,(style & SKIN_EDIT_KEEP_COLOR)!=0)+0.5));
    }
    return true;
}

bool skinArtworkKept(sampler2D skin, int part, int face, ivec2 pixel, int flags) {
    if (skinSwapped(face)!=skinOuterTrace) return false;
    ivec4 data = skinCommand(skin,part,face,pixel,flags);
    int style, gapSteps;
    return data.b<SKIN_EDIT_DEFAULT-64 &&
        skinCommandStyle(data,face,data.r>=128 ? 128 : 64,style,gapSteps);
}

int skinVoxelReach(int grid) {
    return skinLongVoxels ? 11*grid/2 : 2*grid;
}

bool skinChiseledFace(sampler2D skin, vec3 p, ivec3 size, int part, int flags, int grid,
                      int face, int distance, out int style) {
    int depth, gap;
    return skinEdit(skin,part,face,ivec2(skinSurfacePixel(p,size,face)),flags,grid,64,depth,style,gap)
        && distance>=gap && distance<gap+depth;
}

// If several cuts remove the same voxel, the first atlas face owns the cut.
int skinCutFace(sampler2D skin, ivec3 cell, ivec3 size, int part, int flags, int grid, out int style) {
    vec3 p = (vec3(cell)+0.5)/float(grid);
    ivec3 low = cell.zxy, high = (size*grid-1-cell).zxy;
    int maxDepth = skinVoxelReach(grid);
    style = SKIN_EDIT_DEFAULT;
    // A single decoder call site keeps drivers from inlining a copy of the
    // animated edit parser for every face of every ray step.
    for (int face=0; face<6; ++face) {
        int axis = face >> 1;
        int distance = (face & 1)==0 ? low[axis] : high[axis];
        if (distance<maxDepth && skinChiseledFace(skin,p,size,part,flags,grid,face,distance,style)) return face;
    }
    return -1;
}

// Outside face per axis, in atlas order (Z, X, Y). -1 is inside the base span.
ivec3 skinOutsideFaces(ivec3 cell, ivec3 size) {
    return ivec3(cell.z < 0 ? 0 : cell.z >= size.z ? 1 : -1,
                 cell.x < 0 ? 2 : cell.x >= size.x ? 3 : -1,
                 cell.y < 0 ? 4 : cell.y >= size.y ? 5 : -1);
}

bool skinOutsideCorner(ivec3 faces) {
    return (faces.x>=0 && (faces.y>=0 || faces.z>=0)) || (faces.y>=0 && faces.z>=0);
}

// A straight column needs one edit. Outside edges and corners prefer a join
// from all incident faces. Reach can also fill unsupported axes.
int skinExtrusionSources(sampler2D skin, ivec3 cell, ivec3 size, int part, int flags,
                         int grid, ivec3 faces) {
    ivec3 gridSize = size*grid;
    ivec3 distance = max(-cell,cell-gridSize+1).zxy;
    vec3 p = (vec3(cell)+0.5)/float(grid);
    bool diagonal = skinOutsideCorner(faces);
    int outsideMask = 0, joined = 0, reaching = 0;
    for (int i=0; i<3; ++i) {
        int face = faces[i];
        if (face<0) continue;
        int bit = 1 << face;
        outsideMask |= bit;
        int depth, style, gap;
        // Clamping its face UV keeps an outside column over its border texel.
        if (!skinEdit(skin,part,face,ivec2(floor(skinSurfacePixel(p,size,face))),flags,grid,128,depth,style,gap)
            || distance[i]<=gap || distance[i]>gap+depth) {
            if (!skinFaceOptions) return 0;
            continue;
        }
        if (!diagonal) return bit;
        int directions = style >> 9;
        style &= 255;
        if (style>=SKIN_EXTRUDE_REACH) {
            // UV axes from skinSurfacePixel, with outside axes in Z,X,Y order.
            int u = i==1 ? 0 : 1;
            int v = i==2 ? 0 : 2;
            bool outsideU = faces[u]>=0;
            int direction = faces[v]<0 ? 1 : outsideU ? 4 : 2;
            if ((directions & direction)==0) continue;
            if (max(distance[u],distance[v])<=depth) reaching |= bit;
        }
        if (style==SKIN_EXTRUDE_WRAP || style==SKIN_EXTRUDE_WRAP_SIDE ||
            style==SKIN_EXTRUDE_WRAP_NEIGHBOR || style>=SKIN_EXTRUDE_REACH) joined |= bit;
    }
    return joined==outsideMask ? joined : reaching;
}

bool skinOccupied(sampler2D skin, ivec3 cell, ivec3 size, int part, int flags, int grid) {
    ivec3 faces = skinOutsideFaces(cell,size*grid);
    if (all(lessThan(faces,ivec3(0)))) {
        int style;
        return skinCutFace(skin,cell,size,part,flags,grid,style)<0;
    }

    return skinExtrusionSources(skin,cell,size,part,flags,grid,faces)!=0;
}

int skinVoxelMaterial(sampler2D skin, ivec3 cell, ivec3 size, int part, int flags,
                      int grid, vec3 normal, out ivec3 materialCell, out int surfaceFace) {
    materialCell = cell;
    int face = skinNormalFace(normal);
    surfaceFace = face;
    ivec3 outside = skinOutsideFaces(cell,size*grid);
    if (any(greaterThanEqual(outside,ivec3(0)))) {
        if (skinFaceOptions && skinOutsideCorner(outside)) {
            int sources = skinExtrusionSources(skin,cell,size,part,flags,grid,outside);
            if (outside.x>=0 && (sources & (1 << outside.x))==0) outside.x=-1;
            if (outside.y>=0 && (sources & (1 << outside.y))==0) outside.y=-1;
            if (outside.z>=0 && (sources & (1 << outside.z))==0) outside.z=-1;
        }
        // Ordinary extrusion walls inherit their original texel. On wraps,
        // prefer the exposed face when it contributed to this diagonal cell.
        if (any(equal(outside,ivec3(face)))) return face;
        // A detached wall facing back toward the base is the inner cap of
        // the contributor across that axis, including on a wrapped corner.
        if (any(equal(outside,ivec3(face^1)))) {
            surfaceFace = face^1;
            return surfaceFace;
        }
        int sourceFace = outside.x>=0 ? outside.x : outside.y>=0 ? outside.y : outside.z;
        surfaceFace = sourceFace;
        vec3 p = (vec3(cell)+0.5)/float(grid);
        int depth, style, gap;
        skinEdit(skin,part,sourceFace,ivec2(floor(skinSurfacePixel(p,size,sourceFace))),flags,grid,128,depth,style,gap);
        skinKeepOriginalColor = (style & SKIN_EDIT_KEEP_COLOR)!=0;
        style &= 255;
        if (style==SKIN_EXTRUDE_SIDE || style==SKIN_EXTRUDE_WRAP_SIDE || style==SKIN_EXTRUDE_REACH_SIDE) return face;
        if (style==SKIN_EXTRUDE_NEIGHBOR || style==SKIN_EXTRUDE_WRAP_NEIGHBOR || style==SKIN_EXTRUDE_REACH_NEIGHBOR)
            materialCell=cell+ivec3(normal)*grid;
        return sourceFace;
    }

    ivec3 adjacent = cell+ivec3(normal);
    if (skinInside(adjacent,size*grid)) {
        int style;
        int cutFace = skinCutFace(skin,adjacent,size,part,flags,grid,style);
        if (cutFace>=0) surfaceFace = cutFace;
        skinKeepOriginalColor = cutFace>=0 && (style & SKIN_EDIT_KEEP_COLOR)!=0;
        style &= 255;
        if (cutFace>=0 && style!=SKIN_EDIT_DEFAULT) {
            if (style==SKIN_CHISEL_REMOVED) materialCell=adjacent;
            return cutFace;
        }
    }
    return face;
}

bool skinTrace(sampler2D skin, vec3 ro, vec3 rd, float clipStart, ivec3 size, int part, int flags,
               int grid, bool hollow, out vec3 hit, out vec3 normal, out ivec3 hitCell) {
    // Slab intersection, then exact voxel DDA, not fixed-step ray marching.
    vec3 safeDir = mix(vec3(1.e-8), rd, greaterThan(abs(rd), vec3(1.e-8)));
    int padding = skinVoxelReach(grid);
    vec3 a = (vec3(-padding)-ro)/safeDir;
    vec3 b = (vec3(size*grid+padding)-ro)/safeDir;
    vec3 nearT = min(a,b), farT = max(a,b);
    float begin = max(max(nearT.x,nearT.y),nearT.z);
    float end = min(min(farT.x,farT.y),farT.z);
    float t = max(begin,clipStart);
    if (end<t) return false;
    vec3 point = ro + rd*(t+0.00001);
    ivec3 cell = ivec3(floor(point));
    // A near plane inside the solid must not become an artificial surface.
    // Keep tracing to the real exit, with the material from the occupied cell.
    bool occupied = false;
    bool findExit = hollow;
    ivec3 previousCell = cell;
    ivec3 stepDir = ivec3(sign(safeDir));
    vec3 delta = abs(1.0/safeDir);
    vec3 nextT = (vec3(cell)+step(vec3(0.0),safeDir)-ro)/safeDir;
    normal = vec3(0.0);
    if (nearT.x >= nearT.y && nearT.x >= nearT.z) normal.x = -float(stepDir.x);
    else if (nearT.y >= nearT.z) normal.y = -float(stepDir.y);
    else normal.z = -float(stepDir.z);
    // Head and torso span at most 114 half cells across all three axes.
    int maxIterations = skinLongVoxels ? 120 : 80;
    for (int iteration=0; iteration<maxIterations; ++iteration) {
        bool previousOccupied = occupied;
        occupied = skinOccupied(skin,cell,size,part,flags,grid);
        if (iteration==0 && clipStart>begin && occupied) findExit = true;
        // Inverted solids show exiting surfaces. The ray must enter the
        // solid before it can hit a back wall, or it would shade empty space.
        if (findExit ? (previousOccupied && !occupied) : occupied) {
            hit = ro+rd*t;
            hitCell = findExit ? previousCell : cell;
            if (findExit) normal=-normal;
            return true;
        }
        float next = min(min(nextT.x,nextT.y),nextT.z);
        if (next > end+0.00001) break;
        // Step tied axes together to avoid spurious zero-width edge voxels.
        bvec3 axes = lessThanEqual(nextT,vec3(next+0.000001));
        normal = vec3(0.0);
        previousCell = cell;
        if (axes.x) { cell.x+=stepDir.x; nextT.x+=delta.x; normal.x=-float(stepDir.x); }
        if (axes.y) { cell.y+=stepDir.y; nextT.y+=delta.y; if (!axes.x) normal.y=-float(stepDir.y); }
        if (axes.z) { cell.z+=stepDir.z; nextT.z+=delta.z; if (!axes.x && !axes.y) normal.z=-float(stepDir.z); }
        t = next;
    }
    return false;
}

bool skinTraceArtwork(sampler2D skin, vec3 localOrigin, vec3 localDir, float nearT,
                      ivec3 size, int part, int flags, int grid, bool hollow,
                      out vec3 localHit) {
    float nearest = 1.e20;
    float gridScale = float(grid);
    float pad = skinOuterPad(part);
    vec3 outerScale = 1.0+2.0*pad/vec3(size);
    bool keepColor = false;
    int layerCount = skinSwappedFaces==0 ? 1 : 2;
    int firstLayer = skinSwappedFaces==63 ? 1 : 0;
    for (int layer=firstLayer; layer<layerCount; ++layer) {
        skinOuterTrace = layer==1;
        vec3 scale = skinOuterTrace ? outerScale : vec3(1.0);
        float offset = skinOuterTrace ? pad : 0.0;
        // Keep the same ray parameter on both grids. The inflated grid shares
        // its face edges and texel spacing with the untouched native overlay.
        vec3 origin = (localOrigin+offset)*gridScale/scale;
        vec3 direction = localDir*gridScale/scale;
        vec3 hit, normal;
        ivec3 cell;
        if (!skinTrace(skin,origin,direction,nearT,size,part,flags,grid,hollow,hit,normal,cell)) continue;
        ivec3 materialCell;
        int surfaceFace;
        skinKeepOriginalColor = false;
        int sampleFace = skinVoxelMaterial(skin,cell,size,part,flags,grid,normal,materialCell,surfaceFace);
        if (skinSwapped(surfaceFace)!=skinOuterTrace) continue;
        hit /= gridScale;
        vec3 modelHit = hit*scale-offset;
        float distance = dot(modelHit-localOrigin,localDir);
        if (distance>=nearest) continue;
        ivec4 rect = skinFaceRect(skinOuterTrace ? part+6 : part,sampleFace,flags);
        // Keep the intersection's UV inside the texel chosen by the voxel
        // material so sampling stays stable on pixel edges and animated poses.
        vec2 owner = floor(skinSurfacePixel((vec3(materialCell)+0.5)/gridScale,size,sampleFace));
        owner = clamp(owner,vec2(0.0),vec2(rect.zw)-1.0);
        if (skinOuterTrace && skinBytes(skin,rect.xy+ivec2(owner)).a==0) continue;
        vec2 pixel = clamp(skinSurfacePixel(hit,size,sampleFace),owner+vec2(0.001),owner+vec2(0.999));
        keepColor = skinKeepOriginalColor ||
            (skinFaceOptions && skinArtworkKept(skin,part,sampleFace,ivec2(owner),flags));
        skinUV = (vec2(rect.xy)+pixel)/64.0;
        skinShade = normal.y < -0.5 ? 1.0 : normal.y > 0.5 ? 0.6 : abs(normal.x)>0.5 ? 0.8 : 0.9;
        localHit = modelHit;
        nearest = distance;
    }
    skinKeepOriginalColor = keepColor;
    return nearest<1.e20;
}

void skinNativeArtwork(int part, int face, int flags, int artworkMasks) {
    if (part<0 || (artworkMasks & (1 << part))==0) return;
    int source = part<6 ? part+6 : part-6;
    ivec2 offset = skinFaceRect(source,face,flags).xy-skinFaceRect(part,face,flags).xy;
    skinUV += vec2(offset)/64.0;
}

bool skinGeometry(sampler2D skin, int flags) {
    int proxyMode=(skinEffectMetadata.x >> 6) & 15;
    skinUsesProxy=proxyMode!=0;
    int layerData = skinEffectMetadata.z;
    int artworkMasks = layerData >> 13;
    if (!skinUsesProxy && (flags & 3)==0 && artworkMasks==0) return true;

    // The bounded proxy gives an affine interpolation of the original quad.
    // Reconstruct its actual UV rectangle before whitelisting: small quads
    // cannot accidentally become whole heads or limbs.
    vec2 uv = texCoord0*64.0;
    vec2 proxyX = dFdx(skinProxyUV), proxyY = dFdy(skinProxyUV);
    vec2 atlasDx = dFdx(uv), atlasDy = dFdy(uv);
    vec3 viewDx = dFdx(skinOriginalView), viewDy = dFdy(skinOriginalView);
    float proxyDet = proxyX.x*proxyY.y-proxyY.x*proxyX.y;
    if (abs(proxyDet)<1.e-12) return !skinUsesProxy;
    // Bounded quads may be sheared: invert the complete screen Jacobian.
    vec2 uvX = (atlasDx*proxyY.y-atlasDy*proxyX.y)/proxyDet;
    vec2 uvY = (atlasDy*proxyX.x-atlasDx*proxyY.x)/proxyDet;
    vec2 extent = abs(uvX)+abs(uvY);
    vec2 center = uv + uvX*(0.5-skinProxyUV.x) + uvY*(0.5-skinProxyUV.y);
    vec2 lo = center - extent*0.5;
    int face;
    bool wholeFace;
    int part = skinFindFace(lo,extent,flags,face,wholeFace);
    int route = skinEffectMetadata.y;
    ivec2 routing = route < 0 ? ivec2(-1) : ivec2(route & 63,(route >> 6) & 63);
    int extraVoxels = route < 0 ? 0 : route >> 12;
    int partFlags = skinLayerFlags(part,skinPartFlags(part,flags,routing),(layerData & 8191)-1);
    bool voxelOverlay = part>=6 && (partFlags & 2)!=0;
    int mixedMask = extraVoxels & 63;
    skinFaceOptions = (skinEffectMetadata.x & (1 << 22))!=0;
    if (skinFaceOptions && part>=0 && (partFlags & 2)!=0)
        skinSwappedFaces = skinSwappedFaceMask(skin,part%6);
    bool mixedOverlay = voxelOverlay && (mixedMask & (1 << (part-6)))!=0 && !skinSwapped(face);
    if (!skinUsesProxy) {
        // Geometry edits replace their original cube, but unrelated Normal
        // meshes retain their actual triangles, culling, UVs and native depth.
        // In particular a repeated fourth vertex is never expanded to a quad.
        if (mixedOverlay) return skinBytes(skin,clamp(ivec2(floor(uv)),ivec2(0),ivec2(63))).a!=0;
        if (part<0) return true;
        if ((partFlags & 2)!=0) return false;
        skinNativeArtwork(part,face,flags,artworkMasks);
        return true;
    }
    bool selectedProxy=proxyMode>=1 && proxyMode<=6;
    bool voxelFace = (partFlags & 2)!=0 && part>=0 && part<6 && wholeFace;
    if (voxelOverlay && !mixedOverlay) return false;
    int proxyFace=selectedProxy && part>=0 && part<6 ? skinVoxelProxyFace(part,mixedMask) : 0;
    if (voxelFace && face!=proxyFace) return false;
    vec3 pX = (viewDx*proxyY.y-viewDy*proxyX.y)/proxyDet;
    vec3 pY = (viewDy*proxyX.x-viewDx*proxyY.x)/proxyDet;
    // Minecraft packs Normal into signed bytes. Using it as a geometric axis
    // makes small breathing/hand rotations jump whenever a byte changes. The
    // actual vertex positions retain the smoothly interpolated pose: recover
    // their plane normal and use the packed input only to choose its hemisphere.
    vec3 planeNormal = cross(pX,pY);
    float normalLengthSquared = dot(planeNormal,planeNormal);
    if (normalLengthSquared<1.e-24) return false;
    vec3 N = planeNormal*inversesqrt(normalLengthSquared);
    if (dot(N,skinOriginalNormal)<0.0) N=-N;
    if ((partFlags & 3)==1 && part>=0) {
        // Retain early hollow rejection, using the full-precision plane.
        float facing = skinPerspectiveCamera() ? dot(skinOriginalView-skinCameraEye(),N)
                                               : dot(skinOrthographicDirection(),N);
        if (facing<=0.0) return false;
    }
    vec3 ro,rd;
    float nearT;
    skinRay(ro,rd,nearT);

    if (voxelFace) {
        // One original cube face is the proxy for the entire edited solid.
        if (part>=6 || face!=proxyFace) return false;
        // The full face passed the atlas rectangle check. Its chart spans
        // a whole number of texels regardless of the camera projection.
        vec2 chartX = round(uvX), chartY = round(uvY);
        float det = chartX.x*chartY.y-chartY.x*chartX.y;
        if (abs(det)<0.00001) return false;
        vec3 U = (pX*chartY.y-pY*chartX.y)/det;
        vec3 V = (pY*chartX.x-pX*chartY.x)/det;
        vec2 pixelOffset = max(-chartX,vec2(0.0)) + max(-chartY,vec2(0.0))
                         + chartX*skinProxyUV.x + chartY*skinProxyUV.y;
        vec3 p0 = skinOriginalView - U*pixelOffset.x - V*pixelOffset.y;
        ivec3 size = skinBoxSize(part,flags);
        vec3 u = normalize(U), v = normalize(V), z = -N;
        // A pose may stretch the body's vertical axis without changing the
        // width or depth. The side/front chart measures these independently.
        float pixelWidth = length(U), pixelHeight = length(V);
        vec3 pixelScale = vec3(pixelWidth,pixelHeight,pixelWidth);
        if (proxyFace==2 || proxyFace==3) {
            if (proxyFace==3) {
                // Side UV minimum is (width,0,0); U runs toward +Z.
                z=u;
                u=N;
                p0-=u*float(size.x)*pixelWidth;
            } else {
                // Side UV minimum is (0,0,depth); U runs toward -Z.
                z=-u;
                u=-N;
                p0-=z*float(size.z)*pixelWidth;
            }
            #if defined(PER_FACE_LIGHTING) || !defined(NO_CARDINAL_LIGHTING)
            // Retain the former front-proxy light multiplier while using a UV
            // chart that cannot collide with Fresh Moves expressions. Recover
            // the input-space front normal, including Minecraft's byte packing.
            vec3 front=normalize(transpose(mat3(ModelViewMat))*(-z));
            front=trunc(clamp(front,vec3(-1.0),vec3(1.0))*127.0)/127.0;
            vec3 source=transpose(mat3(ModelViewMat))*skinOriginalNormal;
            #ifdef PER_FACE_LIGHTING
            if (!gl_FrontFacing) { front=-front; source=-source; }
            #endif
            float oldLight=minecraft_mix_light(Light0_Direction,Light1_Direction,source,vec4(1.0)).r;
            float frontLight=minecraft_mix_light(Light0_Direction,Light1_Direction,front,vec4(1.0)).r;
            skinLightCorrection=frontLight/oldLight;
            #endif
        }
        vec3 rel = ro-p0;
        vec3 localOrigin = vec3(dot(rel,u),dot(rel,v),dot(rel,z))/pixelScale;
        vec3 localDir = vec3(dot(rd,u),dot(rd,v),dot(rd,z))/pixelScale;
        vec3 hit;
        int bit = 1 << part;
        bool hollow = ((skinEffectMetadata.x >> 10) & bit)!=0;
        int grid = ((skinEffectMetadata.x >> 16) & bit)!=0 ? 2 : 1;
        skinLongVoxels = ((extraVoxels >> 6) & bit)!=0;
        if (!skinTraceArtwork(skin,localOrigin,localDir,nearT,size,part,flags,grid,hollow,hit)) return false;
        hit*=pixelScale;
        skinHitView = p0+u*hit.x+v*hit.y+z*hit.z;
    } else {
        if ((partFlags & 3)==1 && part>=0) {
            // Proxy triangles bypass the original face culling. Selecting the
            // opposite facing here is exactly reversed winding at the ORIGINAL
            // face plane; UVs stay on their original walls. No thickness guess
            // or body-part vertex ordering is required, including both layers.
            if (dot(rd,N)<=0.00001) return false;
        }
        float denom = dot(rd,N);
        if (abs(denom)<0.00001) return false;
        vec3 p0 = skinOriginalView-pX*skinProxyUV.x-pY*skinProxyUV.y;
        float t = dot(p0-ro,N)/denom;
        if (t<=0.0) return false;
        skinHitView = ro+rd*t;
        vec3 offset = skinHitView-p0;
        // Intersect the actual quad, independent of its UV area. Pixel-mesh
        // sidewalls can legitimately use a line or a single texture coordinate.
        float xx=dot(pX,pX), xy=dot(pX,pY), yy=dot(pY,pY);
        float frameDet=xx*yy-xy*xy;
        if (frameDet<=1.e-24) return false;
        vec2 along=vec2(dot(offset,pX),dot(offset,pY));
        vec2 local=vec2(along.x*yy-along.y*xy,along.y*xx-along.x*xy)/frameDet;
        if (any(lessThan(local,vec2(0.0))) || any(greaterThanEqual(local,vec2(1.0)))) return false;
        skinUV=(uv+uvX*(local.x-skinProxyUV.x)+uvY*(local.y-skinProxyUV.y))/64.0;
        if (mixedOverlay && skinBytes(skin,clamp(ivec2(floor(skinUV*64.0)),ivec2(0),ivec2(63))).a==0) return false;
        if ((partFlags & 2)==0) skinNativeArtwork(part,face,flags,artworkMasks);
    }
    vec4 clip = ProjMat*vec4(skinHitView,1.0);
    float depth = clip.z/clip.w;
    #ifndef RENDERPEARL_DEPTH_IS_ZERO_TO_ONE
    depth = depth*0.5+0.5;
    #endif
    if (clip.w<=0.0 || depth<0.0 || depth>1.0) return false;
    gl_FragDepth = depth;
    skinDeviceDepth = depth;
    skinHitPosition = (skinViewInverse*vec4(skinHitView,1.0)).xyz;
    return true;
}
#endif
