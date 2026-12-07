#ifndef SKINS3D_METADATA
#define SKINS3D_METADATA

// Header bytes are multiples of four, leaving VESE's low RGB bits clear.
int skinEffects(sampler2D skin) {
    if (textureSize(skin, 0) != ivec2(64)) return 0;
    ivec4 tag = ivec4(round(texelFetch(skin, ivec2(1, 0), 0) * 255.0));
    if (tag.r != 52 || tag.g != 68 || tag.a != 255 || (tag.b & 3) != 0) return 0;
    return tag.b >> 2;
}

// Optional per-body-part routing, stored outside the ordinary skin UVs and the
// VESE/Fresh Moves data blocks. Bit order matches skinBoxOrigin's base parts.
// RGB = (inverted part mask * 4, voxel part mask * 4, 208), alpha = 255.
ivec2 skinRouting(sampler2D skin, int flags) {
    if ((flags & 32) == 0) return ivec2(-1);
    ivec4 routing = ivec4(round(texelFetch(skin, ivec2(56, 16), 0)*255.0));
    if (routing.b != 208 || routing.a != 255 ||
        (routing.r & 3) != 0 || (routing.g & 3) != 0) return ivec2(-1);
    return routing.rg >> 2;
}

// Optional layer masks. Older skins without this record invert both layers.
// RGB = (base hollow mask * 4, outer hollow mask * 4, 212), alpha = 255.
ivec2 skinHollowRouting(sampler2D skin, int flags, ivec2 routing) {
    if ((flags & 32) == 0 || routing.x < 0) return ivec2(-1);
    ivec4 layers = ivec4(round(texelFetch(skin, ivec2(57, 16), 0)*255.0));
    if (layers.b != 212 || layers.a != 255 ||
        (layers.r & 3) != 0 || (layers.g & 3) != 0) return ivec2(-1);
    return layers.rg >> 2;
}

int skinPartFlags(int part, int flags, ivec2 routing) {
    if (part < 0 || routing.x < 0) return flags;
    int bit = 1 << (part % 6);
    int selected = flags & ~3;
    if ((flags & 1) != 0 && (routing.x & bit) != 0) selected |= 1;
    if ((flags & 2) != 0 && (routing.y & bit) != 0) selected |= 2;
    return selected;
}

int skinLayerFlags(int part, int partFlags, int layers) {
    if (part < 0 || layers < 0) return partFlags;
    int mask = part < 6 ? (layers & 63) : (layers >> 6);
    if ((mask & (1 << (part % 6))) == 0) partFlags &= ~1;
    return partFlags;
}

int skinPackMasks(ivec2 masks) {
    return masks.x < 0 ? -1 : masks.x | (masks.y << 6);
}

// Optional routed extension. R selects inside-out voxel parts. G selects a
// half-pixel grid per part so legacy G bytes and whole-grid tracing still work.
int skinVoxelOptions(sampler2D skin, int flags, ivec2 routing) {
    if ((flags & 2)==0 || routing.x<0) return 0;
    ivec4 options = ivec4(round(texelFetch(skin,ivec2(58,16),0)*255.0));
    if (options.b!=224 || options.a!=255 || (options.r & 3)!=0 || (options.g & 3)!=0) return 0;
    return skinPackMasks((options.rg >> 2) & ivec2(routing.y));
}

int skinExtraVoxelOptions(sampler2D skin, int flags, ivec2 routing) {
    if ((flags & 2)==0 || routing.x<0) return 0;
    ivec4 options = ivec4(round(texelFetch(skin,ivec2(59,16),0)*255.0));
    if (options.b!=228 || options.a!=255 || (options.r & 3)!=0 || (options.g & 3)!=0) return 0;
    return skinPackMasks((options.rg >> 2) & ivec2(routing.y));
}

bool skinFaceOptionsPresent(sampler2D skin, int flags, ivec2 routing) {
    if ((flags & 2)==0 || routing.x<0) return false;
    return ivec4(round(texelFetch(skin,ivec2(62,16),0)*255.0))==ivec4(52,68,232,255);
}

int skinSwappedFaceMask(sampler2D skin, int part) {
    ivec4 masks = ivec4(round(texelFetch(skin,ivec2(60+part/3,16),0)*255.0));
    int value = masks[part%3];
    return masks.a==255 && (value & 3)==0 ? value>>2 : 0;
}

int skinArtworkOptions(sampler2D skin, int flags) {
    if ((flags & 32)==0) return 0;
    ivec4 data = ivec4(round(texelFetch(skin,ivec2(63,16),0)*255.0));
    if (data.b!=236 || data.a!=255 || ((data.r | data.g) & 3)!=0) return 0;
    return skinPackMasks(data.rg >> 2);
}

// Order: head, torso, right arm, right leg, left arm, left leg, then overlays.
ivec2 skinBoxOrigin(int part) {
    if (part == 0) return ivec2(0, 0);
    if (part == 1) return ivec2(16, 16);
    if (part == 2) return ivec2(40, 16);
    if (part == 3) return ivec2(0, 16);
    if (part == 4) return ivec2(32, 48);
    if (part == 5) return ivec2(16, 48);
    if (part == 6) return ivec2(32, 0);
    if (part == 7) return ivec2(16, 32);
    if (part == 8) return ivec2(40, 32);
    if (part == 9) return ivec2(0, 32);
    if (part == 10) return ivec2(48, 48);
    return ivec2(0, 48);
}

ivec3 skinBoxSize(int part, int flags) {
    int body = part % 6;
    if (body == 0) return ivec3(8);
    if (body == 1) return ivec3(8, 12, 4);
    if ((body == 2 || body == 4) && (flags & 16) != 0) return ivec3(3, 12, 4);
    return ivec3(4, 12, 4);
}

// Faces: front, back, left, right, top, bottom. Bounds are half-open texels.
ivec4 skinFaceRect(int part, int face, int flags) {
    ivec2 o = skinBoxOrigin(part);
    ivec3 s = skinBoxSize(part, flags);
    if (face == 0) return ivec4(o + ivec2(s.z, s.z), s.xy);
    if (face == 1) return ivec4(o + ivec2(2*s.z + s.x, s.z), s.xy);
    if (face == 2) return ivec4(o + ivec2(0, s.z), s.zy);
    if (face == 3) return ivec4(o + ivec2(s.z + s.x, s.z), s.zy);
    if (face == 4) return ivec4(o + ivec2(s.z, 0), s.xz);
    return ivec4(o + ivec2(s.z + s.x, 0), s.xz);
}

// Head-side tuples cannot alias another part or the audited expression UVs.
// Head-back tuples also touch Fresh Moves eye data and must not be used.
// Other front tuples can also
// select vertices of that same edited part's caps/outer data; those primitives
// are discarded before intersection. All Normal parts remain fully native.
// Head-front tuples are unsafe: they also select normal leg-cap vertices.
int skinVoxelProxyFace(int part, int mixedMask) {
    // A limb's first side has no corner aliases with visible overlay UVs.
    return part==0 ? 3 : ((mixedMask & (1 << part))!=0 ? 2 : 0);
}

int skinVoxelProxyPart(vec2 uv, int corner, int flags, ivec2 routing, int mixedMask) {
    if ((flags & 2) == 0) return -1;
    for (int part=0; part<6; ++part) {
        if ((skinPartFlags(part,flags,routing) & 2) == 0) continue;
        ivec4 rect=skinFaceRect(part,skinVoxelProxyFace(part,mixedMask),flags);
        float u=float(rect.x+((corner==0 || corner==3) ? rect.z : 0));
        bool matchV=abs(uv.y-float(rect.y))<0.001 || abs(uv.y-float(rect.y+rect.w))<0.001;
        if (abs(uv.x-u)<0.001 && matchV) return part;
    }
    return -1;
}

// Read a voxel edit from the matching outer-layer texel. RGB survives alpha=0
// in the PNG; image editors/skin mods which erase hidden RGB destroy edits.
const int SKIN_EDIT_DEFAULT = 196;
const int SKIN_CHISEL_ADJACENT = 200;
const int SKIN_CHISEL_REMOVED = 204;
const int SKIN_EXTRUDE_WRAP = 208;
const int SKIN_EXTRUDE_SIDE = 212;
const int SKIN_EXTRUDE_WRAP_SIDE = 216;
const int SKIN_EXTRUDE_NEIGHBOR = 220;
const int SKIN_EXTRUDE_WRAP_NEIGHBOR = 224;
const int SKIN_EXTRUDE_REACH = 228;
const int SKIN_EXTRUDE_REACH_SIDE = 232;
const int SKIN_EXTRUDE_REACH_NEIGHBOR = 236;
const int SKIN_EDIT_KEEP_COLOR = 256;
#endif
