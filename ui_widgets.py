"""Look and feel of the Chess Assistant panel: colours, fonts and a few widgets.

The style is a quiet professional tool: near-black graphite, hairline borders, small corner
radii and a single blue accent. Plain Tk cannot draw rounded shapes, so those are small
Pillow images.
"""
from __future__ import annotations

import ctypes
import tkinter as tk
from tkinter import font as tkfont

from PIL import Image, ImageDraw, ImageTk

BG = "#111214"            # window background
SURFACE = "#17181B"       # the settings box
HOVER = "#1E2024"         # an outlined button under the mouse
LINE = "#2A2D33"          # hairlines, and the tile behind a selected option
TEXT = "#E7E9EC"
MUTED = "#8A9099"         # secondary text
FAINT = "#555A63"         # a move that is no longer current
ACCENT = "#4C8DF6"        # the one primary action
ACCENT_HOVER = "#6BA1F8"
ACCENT_DOWN = "#3D7BE0"
OK = "#3FB27F"
WARN = "#D9A441"
ERROR = "#E5736B"
PAD = 14                  # panel margin
GEAR = ""           # "Settings" in the Windows icon font


def mix(a: str, b: str, t: float) -> str:
    """Colour `a` blended `t` of the way towards colour `b`."""
    pa, pb = (tuple(int(c[i:i + 2], 16) for i in (1, 3, 5)) for c in (a, b))
    return "#%02X%02X%02X" % tuple(round(x + (y - x) * t) for x, y in zip(pa, pb))


_fonts: dict = {}


def fonts(root: tk.Misc) -> dict:
    """One font per role; faces missing on this PC fall back to the classic Windows ones."""
    if not _fonts:
        have = set(tkfont.families(root))

        def pick(*names):
            return next((n for n in names if n in have), names[-1])

        text = pick("Segoe UI Variable Text", "Segoe UI")
        semi = pick("Segoe UI Variable Text Semibold", "Segoe UI Semibold", "Segoe UI")
        icons = pick("Segoe Fluent Icons", "Segoe MDL2 Assets")
        _fonts.update({"text": (text, 10), "small": (text, 9), "button": (semi, 10), "move": (semi, 15),
                       "icon": (icons, 12), "symbol": ("Segoe UI Symbol", 9)})
    return _fonts


_images: dict = {}


def rounded(w: int, h: int, r: int, fill: str, bg: str, outline: str | None = None) -> ImageTk.PhotoImage:
    """A w×h rounded rectangle of `fill` on `bg` with an optional 1-pixel outline,
    drawn 4× larger and shrunk for smooth edges."""
    key = (w, h, r, fill, bg, outline)
    if key not in _images:
        if len(_images) > 300:
            _images.clear()
        s = 4
        big = Image.new("RGB", (w * s, h * s), bg)
        ImageDraw.Draw(big).rounded_rectangle([0, 0, w * s - 1, h * s - 1], radius=min(r, w // 2, h // 2) * s,
                                              fill=fill, outline=outline, width=s if outline else 0)
        _images[key] = ImageTk.PhotoImage(big.resize((w, h), Image.LANCZOS))
    return _images[key]


def _toplevel_handle(window: tk.Misc) -> int:
    window.update_idletasks()
    child = window.winfo_id()
    return ctypes.windll.user32.GetParent(child) or child


HIDE_FROM_CAPTURE = True   # the app turns this off when the user's settings say so


def exclude_from_capture(window: tk.Misc) -> None:
    """Keep a window out of screen shares and recordings. It stays visible on the monitor."""
    if not HIDE_FROM_CAPTURE:
        return
    try:
        ctypes.windll.user32.SetWindowDisplayAffinity(_toplevel_handle(window), 0x11)  # WDA_EXCLUDEFROMCAPTURE
    except Exception:
        pass


def tint_titlebar(root: tk.Tk, color: str, text: str) -> None:
    """Colour the Windows title bar like the panel (Windows 11; silently skipped elsewhere)."""
    def ref(c):
        return ctypes.c_int(int(c[5:7] + c[3:5] + c[1:3], 16))  # COLORREF is 0x00BBGGRR

    try:
        hwnd = _toplevel_handle(root)
        # 20 = dark mode, 35 = caption colour, 36 = caption text colour
        for attr, value in ((20, ctypes.c_int(1)), (35, ref(color)), (36, ref(text))):
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(value), ctypes.sizeof(value))
    except Exception:
        pass


class Tooltip:
    """Help text that appears when the mouse rests on a widget (or on one of `also`).
    Set `.text` to change it; empty text shows nothing."""

    _open: list = []

    def __init__(self, widget: tk.Widget, text: str, delay: int = 450, also: tuple = ()):
        self.widget, self.text, self.delay = widget, text, delay
        self._parts = (widget, *also)
        self._job = None
        self._tip = None
        for w in self._parts:
            w.bind("<Enter>", self._schedule, add="+")
            w.bind("<Leave>", self._leave, add="+")
            w.bind("<ButtonPress>", self.hide, add="+")

    def _pointer_inside(self) -> bool:
        """True while the mouse is over one of the widgets or their children."""
        try:
            w = self.widget.winfo_containing(*self.widget.winfo_pointerxy())
        except Exception:
            return False
        while w is not None:
            if w in self._parts:
                return True
            w = w.master
        return False

    def _leave(self, _e=None):
        # Moving from one part of a widget to the next is not "leaving" it.
        if not self._pointer_inside():
            self.hide()

    def _schedule(self, _e=None):
        self._cancel()
        self._job = self.widget.after(self.delay, self._show)

    def _cancel(self):
        if self._job:
            self.widget.after_cancel(self._job)
            self._job = None

    def _show(self):
        self._job = None
        if self._tip or not self.text or not self.widget.winfo_viewable():
            return
        tip = tk.Toplevel(self.widget, bg=LINE)
        tip.overrideredirect(True)
        tip.attributes("-topmost", True)
        top = self.widget.winfo_toplevel()
        tk.Label(tip, text=self.text, bg=HOVER, fg=TEXT, font=fonts(top)["small"], justify="left",
                 wraplength=max(180, top.winfo_width() - 40), padx=10, pady=7).pack(padx=1, pady=1)
        exclude_from_capture(tip)   # the panel is hidden from screen sharing; so are its tips
        # Keep the tip within the panel's width so it never runs off the screen edge.
        right = top.winfo_rootx() + top.winfo_width()
        x = max(top.winfo_rootx(), min(self.widget.winfo_rootx(), right - tip.winfo_reqwidth()))
        y = self.widget.winfo_rooty() + self.widget.winfo_height() + 4
        tip.geometry(f"+{x}+{y}")
        self._tip = tip
        Tooltip._open.append(self)

    def hide(self, _e=None):
        self._cancel()
        if self._tip:
            self._tip.destroy()
            self._tip = None
            if self in Tooltip._open:
                Tooltip._open.remove(self)

    @classmethod
    def hide_all(cls):
        for t in list(cls._open):
            t.hide()


class RoundButton(tk.Canvas):
    """A button with slightly rounded corners. Being a canvas, it never takes keyboard
    focus from the game. `keycap` shows a shortcut hint after the label."""

    def __init__(self, master, text: str, command, *, font, bg=BG, fill=BG, hover=HOVER, down=None,
                 fg=TEXT, outline: str | None = None, padx=12, pady=6, radius=6, width: int | None = None,
                 height: int | None = None, keycap: str | None = None, stretch: bool = False):
        self._font = tkfont.Font(root=master, font=font)
        self._cap_font = tkfont.Font(root=master, font=(font[0], font[1] - 2))
        self._text, self._cap, self._command = text, keycap, command
        self._back, self._outline, self._radius = bg, outline, radius
        self._state, self._inside = "idle", False
        self._bg_item = self._cap_item = None
        self.restyle(fill, hover, down, fg)
        natural = self._font.measure(text) + 2 * padx + (self._cap_width() + 8 if keycap else 0)
        super().__init__(master, width=1 if stretch else (width or natural), bg=bg, highlightthickness=0, bd=0,
                         height=height or self._font.metrics("linespace") + 2 * pady, cursor="hand2", takefocus=0)
        self.bind("<Configure>", self._draw)
        self.bind("<Enter>", lambda e: self._hover(True))
        self.bind("<Leave>", lambda e: self._hover(False))
        self.bind("<ButtonPress-1>", lambda e: self._set("down"))
        self.bind("<ButtonRelease-1>", self._release)

    def _cap_width(self) -> int:
        return self._cap_font.measure(self._cap) + 12

    def restyle(self, fill: str, hover: str, down: str | None = None, fg: str = TEXT):
        """Change the button's colours (e.g. while it is busy or switched on)."""
        self._fills = {"idle": fill, "hover": hover, "down": down or hover}
        self._fg = fg
        if self._bg_item is not None:
            self._draw()

    def relabel(self, text: str, keycap: str | None = None):
        self._text, self._cap = text, keycap
        self._draw()

    def _draw(self, _e=None):
        w, h = self.winfo_width(), self.winfo_height()
        if w < 8:
            return
        self.delete("all")
        self._bg_item = self.create_image(0, 0, anchor="nw")
        label_w = self._font.measure(self._text)
        cap_w = self._cap_width() if self._cap else 0
        x = (w - label_w - (cap_w + 8 if cap_w else 0)) / 2     # label and key cap centred as a pair
        self.create_text(x, h / 2, text=self._text, anchor="w", fill=self._fg, font=self._font)
        self._cap_item = None
        if cap_w:
            self._cap_size = (cap_w, self._cap_font.metrics("linespace") + 4)
            cx = x + label_w + 8
            self._cap_item = self.create_image(cx, h / 2, anchor="w")
            self.create_text(cx + cap_w / 2, h / 2, text=self._cap, fill=self._fg, font=self._cap_font)
        self._paint()

    def _paint(self):
        if self._bg_item is None:
            return
        fill = self._fills[self._state]
        self._img = rounded(self.winfo_width(), self.winfo_height(), self._radius, fill, self._back, self._outline)
        self.itemconfigure(self._bg_item, image=self._img)
        if self._cap_item:
            self._cap_img = rounded(*self._cap_size, 4, fill, fill, mix(fill, "#FFFFFF", 0.5))
            self.itemconfigure(self._cap_item, image=self._cap_img)

    def _set(self, state: str):
        self._state = state
        self._paint()

    def _hover(self, inside: bool):
        self._inside = inside
        self._set("hover" if inside else "idle")

    def _release(self, e):
        self._set("hover" if self._inside else "idle")
        if 0 <= e.x < self.winfo_width() and 0 <= e.y < self.winfo_height():
            self._command()


class Segmented(tk.Canvas):
    """A row of mutually exclusive options: one click to switch; the current one sits on a tile."""

    GAP = 2   # between the outline and the tile

    def __init__(self, master, options: list, value, command, *, font, bg=BG):
        self._font = tkfont.Font(root=master, font=font)
        self._choices, self._command, self._back = list(options), command, bg
        self.value = value
        self._texts: dict = {}
        self._hovered = None
        self._slide_job = None
        super().__init__(master, width=1, height=self._font.metrics("linespace") + 10, bg=bg,
                         highlightthickness=0, bd=0, cursor="hand2", takefocus=0)
        self.bind("<Configure>", self._layout)
        self.bind("<Motion>", lambda e: self._hover(self._at(e.x)))
        self.bind("<Leave>", lambda e: self._hover(None))
        self.bind("<Button-1>", lambda e: self.set(self._at(e.x), notify=True))

    def _index(self, value) -> int:
        return next((i for i, (v, _) in enumerate(self._choices) if v == value), 0)

    def _x(self, value) -> int:
        return round(self.GAP + self._index(value) * self._seg)

    def _at(self, x: int):
        i = int((x - self.GAP) // self._seg) if self._texts else 0
        return self._choices[max(0, min(len(self._choices) - 1, i))][0]

    def _layout(self, _e=None):
        w, h = self.winfo_width(), self.winfo_height()
        if w < 8 * len(self._choices):
            return
        if self._slide_job:
            self.after_cancel(self._slide_job)
            self._slide_job = None
        self.delete("all")
        self._track = rounded(w, h, 6, self._back, self._back, LINE)
        self.create_image(0, 0, image=self._track, anchor="nw")
        self._seg = (w - 2 * self.GAP) / len(self._choices)
        self._tile_img = rounded(round(self._seg), h - 2 * self.GAP, 4, LINE, self._back)
        self._tile = self.create_image(self._x(self.value), self.GAP, image=self._tile_img, anchor="nw")
        self._texts = {val: self.create_text(self.GAP + (i + 0.5) * self._seg, h / 2, text=label, font=self._font)
                       for i, (val, label) in enumerate(self._choices)}
        self._colour()

    def _colour(self):
        for val, item in self._texts.items():
            self.itemconfigure(item, fill=TEXT if val in (self.value, self._hovered) else MUTED)

    def _hover(self, value):
        if value != self._hovered:
            self._hovered = value
            self._colour()

    def _slide(self, target: int):
        """Ease the tile to its new place (about a tenth of a second)."""
        self._slide_job = None
        x = self.coords(self._tile)[0]
        x = target if abs(target - x) < 1.5 else x + (target - x) * 0.4
        self.coords(self._tile, x, self.GAP)
        if x != target:
            self._slide_job = self.after(12, self._slide, target)

    def set(self, value, notify: bool = False):
        self.value = value
        if self._texts:
            self._colour()
            if self._slide_job:
                self.after_cancel(self._slide_job)
            self._slide(self._x(value))
        if notify:
            self._command(value)


class Box(tk.Canvas):
    """An outlined panel with rounded corners. Put the content in `.body`; the box grows to fit it."""

    def __init__(self, master, *, fill=SURFACE, outline=LINE, bg=BG, radius=6, padx=10, pady=8):
        super().__init__(master, width=1, height=1, bg=bg, highlightthickness=0, bd=0)
        self._fill, self._line, self._back, self._radius = fill, outline, bg, radius
        self._padx, self._pady = padx, pady
        self._bg_item = self.create_image(0, 0, anchor="nw")
        self.body = tk.Frame(self, bg=fill)
        self._window = self.create_window(padx, pady, window=self.body, anchor="nw")
        self.body.bind("<Configure>", self._fit)
        self.bind("<Configure>", self._paint)
        # Tk only lays out an embedded frame once it is visible, and a 1-pixel box shows nothing.
        self.after_idle(self._fit)

    def _fit(self, _e=None):
        self.configure(height=self.body.winfo_reqheight() + 2 * self._pady)

    def _paint(self, e):
        self.itemconfigure(self._window, width=max(1, e.width - 2 * self._padx))
        self._img = rounded(e.width, e.height, self._radius, self._fill, self._back, self._line)
        self.itemconfigure(self._bg_item, image=self._img)
