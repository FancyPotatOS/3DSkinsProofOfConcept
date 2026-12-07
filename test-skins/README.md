# WarpedStem shader test skins

These are clones, not edits to `../WarpedStem.png`. `manifest.json` records hashes,
exact descriptor locations, changed-pixel counts and the chosen wide/slim layout.

1. Enable this proof-of-concept pack above VESE. It integrates the VESE evaluator;
   two separate resource-pack overrides of `entity.fsh` cannot stack themselves.
2. Load a fixture as your Minecraft skin using the matching wide/slim model.
   `hollow` flips all twelve cuboids; `chisel` creates recess markers; `extrude`
   creates raised markers; `mixed` contains both. `vese-combined` adds hue-shifting
   head pixels to the mixed geometry example. The checker and pulse fixtures in
   the archived manifest use retired flags.
3. For geometry fixtures, turn all skin layers on. Look at the front, sides and
   top in third person, then walk and crouch. Check first person separately.
   Enable Fresh Moves/EMF/ETF and compare animations and facial expressions.
4. Re-download the uploaded skin and compare its pixel RGBA bytes against the
   generated file. Some editors, services or skin loaders erase RGB beneath
   alpha zero; those channels contain the voxel descriptors, so their loss
   prevents chisel/extrude from working. A local PNG round trip is validated by
   the generator, but the online skin pipeline still requires this test.

The source already carries VESE's `(0,0)` DqC header; normal fixtures preserve
that and all original base skin colors/program bits. Only `vese-combined`
replaces the VESE program/palette tables and quantizes base RGB low bits to
select its explicit program. The source itself remains byte-for-byte intact.

Selector `(1,0)` is RGB `(52,68,flags*4)`, alpha 255. Fixture flags are 1 invert,
2 voxel and 16 slim. Fresh Moves uses this pixel for its top-position
1x3 simple-eye left eyelid, so this requested selector has a known conflict
with that expression variant. See `../research/fresh-moves-map.md`.

Voxel descriptors occupy the corresponding texel in an otherwise fully
transparent outer skin layer: `(64,16*depth,196,0)` for a chisel and
`(128,16*depth,196,0)` for extrusion. All other outer cuboid texels are zero RGBA.
Fresh Moves' expression regions and VESE's tables are preserved outside those
actual outer face rectangles. An outer layer texture cannot carry both visible
clothing and these voxel descriptors in this proof of concept.

Regenerate wide fixtures:

```powershell
python tools/make_test_skins.py --source WarpedStem.png --output test-skins
```

Create separate slim fixtures without overwriting the wide ones:

```powershell
python tools/make_test_skins.py --source WarpedStem.png --output test-skins/slim --slim
```

Requires Pillow. Use your installed Python interpreter if `python` is a Windows
Store alias. The generator rejects source dimensions other than 64x64.
