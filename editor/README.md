# 3D Skin Editor

Double-click **Start Skin Editor.cmd** in the project root. It opens the current WarpedStem custom skin as an example. You can also run:

```powershell
python editor/app.py
```

The editor runs locally with Python 3.10+ and Pillow. Tkinter is included with the normal Windows Python installation. If Pillow is missing, run `python -m pip install -r editor/requirements.txt`. On this computer the installed interpreter is `C:\Users\pc\AppData\Local\Python\pythoncore-3.14-64\python.exe`; the launcher selects it automatically.

## Make a shader skin

1. Open a 64×64 PNG skin, or start with the loaded example. Choose **Wide** or **Slim** to match your Minecraft model.
2. Select a body part. **Normal** shows both ordinary skin layers. **Hollow** enables independent **Base layer** / **Outer layer** inversion checkboxes. For an outline, select **Outer layer** only and paint its artwork opaque in the outline color. Clearing both boxes returns to Normal. Painting with **Chisel** or **Extrude** selects **Voxel edits** for the part. Choose **Hollow voxel edits** to show the inward-facing surfaces of its carved and extruded shape. Enable **Mix outer artwork** on a voxel part to also display and edit its outer-layer pixels.
3. Choose **Base layer** or **Outer layer** above the face tabs, then paint its pixel grid. **Color** paints artwork. On Outer, **Alpha** sets opacity from 0 to 255. **Chisel** and **Extrude** paint geometry on the selected face's artwork layer. Choose a **Depth** or **Height** from 0.5 to 4 pixels in half-pixel steps. **Gap** offsets an extrusion from the surface or leaves material above a chisel by 0, 0.5, 1, or 1.5 pixels. Use an intersecting cut to reveal a gapped chisel from the outside. **Fill face** applies the selected brush to the entire face.
4. Drag the 3D preview to orbit and use the wheel to zoom. Clicking a visible surface selects its body part and source face. The small skin map can also select a face.
5. **Export PNG** creates a shader-compatible skin. Upload it with the matching Minecraft model and keep the resource pack enabled. No shader reload is needed just to author a new skin.

Use **Chisel wall color** to choose the source for walls inside each cut. **Cube side** uses the skin face that points in the same direction as the wall. **Adjacent pixel** uses the neighboring solid pixel on the face you cut into. **Removed pixel** uses the original pixel that made the cut.

Use **Edge color** with the Extrude tool. **Extruded pixel** paints the sidewalls with the pixel you raised. **Adjacent pixel** uses its neighbor on the same face when available. **Cube side** takes the color from the corresponding side of the cube, sampling that face at the matching edge. The raised surface uses the original pixel.

Use **Wrap → Join faces** to join extrusions across the original edges of a part. Paint matching border pixels on both adjoining faces, or paint the three matching pixels at a corner. To make a larger solid cuboid, choose **Join faces**, select a height, and use **Fill face** on all six faces. **Wrap → Reach alone** lets a single border pixel turn an edge or corner without a matching extrusion. In the **Wrap** menu, choose **Horizontal (U)**, **Vertical (V)**, **Diagonal**, or a combination. U and V follow the columns and rows of the selected face grid. Diagonal fills only the region beyond both edges of a corner pixel. The extrusion's selected height sets its sideways reach. A gap offsets the extrusion along its source face's outward direction.

**Use outer art for shape** sculpts the selected face from the original Outer layer position. It clears the entire corresponding Base face in the exported PNG and writes the edit data there. The saved project keeps the original Base artwork so you can switch the face back. On a switched face, **Erase** removes geometry edits and **Color** at **Alpha 0** clears artwork. On other faces, **Erase** removes geometry on Base and clears artwork on Outer.

For a taller helmet, choose **Head → Top**, enable **Use outer art for shape**, and make sure the top of the helmet has artwork on its Outer face. Choose **Extrude**, set **Height** to 2, and click **Fill face**. Enable **Mix outer artwork** to keep ordinary helmet artwork visible on the other faces.

In **Normal** and **Hollow**, use **Outer art on Base** to display a body part's outer texture on the Base geometry, and **Base art on Outer** to display its base texture on the Outer geometry. Enable both for a full swap. The PNG keeps both source textures in their original places. Vanilla and VESE alone display them on their usual layers. With 3D Skins enabled, any VESE program travels with its source artwork. These flags are saved in voxel mode and become active again when the part returns to **Normal** or **Hollow**.

**Undo/Redo** works per painted stroke. **Copy edits to other limb** copies shape operations, mode, hollow and artwork layers, **Mix outer artwork**, and the choices made with **Use outer art for shape**. The **Color** tool's default setting preserves an active VESE skin's program-selection bits on either layer. Clicking the 3D preview or small skin map also selects the surface's artwork layer.

For a ready-made example, open `test-skins/WarpedStem-outline.png` (or `examples/WarpedStem-outline.png` in the portable editor). It combines an ordinary torso with a hollow dark jacket outline, visible Normal trouser cuffs, chiseled head and raised arm pixels. Outer artwork must have nonzero alpha and the relevant hat/jacket/sleeve/trouser option must be enabled in Minecraft. Outline thickness follows the ordinary skin-layer inflation.

## Projects and persistence

**Save project** stores an editable `.skin3d.json` file with the original RGBA skin, artwork changes, effect settings, layer selections and pixel operations. Reopen it with **Open project**. The editor also opens earlier project versions. Projects retain edits and layer preferences when switching a part back to Normal or changing Wide/Slim. Out-of-range wide-arm pixels are retained for switching back.

The editor saves its current session under `editor/.state/` and restores it on the next normal launch. It also remembers the folder from the last successful Open, Save project, or Export PNG across launches. Use a new filename when exporting a skin imported from PNG. Closing the normal editor retains its autosaved session. Use **Save project** for a durable named copy.

Keyboard shortcuts:

| Action | Shortcut |
| --- | --- |
| Open skin | Ctrl+O |
| Open project | Ctrl+Shift+O |
| Save project | Ctrl+S |
| Export PNG | Ctrl+E |
| Undo / redo | Ctrl+Z / Ctrl+Y |

## Preview and compatibility

The preview shows the voxel shape at its full selected size. For **VESE depth**, first assign a supported VESE program such as **Sine Wave** to the artwork pixel in the VESE editor. Use the **Outer layer** pixel for a face with **Use outer art for shape** enabled and the **Base layer** pixel for other faces. Import the skin here, enable **VESE depth**, then paint or repaint the edits. The program's red channel scales the selected size from zero at red 0 to full size at red 255. **Keep skin color** is on by default. With it enabled, the original artwork provides the color and the VESE palette can use any alpha. Turn it off to animate the visible color as well. Minecraft evaluates the animation during play, and edits with no supported program use their full size.

Hidden RGB beneath alpha zero is data, so import, project saving and PNG export use the original RGBA bytes directly. The display canvas never supplies exported image data. Existing VESE tables, base-pixel program bits, and Fresh Moves expression regions are retained. Painting base colors can deliberately change their visible artwork.

With **Mix outer artwork**, a regular voxel face's Outer pixels either show artwork or carry a voxel edit where alpha is zero. Paint visible outer artwork to replace the matching edit. Applying an edit hides the matching outer artwork in the preview and PNG. Erasing the voxel edit from the Base layer recovers the artwork while editing the project. **Use outer art for shape** gives the selected face separate pixels for artwork and edits, so they can coexist at the same location. Existing hollow PNGs without a per-layer record continue to invert both layers. Fresh Moves top-position 1×3 eyes have the documented selector conflict at `(0,0)`/`(1,0)`. See [the metadata contract](../docs/skin-metadata.md).

## Validation

```powershell
python -m unittest editor.test_model editor.test_preview -v
python tools/validate_editor_layers.py
```

The data and mesh tests cover hidden RGB, skin round trips, VESE/Fresh Moves reservations, all edit directions, voxel colors, wrapped edges and corners, gaps, project migration, separate hollow layers, mixed outer artwork, picking, and wide/slim behavior. The isolated Tk check exercises brush options, layer controls, paint/erase, undo/redo, file callbacks, and folder and session restoration using temporary files. GPU checks live under `tools/validate_layers.py`. The Tk check uses mocked file dialogs.
