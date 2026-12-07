# 3dskins proof of concept

## <u>***THIS REPOSITORY IS ENTIRELY AI-GENERATED. USE WITH CAUTION. IT IS INTENDED TO BE A PROOF OF CONCEPT ONLY***</u>


Minecraft Java 26.3 core shaders driven by metadata in a 64x64 player skin. The combined entity shader preserves VESE's skin encoding and adds hollow faces, per-pixel chisels and extrusions, and independent artwork sources for the two skin layers. The original `WarpedStem.png` is retained; test variants belong in `test-skins/`.

To author skins visually, double-click **Start Skin Editor.cmd**. The local desktop editor has a rotatable player preview, independent Base/Outer hollow settings for each part, artwork/opacity painting on either layer, chisel/extrude pixels, wide/slim layouts, undo/redo, projects, autosave, and PNG export that preserves invisible RGB. See [the editor guide](editor/README.md). A portable source package is in `dist/3dskins-editor.zip`.

Enable this resource pack and reload resources with **F3+T** when playing without an Iris shader pack. It includes the VESE entity shaders and their helpers. If you enable the separate VESE pack for its other effects, keep 3D Skins above it.

## Fresh Animations player-layer fit

The Fresh Animations Player Extension uses slightly smaller hat and jacket bounds than vanilla. Build with `--player-model` and the ZIP for the active player model to match those bounds on sculpted outer faces. The builder reads both classic and slim models. Use the fitted pack while that player extension is active.

```powershell
python tools/package_pack.py --player-model ../FA+Player-v1.1.zip --output dist/3D-Skins-Fresh-Animations-Fit.zip
python tools/patch_complementary.py --player-model ../FA+Player-v1.1.zip --output dist/3D-Skins-Iris-Reimagined-r5.9.3-Layer-Fit.zip
```

Read [the metadata contract and compatibility restrictions](docs/skin-metadata.md) for mixing visible outer artwork with transparent voxel records and for the `(1,0)` conflict with Fresh Moves top-position 1x3 eyes. Resource-pack compatibility is version-specific.

The vanilla shaders are archived under `backups/`. Source audits and shader checks/previews are under `research/` and `tests/output/`. Minecraft 26.3 compiles GLSL to SPIR-V through RenderPearl, so the pack uses `gl_VertexIndex`. The OpenGL preview harness translates that builtin to `gl_VertexID` only in memory; OpenGL validation alone cannot establish that a resource reload will compile.

The requested combined example is [WarpedStem-custom.png](test-skins/WarpedStem-custom.png): hollow torso, chiseled head, bumps on both arms, and ordinary legs. It requires the updated per-part routing shader. [Preview the body parts](tests/output/custom/wide/WarpedStem-custom-parts.png). A [slim version](test-skins/slim/WarpedStem-custom.png) is also available; select the matching model when uploading. Recreate these copies with `python tools/make_custom_skin.py`.

[WarpedStem-outline.png](test-skins/WarpedStem-outline.png) demonstrates a normal torso with only its opaque outer layer inverted, plus visible Normal trouser cuffs alongside the original head/arm voxel effects. Recreate this separate copy with `python tools/make_layer_example.py`. Normal/Hollow parts keep their upper artwork even when another part uses voxel operations; only each voxel part consumes its own outer UVs. Existing hollow skins without the new layer record still invert both layers. The relevant outer layer must be enabled in Minecraft's skin customization settings.

The earlier individual demos remain in `test-skins/`, including [WarpedStem-mixed.png](test-skins/WarpedStem-mixed.png). The source skin already contains VESE metadata, which the ordinary test clones preserve. `vese-combined` deliberately adds a hue animation to demonstrate the merged evaluator.

The editor can sculpt individual faces on the inflated outer layer, choose which directions an extrusion reaches around an edge, and animate voxel depth with VESE while retaining the original skin colors. See the [editor guide](editor/README.md) for workflows and the [skin metadata guide](docs/skin-metadata.md) for the PNG format.

Run the production compiler check and the visual regression checks:

```powershell
python tools/validate_spirv.py
python tools/validate_voxel_base_vertex.py
python tools/validate_voxel_materials.py
python tools/validate_voxel_half_steps.py
python tools/validate_voxel_extensions.py
python tools/validate_shaders.py --proofs --all-faces --voxel-faces --test-skin-previews
python tools/validate_custom_skin.py
python tools/validate_proxy_bounds.py
python tools/validate_projection_motion.py
python tools/validate_extrusion_sampling.py
python tools/validate_idle_motion.py
python tools/validate_layers.py
python tools/validate_proxy_selection.py
python tools/validate_voxel_lighting.py
python -m unittest editor.test_model editor.test_preview -v
```

The SPIR-V check uses the locally installed Minecraft 26.3 `shaderc.dll`, with the Vulkan 1.2 options used by RenderPearl's `GlslCompiler`. It checks 19 configurations (38 vertex/fragment stages), including OIT layouts, backend depth flags and shader draw parameters. It also confirms that the old `gl_VertexID` spelling fails as a regression control. The DLL path can be supplied with `--shaderc PATH`.

The visual checks require Windows OpenGL plus Pillow and NumPy. Their report records 15 OpenGL variants, 112 inversion/depth probes, and 36 per-pixel chisel/extrude orientation checks. These are GPU renders, not an in-game Fresh Moves test. Voxel shading approximates directional face lighting, and transparency inside a voxel cuboid is not a multi-surface volume renderer.

The optimized renderer uses bounded screen proxies, a direct skin-face lookup, early rejection of redundant faces, and vertex-stage metadata/matrix work. Existing skins keep the same encoding. The 144 additional near/far, oblique and orthographic comparisons against the original renderer pass for classic/slim models. The old renderer is retained under `backups/pre-optimization-assets/` for reproducible comparisons.

Walking camera bob is handled as part of the full projection matrix: ray origins, hollow-face selection, and screen bounds include its translation and rotation. The 79 motion checks compare equivalent projection/model-view representations through walking phases and alternate depth conventions; the retained pre-fix renderer reproduces the walking distortion. This corrects rendering without modifying Minecraft's animation data or disabling camera bob.

Raised sidewalls keep texture coordinates inside their owning voxel's skin texel. This prevents tiny rounding differences from alternating between neighboring vine/stem colors, while retaining continuous UV movement inside the texel for VESE. Twenty wide/slim/mirrored-arm jitter checks reproduce 2,592 wrong neighboring samples with the old rule and zero with the fixed rule; the depth arrays are identical, so the fix needs no depth bias. Pre-fix shaders are retained under `backups/pre-motion-assets/`.

Idle breathing and hand rotations use a geometric plane normal recovered from full-precision vertex positions. Minecraft stores entity normals as signed normalized bytes; using their stepped directions as the voxel depth axis previously made small, smooth poses jump. Packed normals now choose only the geometric normal's hemisphere, preserving UV mirrors and reflected limbs. The same full-precision normal drives hollow facing and plane intersections; vanilla lighting keeps its original behavior. The GPU harness reproduces Minecraft's signed-byte normal packing rather than supplying only ideal float normals. Across 145 idle-motion GPU cases, packed and ideal float normals now produce bit-identical geometry depths; eight old-renderer controls reproduce the stepping. The previous shader is retained under `backups/pre-idle-assets/`.

An isolated OpenGL GPU benchmark on the local AMD adapter, summing 72 skin quads at 1280x720, improved from 426.37 to 66.84 ms at close range (6.38x) and from 423.08 to 28.60 ms farther away (14.79x). Compilation, uploads and readbacks are excluded. These synthetic timings do not predict Minecraft FPS directly. Reports are in `tests/output/performance/`; rerun with `python tools/benchmark_shaders.py --compare tests/output/performance/before.json`. Close-up views can still fall back to fullscreen bounds. See the metadata document for adjusting bounds for enlarged models.

The camera-bob/material fix retains that performance improvement: its corresponding draw timings are 67.67 ms close and 27.22 ms farther away. That comparison is retained separately in `tests/output/performance/motion/` so the original optimization results remain reproducible.

The subsequent full-precision idle-motion fix adds about 5.6% isolated GPU draw cost in a controlled back-to-back 720p comparison (67.63 to 71.43 ms close, 27.21 to 28.75 ms farther away), while retaining the large original optimization gains. That comparison is under `tests/output/performance/idle/`. These remain synthetic GPU draw timings, not Minecraft FPS measurements.

The layer extension has 65 GPU checks covering independent masks, legacy fallback, all body parts, wide/slim mirrored limbs, a visible jacket while another part is voxel, and an opaque-base/hollow-outer outline. Subdivided planar outer quads with one-texel, line or constant UVs are also covered. This does not establish complete compatibility with every generated mod mesh; see [the local SkinLayers3D audit](research/skinlayers3d-compatibility.md). The previous shader is retained under `backups/pre-layer-assets/`.

In the same controlled 720p benchmark, the layer extension changes custom-skin draw cost from 71.45 to 81.36 ms close and from 28.76 to 32.76 ms farther away (about 14% more). The earlier global outer-layer rejection now permits Normal/Hollow overlays to render, and partial-UV layers need an additional intersection path. Unmarked skin timings remain approximately unchanged. Reports are under `tests/output/performance/layers/`; these are isolated draw timings, not Minecraft FPS predictions.

The subsequent Normal-layer fix keeps unmodified parts on native rasterization when no Hollow effect is active. This removes the spikes seen on the Pillager skin's leg layers while only its head is extruded. All 45 affected-skin GPU cases, including corner-trimmed pixel boxes, alternate quad ordering and Fresh Moves expression data, match native RGBA and depth exactly. Run `python tools/validate_normal_layers.py --skin PATH_TO_PNG` to repeat the check without changing the PNG. The chosen voxel proxy faces have 428,032 exhaustive routing checks across wide/slim layouts, all part masks, reversed caps and mirrored UV order, plus 1,848 expression UV/order combinations per Fresh Moves model. The prior shaders are in `backups/pre-normal-layers-assets/`. Hollow-enabled skins retain the earlier mod-mesh limitation documented in the audit.

The new head proxy also preserves the prior front-face lighting, covered by 48 lighting regressions with ordinary/per-face lighting and animated poses. On the affected Pillager fixture, the controlled 720p draw benchmark drops from about 101 to 4.6 ms near and 41.2 to 1.1 ms farther away by keeping Normal geometry native. These are isolated draw timings on ordinary cube meshes; they do not predict in-game FPS or measure the installed mod's full pixel mesh. Reports are under `tests/output/performance/normal-layers/`.

Edit `assets/skins3d/shaders/include/geometry.glsl` for geometry behavior and `metadata.glsl` for the selector/UV contract. `tools/build_shaders.py` regenerates the core entrypoints from the retained vanilla and VESE references. `tools/package_pack.py` creates a runtime ZIP in `dist/`. Enable either the folder pack or the ZIP. If the separate VESE pack is present, order this pack above it.

See [third-party notices](THIRD_PARTY_NOTICES.md) for upstream attribution.
