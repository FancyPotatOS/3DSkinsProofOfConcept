"""Exercise editor layer callbacks in an isolated Tk instance and session.

No Windows input/UI automation, screenshots, or real file dialogs are used.
All document/session writes stay in a temporary folder under tests/output.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys
import tempfile
import traceback
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from editor.app import SkinEditor
from editor.model import FACES, LAYER_ROUTE, VESE_HEADER, Document, face_rect


def snapshot_files(folder):
    if not folder.exists():
        return {}
    return {str(path.relative_to(folder)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in folder.rglob('*') if path.is_file()}


def settle(app):
    app.update_idletasks()
    app.update()


def visible_layout(app, width, height):
    """Lay out our disabled window offscreen, then keep it withdrawn."""
    # An initially withdrawn Tk root can report its requested outer dimensions
    # while all of its children still measure 1x1. Map every measured layout.
    try:
        app.wm_attributes('-disabled', True)
    except Exception:
        pass
    app.geometry(f'{width}x{height}+{app.winfo_screenwidth()+100}+100')
    app.deiconify()
    settle(app)
    app.withdraw()
    settle(app)
    return app.winfo_width(), app.winfo_height()


def layout_record(app, width, height):
    actual = visible_layout(app, width, height)
    app.select_part('body')
    app.select_face('front')
    settle(app)
    x0, y0, x1, y1 = app._selected_rect()
    ox, oy, cell = app._face_layout
    canvas = app.paint_canvas
    grid_bounds = (ox, oy, ox+(x1-x0)*cell, oy+(y1-y0)*cell)
    canvas_size = (canvas.winfo_width(), canvas.winfo_height())
    clipped = (grid_bounds[0] < 0 or grid_bounds[1] < 0 or
               grid_bounds[2] > canvas_size[0] or grid_bounds[3] > canvas_size[1])
    key_widgets = {
        'face_title': app.face_title, 'paint_canvas': canvas,
        'map_canvas': app.map_canvas, 'swap_face': app.swap_check,
        'preview': app.preview, 'opacity_spin': app.opacity_spin,
        'mix_outer_artwork': app.mixed_overlay_check,
        **{f'artwork_{layer}': check for layer, check in app.layer_artwork_checks.items()},
        **{f'face_{face}': button for face, button in app.face_buttons.items()},
        **{f'layer_{layer}': button for layer, button in app.layer_buttons.items()},
    }
    brush_widgets = [app.animation_check, app.animation_color_check, app.program_check,
                     *app.shape_options.winfo_children(),
                     *app.chisel_options.winfo_children(), *app.extrude_options.winfo_children()]
    key_widgets.update({f'brush_{index}': widget for index, widget in enumerate(brush_widgets)
                        if widget.master.winfo_manager() and widget.winfo_manager()})
    rectangles = {}
    clipped_controls = []
    for name, widget in key_widgets.items():
        x, y = widget.winfo_x(), widget.winfo_y()
        w, h = widget.winfo_width(), widget.winfo_height()
        pw, ph = widget.master.winfo_width(), widget.master.winfo_height()
        rectangles[name] = {'xy': [x, y], 'size': [w, h], 'parent_size': [pw, ph]}
        if x < -2 or y < -2 or x+w > pw+2 or y+h > ph+2 or (name.startswith('brush_') and w < widget.winfo_reqwidth()):
            clipped_controls.append(name)
    return {'requested_size': [width, height], 'actual_size': list(actual),
            'paint_canvas_size': list(canvas_size), 'body_grid_bounds': list(grid_bounds),
            'body_grid_clipped': clipped, 'clipped_controls': clipped_controls,
            'paint_canvas_at_least_120_high': canvas_size[1] >= 120,
            'widgets': rectangles}


def main():
    output = ROOT/'tests/output/editor-layers'
    output.mkdir(parents=True, exist_ok=True)
    original_session = snapshot_files(ROOT/'editor/.state')
    checks = []
    callbacks = []
    layouts = []
    app = None
    restored = None

    def check(name, condition):
        checks.append({'name': name, 'passed': bool(condition)})
        if not condition:
            raise AssertionError(name)

    def no_dialog(*args, **kwargs):
        raise AssertionError('Validation must not open a real file dialog or message box')

    try:
        with tempfile.TemporaryDirectory(prefix='run-', dir=output) as directory:
            temp = Path(directory)
            fixture = temp/'fixture.png'
            # Opaque outer artwork catches accidental global overlay suppression.
            Image.new('RGBA', (64, 64), (72, 108, 144, 255)).save(fixture)
            with patch('editor.app.filedialog.askopenfilename', no_dialog), \
                 patch('editor.app.filedialog.asksaveasfilename', no_dialog), \
                 patch('editor.app.messagebox.showerror', no_dialog), \
                 patch('editor.app.messagebox.showinfo', no_dialog), \
                 patch('editor.app.messagebox.askyesnocancel', no_dialog):
                app = SkinEditor(skin=fixture, autosave=False, state_dir=temp/'state')
                app.withdraw()
                app.report_callback_exception = lambda exc, value, tb: callbacks.append(
                    ''.join(traceback.format_exception(exc, value, tb)))
                normal_width = max(980, min(1410, app.winfo_screenwidth()-70))
                normal_height = max(650, min(940, app.winfo_screenheight()-85))
                layouts.append(layout_record(app, normal_width, normal_height))
                layouts.append(layout_record(app, 1080, 720))
                app.tool.set('extrude')
                app._tool_changed()
                layouts.append(layout_record(app, 1080, 720))
                check('Normal and minimum window layouts keep the grid visible',
                      all(not entry['body_grid_clipped'] and entry['paint_canvas_at_least_120_high']
                          for entry in layouts))
                check('Normal and minimum window layouts keep controls visible',
                      all(not entry['clipped_controls'] for entry in layouts))

                app.select_part('head')
                app.select_face('front')
                app.layer.set('outer')
                app.change_layer()
                rect = face_rect('head', 'front', False, True)
                sample = rect[0]+1, rect[1]+2
                original = app.doc.rgba.getpixel(sample)
                check('Normal permits outer artwork',
                      str(app.layer_buttons['outer'].cget('state')) == 'normal')
                check('Outer layer selection enables alpha',
                      app.layer.get() == 'outer' and str(app.opacity_spin.cget('state')) == 'normal')
                check('Normal export retains outer pixel', app.doc.export_rgba().getpixel(sample) == original)
                app.layer_artwork_checks['base'].invoke()
                check('Outer art on Base writes just the base destination mask',
                      'head' in app.doc.outer_on_base and 'head' not in app.doc.base_on_outer
                      and app.doc.export_rgba().getpixel((63, 16)) == (4, 0, 236, 255))
                app.layer_artwork_checks['outer'].invoke()
                flip_skin = app.doc.export_rgba()
                check('Both artwork flags swap the layers without changing their stored pixels',
                      flip_skin.getpixel((63, 16)) == (4, 4, 236, 255)
                      and flip_skin.crop(rect).tobytes() == app.doc.rgba.crop(rect).tobytes()
                      and flip_skin.crop(face_rect('head', 'front', False)).tobytes()
                          == app.doc.rgba.crop(face_rect('head', 'front', False)).tobytes())
                app.undo()
                check('Undo can restore either layer’s routing independently',
                      app.outer_on_base.get() and not app.base_on_outer.get())
                app.redo()

                app.mode.set('Voxel edits')
                app.change_mode()
                check('Voxel mode locks outer editing and returns to base',
                      app.doc.modes['head'] == 'voxel' and app.layer.get() == 'base'
                      and str(app.layer_buttons['outer'].cget('state')) == 'disabled')
                check('Voxel export hides its own outer artwork', app.doc.export_rgba().getpixel(sample)[3] == 0)
                check('Voxel edits reserve layer artwork routing until Normal or Hollow',
                      all(str(check.cget('state')) == 'disabled' for check in app.layer_artwork_checks.values())
                      and not app.doc.layer_artwork_source_is_outer('head')
                      and app.doc.layer_artwork_source_is_outer('head', outer=True))
                other = face_rect('body', 'front', False, True)
                check('Voxel export preserves another part outer artwork',
                      app.doc.export_rgba().getpixel((other[0], other[1])) == (72, 108, 144, 255))
                app.mode.set('Normal')
                app.change_mode()
                check('Returning to Normal restores outer edit availability',
                      str(app.layer_buttons['outer'].cget('state')) == 'normal')
                check('Returning to Normal retains original outer artwork', app.doc.export_rgba().getpixel(sample) == original)
                check('Returning to Normal restores saved artwork routing',
                      app.outer_on_base.get() and app.base_on_outer.get())

                app.mode.set('Hollow')
                app.change_mode()
                app.hollow_base.set(False)
                app.hollow_outer.set(True)
                app.change_hollow_layers()
                check('Hollow checkboxes select outer-only inversion',
                      app.doc.modes['head'] == 'hollow' and app.doc.hollow_layers['head'] == (False, True))
                check('Outer-only inversion exports exact masks',
                      app.doc.export_rgba().getpixel(LAYER_ROUTE) == (0, 4, 212, 255))

                app.layer.set('outer')
                app.change_layer()
                app.color = '#bd6633'
                app.opacity.set(128)
                app.tool.set('color')
                before = app._snapshot()
                app._apply((1, 2))
                app._record(before, 'Validation outer paint')
                painted = (189, 102, 51, 128)
                check('Outer Color applies selected RGB and alpha', app.doc.rgba.getpixel(sample) == painted)
                app.undo()
                check('Undo restores complete outer RGBA', app.doc.rgba.getpixel(sample) == original)
                app.redo()
                check('Redo restores outer color and alpha', app.doc.rgba.getpixel(sample) == painted)
                before = app._snapshot()
                app.tool.set('erase')
                app._apply((1, 2))
                app._record(before, 'Validation outer erase')
                check('Outer Erase clears alpha and keeps hidden RGB', app.doc.rgba.getpixel(sample) == (*painted[:3], 0))
                app.undo()
                check('Undo restores erased outer alpha', app.doc.rgba.getpixel(sample) == painted)

                app.tool.set('chisel')
                app._tool_changed()
                app.chisel_color.set('Adjacent pixel')
                app.depth.set(1)
                app._apply((1, 2))
                check('Chisel color control writes the adjacent-pixel marker',
                      app.doc.export_rgba().getpixel(sample) == (64, 16, 200, 0))
                app.chisel_color.set('Removed pixel')
                app._apply((1, 2))
                check('Chisel color control writes the removed-pixel marker',
                      app.doc.export_rgba().getpixel(sample) == (64, 16, 204, 0))
                app.tool.set('extrude')
                app._tool_changed()
                app.extrude_wrap.set('Join faces')
                app.depth.set(2)
                app.fill_face()
                filled = app.doc.export_rgba()
                check('Wrap control applies to every extruded pixel when filling a face',
                      all(filled.getpixel((x, y)) == (128, 32, 208, 0)
                          for x in range(rect[0], rect[2]) for y in range(rect[1], rect[3])))
                app.undo()
                check('Undo restores the chisel material after a wrapped fill',
                      app.doc.export_rgba().getpixel(sample) == (64, 16, 204, 0))

                app.mode.set('Hollow voxel edits')
                app.change_mode()
                app.extrude_color.set('Cube side')
                app.depth.set(1.5)
                app._apply((1, 2))
                app.tool.set('chisel')
                app._tool_changed()
                app.depth.set(.5)
                app._apply((2, 2))
                extended = app.doc.export_rgba()
                check('Fractional brushes preserve hollow voxel mode',
                      app.doc.modes['head'] == 'hollow_voxel'
                      and extended.getpixel((58, 16)) == (4, 4, 224, 255))
                check('Cube side and wrap combine with a 1.5 pixel extrusion',
                      extended.getpixel(sample) == (128, 24, 216, 0))
                check('Half-pixel chisel keeps its selected wall color',
                      extended.getpixel((sample[0]+1, sample[1])) == (64, 8, 204, 0))

                check('VESE depth is disabled on a skin without a VESE header',
                      str(app.animation_check.cget('state')) == 'disabled')
                app.doc.rgba.putpixel((0, 0), VESE_HEADER)
                app.mixed_overlay_check.invoke()
                check('Mixed outer artwork unlocks the outer layer in hollow voxel mode',
                      'head' in app.doc.mixed_overlays and str(app.layer_buttons['outer'].cget('state')) == 'normal')
                app.tool.set('extrude')
                app._tool_changed()
                app.depth.set(4)
                app.gap.set(1.5)
                app.extrude_color.set('Adjacent pixel')
                app.animation_check.invoke()
                check('VESE depth keeps the artwork color by default',
                      app.animation_original_color.get() and app.animation_color_check.winfo_manager() == 'pack')
                app.animation_color_check.invoke()
                app._apply((1, 2))
                edit = ('extrude', 4, 'wrap_adjacent_pixel', 1.5, True)
                check('Advanced brush controls combine 4px, gap, animation, adjacent pixel and wrap',
                      app.doc.operation('head', 'front', 1, 2) == edit)
                reimported = Document.from_png_bytes(app.doc.export_png_bytes())
                check('PNG retains mixed artwork next to a fully transparent advanced voxel edit',
                      'head' in reimported.mixed_overlays and reimported.operation('head', 'front', 1, 2) == edit
                      and reimported.rgba.getpixel(sample)[3] == 0
                      and reimported.rgba.getpixel((sample[0]-1, sample[1])) == original)
                app._map_pick(SimpleNamespace(x=sample[0]*app._map_scale, y=sample[1]*app._map_scale))
                check('Skin map opens the mixed outer face for visible painting',
                      app.layer.get() == 'outer' and app.tool.get() == 'color')
                before = app._snapshot()
                app._apply((1, 2))
                app._record(before, 'Validation paint over voxel')
                check('Visible outer paint clears its matching voxel edit',
                      app.doc.operation('head', 'front', 1, 2) is None
                      and app.doc.export_rgba().getpixel(sample)[3] == app.opacity.get())
                app.undo()
                check('Undo restores the matching voxel edit and masks outer paint',
                      app.doc.operation('head', 'front', 1, 2) == edit
                      and app.doc.export_rgba().getpixel(sample)[3] == 0)

                app.select_face('top')
                app.tool.set('extrude')
                app._tool_changed()
                app.swap_check.invoke()
                check('Swapping a face gives shape brushes its outer artwork layer',
                      app.layer.get() == 'outer' and app.doc.is_swapped_face('head', 'top')
                      and str(app.layer_buttons['base'].cget('state')) == 'disabled'
                      and app.shape_options.winfo_manager() == 'pack')
                app.animation_color_check.invoke()
                app.wrap_menu.invoke('Reach alone')
                check('Reach alone shows the axes control and enables every direction by default',
                      str(app.wrap_menu.entrycget('Horizontal (U)', 'state')) == 'normal' and app._reach_mask() == 7)
                app._apply((0, 1))
                reach = ('extrude', 4, 'reach_neighbor', 1.5, True, True)
                check('Reach alone combines with VESE depth-only brush mode',
                      app.doc.operation('head', 'top', 0, 1) == reach)
                base_top = face_rect('head', 'top', False)
                outer_top = face_rect('head', 'top', False, True)
                art_pixel = outer_top[0], outer_top[1] + 1
                reach_pixel = base_top[0], base_top[1] + 1
                swapped = app.doc.export_rgba()
                check('Swapped base face is transparent metadata and outer artwork remains',
                      swapped.getpixel(art_pixel) == original
                      and swapped.getpixel(reach_pixel) == (140, 64, 108, 0)
                      and swapped.crop(base_top).getchannel('A').getextrema() == (0, 0)
                      and swapped.getpixel((60, 16)) == (4 << FACES.index('top'), 0, 0, 255))
                app.wrap_menu.invoke('Horizontal (U)')
                app.wrap_menu.invoke('Vertical (V)')
                app.wrap_menu.invoke('Diagonal')
                check('At least one reach axis stays selected', app._reach_mask() == 4)
                app._apply((0, 0))
                diagonal = (*reach, 4)
                check('Diagonal-only brush writes the selected direction to a separate pixel',
                      app.doc.operation('head', 'top', 0, 0) == diagonal
                      and app.doc.export_rgba().getpixel(base_top[:2]) == (204, 64, 108, 0))
                app._map_pick(SimpleNamespace(x=art_pixel[0]*app._map_scale, y=art_pixel[1]*app._map_scale))
                check('Skin map keeps the extrusion brush on swapped outer art',
                      app.layer.get() == 'outer' and app.tool.get() == 'extrude')
                app.tool.set('color')
                app._tool_changed()
                before = app._snapshot()
                app._apply((0, 1))
                app._record(before, 'Color swapped face')
                check('Painting swapped outer artwork preserves its separate shape edit',
                      app.doc.operation('head', 'top', 0, 1) == reach
                      and app.doc.export_rgba().getpixel(art_pixel)[3] == app.opacity.get())
                app.tool.set('erase')
                app._tool_changed()
                before = app._snapshot()
                app._apply((0, 1))
                app._record(before, 'Erase swapped shape')
                check('Erase on swapped faces removes shape and keeps artwork',
                      app.doc.operation('head', 'top', 0, 1) is None
                      and app.doc.export_rgba().getpixel(art_pixel)[3] == app.opacity.get())
                app.undo()
                check('Undo restores a swapped reach edit', app.doc.operation('head', 'top', 0, 1) == reach)
                app.tool.set('extrude')
                app._tool_changed()
                app.select_face('front')
                check('An adjacent unswapped face returns shape brushes to base',
                      app.layer.get() == 'base' and not app.swapped_face.get()
                      and app.doc.operation('head', 'front', 1, 2) == edit)
                layout = layout_record(app, 1080, 720)
                layouts.append(layout)
                check('Minimum window fits animated color and wrap controls',
                      not layout['clipped_controls'] and layout['paint_canvas_at_least_120_high'])
                body_base = face_rect('body', 'front', False)
                initial_body = app.doc.rgba.crop(body_base).tobytes()
                app.swap_check.invoke()
                check('Swapping a normal face routes its part to voxel edits',
                      app.doc.modes['body'] == 'voxel' and app.layer.get() == 'outer')
                app.swap_check.invoke()
                check('Turning a swap off restores the original base artwork from the project',
                      app.layer.get() == 'base'
                      and app.doc.export_rgba().crop(body_base).tobytes() == initial_body)

                app.select_part('right_arm')
                app.mode.set('Hollow')
                app.change_mode()
                app.hollow_base.set(False)
                app.hollow_outer.set(True)
                app.change_hollow_layers()
                app.layer_artwork_checks['outer'].invoke()
                app.copy_limb()
                check('Copy limb retains per-layer hollow preferences',
                      app.doc.modes['left_arm'] == 'hollow'
                      and app.doc.hollow_layers['left_arm'] == (False, True))
                check('Copy limb retains the selected artwork destinations only',
                      {'left_arm', 'right_arm'} <= app.doc.base_on_outer
                      and not {'left_arm', 'right_arm'} & app.doc.outer_on_base)
                app.layer.set('outer')
                app.change_layer()
                for folder in ('save', 'export', 'import'):
                    (temp/folder).mkdir()
                saved_project = temp/'save'/'saved.skin3d.json'
                with patch('editor.app.filedialog.asksaveasfilename', return_value=str(saved_project)) as dialog:
                    check('Save project callback succeeds', app.save_project())
                    check('Save project starts in the original skin folder', dialog.call_args.kwargs['initialdir'] == str(temp))
                loaded = Document.load_project(saved_project)
                check('Project save preserves layer modes', loaded.hollow_layers == app.doc.hollow_layers)
                check('Project save preserves mixed artwork and all per-pixel brush settings',
                      'head' in loaded.mixed_overlays and loaded.operation('head', 'front', 1, 2) == edit)
                check('Project save preserves swapped artwork and a one-sided reach edit',
                      loaded.is_swapped_face('head', 'top') and loaded.operation('head', 'top', 0, 1) == reach)
                check('Project save preserves selective reach and drawable artwork layers',
                      loaded.operation('head', 'top', 0, 0) == diagonal and loaded.outer_on_base == app.doc.outer_on_base
                      and loaded.base_on_outer == app.doc.base_on_outer)
                exported = temp/'export'/'exported.png'
                with patch('editor.app.filedialog.asksaveasfilename', return_value=str(exported)) as dialog:
                    app.export_png()
                    check('PNG Export starts in the last project save folder',
                          dialog.call_args.kwargs['initialdir'] == str(saved_project.parent))
                check('Export callback creates exact metadata PNG',
                      Image.open(exported).convert('RGBA').tobytes() == app.doc.export_rgba().tobytes())
                app._autosave_enabled = True
                app._autosave()
                expected_document = app.doc.to_project()
                app.destroy()
                app = None
                restored = SkinEditor(autosave=True, state_dir=temp/'state')
                restored.withdraw()
                restored.report_callback_exception = lambda exc, value, tb: callbacks.append(str(value))
                settle(restored)
                check('Temporary session restores selected outer layer', restored.layer.get() == 'outer')
                check('Temporary session restores selected part and face',
                      restored.selected_part == 'right_arm' and restored.selected_face == 'front')
                check('Temporary session restores independent layer preferences',
                      restored.doc.hollow_layers == {p: tuple(v) for p, v in expected_document['hollow_layers'].items()})
                with patch('editor.app.filedialog.askopenfilename', return_value='') as dialog:
                    restored.open_project()
                    check('New editor starts file dialogs in the previous export folder',
                          dialog.call_args.kwargs['initialdir'] == str(exported.parent))
                check('Cancel does not change preferred folder', restored._dialog_folder() == str(exported.parent))
                with patch('editor.app.filedialog.askopenfilename', return_value=str(saved_project)):
                    restored.open_project()
                imported = temp/'import'/'external.png'
                imported.write_bytes(fixture.read_bytes())
                with patch('editor.app.filedialog.askopenfilename', return_value=str(imported)) as dialog:
                    restored.open_skin()
                    check('Open Skin starts in the last opened project folder',
                          dialog.call_args.kwargs['initialdir'] == str(saved_project.parent))
                check('Opening a skin updates persisted preferences',
                      json.loads((temp/'state'/'dialogs.json').read_text(encoding='utf-8'))['last_folder']
                      == str(imported.parent))
                restored.destroy()
                restored = None
        check('Existing editor session files unchanged', snapshot_files(ROOT/'editor/.state') == original_session)
        check('No Tk callback errors', not callbacks)
    finally:
        for window in (app, restored):
            if window is not None:
                window.destroy()
        report = {'checks': checks, 'callbacks': callbacks, 'layouts': layouts,
                  'passed': all(c['passed'] for c in checks) and not callbacks}
        (output/'validation.json').write_text(json.dumps(report, indent=2)+'\n')
        print(json.dumps({'passed': report['passed'], 'checks': len(checks),
                          'callbacks': callbacks,
                          'layouts': [{k:v for k,v in entry.items() if k != 'widgets'} for entry in layouts]}, indent=2))


if __name__ == '__main__':
    main()
