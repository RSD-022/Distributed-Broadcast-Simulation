"""widgets.py - Apple-style look for Tkinter: colors, fonts and small custom widgets."""
from __future__ import annotations

import math
import sys
import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk
from typing import Callable, Optional

C = {
    "bg": "#F2F2F7", "card": "#FFFFFF", "sidebar": "#E8E8ED", "hover": "#DADAE0",
    "text": "#1C1C1E", "text2": "#6E6E73", "text3": "#98989D", "sep": "#D9D9DE",
    "blue": "#007AFF", "green": "#34C759", "orange": "#FF9500", "red": "#FF3B30",
    "purple": "#AF52DE", "pink": "#FF2D55", "teal": "#30B0C7", "indigo": "#5856D6", "yellow": "#FFCC00",
    "term_bg": "#1C1C1E", "term_fg": "#E5E5EA", "disabled": "#D1D1D6", "disabled_fg": "#8E8E93",
}

FONT_FAMILY = "Helvetica"
MONO_FAMILY = "Courier"


def init_fonts(root: tk.Misc) -> None:
    global FONT_FAMILY, MONO_FAMILY
    fams = set(tkfont.families(root))
    for f in ("SF Pro Text", "SF Pro Display", "Segoe UI Variable Text", "Segoe UI", "Helvetica Neue", "Inter", "Arial"):
        if f in fams:
            FONT_FAMILY = f
            break
    for f in ("SF Mono", "Cascadia Mono", "Consolas", "Menlo", "DejaVu Sans Mono", "Courier New"):
        if f in fams:
            MONO_FAMILY = f
            break
    for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont"):
        try:
            tkfont.nametofont(name).configure(family=FONT_FAMILY, size=10)
        except tk.TclError:
            pass


def font(size: int = 10, weight: str = "normal") -> tuple:
    return (FONT_FAMILY, size, weight)


def mono(size: int = 10) -> tuple:
    return (MONO_FAMILY, size)


def _rgb(h: str) -> tuple:
    h = h.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def mix(a: str, b: str, t: float) -> str:
    ra, rb = _rgb(a), _rgb(b)
    return "#%02X%02X%02X" % tuple(int(round(x + (y - x) * t)) for x, y in zip(ra, rb))


def darker(h: str, t: float = 0.12) -> str:
    return mix(h, "#000000", t)


def lighter(h: str, t: float = 0.85) -> str:
    return mix(h, "#FFFFFF", t)


def round_rect(cv: tk.Canvas, x1, y1, x2, y2, r, **kw):
    r = max(0, min(r, (x2 - x1) / 2, (y2 - y1) / 2))
    pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2, x2 - r, y2,
           x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
    return cv.create_polygon(pts, smooth=True, **kw)


def parent_bg(widget: tk.Misc, default: str) -> str:
    try:
        return str(widget.cget("bg"))
    except tk.TclError:
        return default


# ---------------------------------------------------------------------------

def setup_ttk(root: tk.Misc) -> None:
    s = ttk.Style(root)
    try:
        s.theme_use("clam")
    except tk.TclError:
        pass
    s.configure("TCombobox", fieldbackground="#FFFFFF", background="#FFFFFF", foreground=C["text"],
                bordercolor=C["sep"], lightcolor="#FFFFFF", darkcolor="#FFFFFF", arrowcolor=C["text2"],
                padding=5, relief="flat")
    s.map("TCombobox", fieldbackground=[("readonly", "#FFFFFF")], foreground=[("readonly", C["text"])],
          bordercolor=[("focus", C["blue"])])
    for name, color in (("Blue", C["blue"]), ("Green", C["green"]), ("Orange", C["orange"])):
        s.configure(f"{name}.Horizontal.TProgressbar", troughcolor="#E5E5EA", background=color,
                    bordercolor="#E5E5EA", lightcolor=color, darkcolor=color, thickness=8)
    s.configure("Treeview", background="#FFFFFF", fieldbackground="#FFFFFF", foreground=C["text"],
                rowheight=26, borderwidth=0, font=font(10))
    s.configure("Treeview.Heading", background=C["bg"], foreground=C["text2"], relief="flat",
                font=font(9, "bold"), borderwidth=0, padding=(6, 5))
    s.map("Treeview", background=[("selected", lighter(C["blue"], 0.82))], foreground=[("selected", C["text"])])
    s.layout("Treeview", [("Treeview.treearea", {"sticky": "nswe"})])
    s.configure("Vertical.TScrollbar", background=C["sep"], troughcolor=C["bg"], bordercolor=C["bg"],
                arrowcolor=C["bg"], lightcolor=C["sep"], darkcolor=C["sep"], relief="flat", gripcount=0)
    s.configure("Horizontal.TScrollbar", background=C["sep"], troughcolor=C["bg"], bordercolor=C["bg"],
                arrowcolor=C["bg"], lightcolor=C["sep"], darkcolor=C["sep"], relief="flat", gripcount=0)


# ---------------------------------------------------------------------------

class RoundedButton(tk.Canvas):
    def __init__(self, master, text: str, command: Optional[Callable] = None, color: str = C["blue"],
                 fg: str = "#FFFFFF", width: int = 0, height: int = 36, radius: int = 10,
                 outline: bool = False, size: int = 10, bg: Optional[str] = None):
        self._bg = bg or parent_bg(master, C["card"])
        self._font = font(size, "bold")
        w = width or (tkfont.Font(font=self._font).measure(text) + 34)
        super().__init__(master, width=w, height=height, bg=self._bg, highlightthickness=0, bd=0, cursor="hand2")
        self.command = command
        self.text = text
        self.color = color
        self.fg = fg
        self.radius = radius
        self.outline = outline
        self.enabled = True
        self._hover = False
        self._down = False
        self.bind("<Enter>", lambda e: self._set_hover(True))
        self.bind("<Leave>", lambda e: self._set_hover(False))
        self.bind("<ButtonPress-1>", self._press)
        self.bind("<ButtonRelease-1>", self._release)
        self.bind("<Configure>", lambda e: self._draw())
        self._draw()

    def _set_hover(self, v: bool) -> None:
        self._hover = v
        self._draw()

    def _press(self, _e) -> None:
        if self.enabled:
            self._down = True
            self._draw()

    def _release(self, e) -> None:
        was = self._down
        self._down = False
        self._draw()
        if was and self.enabled and 0 <= e.x <= self.winfo_width() and 0 <= e.y <= self.winfo_height():
            if self.command:
                self.command()

    def set_enabled(self, enabled: bool) -> None:
        self.enabled = enabled
        self.configure(cursor="hand2" if enabled else "arrow")
        self._draw()

    def set_text(self, text: str) -> None:
        self.text = text
        self._draw()

    def set_color(self, color: str) -> None:
        self.color = color
        self._draw()

    def _draw(self) -> None:
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        if w < 4:
            w, h = int(self["width"]), int(self["height"])
        if not self.enabled:
            fill, fg, edge = C["disabled"], C["disabled_fg"], C["disabled"]
            if self.outline:
                fill, edge = self._bg, C["disabled"]
        elif self.outline:
            base = lighter(self.color, 0.9) if self._hover else self._bg
            fill = darker(base, 0.06) if self._down else base
            fg, edge = self.color, self.color
        else:
            fill = darker(self.color, 0.18) if self._down else (darker(self.color, 0.08) if self._hover else self.color)
            fg, edge = self.fg, fill
        round_rect(self, 1, 1, w - 1, h - 1, self.radius, fill=fill, outline=edge, width=1)
        self.create_text(w / 2, h / 2, text=self.text, fill=fg, font=self._font)


class Card(tk.Frame):
    """A white rounded card. Put children inside `.body`."""

    def __init__(self, master, pad: int = 16, radius: int = 14, fill: str = C["card"],
                 page_bg: Optional[str] = None):
        pb = page_bg or parent_bg(master, C["bg"])
        super().__init__(master, bg=pb)
        self._pb, self._fill, self._r = pb, fill, radius
        self._cv = tk.Canvas(self, bg=pb, highlightthickness=0, bd=0)
        self._cv.place(x=0, y=0, relwidth=1, relheight=1)
        self.body = tk.Frame(self, bg=fill)
        self.body.pack(fill="both", expand=True, padx=pad, pady=pad)
        self._cv.bind("<Configure>", self._draw)

    def _draw(self, e) -> None:
        self._cv.delete("all")
        round_rect(self._cv, 1, 1, e.width - 1, e.height - 1, self._r, fill=self._fill, outline=C["sep"])


def label(master, text: str = "", size: int = 10, weight: str = "normal", color: str = C["text"],
          bg: Optional[str] = None, **kw) -> tk.Label:
    return tk.Label(master, text=text, font=font(size, weight), fg=color, bg=bg or parent_bg(master, C["card"]),
                    anchor=kw.pop("anchor", "w"), **kw)


def entry(master, var: tk.Variable, width: int = 18, **kw) -> tk.Entry:
    return tk.Entry(master, textvariable=var, width=width, font=font(10), relief="flat", bg="#FFFFFF",
                    fg=C["text"], insertbackground=C["text"], highlightthickness=1,
                    highlightbackground=C["sep"], highlightcolor=C["blue"], bd=0, **kw)


class Chip(tk.Canvas):
    """A pill that toggles on and off and writes to a BooleanVar."""

    def __init__(self, master, text: str, var: tk.BooleanVar, color: str = C["blue"],
                 command: Optional[Callable] = None):
        self._f = font(10, "bold")
        w = tkfont.Font(font=self._f).measure(text) + 28
        bg = parent_bg(master, C["card"])
        super().__init__(master, width=w, height=30, bg=bg, highlightthickness=0, bd=0, cursor="hand2")
        self.var, self.text, self.color, self.command = var, text, color, command
        self.bind("<Button-1>", self._click)
        var.trace_add("write", lambda *a: self._draw())
        self._draw()

    def _click(self, _e) -> None:
        self.var.set(not self.var.get())
        if self.command:
            self.command()

    def _draw(self) -> None:
        self.delete("all")
        w, h = int(self["width"]), int(self["height"])
        on = bool(self.var.get())
        if on:
            round_rect(self, 1, 1, w - 1, h - 1, 14, fill=self.color, outline=self.color)
            self.create_text(w / 2, h / 2, text=self.text, fill="#FFFFFF", font=self._f)
        else:
            round_rect(self, 1, 1, w - 1, h - 1, 14, fill=lighter(self.color, 0.9), outline=lighter(self.color, 0.55))
            self.create_text(w / 2, h / 2, text=self.text, fill=darker(self.color, 0.2), font=self._f)


class Pill(tk.Canvas):
    def __init__(self, master, text: str = "", color: str = C["green"]):
        self._bg = parent_bg(master, C["card"])
        super().__init__(master, height=26, bg=self._bg, highlightthickness=0, bd=0, width=80)
        self.set(text, color)

    def set(self, text: str, color: str) -> None:
        self.delete("all")
        f = font(9, "bold")
        w = tkfont.Font(font=f).measure(text) + 26
        self.configure(width=w)
        round_rect(self, 1, 1, w - 1, 25, 12, fill=lighter(color, 0.84), outline=lighter(color, 0.84))
        self.create_oval(9, 9, 17, 17, fill=color, outline=color)
        self.create_text(22, 13, text=text, fill=darker(color, 0.35), font=f, anchor="w")


class Dot(tk.Canvas):
    def __init__(self, master, color: str = C["green"], size: int = 14):
        super().__init__(master, width=size, height=size, bg=parent_bg(master, C["card"]), highlightthickness=0, bd=0)
        self._s = size
        self.set(color)

    def set(self, color: str) -> None:
        self.delete("all")
        self.create_oval(1, 1, self._s - 1, self._s - 1, fill=color, outline=color)


def draw_icon(cv: tk.Canvas, kind: str, color: str, size: int = 30) -> None:
    cv.delete("all")
    round_rect(cv, 1, 1, size - 1, size - 1, 8, fill=color, outline=color)
    c = size / 2
    w = "#FFFFFF"
    if kind == "algorithm":
        cv.create_text(c, c, text="</>", fill=w, font=font(9, "bold"))
    elif kind == "build":
        cv.create_oval(c - 5, c - 5, c + 5, c + 5, outline=w, width=2)
        for k in range(8):
            a = k * math.pi / 4
            cv.create_line(c + 7 * math.cos(a), c + 7 * math.sin(a), c + 10 * math.cos(a), c + 10 * math.sin(a),
                           fill=w, width=2)
    elif kind == "simulate":
        cv.create_polygon(c - 4, c - 7, c - 4, c + 7, c + 7, c, fill=w, outline=w)
    elif kind == "draw":
        cv.create_line(c - 7, c + 5, c + 1, c - 6, fill=w, width=2)
        cv.create_line(c + 1, c - 6, c + 8, c + 4, fill=w, width=2)
        for (x, y) in ((c - 7, c + 5), (c + 1, c - 6), (c + 8, c + 4)):
            cv.create_oval(x - 3, y - 3, x + 3, y + 3, fill=w, outline=w)
    elif kind == "results":
        for i, hgt in enumerate((6, 11, 8)):
            x = c - 8 + i * 6
            cv.create_rectangle(x, c + 7 - hgt, x + 4, c + 7, fill=w, outline=w)


class SidebarItem(tk.Frame):
    def __init__(self, master, text: str, icon: str, color: str, command: Callable):
        super().__init__(master, bg=C["sidebar"], cursor="hand2")
        self.command = command
        self.selected = False
        self.icon = tk.Canvas(self, width=30, height=30, bg=C["sidebar"], highlightthickness=0, bd=0)
        draw_icon(self.icon, icon, color)
        self.icon.pack(side="left", padx=(10, 10), pady=7)
        self.text = tk.Label(self, text=text, font=font(11, "bold"), fg=C["text"], bg=C["sidebar"])
        self.text.pack(side="left")
        for w in (self, self.icon, self.text):
            w.bind("<Button-1>", lambda e: self.command())
            w.bind("<Enter>", lambda e: self._paint(True))
            w.bind("<Leave>", lambda e: self._paint(False))

    def _paint(self, hover: bool) -> None:
        bg = "#FFFFFF" if self.selected else (C["hover"] if hover else C["sidebar"])
        for w in (self, self.icon, self.text):
            w.configure(bg=bg)

    def select(self, on: bool) -> None:
        self.selected = on
        self._paint(False)


class Terminal(tk.Frame):
    def __init__(self, master, height: int = 14, title: str = "Terminal"):
        super().__init__(master, bg=C["term_bg"], highlightthickness=1, highlightbackground="#3A3A3C")
        head = tk.Frame(self, bg="#2C2C2E")
        head.pack(fill="x")
        dots = tk.Canvas(head, width=64, height=26, bg="#2C2C2E", highlightthickness=0, bd=0)
        for i, col in enumerate(("#FF5F57", "#FEBC2E", "#28C840")):
            dots.create_oval(10 + i * 18, 8, 20 + i * 18, 18, fill=col, outline=col)
        dots.pack(side="left")
        tk.Label(head, text=title, font=font(9, "bold"), fg="#98989D", bg="#2C2C2E").pack(side="left", padx=6)
        self.clear_btn = tk.Label(head, text="Clear", font=font(9), fg="#98989D", bg="#2C2C2E", cursor="hand2")
        self.clear_btn.pack(side="right", padx=10)
        self.clear_btn.bind("<Button-1>", lambda e: self.clear())
        self.text = tk.Text(self, height=height, bg=C["term_bg"], fg=C["term_fg"], insertbackground="#FFFFFF",
                            relief="flat", bd=0, padx=12, pady=10, wrap="none", font=mono(10), state="disabled",
                            highlightthickness=0)
        sb = ttk.Scrollbar(self, orient="vertical", command=self.text.yview)
        self.text.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.text.pack(side="left", fill="both", expand=True)
        for tag, col in (("out", "#E5E5EA"), ("err", "#FF6961"), ("warn", "#FFD60A"), ("ok", "#30D158"),
                         ("cmd", "#64D2FF"), ("dim", "#8E8E93")):
            self.text.tag_configure(tag, foreground=col)

    def write(self, line: str, kind: str = "out") -> None:
        self.text.configure(state="normal")
        self.text.insert("end", line + "\n", kind)
        count = int(self.text.index("end-1c").split(".")[0])
        if count > 6000:
            self.text.delete("1.0", f"{count - 5000}.0")
        self.text.see("end")
        self.text.configure(state="disabled")

    def clear(self) -> None:
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        self.text.configure(state="disabled")


class ScrollFrame(tk.Frame):
    """Vertically scrollable area. Put children inside `.inner`."""

    def __init__(self, master, bg: str = C["bg"]):
        super().__init__(master, bg=bg)
        self.canvas = tk.Canvas(self, bg=bg, highlightthickness=0, bd=0)
        self.sb = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.sb.set)
        self.sb.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.inner = tk.Frame(self.canvas, bg=bg)
        self._win = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.inner.bind("<Configure>", lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(self._win, width=e.width))
        self.canvas.bind("<Enter>", self._bind_wheel)
        self.canvas.bind("<Leave>", self._unbind_wheel)

    def _bind_wheel(self, _e) -> None:
        self.canvas.bind_all("<MouseWheel>", self._wheel)
        self.canvas.bind_all("<Button-4>", lambda e: self.canvas.yview_scroll(-3, "units"))
        self.canvas.bind_all("<Button-5>", lambda e: self.canvas.yview_scroll(3, "units"))

    def _unbind_wheel(self, _e) -> None:
        self.canvas.unbind_all("<MouseWheel>")
        self.canvas.unbind_all("<Button-4>")
        self.canvas.unbind_all("<Button-5>")

    def _wheel(self, e) -> None:
        step = -1 * (e.delta // 120) if sys.platform.startswith("win") else -1 * e.delta
        self.canvas.yview_scroll(int(step) * 2, "units")


def title_block(master, title: str, subtitle: str, color: str) -> tk.Frame:
    f = tk.Frame(master, bg=C["bg"])
    tk.Label(f, text=title, font=font(24, "bold"), fg=C["text"], bg=C["bg"]).pack(anchor="w")
    tk.Label(f, text=subtitle, font=font(11), fg=C["text2"], bg=C["bg"]).pack(anchor="w", pady=(2, 0))
    bar = tk.Canvas(f, width=44, height=4, bg=C["bg"], highlightthickness=0, bd=0)
    bar.create_rectangle(0, 0, 44, 4, fill=color, outline=color)
    bar.pack(anchor="w", pady=(8, 0))
    return f
