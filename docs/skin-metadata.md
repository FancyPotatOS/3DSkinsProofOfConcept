# Skin metadata contract

This proof of concept targets 64x64 player skins in Minecraft Java 26.3. Coordinates are zero-based PNG coordinates, with `(0,0)` at the top left. Ranges below are inclusive. It uses the twelve ordinary player cuboids: six body parts, each with a base and outer layer.

## Selector

Pixel `(1,0)` is RGBA **`(52,68,flags*4,255)`**. R and G identify this format; B encodes the following bit flags after division by four. Unknown/unmarked skins keep the ordinary rendering path.

| Flag value | Effect |
| --- | --- |
| `1` | Render ordinary skin faces inside out for a hollow effect |
| `2` | Read per-pixel voxel operations from the transparent outer layer |
| `4`, `8` | Retired visibility and brightness flags. The shader ignores them. |
| `16` | Slim-arm skin layout; omit for classic four-pixel arms |
| `32` | Use the per-part geometry masks at `(56,16)` |

Combine values by addition/bitwise OR. For example, a classic voxel skin uses flags `2`, giving selector RGBA `(52,68,8,255)`. A slim voxel skin uses flags `18`, giving `(52,68,72,255)`. When both inversion and voxel mode are enabled (`(flags & 3) == 3`), voxel mode takes precedence for ordinary base cuboids; it does not raycast a hollow voxel shell. Use the separate generated demo skins first when comparing effects.

With flag `32`, pixel `(56,16)` routes geometry effects to individual body parts. Its RGBA is **`(invertedMask*4, voxelMask*4, 208, 255)`**. The six mask bits are head=`1`, torso=`2`, right arm=`4`, right leg=`8`, left arm=`16`, left leg=`32`. Unselected parts retain their ordinary shape and visible outer artwork. If a part belongs to both geometry masks, voxel mode takes precedence there. Without flag `32`, existing skins behave as before. A missing or invalid routing record falls back to the global geometry flags.

An optional second routing pixel, `(57,16)`, selects **which layers are hollow**. Its RGBA is **`(baseHollowMask*4, outerHollowMask*4, 212, 255)`**, using the same six part bits. `invertedMask` at `(56,16)` is the union of these two masks. Each layer mask only filters an already enabled/routed hollow effect; it cannot turn a Normal part hollow. This extension requires flag `32` and a valid first routing record. Missing/invalid layer records retain the legacy behavior: invert both layers of each hollow part.

| Selected part mode | Base layer | Outer layer |
| --- | --- | --- |
| Normal | Ordinary skin | Visible ordinary artwork |
| Hollow: Base only | Inverted faces | Visible ordinary artwork |
| Hollow: Outer only | Ordinary skin | Inverted faces; opaque artwork creates an outline |
| Hollow: Base + Outer | Inverted faces | Inverted faces |
| Voxel edits | Chiseled/extruded solid | Transparent operation data and optional visible artwork |
| Hollow voxel edits | Inward-facing chiseled/extruded surfaces | Transparent operation data and optional visible artwork |

For a torso outline with no other geometry effects, use flags `33`, routing `(8,0,208,255)`, and layer routing `(0,8,212,255)`. Paint the torso's outer UVs opaque in the desired outline color. Its ordinary inflated jacket geometry controls outline thickness; this setting does not enlarge it. Switching off both hollow checkboxes in the editor selects Normal. Minecraft's skin customization settings must enable the relevant outer layer.

The optional artwork record at `(63,16)` is RGBA `(outerOnBaseMask*4, baseOnOuterMask*4, 236, 255)` with selector flag `32`. Each mask uses the same part bits as the geometry route. For Normal and Hollow parts these independently change which artwork a destination layer reads, including its alpha and VESE program. Both flags swap the two artwork sources. UVs in the PNG stay in their authored places so an ordinary renderer still displays the fallback artwork. Voxel modes use their separate per-face artwork and command routing.

`WarpedStem-custom.png` uses global flags `35` and routing RGBA `(8,84,208,255)`: torso-only inversion, voxel head and arms, ordinary legs. Its head has seven chisel markers and each arm has eight extruded bumps, alternating one and two pixels in depth/height. The source base-layer colors and VESE program bits are preserved. The routing pixel is outside ordinary skin UV rectangles, VESE's program/palette blocks, and the mapped Fresh Moves expression regions.

## Chisel and extrude data

By default a face takes artwork from the base layer and stores edits in corresponding outer-layer texels with alpha zero. **Mix outer artwork** also displays the other outer texels with Minecraft's ordinary alpha rules. Each outer texel holds either artwork or an edit on that face.

**Use outer art for shape** sculpts the selected face on the inflated outer-layer cuboid. Its base face stores edits, with the entire base face transparent in the exported PNG and unused command texels cleared. The shader accepts known RGB commands on that face even if Minecraft makes these base texels opaque. The sculpted surface uses the outer face's texel size and meets neighboring ordinary outer faces at the inflated edge. Vanilla inflation per side is ½ model pixel for the head and ¼ for other parts. A build fitted to an EMF player model uses that model's inflation instead. A height of two extends by two texels on that outer face. The shader replaces the original flat outer face and keeps its artwork, alpha and VESE program.

The optional voxel settings record at `(58,16)` is RGBA `(hollowVoxelMask*4, fractionalDepthMask*4, 224, 255)`. Its masks use the part bits from `(56,16)` and apply only to parts selected by that record's voxel mask. With the fractional-depth bit, `G=8,16,24,32` encodes `½,1,1½,2` pixels. Without it, those bytes retain their legacy whole-pixel interpretation, where `G=8..23` means one pixel and `G=24..32` means two. The editor writes the record and enables the finer grid for each part with fractional edits.

The optional extension at `(59,16)` is RGBA `(mixedOverlayMask*4, extendedRangeMask*4, 228, 255)`. Both masks apply only to parts in the voxel route. Extended range allows depth up to `4` px and a gap of `0`, `½`, `1`, or `1½` px. The gap skips the first part of the column. Set the fractional-depth bit for half-pixel depths or gaps. A gapped extrusion creates a detached island. A gapped chisel cuts an internal cavity, which becomes visible from an intersecting cut or through another opening.

The face options marker is `(62,16) = (52,68,232,255)`. With that marker, `(60,16)` contains the head, torso and right-arm face masks in RGB, and `(61,16)` contains the right-leg, left-arm and left-leg masks. Each channel holds its six-bit mask multiplied by four. Both records have alpha `255`. In editor order the face bits run front, back, right, left, top, bottom. A set bit moves artwork to the outer layer and commands to the base layer. Use the marker with two zero masks for skins that use one-sided wrap or depth-only VESE without any swapped faces. These records sit outside the ordinary face UVs and the audited VESE and Fresh Moves data regions.

| Channel | Value |
| --- | --- |
| R | `64` chisel or `128` extrude, plus `8*gap` for an extended part. On one-sided wrap styles, also add `16*directionMask`. A zero direction mask is the legacy all-directions setting. |
| G | `16*n`, where `n` is the depth or height in model pixels, up to `4` in extended range |
| B | `196` default, `200` chisel adjacent pixel, `204` chisel removed pixel, `208` extrusion wrap, `212` extrusion cube side, `216` extrusion cube side with wrap, `220` extrusion adjacent pixel, `224` extrusion adjacent pixel with wrap. One-sided wrap uses `228` for extruded pixel, `232` for cube side, and `236` for adjacent pixel. Subtract `64` for VESE depth with VESE color, or `128` for VESE depth with the skin's original color. |
| A | `0` in the exported PNG. Swapped base faces accept RGB commands at any alpha. |

Examples: `(64,16,196,0)` chisels one pixel deep; `(128,32,196,0)` extrudes two pixels. Nonmatching pixels mean no operation. Use the matching UV of the same surface texel rather than a uniform offset across the entire image.

The chisel's color setting applies to the exposed wall or floor inside the cut. **Cube side** samples the original side facing in that direction. **Adjacent pixel** samples the cut's original face at the solid voxel along the edge. **Removed pixel** samples that face at the voxel the cut removed. The latter two use the same pixel at the floor of a straight cut. If multiple cuts remove a voxel, the first applies in front, back, right, left, top, bottom order.

In the Extrude tool, **Extruded pixel** uses the source pixel on the walls of a raised feature. **Cube side** projects those walls onto the original cube side they face and samples the closest texel along that face's edge. This is the existing **Adjacent face** setting under its new name. **Adjacent pixel** samples one texel over from the raised pixel on the original source face. The end of an extrusion keeps its source pixel. On a wrapped join, a face that supplied the joined voxel keeps its own artwork when viewed directly from that side.

**VESE depth** reads the program on the matching artwork pixel of the selected layer. Impulse, Square, Sine, Sawtooth and Heartbeat programs interpolate their two red values. The resulting red channel scales the edit thickness from zero to its painted depth, rounded to the active voxel grid. **Keep skin color** uses the original artwork for appearance through the entire cycle and uses those red values regardless of palette opacity. With the option off, the VESE program also supplies the visible color. A pixel without a supported program uses its full depth. The editor preview shows the full edit, and Minecraft runs the animation.

Select **Wrap → Join faces** when painting extrusions that meet at an edge. Each adjoining face needs a wrapped extrusion at the matching edge texel. All three faces must agree to fill a corner. Each side's depth determines how far its part of the join extends. Filling all six faces at the same depth creates one larger cuboid. Wrapped surfaces inherit the adjoining faces' artwork, extending the nearest edge texels through the join.

**Wrap → Reach alone** can also fill an edge or corner from a single raised border texel. The direction mask has independent bits for horizontal face UV (`1`), vertical face UV (`2`) and the diagonal where both axes cross a boundary (`4`). A corner texel can fill the diagonal on its own with bit `4`. The animated or static thickness limits its overhang past each unsupported adjoining face. The gap offsets the start along the brush's own axis. When all adjoining faces supply a joined extrusion with the needed directions enabled, each contributor uses its own depth as usual.

| Body part | Base UV origin | Outer UV origin | Classic dimensions (width, height, depth) |
| --- | --- | --- | --- |
| Head | `(0,0)` | `(32,0)` | `8,8,8` |
| Torso | `(16,16)` | `(16,32)` | `8,12,4` |
| Right arm | `(40,16)` | `(40,32)` | `4,12,4` |
| Left arm | `(32,48)` | `(48,48)` | `4,12,4` |
| Right leg | `(0,16)` | `(0,32)` | `4,12,4` |
| Left leg | `(16,48)` | `(0,48)` | `4,12,4` |

Slim arms are three pixels wide; their depth remains four. The flags must match the skin model selected in the launcher. Origins refer to each cuboid's complete UV layout, not its front face.

The chisel/extrude renderer intersects one-pixel voxels or half-pixel voxels according to the fractional-depth mask. Each brush mark still covers one skin texel across the face. The shader reconstructs the surfaces and their actual fragment depths from the existing triangles. Its chart measures the vertical and horizontal scales separately and uses the same horizontal scale for width and depth. It supports rigid poses, uniform scale and vertical stretches with equal horizontal scales. Hitboxes remain Minecraft's ordinary hitboxes.

**Hollow voxel edits** draws the inward-facing surfaces of the sculpted part. The trace skips the first surface facing the viewer and finds the first exit from the solid. A chisel on the far wall can look like a raised feature inside the hollow part, and an extrusion can look like a recess. This mode follows the same artwork and command layer settings as regular voxel edits. The old Hollow and Voxel route bits still use the existing precedence. Use the voxel settings record to combine them.

The geometry frame uses the smooth plane normal derived from the actual vertex positions. Minecraft's signed-byte vertex normal is used only for its facing sign, so quantized normal values do not make subtle breathing or first-person hand poses step between orientations. Mirrored UVs and reflected limbs keep their original facing; ordinary packed-normal lighting is unchanged.

Surface color/program sampling stays within the owning voxel's original skin texel, including when a sidewall lies exactly on a pixel boundary. Continuous subpixel UV variation is retained within that texel for VESE effects. Depth remains the actual surface intersection; no artificial depth offset is used to hide material flicker.

Geometry modes draw conservative screen bounds around the edited parts instead of drawing every quad across the full viewport. Close surfaces which intersect the bound fall back to fullscreen coverage to avoid clipping. Skin-face identification uses a direct atlas lookup; only exact full face rectangles can reconstruct voxel cuboids. Contained partial rectangles are associated with their base/outer layer for hollow selection. Ordinary planar quads can use full, partial, line or constant UVs. Metadata reads, including both routing pixels, and matrix inversions run at vertex frequency. Consumed voxel overlays, redundant voxel proxies and outward hollow walls are rejected before expensive frame/ray work, and chisel data is fetched only within its two-pixel reach.

When no Hollow effect is enabled, only one original face per voxel part traces the solid: the head's left side, or another part's front. These UV/corner selections cannot expand any Normal part's vertices or the audited Fresh Moves expression meshes. Some original caps and consumed overlay vertices of the same Voxel part can also be expanded; the fragment shader discards those before intersection. All Normal geometry stays on native rasterization, preserving actual triangles, culling, UV interpolation and depth. This fixes normal-layer spikes from interpreting SkinLayers' trimmed triangles as complete quads. The head proxy compensates its light multiplier to preserve the previous front-face lighting; geometry keeps the original outward normal. No skin metadata changes or re-export are needed.

Skins with the global Hollow flag still use the general proxy path to reverse faces on culled pipelines. Corner-trimmed/non-parallelogram mod meshes on such skins remain outside the validated support, including Normal parts on the same skin. The [SkinLayers audit](../research/skinlayers3d-compatibility.md) distinguishes that limitation from the tested voxel-only/native path.

The ray origin and bounds use the full homogeneous projection, including the camera-bob translation and rotation that Minecraft composes into `ProjMat` while walking. The eye is recovered from the inverse projection rather than assumed to remain at view-space zero. Perspective, orthographic, and alternate depth conventions are covered by the local GPU regressions.

The bound in `assets/skins3d/shaders/include/proxy.glsl` uses a larger envelope for extended-range parts. Arbitrarily enlarged entities or unusually enlarged animation models may need a higher `SKINS3D_PROXY_RADIUS`, or `SKINS3D_FULLSCREEN_PROXY` set to `1` in that file to restore conservative fullscreen coverage. Very close views, high resolutions, multiple marked players and many additional Fresh Moves quads can still be expensive.

Voxel tracing starts at the camera's near plane. If that plane cuts through a solid voxel, the trace continues to the next actual surface and writes its depth. This keeps the visible part of the mesh from disappearing when the camera approaches an extrusion. `tools/validate_voxel_occlusion.py` checks clipping and occlusion against a foreground depth plane.

After confirming a full cube face, the shader uses its whole-texel UV dimensions to reconstruct the voxel grid. This reduces depth variation as the camera moves close to the skin. `tools/validate_voxel_motion.py` compares traced depths to independent box intersections during camera bob. `tools/validate_voxel_shade.py` checks that sampled sky light changes shading while preserving depth and coverage.

Minecraft batches geometry into shared vertex buffers, so a draw can start at an index that is not a multiple of four. With RenderPearl's shader draw parameters enabled, the vertex shader subtracts the draw's base vertex before working out which corner of the quad it is drawing. The legacy backend path uses the original index and still requires aligned draws. `tools/validate_voxel_base_vertex.py` tests unaligned draws with the GPU's indexed draw command.


## VESE compatibility

The inspected local `VeseRP - 26.3.zip` and the [author's region definitions](https://github.com/DqwertyC/animated-entities/blob/5031d31da3798d664f8ce5a33f898856eeea0da1/src/TextureRegions.js) reserve:

| Use | Coordinates |
| --- | --- |
| Player header, RGBA `(68,113,67,255)` | `(0,0)` |
| 64 program records | `x56..63, y32..39` |
| 64 palette records | `x56..63, y40..47` |
| Per-pixel program selection | Lowest two bits of R, G and B on each ordinary surface texel |

The geometry selector leaves `(0,0)` untouched. Chisel/extrude data goes into transparent RGB on the face's selected command layer, preserving the artwork bytes and their VESE program selections. Preserve all four channels of VESE's table records, since their alpha carries program parameters or palette transparency.

The [VESE editor](https://github.com/DqwertyC/animated-entities/blob/5031d31da3798d664f8ce5a33f898856eeea0da1/src/App.jsx) quantizes ordinary RGB to multiples of four before inserting program bits. All selector and operation RGB values in this contract are multiples of four, which avoids simple low-bit quantization damage. A complete editor round trip can still assign programs, rewrite alpha, or change transparent pixels. **Finish VESE editing/export first, then apply the geometry metadata.** Do not use a PNG optimizer that clears RGB where alpha is zero. Verify the bytes again after uploading/downloading a skin; a local PNG round trip does not prove the skin service preserves them.

The entity shader includes its own VESE evaluator and helpers. The separate VESE pack is optional. If installed, put 3D Skins above it so Minecraft chooses the combined entity shader. See [VESE's project documentation](https://modrinth.com/resourcepack/vanilla-entity-shader-effects) and the detailed local audit in [vese-map.md](../research/vese-map.md).

## Fresh Moves compatibility and the selector exception

The [Fresh Moves wiki](https://github.com/IthanMendoza/Fresh-Moves/wiki) and inspected [classic](https://github.com/IthanMendoza/Fresh-Moves/blob/cec1c944662a978f911482d232820b03d3a23b51/assets/minecraft/optifine/cem/player.jem)/[slim](https://github.com/IthanMendoza/Fresh-Moves/blob/cec1c944662a978f911482d232820b03d3a23b51/assets/minecraft/optifine/cem/player_slim.jem) models use these conservative expression-data regions:

| Coordinates | Contents |
| --- | --- |
| `x0..7, y0..7` | Simple eyelids, normal 2x1 eyes and derp pupils |
| `x24..39, y0..7` | 2x2/2x3/Enderman/fox eyes and villager/fox eyebrows |
| `x56..63, y0..7` | Eyebrows, outer-layer eyebrows and eyelashes |

**The requested `(1,0)` selector is not universally free in Fresh Moves.** Top-position 1x3 simple eyes use `(1,0)` for `left_blink20`; their other eyelid uses `(0,0)`, which VESE also occupies. Avoid that eye variant on test skins carrying these selectors. All other expression pixels should be preserved. The complete feature map and exact UV mask are in [fresh-moves-map.md](../research/fresh-moves-map.md) and its adjacent JSON.

Fresh Moves adds animated expression cuboids through CEM/EMF/ETF, so vertex order is not a reliable body-part ID. Geometry effects should target ordinary full-size skin faces and leave those extra expression meshes alone. They can consequently remain visible outside a hollow head. This is a documented visual limitation, not a claim of complete Fresh Moves compatibility.

The inspected public model says 1.21.2 and below. Its metadata agrees with the linked wiki, but a newer installed release may change the geometry. The [black-eye guide](https://github.com/IthanMendoza/Fresh-Moves/wiki/Fix-Black-Eyes) also calls for ETF player-skin transparency. Enable required transparency deliberately when testing, and keep the hidden RGB intact.
