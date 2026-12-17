from unittest.mock import Mock
import tkinter as tk
import subprocess
import sys
from pathlib import Path


def test_native_window_controls():
    # Keep the native Tk message loop independent of other GUI tests.
    subprocess.run([sys.executable, str(Path(__file__).resolve())], check=True, timeout=30)


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    import ui
    d = object.__new__(ui.DexUI)
    root = d.root = tk.Tk()
    try:
        root.title("Dex · Pencere testi")
        root.geometry("810x580+40+40")
        d.bg = tk.Canvas(root)
        d.W, d.H = 810,580
        d._hidden = False
        d._shutdown = Mock()
        d._resize_surface = d._set_layout_metrics
        d._hide_windows_titlebar()
        d._build_window_controls()
        for i,(c,_) in enumerate(d._window_controls):
            c.place(x=i*46,y=0)
        root.update()
        def click(i):
            button = d._window_controls[i][0]
            button.event_generate("<ButtonPress-1>",x=22,y=18)
            button.event_generate("<ButtonRelease-1>",x=22,y=18)
            root.update()
        original = root.geometry()
        click(1)
        assert root.state()=="zoomed" and d._maximized
        assert (d.W,d.H)==(root.winfo_width(),root.winfo_height())
        click(1)
        assert root.state()=="normal" and root.geometry()==original
        click(0)
        assert root.state()=="iconic" and not d._hidden
        root.deiconify()
        root.update()
        assert root.state()=="normal"
        click(2)
        d._shutdown.assert_called_once()
    finally:
        root.destroy()
