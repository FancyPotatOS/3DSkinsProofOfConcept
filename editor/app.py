"""Local, byte-preserving desktop editor for the 3D skin shader."""
from __future__ import annotations

import argparse
import copy
import json
from pathlib import Path
import sys
import tkinter as tk
from tkinter import colorchooser, filedialog, messagebox, ttk
import traceback

from PIL import Image, ImageTk

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from editor.model import (DEPTHS, GAPS, Document, PARTS, FACES, VOXEL_MODES, WRAP_OPTIONS,
                          _atomic_write, face_rect, part_size)
from editor.preview import SkinPreview

BG = '#0c1420'
PANEL = '#142131'
FIELD = '#0e1928'
BORDER = '#2b4055'
TEXT = '#e8f0f7'
MUTED = '#9cafc2'
ACCENT = '#6de0cf'
CUT = '#ffb28e'
RAISE = '#79dcee'
PART_NAMES = {'head': 'Head', 'body': 'Torso', 'right_arm': 'Right arm',
              'left_arm': 'Left arm', 'right_leg': 'Right leg', 'left_leg': 'Left leg'}
MODE_NAMES = {'normal': 'Normal', 'hollow': 'Hollow', 'voxel': 'Voxel edits',
              'hollow_voxel': 'Hollow voxel edits'}
MODE_VALUES = {value: key for key, value in MODE_NAMES.items()}
FACE_NAMES = {face: face.capitalize() for face in FACES}
CHISEL_COLORS = {'Cube side': None, 'Adjacent pixel': 'adjacent', 'Removed pixel': 'removed'}
CHISEL_COLOR_NAMES = {value: name for name, value in CHISEL_COLORS.items()}
EXTRUDE_COLORS = {
    'Extruded pixel': (None, 'wrap', 'reach'),
    'Cube side': ('adjacent', 'wrap_adjacent', 'reach_adjacent'),
    'Adjacent pixel': ('adjacent_pixel', 'wrap_adjacent_pixel', 'reach_neighbor'),
}
EXTRUDE_COLOR_NAMES = {option: name for name, options in EXTRUDE_COLORS.items() for option in options}
WRAP_MODES = ('Off', 'Join faces', 'Reach alone')
REACH_OPTIONS = {options[2] for options in EXTRUDE_COLORS.values()}
REACH_AXES = ((1, 'Horizontal (U)', 'U'), (2, 'Vertical (V)', 'V'), (4, 'Diagonal', 'Diagonal'))


def label(parent, text='', *, color=TEXT, size=11, bold=False, **kwargs):
    return tk.Label(parent, text=text, bg=parent.cget('bg'), fg=color,
                    font=('Segoe UI', size, 'bold' if bold else 'normal'), **kwargs)


def button(parent, text, command, *, accent=False, **kwargs):
    options = dict(bg=ACCENT if accent else '#22364a', fg=BG if accent else TEXT,
                   activebackground='#96f1df' if accent else '#34506b',
                   activeforeground=BG if accent else TEXT,
                   disabledforeground='#62768b', relief='flat', borderwidth=0,
                   font=('Segoe UI', 10, 'bold' if accent else 'normal'),
                   padx=12, pady=7, cursor='hand2', takefocus=True)
    options.update(kwargs)
    return tk.Button(parent, text=text, command=command, **options)


def pixels_line(a, b):
    x, y = a
    tx, ty = b
    dx, dy = abs(tx-x), -abs(ty-y)
    sx, sy = (1 if x < tx else -1), (1 if y < ty else -1)
    error = dx+dy
    while True:
        yield x, y
        if (x, y) == (tx, ty):
            break
        twice = error*2
        if twice >= dy:
            error += dy
            x += sx
        if twice <= dx:
            error += dx
            y += sy


class SkinEditor(tk.Tk):
    def __init__(self, *, skin=None, project=None, autosave=True, state_dir=None):
        super().__init__()
        self.title('3D Skin Editor')
        width = max(980, min(1410, self.winfo_screenwidth()-70))
        height = max(650, min(940, self.winfo_screenheight()-85))
        self.geometry(f'{width}x{height}')
        self.minsize(min(1080,width),min(720,height))
        self.configure(bg=BG)
        self.option_add('*Font', '{Segoe UI} 11')
        self.option_add('*Menu.background', PANEL)
        self.option_add('*Menu.foreground', TEXT)
        self.report_callback_exception = self._callback_error
        self._autosave_enabled = autosave
        self._state_dir = Path(state_dir) if state_dir else Path(__file__).parent/'.state'
        self._session = self._state_dir/'session.skin3d.json'
        self._dialog_preferences = self._state_dir/'dialogs.json'
        self._last_folder = self._load_last_folder()
        self._autosave_job = None
        self._dirty = False
        self._history = []
        self._future = []
        self._stroke_before = None
        self._last_pixel = None
        self._hover_pixel = None
        self._photo = None
        self._map_scale = 2
        self._face_layout = (0, 0, 1)
        self.project_path = None
        self.selected_part = 'head'
        self.selected_face = 'front'
        self.tool = tk.StringVar(value='chisel')
        self.depth = tk.DoubleVar(value=1)
        self.gap = tk.DoubleVar(value=0)
        self.animate_geometry = tk.BooleanVar(value=False)
        self.animation_original_color = tk.BooleanVar(value=True)
        self.chisel_color = tk.StringVar(value='Cube side')
        self.extrude_color = tk.StringVar(value='Extruded pixel')
        self.extrude_wrap = tk.StringVar(value=WRAP_MODES[0])
        self.wrap_label = tk.StringVar()
        self.reach_axes = {bit: tk.BooleanVar(value=True) for bit, _, _ in REACH_AXES}
        self.color = '#58bbac'
        self.mode = tk.StringVar(value='Normal')
        self.layer = tk.StringVar(value='base')
        self.hollow_base = tk.BooleanVar(value=True)
        self.hollow_outer = tk.BooleanVar(value=True)
        self.mixed_overlay = tk.BooleanVar(value=False)
        self.swapped_face = tk.BooleanVar(value=False)
        self.outer_on_base = tk.BooleanVar(value=False)
        self.base_on_outer = tk.BooleanVar(value=False)
        self.opacity = tk.IntVar(value=255)
        self.model_type = tk.StringVar(value='Wide')
        self.preserve_programs = tk.BooleanVar(value=True)
        self.status = tk.StringVar(value='Ready')
        self.pixel_status = tk.StringVar(value='Choose a face, then paint pixels.')
        self._build_style()
        self._build_menu()
        self._build_ui()
        self._bind_shortcuts()
        self.protocol('WM_DELETE_WINDOW', self.close_editor)
        self.doc = Document.blank()
        restored = False
        if project:
            self.doc = Document.load_project(Path(project))
            self.project_path = Path(project)
            self._remember_file_folder(project)
        elif skin:
            self.doc = Document.load_png(Path(skin))
            self._remember_file_folder(skin)
        elif autosave and self._session.exists():
            try:
                session = json.loads(self._session.read_text(encoding='utf-8'))
                self.doc = Document.from_project(session['document'])
                self.selected_part = session.get('part', 'head')
                self.selected_face = session.get('face', 'front')
                self.layer.set('outer' if session.get('layer') == 'outer' else 'base')
                if self.selected_part not in PARTS:
                    self.selected_part = 'head'
                if self.selected_face not in FACES:
                    self.selected_face = 'front'
                if self.layer.get() == 'outer' and not self.doc.is_swapped_face(self.selected_part, self.selected_face):
                    self.tool.set('color')
                self.project_path = Path(session['project_path']) if session.get('project_path') else None
                self._dirty = bool(session.get('dirty'))
                restored = True
            except (ValueError, KeyError, OSError, TypeError):
                self._load_example()
        else:
            self._load_example()
        self._sync_controls()
        self._refresh()
        self.status.set('Restored your last session.' if restored else f'Loaded {self.doc.source_name or "new skin"}. Imports stay untouched.')

    def _load_example(self):
        for candidate in (ROOT/'test-skins/WarpedStem-custom.png',
                          ROOT/'examples/WarpedStem-custom.png', ROOT/'WarpedStem.png'):
            if candidate.exists():
                self.doc = Document.load_png(candidate)
                return

    def _build_style(self):
        style = ttk.Style(self)
        style.theme_use('clam')
        style.configure('TCombobox', fieldbackground=FIELD, background=BORDER,
                        foreground=TEXT, arrowcolor=TEXT, bordercolor=BORDER,
                        lightcolor=BORDER, darkcolor=BORDER, padding=6)
        style.map('TCombobox', fieldbackground=[('readonly', FIELD)],
                  foreground=[('readonly', TEXT)], selectbackground=[('readonly', FIELD)])
        self.option_add('*TCombobox*Listbox.background', FIELD)
        self.option_add('*TCombobox*Listbox.foreground', TEXT)
        self.option_add('*TCombobox*Listbox.selectBackground', '#31586b')

    def _build_menu(self):
        menu = tk.Menu(self)
        files = tk.Menu(menu, tearoff=False)
        files.add_command(label='Open skin…', accelerator='Ctrl+O', command=self.open_skin)
        files.add_command(label='Open project…', accelerator='Ctrl+Shift+O', command=self.open_project)
        files.add_command(label='Save project…', accelerator='Ctrl+S', command=self.save_project)
        files.add_command(label='Export skin PNG…', accelerator='Ctrl+E', command=self.export_png)
        files.add_separator()
        files.add_command(label='New blank skin', command=self.new_skin)
        files.add_command(label='Load WarpedStem example', command=self.open_example)
        files.add_separator()
        files.add_command(label='Exit', command=self.close_editor)
        menu.add_cascade(label='File', menu=files)
        edits = tk.Menu(menu, tearoff=False)
        edits.add_command(label='Undo', accelerator='Ctrl+Z', command=self.undo)
        edits.add_command(label='Redo', accelerator='Ctrl+Y', command=self.redo)
        menu.add_cascade(label='Edit', menu=edits)
        menu.add_command(label='How to use', command=self.show_help)
        self.config(menu=menu)

    def _build_ui(self):
        top = tk.Frame(self, bg=BG)
        top.pack(fill='x', padx=22, pady=(16, 14))
        brand = tk.Frame(top, bg=BG)
        brand.pack(side='left')
        label(brand, '3D Skin Editor', size=21, bold=True).pack(anchor='w')
        self.file_label = label(brand, '', color=MUTED, size=10)
        self.file_label.pack(anchor='w', pady=(3, 0))
        actions = tk.Frame(top, bg=BG)
        actions.pack(side='right', anchor='center')
        for text, command in [('Open skin', self.open_skin), ('Open project', self.open_project),
                              ('Save project', self.save_project)]:
            button(actions, text, command).pack(side='left', padx=(0, 7))
        button(actions, 'Export PNG', self.export_png, accent=True).pack(side='left')

        main = tk.Frame(self, bg=BG)
        main.pack(fill='both', expand=True, padx=18)
        main.grid_columnconfigure(0, minsize=205, weight=0)
        main.grid_columnconfigure(1, minsize=370, weight=5)
        main.grid_columnconfigure(2, minsize=350, weight=6)
        main.grid_rowconfigure(0, weight=1)
        sidebar = tk.Frame(main, bg=PANEL)
        sidebar.grid(row=0, column=0, sticky='nsew', padx=(0, 12))
        scroll = tk.Canvas(sidebar, bg=PANEL, width=220, highlightthickness=0)
        scroll.pack(side='left', fill='both', expand=True)
        scrollbar = ttk.Scrollbar(sidebar, orient='vertical', command=scroll.yview)
        scrollbar.pack(side='right', fill='y')
        scroll.configure(yscrollcommand=scrollbar.set)
        left = tk.Frame(scroll, bg=PANEL, padx=14, pady=14)
        window = scroll.create_window(0, 0, window=left, anchor='nw')
        left.bind('<Configure>', lambda e: scroll.configure(scrollregion=scroll.bbox('all')))
        scroll.bind('<Configure>', lambda e: scroll.itemconfigure(window, width=e.width))
        def scroll_sidebar(event):
            widget = event.widget
            while widget is not None:
                if widget is sidebar:
                    scroll.yview_scroll(-int(event.delta/120), 'units')
                    return 'break'
                widget = getattr(widget, 'master', None)
        self.bind('<MouseWheel>', scroll_sidebar, add='+')
        label(left, 'BODY PARTS', color=MUTED, size=10, bold=True).pack(anchor='w', pady=(0, 9))
        self.part_buttons = {}
        for part in ('head', 'body', 'right_arm', 'left_arm', 'right_leg', 'left_leg'):
            b = button(left, PART_NAMES[part], lambda p=part: self.select_part(p), anchor='w', pady=5)
            b.pack(fill='x', pady=3)
            self.part_buttons[part] = b
        label(left, 'Selected part', color=MUTED, size=10).pack(anchor='w', pady=(12, 5))
        mode = ttk.Combobox(left, state='readonly', textvariable=self.mode,
                            values=list(MODE_VALUES), width=15)
        mode.pack(fill='x')
        mode.bind('<<ComboboxSelected>>', lambda e: self.change_mode())
        label(left, 'Invert these layers in Hollow:', color=MUTED, size=9).pack(anchor='w', pady=(8, 2))
        self.hollow_checks = []
        for text, var in [('Base layer', self.hollow_base), ('Outer layer', self.hollow_outer)]:
            check = self._check(left, text, var, self.change_hollow_layers)
            check.pack(anchor='w')
            self.hollow_checks.append(check)
        self.mixed_overlay_check = self._check(left, 'Mix outer artwork', self.mixed_overlay,
                                               self.change_mixed_overlay)
        self.mixed_overlay_check.pack(anchor='w', pady=(5, 0))
        label(left, 'LAYER ARTWORK', color=MUTED, size=10, bold=True).pack(anchor='w', pady=(12, 3))
        self.layer_artwork_checks = {}
        for target, name, var in [('base', 'Outer art on Base', self.outer_on_base),
                                  ('outer', 'Base art on Outer', self.base_on_outer)]:
            check = self._check(left, name, var, lambda layer=target: self.change_layer_artwork(layer))
            check.pack(anchor='w')
            self.layer_artwork_checks[target] = check
        label(left, 'MODEL', color=MUTED, size=10, bold=True).pack(anchor='w', pady=(16, 6))
        models = tk.Frame(left, bg=PANEL)
        models.pack(fill='x')
        for text in ('Wide', 'Slim'):
            self._radio(models, text, self.model_type, text, self.change_model).pack(side='left', expand=True, fill='x')
        label(left, 'VESE animations run in-game.', color=MUTED,
              size=9, justify='left', wraplength=190).pack(anchor='w', pady=(10, 6))
        self.stats_label = label(left, '', color=ACCENT, size=10, justify='left')
        self.stats_label.pack(anchor='w', pady=(4, 8))
        self.copy_button = button(left, 'Copy edits to other limb', self.copy_limb)
        self.copy_button.pack(fill='x', pady=(8, 0))

        center = tk.Frame(main, bg=PANEL, padx=14, pady=13)
        center.grid(row=0, column=1, sticky='nsew', padx=(0, 12))
        center.grid_columnconfigure(0, weight=1)
        center.grid_rowconfigure(4, weight=1)
        face_bar = tk.Frame(center, bg=PANEL)
        face_bar.grid(row=0, column=0, sticky='ew')
        self.face_title = label(face_bar, 'Head / Front', size=14, bold=True)
        self.face_title.pack(side='left')
        history = tk.Frame(face_bar, bg=PANEL)
        history.pack(side='right')
        self.undo_button = button(history, 'Undo', self.undo, padx=8, pady=4)
        self.undo_button.pack(side='left', padx=2)
        self.redo_button = button(history, 'Redo', self.redo, padx=8, pady=4)
        self.redo_button.pack(side='left', padx=2)
        face_tabs = tk.Frame(center, bg=PANEL)
        face_tabs.grid(row=1, column=0, sticky='ew', pady=(9, 10))
        layer_bar = tk.Frame(face_tabs, bg=PANEL)
        layer_bar.pack(fill='x', pady=(0, 7))
        self.layer_buttons = {}
        for text, value in [('Base layer', 'base'), ('Outer layer', 'outer')]:
            b = self._radio(layer_bar, text, self.layer, value, self.change_layer)
            b.config(padx=4)
            b.pack(side='left', padx=(0, 3))
            self.layer_buttons[value] = b
        self.opacity_spin = tk.Spinbox(layer_bar, from_=0, to=255, width=4, textvariable=self.opacity,
                                      bg=FIELD, fg=TEXT, buttonbackground=BORDER,
                                      insertbackground=TEXT, relief='flat')
        self.opacity_spin.pack(side='right')
        label(layer_bar, 'Alpha', color=MUTED, size=9).pack(side='right', padx=5)
        self.animation_check = self._check(layer_bar, 'VESE depth', self.animate_geometry,
                                           self._animation_hint)
        face_row = tk.Frame(face_tabs, bg=PANEL)
        face_row.pack(fill='x')
        self.face_buttons = {}
        for face in FACES:
            b = button(face_row, FACE_NAMES[face], lambda f=face: self.select_face(f), padx=7, pady=5)
            b.pack(side='left', expand=True, fill='x', padx=1)
            self.face_buttons[face] = b
        tools = tk.Frame(center, bg=PANEL)
        tools.grid(row=2, column=0, sticky='ew')
        for name, value in [('Chisel', 'chisel'), ('Extrude', 'extrude'), ('Erase', 'erase'), ('Color', 'color')]:
            self._radio(tools, name, self.tool, value, self._tool_changed).pack(side='left', expand=True, fill='x', padx=1)
        options_area = tk.Frame(center, bg=PANEL)
        options_area.grid(row=3, column=0, sticky='ew', pady=(9, 5))
        options = tk.Frame(options_area, bg=PANEL)
        options.pack(fill='x')
        self.color_button = button(options, 'Color', self.choose_color, padx=9, pady=4)
        self.color_button.pack(side='right')
        button(options, 'Fill face', self.fill_face, padx=9, pady=4).pack(side='right', padx=5)
        self.shape_options = tk.Frame(options, bg=PANEL)
        self.depth_label = label(self.shape_options, 'Depth', color=MUTED, size=10)
        self.depth_label.pack(side='left', padx=(0, 4))
        ttk.Combobox(self.shape_options, textvariable=self.depth, width=3, state='readonly',
                     values=tuple(float(depth) for depth in DEPTHS)).pack(side='left')
        label(self.shape_options, 'Gap', color=MUTED, size=10).pack(side='left', padx=(6, 4))
        ttk.Combobox(self.shape_options, textvariable=self.gap, width=3, state='readonly',
                     values=tuple(float(gap) for gap in GAPS)).pack(side='left')
        self.chisel_options = tk.Frame(options_area, bg=PANEL)
        label(self.chisel_options, 'Chisel wall color', color=MUTED, size=10).pack(side='left', padx=(0, 8))
        ttk.Combobox(self.chisel_options, textvariable=self.chisel_color, width=17,
                     state='readonly', values=tuple(CHISEL_COLORS)).pack(side='left')
        self.extrude_options = tk.Frame(options_area, bg=PANEL)
        label(self.extrude_options, 'Edge color', color=MUTED, size=10).pack(side='left', padx=(0, 4))
        ttk.Combobox(self.extrude_options, textvariable=self.extrude_color, width=12,
                     state='readonly', values=tuple(EXTRUDE_COLORS)).pack(side='left')
        label(self.extrude_options, 'Wrap', color=MUTED, size=10).pack(side='left', padx=(5, 2))
        self.wrap_option = tk.Menubutton(self.extrude_options, textvariable=self.wrap_label,
                                        bg='#22364a', fg=TEXT, activebackground='#34506b', activeforeground=TEXT,
                                        relief='flat', padx=5, pady=2, width=12, takefocus=True, font=('Segoe UI', 10))
        self.wrap_option.pack(side='left')
        self.wrap_menu = tk.Menu(self.wrap_option, tearoff=False)
        for mode in WRAP_MODES:
            self.wrap_menu.add_radiobutton(label=mode, value=mode, variable=self.extrude_wrap, command=self._wrap_hint)
        self.wrap_menu.add_separator()
        for bit, name, _ in REACH_AXES:
            self.wrap_menu.add_checkbutton(label=name, variable=self.reach_axes[bit],
                                            command=lambda axis=bit: self._reach_axis_changed(axis))
        self.wrap_option.configure(menu=self.wrap_menu)
        self.paint_canvas = tk.Canvas(center, bg=FIELD, highlightthickness=1,
                                      highlightbackground=BORDER, cursor='crosshair')
        self.paint_canvas.grid(row=4, column=0, sticky='nsew', pady=(5, 0))
        self.paint_canvas.bind('<Configure>', lambda e: self._draw_face())
        self.paint_canvas.bind('<ButtonPress-1>', self._paint_start)
        self.paint_canvas.bind('<B1-Motion>', self._paint_drag)
        self.paint_canvas.bind('<Motion>', self._paint_hover)
        self.paint_canvas.bind('<Leave>', lambda e: self._clear_hover())
        label(center, textvariable=self.pixel_status, color=MUTED, size=9, anchor='w', width=1).grid(
            row=5, column=0, sticky='ew', pady=(5, 7))
        face_options = tk.Frame(center, bg=PANEL)
        face_options.grid(row=6, column=0, sticky='ew', pady=(0, 9))
        self.swap_check = self._check(face_options, 'Use outer art for shape', self.swapped_face,
                                      self.change_swapped_face)
        self.swap_check.pack(side='right')
        self.program_check = self._check(face_options, 'Keep VESE program bits', self.preserve_programs)
        self.animation_color_check = self._check(face_options, 'Keep skin color', self.animation_original_color,
                                                 self._animation_hint)
        map_row = tk.Frame(center, bg=PANEL)
        map_row.grid(row=7, column=0, sticky='ew')
        self.map_canvas = tk.Canvas(map_row, width=128, height=128, bg=FIELD,
                                    highlightthickness=1, highlightbackground=BORDER)
        self.map_canvas.pack(side='left')
        self.map_canvas.bind('<Button-1>', self._map_pick)
        map_info = tk.Frame(map_row, bg=PANEL, padx=12)
        map_info.pack(side='left', fill='both', expand=True)
        label(map_info, 'SKIN MAP', color=MUTED, size=10, bold=True).pack(anchor='w', pady=(8, 7))
        label(map_info, 'Click a face to select it.\nColored marks show\ngeometry edits.', color=MUTED,
              size=10, justify='left').pack(anchor='w')
        label(map_info, 'Chisel  −\nExtrude  +', color=ACCENT, size=10,
              justify='left').pack(anchor='w', pady=(10, 0))

        right = tk.Frame(main, bg=PANEL, padx=12, pady=13)
        right.grid(row=0, column=2, sticky='nsew')
        preview_bar = tk.Frame(right, bg=PANEL)
        preview_bar.pack(fill='x', pady=(0, 9))
        label(preview_bar, '3D preview', size=14, bold=True).pack(side='left')
        button(preview_bar, 'Reset view', lambda: self.preview.reset_view(), padx=9, pady=4).pack(side='right')
        self.preview = SkinPreview(right, on_select=self._preview_pick, bg=FIELD,
                                   highlightthickness=1, highlightbackground=BORDER)
        self.preview.pack(fill='both', expand=True)
        label(right, 'Drag to orbit · click a surface to select · wheel to zoom',
              color=MUTED, size=9).pack(anchor='w', pady=(7, 9))
        note = tk.Frame(right, bg=FIELD, padx=12, pady=10)
        note.pack(fill='x')
        label(note, 'PNG exports keep invisible RGB data intact.', color=ACCENT, size=10).pack(anchor='w')
        label(note, 'Use outer art for shape starts the selected face at the outer layer.\nMix outer artwork keeps the regular overlay between edits.',
              color=MUTED, size=10, justify='left', wraplength=480).pack(anchor='w', pady=(4, 0))
        footer = tk.Frame(self, bg=BG)
        footer.pack(fill='x', padx=22, pady=10)
        label(footer, textvariable=self.status, color=MUTED, size=10, anchor='w').pack(side='left', fill='x', expand=True)
        label(footer, 'Ctrl+S project   Ctrl+E PNG', color=MUTED, size=9).pack(side='right')

    def _radio(self, parent, text, variable, value, command=None):
        return tk.Radiobutton(parent, text=text, variable=variable, value=value, command=command,
                              indicatoron=False, bg='#203247', fg=TEXT, selectcolor='#315b67',
                              activebackground='#365365', activeforeground=TEXT, relief='flat',
                              borderwidth=0, font=('Segoe UI', 10), padx=9, pady=6, cursor='hand2')

    def _check(self, parent, text, variable, command=None):
        return tk.Checkbutton(parent, text=text, variable=variable, command=command,
                              bg=parent.cget('bg'), fg=TEXT, selectcolor=FIELD,
                              activebackground=parent.cget('bg'), activeforeground=TEXT,
                              font=('Segoe UI', 10), anchor='w', cursor='hand2')

    def _bind_shortcuts(self):
        commands = {'<Control-o>': self.open_skin, '<Control-Shift-O>': self.open_project,
                    '<Control-s>': self.save_project, '<Control-e>': self.export_png,
                    '<Control-z>': self.undo, '<Control-y>': self.redo}
        for key, command in commands.items():
            self.bind(key, lambda e, fn=command: (fn(), 'break')[-1])
        self.bind('<ButtonRelease-1>', self._paint_end, add='+')

    def _snapshot(self):
        return copy.deepcopy(self.doc.to_project())

    def _record(self, before, message='Updated skin.'):
        if before == self.doc.to_project():
            return False
        self._history.append(before)
        self._history = self._history[-80:]
        self._future.clear()
        self._dirty = True
        self._sync_controls()
        self._refresh()
        self.status.set(message)
        self._queue_autosave()
        return True

    def _sync_controls(self):
        mode = self.doc.modes[self.selected_part]
        self.mode.set(MODE_NAMES[mode])
        base, outer = self.doc.hollow_layers[self.selected_part]
        self.hollow_base.set(base)
        self.hollow_outer.set(outer)
        for check in self.hollow_checks:
            check.config(state='normal' if mode == 'hollow' else 'disabled')
        mixed = self.selected_part in self.doc.mixed_overlays
        self.mixed_overlay.set(mixed)
        self.mixed_overlay_check.config(state='normal' if mode in VOXEL_MODES else 'disabled')
        swapped = self.doc.is_swapped_face(self.selected_part, self.selected_face)
        self.swapped_face.set(swapped)
        outer_available = self._outer_available(self.selected_part, self.selected_face)
        self.layer_buttons['base'].config(state='disabled' if swapped else 'normal')
        self.layer_buttons['outer'].config(state='normal' if outer_available else 'disabled')
        if swapped:
            self.layer.set('outer')
        elif not outer_available or self.tool.get() in ('chisel', 'extrude'):
            self.layer.set('base')
        self.opacity_spin.config(state='normal' if self.layer.get() == 'outer' else 'disabled')
        self.model_type.set('Slim' if self.doc.slim else 'Wide')
        self.outer_on_base.set(self.selected_part in self.doc.outer_on_base)
        self.base_on_outer.set(self.selected_part in self.doc.base_on_outer)
        for check in self.layer_artwork_checks.values():
            check.config(state='disabled' if mode in VOXEL_MODES else 'normal')
        self.program_check.config(state='normal' if self.doc.has_vese else 'disabled')
        self.animation_check.config(state='normal' if self.doc.has_vese else 'disabled')
        self._sync_brush_options()

    def _outer_available(self, part, face):
        return (self.doc.modes[part] not in VOXEL_MODES or part in self.doc.mixed_overlays
                or self.doc.is_swapped_face(part, face))

    def _sync_brush_options(self):
        self.shape_options.pack_forget()
        self.animation_check.pack_forget()
        self.animation_color_check.pack_forget()
        self.program_check.pack_forget()
        self.chisel_options.pack_forget()
        self.extrude_options.pack_forget()
        self._update_reach_options()
        tool = self.tool.get()
        if tool == 'color':
            self.program_check.pack(side='left')
        if tool not in ('chisel', 'extrude'):
            return
        self.depth_label.config(text='Depth' if tool == 'chisel' else 'Height')
        self.shape_options.pack(side='left')
        self.animation_check.pack(side='left', padx=(4, 0))
        if self.doc.has_vese and self.animate_geometry.get():
            self.animation_color_check.pack(side='left')
        options = self.chisel_options if tool == 'chisel' else self.extrude_options
        options.pack(fill='x', pady=(5, 0))

    def _refresh(self):
        if not hasattr(self, 'doc'):
            return
        name = self.project_path.name if self.project_path else self.doc.source_name or 'New skin'
        self.title(f'{"* " if self._dirty else ""}{name} — 3D Skin Editor')
        self.file_label.config(text=f'{name}  ·  {"Slim" if self.doc.slim else "Wide"}  ·  64 × 64')
        for part, b in self.part_buttons.items():
            b.config(bg='#315b67' if part == self.selected_part else '#22364a',
                     text=f'{PART_NAMES[part]}  ·  {MODE_NAMES[self.doc.modes[part]]}')
        for face, b in self.face_buttons.items():
            b.config(bg='#315b67' if face == self.selected_face else '#22364a')
        self.undo_button.config(state='normal' if self._history else 'disabled')
        self.redo_button.config(state='normal' if self._future else 'disabled')
        self.copy_button.config(state='normal' if self.selected_part in ('right_arm','left_arm','right_leg','left_leg') else 'disabled')
        r = self._selected_rect()
        self.face_title.config(text=f'{PART_NAMES[self.selected_part]} / {FACE_NAMES[self.selected_face]} · {r[2]-r[0]} × {r[3]-r[1]}')
        counts = self.doc.counts()
        summary = f'{counts["chisel"]} chiseled pixels\n{counts["extrude"]} extruded pixels'
        if counts['inactive']:
            summary += f'\n{counts["inactive"]} stored while part is inactive'
        if counts['out_of_bounds']:
            summary += f'\n{counts["out_of_bounds"]} kept for the wide layout'
        self.stats_label.config(text=summary)
        self.color_button.config(bg=self.color, fg='#08111d' if self._brightness(self.color)>140 else '#ffffff')
        self._draw_face()
        self._draw_map()
        self.preview.set_document(self.doc)
        self.preview.set_selection(self.selected_part, self.selected_face, self.layer.get() == 'outer')

    def _selected_rect(self):
        return face_rect(self.selected_part, self.selected_face, self.doc.slim, outer=self.layer.get() == 'outer')

    def _display_operation(self, x, y):
        part = self.selected_part
        if (self.layer.get() == 'base' or self.doc.is_swapped_face(part, self.selected_face)
                or (part in self.doc.mixed_overlays and self.doc.modes[part] in VOXEL_MODES)):
            return self.doc.operation(part, self.selected_face, x, y)
        return None

    @staticmethod
    def _brightness(color):
        return sum(int(color[i:i+2],16) for i in (1,3,5))/3

    def select_part(self, part):
        self._finish_stroke()
        self.selected_part = part
        self._hover_pixel = None
        self._sync_controls()
        self._refresh()
        self._queue_autosave()

    def select_face(self, face):
        self._finish_stroke()
        self.selected_face = face
        self._hover_pixel = None
        self._sync_controls()
        self._refresh()
        self._queue_autosave()

    def _preview_pick(self, part, face, outer=False):
        if part in PARTS and face in FACES:
            self._finish_stroke()
            self.selected_part, self.selected_face = part, face
            self.layer.set('outer' if outer else 'base')
            if outer and not self.doc.is_swapped_face(part, face) and self.tool.get() in ('chisel', 'extrude'):
                self.tool.set('color')
            self._sync_controls()
            self._refresh()
            self._queue_autosave()

    def change_mode(self):
        before = self._snapshot()
        self.doc.set_mode(self.selected_part, MODE_VALUES[self.mode.get()])
        self._record(before, f'{PART_NAMES[self.selected_part]}: {self.mode.get()}.')

    def change_hollow_layers(self):
        before = self._snapshot()
        self.doc.set_hollow_layers(self.selected_part, self.hollow_base.get(), self.hollow_outer.get())
        self._record(before, 'Updated hollow layers. Base normal + outer hollow creates an outline.')

    def change_mixed_overlay(self):
        self._finish_stroke()
        before = self._snapshot()
        mixed = self.mixed_overlay.get()
        self.doc.set_mixed_overlay(self.selected_part, mixed)
        self._record(before, 'Enabled outer artwork between voxel edits.' if mixed else 'Hid outer artwork for this voxel part.')

    def change_swapped_face(self):
        self._finish_stroke()
        before = self._snapshot()
        enabled = self.swapped_face.get()
        self.doc.set_swapped_face(self.selected_part, self.selected_face, enabled)
        self.layer.set('outer' if enabled else 'base')
        self._record(before, 'This face starts at the outer layer. The exported base face stores edits.'
                     if enabled else 'This face uses base artwork.')

    def change_layer(self):
        self._finish_stroke()
        swapped = self.doc.is_swapped_face(self.selected_part, self.selected_face)
        if self.layer.get() == 'outer' and not swapped and self.tool.get() in ('chisel', 'extrude'):
            self.tool.set('color')
        self._hover_pixel = None
        self._sync_controls()
        self._refresh()
        if swapped:
            self.status.set('Outer artwork supplies this face. Color with Alpha 0 clears artwork.')
        elif self.layer.get() == 'outer':
            self.status.set('Outer artwork uses the selected alpha. Erase makes pixels transparent.')
        else:
            self.status.set('Base layer: paint colors, chisel cuts, or extruded bumps.')
        self._queue_autosave()

    def change_model(self):
        before = self._snapshot()
        self.doc.slim = self.model_type.get() == 'Slim'
        self._record(before, 'Model layout changed. Project edits are retained when switching layouts.')

    def change_layer_artwork(self, destination):
        self._finish_stroke()
        before = self._snapshot()
        toggle = self.outer_on_base if destination == 'base' else self.base_on_outer
        self.doc.set_layer_artwork(self.selected_part, destination, toggle.get())
        source = 'outer' if destination == 'base' else 'base'
        message = (f'The {destination} layer now shows this part’s {source} artwork.' if toggle.get()
                   else f'The {destination} layer now shows its own artwork.')
        self._record(before, message)

    def _tool_changed(self):
        if self.tool.get() in ('chisel', 'extrude'):
            self._sync_controls()
            self._refresh()
        self._sync_brush_options()
        outer_artwork = self.layer.get() == 'outer'
        geometry_erase = not outer_artwork or self.doc.is_swapped_face(self.selected_part, self.selected_face)
        hints = {'chisel': 'Paint pixels to cut into the part. Gap leaves material above the cut.',
                 'extrude': 'Paint pixels to raise bumps. Gap offsets them from the skin.',
                 'erase': 'Erase geometry edits to restore solid pixels.' if geometry_erase else 'Erase outer artwork.',
                 'color': 'Paint outer artwork with the selected alpha.' if outer_artwork else 'Paint base colors. VESE program bits can be preserved.'}
        self.status.set(hints[self.tool.get()])

    def _animation_hint(self):
        self._sync_brush_options()
        if not self.animate_geometry.get():
            self.status.set('New voxel edits use the full selected size.')
        elif self.animation_original_color.get():
            self.status.set('VESE red controls voxel size. The artwork keeps its original color.')
        else:
            self.status.set('VESE controls voxel size and animates the artwork color.')

    def _wrap_hint(self):
        self._update_reach_options()
        messages = {
            'Off': 'Extrusion goes straight out from the face.',
            'Join faces': 'Wrap joins matching extrusions painted on both faces of an edge.',
            'Reach alone': 'Use the Wrap menu to choose which directions can reach around an edge.',
        }
        self.status.set(messages[self.extrude_wrap.get()])

    def _update_reach_options(self):
        mode = self.extrude_wrap.get()
        self.wrap_label.set(f'{mode} ▾')
        for _, name, _ in REACH_AXES:
            self.wrap_menu.entryconfigure(name, state='normal' if mode == 'Reach alone' else 'disabled')

    def _reach_mask(self):
        return sum(bit for bit, flag in self.reach_axes.items() if flag.get())

    def _reach_axis_changed(self, bit):
        mask = self._reach_mask()
        if mask == 0:
            self.reach_axes[bit].set(True)
            self.status.set('Choose at least one axis for Reach alone, or set Wrap to Off.')
            return
        axes = ', '.join(name for axis, name, _ in REACH_AXES if axis & mask)
        self.status.set(f'Reach alone uses {axes}.')

    def choose_color(self):
        choice = colorchooser.askcolor(self.color, title='Skin color', parent=self)
        if choice[1]:
            self.color = choice[1]
            self.tool.set('color')
            self._tool_changed()
            self._refresh()

    def _draw_face(self):
        if not hasattr(self, 'doc'):
            return
        c = self.paint_canvas
        c.delete('all')
        x0, y0, x1, y1 = self._selected_rect()
        w, h = x1-x0, y1-y0
        cw, ch = max(c.winfo_width(), 1), max(c.winfo_height(), 1)
        cell = max(1, min((cw-44)//w, (ch-42)//h, 54))
        ox, oy = (cw-w*cell)//2, (ch-h*cell)//2
        self._face_layout = (ox, oy, cell)
        for x in range(w):
            c.create_text(ox+(x+.5)*cell, oy-13, text=str(x), fill=MUTED, font=('Segoe UI',9))
        outer_metadata = self.layer.get() == 'outer' and not self.doc.is_swapped_face(self.selected_part, self.selected_face)
        for y in range(h):
            c.create_text(ox-13, oy+(y+.5)*cell, text=str(y), fill=MUTED, font=('Segoe UI',9))
            for x in range(w):
                op = self._display_operation(x, y)
                r, g, b, alpha = self.doc.rgba.getpixel((x0+x,y0+y))
                if op and outer_metadata:
                    alpha = 0
                checker = 41 if (x+y)%2 else 32
                rgb = tuple(round(channel*alpha/255+checker*(1-alpha/255)) for channel in (r, g, b))
                fill = '#%02x%02x%02x' % rgb
                left, top = ox+x*cell, oy+y*cell
                c.create_rectangle(left, top, left+cell, top+cell, fill=fill, outline='#3c5064')
                if op:
                    operation, depth = op[:2]
                    color = CUT if operation == 'chisel' else RAISE
                    c.create_rectangle(left+2,top+2,left+cell-2,top+cell-2,outline=color,width=2)
                    if cell>=21:
                        depth_symbol = {0.5: '½', 1.5: '1½', 2.5: '2½', 3.5: '3½'}.get(depth, f'{depth:g}')
                        symbol = f'{"−" if operation=="chisel" else "+"}{depth_symbol}'
                        c.create_rectangle(left+cell-24,top+cell-20,left+cell-2,top+cell-2,fill=BG,outline='')
                        c.create_text(left+cell-13,top+cell-11,text=symbol,fill=color,font=('Segoe UI',10,'bold'))
        if self._hover_pixel:
            x,y = self._hover_pixel
            c.create_rectangle(ox+x*cell+1,oy+y*cell+1,ox+(x+1)*cell-1,oy+(y+1)*cell-1,
                               outline='#fff1bc',width=2)

    def _pixel_at(self, event):
        ox, oy, cell = self._face_layout
        x, y = int((event.x-ox)//cell), int((event.y-oy)//cell)
        r = self._selected_rect()
        return (x,y) if 0<=x<r[2]-r[0] and 0<=y<r[3]-r[1] else None

    def _paint_hover(self, event):
        point = self._pixel_at(event)
        if point != self._hover_pixel:
            self._hover_pixel = point
            self._draw_face()
        if point:
            x,y = point
            r = self._selected_rect()
            op = self._display_operation(x, y)
            if op:
                operation, depth = op[:2]
                option = op[2] if len(op) >= 3 else None
                names = CHISEL_COLOR_NAMES if operation == 'chisel' else EXTRUDE_COLOR_NAMES
                sign = '−' if operation == 'chisel' else '+'
                info = f'{sign}{depth:g} px · {names[option]}'
                if option in REACH_OPTIONS:
                    mask = op[6] if len(op) == 7 else 7
                    axes = '+'.join(short for bit, _, short in REACH_AXES if bit & mask)
                    info += f' · Reach {axes}'
                elif option in WRAP_OPTIONS:
                    info += ' · Wrap'
                if len(op) >= 5:
                    if op[3]:
                        info += f' · Gap {op[3]:g}'
                    if op[4]:
                        info += ' · VESE depth' if len(op) >= 6 and op[5] else ' · VESE depth & color'
            elif self.layer.get() == 'outer':
                info = f'Outer alpha {self.doc.rgba.getpixel((r[0]+x,r[1]+y))[3]}'
            else:
                info = 'Solid'
            self.pixel_status.set(f'({x}, {y}) · UV ({r[0]+x}, {r[1]+y}) · {info}')

    def _clear_hover(self):
        self._hover_pixel = None
        self._draw_face()

    def _apply(self, point):
        x,y = point
        outer = self.layer.get() == 'outer'
        swapped = self.doc.is_swapped_face(self.selected_part, self.selected_face)
        tool = self.tool.get()
        if tool == 'color':
            rgb = tuple(int(self.color[i:i+2],16) for i in (1,3,5))
            self.doc.paint_color(self.selected_part,self.selected_face,x,y,rgb,
                                 preserve_vese_bits=self.preserve_programs.get(), outer=outer,
                                 opacity=self.opacity.get() if outer else None)
        elif outer and not swapped and tool == 'erase':
            self.doc.erase_color(self.selected_part,self.selected_face,x,y,outer=True)
        else:
            option = None
            if tool == 'chisel':
                option = CHISEL_COLORS[self.chisel_color.get()]
            elif tool == 'extrude':
                option = EXTRUDE_COLORS[self.extrude_color.get()][WRAP_MODES.index(self.extrude_wrap.get())]
            animated = self.animate_geometry.get() and self.doc.has_vese
            self.doc.paint(self.selected_part,self.selected_face,x,y,tool,self.depth.get(),option=option,
                           gap=self.gap.get(), animated=animated,
                           original_color=animated and self.animation_original_color.get(),
                           reach_axes=self._reach_mask() if option in REACH_OPTIONS else 7)

    def _paint_start(self, event):
        point = self._pixel_at(event)
        if point is None:
            return
        self._stroke_before = self._snapshot()
        self._last_pixel = point
        self._apply(point)
        self._sync_controls()
        self._draw_face()
        self.preview.set_document(self.doc)

    def _paint_drag(self, event):
        point = self._pixel_at(event)
        if point is None or self._stroke_before is None:
            return
        for pixel in pixels_line(self._last_pixel or point,point):
            self._apply(pixel)
        self._last_pixel = point
        self._hover_pixel = point
        self._draw_face()
        self.preview.set_document(self.doc)

    def _paint_end(self, event=None):
        self._finish_stroke()

    def _finish_stroke(self):
        if self._stroke_before is not None:
            before, self._stroke_before = self._stroke_before, None
            self._last_pixel = None
            self._record(before, 'Painted pixels. Ctrl+Z to undo the stroke.')

    def fill_face(self):
        before = self._snapshot()
        r = self._selected_rect()
        for y in range(r[3]-r[1]):
            for x in range(r[2]-r[0]):
                self._apply((x,y))
        self._record(before, 'Filled the selected face.')

    def copy_limb(self):
        other = {'right_arm':'left_arm','left_arm':'right_arm',
                 'right_leg':'left_leg','left_leg':'right_leg'}.get(self.selected_part)
        if not other:
            return
        before = self._snapshot()
        source = [(key,value) for key,value in self.doc.edits.items() if key[0] == self.selected_part]
        for key in list(self.doc.edits):
            if key[0] == other:
                del self.doc.edits[key]
        self.doc.modes[other] = self.doc.modes[self.selected_part]
        self.doc.hollow_layers[other] = self.doc.hollow_layers[self.selected_part]
        self.doc.set_mixed_overlay(other, self.selected_part in self.doc.mixed_overlays)
        self.doc.set_layer_artwork(other, 'base', self.selected_part in self.doc.outer_on_base)
        self.doc.set_layer_artwork(other, 'outer', self.selected_part in self.doc.base_on_outer)
        swapped = {face for part, face in self.doc.swapped_faces if part == self.selected_part}
        self.doc.swapped_faces.difference_update((other, face) for face in FACES)
        self.doc.swapped_faces.update((other, face) for face in swapped)
        for (part,face,x,y),value in source:
            self.doc.edits[(other,face,x,y)] = value
        self._record(before, f'Copied shape edits to {PART_NAMES[other].lower()}. Base colors were preserved.')

    def _draw_map(self):
        c = self.map_canvas
        c.delete('all')
        background = Image.new('RGBA',(64,64))
        pix = background.load()
        for y in range(64):
            for x in range(64):
                v = 40 if (x//4+y//4)%2 else 28
                pix[x,y] = (v,v+7,v+14,255)
        artwork = self.doc.rgba
        if self.doc.swapped_faces:
            artwork = artwork.copy()
            for part, face in self.doc.swapped_faces:
                if self.doc.is_swapped_face(part, face):
                    artwork.paste((0, 0, 0, 0), face_rect(part, face, self.doc.slim))
        image = Image.alpha_composite(background,artwork)
        scale = self._map_scale
        self._photo = ImageTk.PhotoImage(image.resize((64*scale,64*scale),Image.Resampling.NEAREST),master=self)
        c.create_image(0,0,image=self._photo,anchor='nw')
        for (part,face,x,y),edit in self.doc.edits.items():
            r = face_rect(part,face,self.doc.slim,outer=self.doc.is_swapped_face(part, face))
            if 0<=x<r[2]-r[0] and 0<=y<r[3]-r[1]:
                px,py = (r[0]+x)*scale,(r[1]+y)*scale
                c.create_rectangle(px,py,px+scale,py+scale,fill=CUT if edit[0]=='chisel' else RAISE,outline='')
        r = self._selected_rect()
        c.create_rectangle(r[0]*scale,r[1]*scale,r[2]*scale,r[3]*scale,outline=ACCENT,width=2)

    def _map_pick(self, event):
        x,y = event.x//self._map_scale,event.y//self._map_scale
        for part in PARTS:
            for outer in (False, True):
                for face in FACES:
                    if outer and not self._outer_available(part, face):
                        continue
                    r = face_rect(part,face,self.doc.slim,outer=outer)
                    if r[0]<=x<r[2] and r[1]<=y<r[3]:
                        self._preview_pick(part,face,outer)
                        return

    def undo(self):
        self._finish_stroke()
        if self._history:
            self._future.append(self._snapshot())
            self.doc = Document.from_project(self._history.pop())
            self._dirty = True
            self._sync_controls()
            self._refresh()
            self.status.set('Undid the last change.')
            self._queue_autosave()

    def redo(self):
        if self._future:
            self._history.append(self._snapshot())
            self.doc = Document.from_project(self._future.pop())
            self._dirty = True
            self._sync_controls()
            self._refresh()
            self.status.set('Redid the last change.')
            self._queue_autosave()

    def _save_before_open(self):
        self._finish_stroke()
        if not self._dirty:
            return True
        result = messagebox.askyesnocancel('Save your work?', 'Save the current skin project before continuing?',parent=self)
        if result is None:
            return False
        return self.save_project() if result else True

    def _replace_document(self, document, project_path=None):
        self.doc = document
        self.project_path = project_path
        self._history.clear()
        self._future.clear()
        self._dirty = False
        self._hover_pixel = None
        self._sync_controls()
        self._refresh()
        self._queue_autosave()

    def _load_last_folder(self):
        try:
            data = json.loads(self._dialog_preferences.read_text(encoding='utf-8'))
            folder = data.get('last_folder') if isinstance(data, dict) else None
            return Path(folder) if isinstance(folder, str) and folder else None
        except (OSError, ValueError):
            return None

    def _remember_file_folder(self, filename):
        folder = Path(filename).absolute().parent
        try:
            _atomic_write(self._dialog_preferences, json.dumps({'last_folder': str(folder)}).encode('utf-8'))
        except OSError:
            # The folder can still be remembered for this session.
            pass
        self._last_folder = folder

    def _dialog_folder(self):
        for folder in (self._last_folder, self.project_path.parent if self.project_path else None,
                       self.doc.source_path.parent if self.doc.source_path else None):
            if folder and folder.is_dir():
                return str(folder)
        return str(ROOT)

    def open_skin(self):
        if not self._save_before_open():
            return
        filename = filedialog.askopenfilename(parent=self,title='Open a 64 × 64 skin PNG',
                                              initialdir=self._dialog_folder(),filetypes=[('Skin PNG','*.png')])
        if filename:
            self._replace_document(Document.load_png(Path(filename)))
            self._remember_file_folder(filename)
            self.status.set('Imported skin. Original file remains untouched.')

    def open_project(self):
        if not self._save_before_open():
            return
        filename = filedialog.askopenfilename(parent=self,title='Open a skin project',
                                              initialdir=self._dialog_folder(),filetypes=[('Skin project','*.skin3d.json'),('JSON','*.json')])
        if filename:
            path = Path(filename)
            self._replace_document(Document.load_project(path),path)
            self._remember_file_folder(path)
            self.status.set('Opened skin project.')

    def new_skin(self):
        if self._save_before_open():
            self._replace_document(Document.blank(self.doc.slim))
            self.status.set('Created a blank skin. Import an existing skin to keep its artwork.')

    def open_example(self):
        if self._save_before_open():
            self.doc = Document.blank()
            self._load_example()
            self._replace_document(self.doc)
            self.status.set('Loaded the WarpedStem example.')

    def save_project(self):
        self._finish_stroke()
        default = self.project_path.name if self.project_path else Path(self.doc.source_name or 'skin').stem+'.skin3d.json'
        filename = filedialog.asksaveasfilename(parent=self,title='Save skin project',initialdir=self._dialog_folder(),
                                               initialfile=default,defaultextension='.skin3d.json',filetypes=[('Skin project','*.skin3d.json')])
        if not filename:
            return False
        self.doc.save_project(Path(filename))
        self._remember_file_folder(filename)
        self.project_path = Path(filename)
        self._dirty = False
        self._refresh()
        self._queue_autosave()
        self.status.set(f'Saved project: {Path(filename).name}')
        return True

    def export_png(self):
        self._finish_stroke()
        filename = filedialog.asksaveasfilename(parent=self,title='Export shader skin PNG',initialdir=self._dialog_folder(),
                                               initialfile=Path(self.doc.source_name or 'skin').stem+'-edited.png',
                                               defaultextension='.png',filetypes=[('Skin PNG','*.png')])
        if not filename:
            return
        self.doc.export_png(Path(filename))
        self._remember_file_folder(filename)
        self._dirty = False
        self._refresh()
        self._queue_autosave()
        self.status.set(f'Exported {Path(filename).name}. Use the matching {"slim" if self.doc.slim else "wide"} Minecraft skin model.')

    def _queue_autosave(self):
        if not self._autosave_enabled:
            return
        if self._autosave_job is not None:
            self.after_cancel(self._autosave_job)
        self._autosave_job = self.after(700,self._autosave)

    def _autosave(self):
        self._autosave_job = None
        if not self._autosave_enabled:
            return
        data = {'document':self.doc.to_project(),'part':self.selected_part,'face':self.selected_face,'layer':self.layer.get(),
                'project_path':str(self.project_path) if self.project_path else None,'dirty':self._dirty}
        try:
            self._state_dir.mkdir(parents=True,exist_ok=True)
            temporary = self._session.with_suffix('.tmp')
            temporary.write_text(json.dumps(data),encoding='utf-8')
            temporary.replace(self._session)
        except OSError as error:
            self.status.set(f'Autosave unavailable: {error}. Use Save project to keep your work.')

    def show_help(self):
        messagebox.showinfo('Using the 3D Skin Editor',
            '1. Open a 64 × 64 skin, or use the loaded example.\n\n'
            '2. Select a body part and face. Choose Hollow and tick Base and/or Outer to invert those layers. '
            'Base normal + outer hollow makes an outline when outer artwork is opaque. '
            'Choose Hollow voxel edits to see the inward-facing carved shape. '
            'Paint Chisel or Extrude pixels in half-pixel steps up to 4 pixels. Choose a wall or edge color. '
            'Gap offsets an extrusion from the surface or leaves material above a chisel. '
            'Wrap: Join faces connects matching extrusions at a border. Reach alone extends a border pixel past the edge on its own. '
            'Use the Wrap menu to select horizontal, vertical, or diagonal reach on the face. '
            'Erase restores solid pixels.\n\n'
            '3. Choose Base / Outer layer to paint artwork. Outer Color uses the Alpha value. Erase clears it. '
            'Enable Mix outer artwork to display regular outer artwork between edits. '
            'Use outer art for shape to sculpt the selected face at its original Outer layer position and put its edits in the transparent Base layer. '
            'On that face, Erase removes geometry and Color with Alpha 0 clears artwork. '
            'In Normal and Hollow modes, Outer art on Base and Base art on Outer can redirect the selected part’s artwork between layers. '
            'Drag the 3D preview to orbit. Click a visible surface to select its face and layer. '
            'The wheel zooms. Undo/Redo works per stroke.\n\n'
            '4. Export PNG for Minecraft. Select the same Wide/Slim model when uploading. '
            'Save a project to preserve your original texture and editable geometry.\n\n'
            'VESE data and Fresh Moves expression areas are preserved. The required selector '
            'still conflicts with Fresh Moves top-position 1×3 eyes. '
            'VESE depth animates the voxel size using the red channel of a supported VESE program on the artwork pixel. '
            'Keep skin color uses the skin’s original color. The preview shows the maximum size.',parent=self)

    def close_editor(self):
        self._finish_stroke()
        self._autosave()
        if self._dirty and not self._autosave_enabled:
            if not self._save_before_open():
                return
        self.destroy()

    def _callback_error(self, exc, value, tb):
        detail = ''.join(traceback.format_exception(exc,value,tb))
        print(detail,file=sys.stderr)
        try:
            self._state_dir.mkdir(parents=True,exist_ok=True)
            with (self._state_dir/'editor-errors.log').open('a',encoding='utf-8') as handle:
                handle.write(detail+'\n')
        except OSError:
            pass
        messagebox.showerror('Could not finish that action',str(value),parent=self)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--skin',type=Path)
    parser.add_argument('--project',type=Path)
    parser.add_argument('--no-autosave',action='store_true')
    parser.add_argument('--state-dir',type=Path)
    parser.add_argument('--smoke-test',action='store_true')
    args = parser.parse_args()
    app = SkinEditor(skin=args.skin,project=args.project,autosave=not args.no_autosave,state_dir=args.state_dir)
    if args.smoke_test:
        app.update()
        assert app.paint_canvas.winfo_width()>200
        assert app.preview.winfo_width()>200
        print('Editor window and preview initialized successfully.')
        app.destroy()
    else:
        app.mainloop()


if __name__=='__main__':
    main()
