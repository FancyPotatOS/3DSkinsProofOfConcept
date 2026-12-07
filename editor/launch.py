"""Windowed launcher which reports startup errors instead of failing silently."""
from pathlib import Path
import sys
import traceback

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

try:
    from editor.app import main
    main()
except Exception as error:
    detail = traceback.format_exc()
    try:
        folder = Path(__file__).parent/'.state'
        folder.mkdir(exist_ok=True)
        (folder/'startup-error.log').write_text(detail,encoding='utf-8')
    except OSError:
        pass
    try:
        import tkinter as tk
        from tkinter import messagebox
        root = tk._default_root or tk.Tk()
        root.withdraw()
        messagebox.showerror('3D Skin Editor could not start',
            f'{error}\n\nThis editor needs Python 3.10 or newer, Tkinter and Pillow.\n'
            'Install dependencies with: python -m pip install -r editor/requirements.txt\n\n'
            'Details are in editor/.state/startup-error.log.',parent=root)
        root.destroy()
    except Exception:
        if sys.stderr:
            sys.stderr.write(detail)
    raise SystemExit(1)
