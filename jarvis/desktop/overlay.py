"""Draws one mark on top of the screen, then exits. Run as a separate process: the shape arrives on stdin."""

from __future__ import annotations

import json
import sys

COLOR, SHADOW, KEY = "#22d3ee", "#082f49", "#010203"  # KEY becomes fully transparent


def main() -> int:
    shape = json.load(sys.stdin)
    try:
        import tkinter as tk
    except ImportError:
        print("this Python has no tkinter, which is needed to draw on the screen")
        return 1
    if sys.platform == "win32":
        import ctypes

        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    left, top, right, bottom = shape["screen"]
    root = tk.Tk()
    root.withdraw()
    root.overrideredirect(True)
    root.geometry(f"{right - left}x{bottom - top}{left:+d}{top:+d}")
    root.attributes("-topmost", True)
    if sys.platform == "win32":
        root.attributes("-transparentcolor", KEY)
    canvas = tk.Canvas(root, bg=KEY, highlightthickness=0)
    canvas.pack(fill="both", expand=True)
    x0, y0, x1, y1 = (v - (left if i % 2 == 0 else top) for i, v in enumerate(shape["points"]))
    kind, text = shape["kind"], shape["text"]
    for color, width in ((SHADOW, 7), (COLOR, 3)):
        if kind == "highlight":
            canvas.create_rectangle(x0, y0, x1, y1, outline=color, width=width)
        elif kind == "circle":
            canvas.create_oval(x0 - 10, y0 - 10, x1 + 10, y1 + 10, outline=color, width=width)
        elif kind == "arrow":
            canvas.create_line(x0, y0, x1, y1, fill=color, width=width, arrow="last", arrowshape=(16, 20, 7))
    if text:
        anchor = (x0, y0) if kind in ("text", "arrow") else (x0, y0 - 14)
        note = canvas.create_text(*anchor, text=text, fill="white", font=("Segoe UI", 13, "bold"), anchor="nw" if kind == "text" else "sw", width=420)
        a, b, c, d = canvas.bbox(note)
        canvas.create_rectangle(a - 8, b - 5, c + 8, d + 5, fill=SHADOW, outline=COLOR)
        canvas.tag_raise(note)
    root.update_idletasks()
    if sys.platform == "win32":  # let clicks fall through, keep it off the taskbar, never take the focus
        import ctypes

        user32 = ctypes.windll.user32
        handle = user32.GetAncestor(root.winfo_id(), 2)
        style = user32.GetWindowLongW(handle, -20)
        user32.SetWindowLongW(handle, -20, style | 0x20 | 0x80 | 0x80000 | 0x08000000)
    root.deiconify()
    root.after(int(float(shape["seconds"]) * 1000), root.destroy)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
