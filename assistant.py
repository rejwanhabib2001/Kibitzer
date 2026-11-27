"""Kibitzer - press a hotkey while you play; it screenshots the board,
reads the position and shows Stockfish's best move.

Run:  python assistant.py      (or double-click start.bat)
"""
from __future__ import annotations

import ctypes
import json
import os
import queue
import re
import sys
import threading
import time
import traceback
import tkinter as tk
from tkinter import font as tkfont
from tkinter import messagebox

# Must happen before Tk starts so screen pixels and window pixels agree.
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass

import chess  # noqa: E402
import cv2  # noqa: E402
import numpy as np  # noqa: E402
from PIL import Image, ImageTk  # noqa: E402
from pynput import keyboard  # noqa: E402

import board_art  # noqa: E402
import board_vision as bv  # noqa: E402
import ui_widgets as ui  # noqa: E402
from engine import Engine, describe, find_stockfish  # noqa: E402

APP_NAME = "Kibitzer"
# Settings live beside the script, or beside the .exe when run as the packaged app.
HERE = os.path.dirname(sys.executable if getattr(sys, "frozen", False) else os.path.abspath(__file__))
CONFIG_PATH = os.path.join(HERE, "config.json")
CAL_PATH = os.path.join(HERE, "calibration.npz")
DEBUG_DIR = os.path.join(HERE, "debug")

DEFAULTS = {
    "hotkey": "<f8>",          # pynput format, e.g. "<ctrl>+<alt>+s"
    "think_time": 1.0,         # seconds Stockfish thinks per suggestion
    "suggest_for": "me",       # "me" (the side at the bottom) or "auto" (side to move)
    "orientation": "auto",     # "auto", "white" (white at bottom) or "black"
    "board": None,             # remembered board rectangle on screen
    "stockfish_path": None,
    "threads": 4,
    "hash_mb": 256,
    "hide_from_screen_share": True,   # keep the panel out of screenshots, recordings and screen shares
}

THINK_PRESETS = {"fast": ("Fast", 0.5), "normal": ("Normal", 1.0), "deep": ("Deep", 3.0)}
SQ = 36            # mini-board square size
ROW_H = 34         # height of the buttons in the row under the board


def hotkey_label(hk: str) -> str:
    return "+".join(p.strip("<>").capitalize() if len(p.strip("<>")) > 1 else p.upper()
                    for p in hk.split("+"))


def load_config() -> dict:
    cfg = dict(DEFAULTS)
    try:
        with open(CONFIG_PATH, encoding="utf-8-sig") as f:  # -sig: tolerate Notepad's BOM
            cfg.update(json.load(f))
    except (OSError, ValueError):
        pass
    return cfg


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.cfg = load_config()
        self.q: queue.Queue = queue.Queue()
        self.engine: Engine | None = None
        self.busy = False
        self.rect = bv.Rect.from_dict(self.cfg["board"]) if self.cfg.get("board") else None
        self.cal = None
        if os.path.exists(CAL_PATH):
            try:
                self.cal = bv.Calibration.load(CAL_PATH)
            except Exception:
                self.cal = None
        self.last_white_bottom = self.cal.white_bottom if self.cal else True
        self.hk = hotkey_label(self.cfg["hotkey"])

        self._hidden = False        # panel made invisible during a screenshot
        self._pos_job = None        # pending "remember window position" save
        self._track_pos = False     # ignore the window's own startup placement
        self._reading = False       # a suggestion is being worked out
        self._has_result = False    # the row shows a move (not just "Ready")
        self._settings_open = False
        self._shown = None          # (board, move, white_bottom) on the mini board
        ui.HIDE_FROM_CAPTURE = bool(self.cfg.get("hide_from_screen_share", True))

        self._build_ui()
        self._update_board_status()
        self._restore_position()
        self._hide_from_capture()
        ui.tint_titlebar(self.root, ui.BG, ui.MUTED)
        if not self.cfg.get("window") and self.rect:
            self.root.after(200, self.place_beside_board)   # first start: beside the board
        self._start_engine()
        hotkey_error = self._start_hotkey()
        self.root.after(50, self._poll)
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.root.bind("<Configure>", self._on_configure)
        self.root.after(1500, lambda: setattr(self, "_track_pos", True))

        if hotkey_error:
            self.set_status(hotkey_error, "error")
        elif not self.rect:
            # First run: the one thing to do is in the settings, so open them.
            self.toggle_settings(True)
            self.set_status("Open your chess game so the whole board is visible, then click Find board.")

    # ------------------------------------------------------------------ UI
    def _build_ui(self):
        r = self.root
        r.title(APP_NAME)
        r.attributes("-topmost", True)
        r.resizable(False, False)
        r.configure(bg=ui.BG)
        self._icon = ImageTk.PhotoImage(board_art.icon(64))
        r.iconphoto(True, self._icon)

        f = ui.fonts(r)
        bg, box = ui.BG, ui.SURFACE
        pad = dict(padx=ui.PAD)

        # 1) The position as it was read, with the move drawn on it.
        self.canvas = tk.Canvas(r, width=8 * SQ, height=8 * SQ, bg=bg, highlightthickness=0)
        self.canvas.pack(pady=(ui.PAD, 0), **pad)

        # 2) One row: the move, the Suggest button and the settings gear.
        row = self.row = tk.Frame(r, bg=bg)
        row.pack(fill="x", pady=(10, 0), **pad)
        self.gear_btn = ui.RoundButton(row, ui.GEAR, self.toggle_settings, font=f["icon"], width=ROW_H,
                                       height=ROW_H, outline=ui.LINE, fg=ui.MUTED)
        self.gear_btn.pack(side="right")
        self.suggest_btn = ui.RoundButton(row, "Suggest", self.suggest, font=f["button"], height=ROW_H,
                                          fill=ui.ACCENT, hover=ui.ACCENT_HOVER, down=ui.ACCENT_DOWN,
                                          fg="#FFFFFF", keycap=self.hk)
        self.suggest_btn.pack(side="right", padx=(10, 8))
        ui.Tooltip(self.suggest_btn, f"Reads the board and shows the best move.\nWorks from any window: "
                                     f"just press {self.hk} (Fn+{self.hk} on some laptops).")
        ui.Tooltip(self.gear_btn, "Settings: your colour, thinking time, and finding the board.")

        left = tk.Frame(row, bg=bg)
        left.pack(side="left", fill="both", expand=True)
        left.grid_rowconfigure(0, weight=1)
        left.grid_columnconfigure(0, weight=1)

        res = self.result_face = tk.Frame(left, bg=bg)      # the move and its evaluation
        res.grid(row=0, column=0, sticky="nsew")
        pair = tk.Frame(res, bg=bg)
        pair.pack(expand=True, anchor="w")
        self._move_font = tkfont.Font(root=r, font=f["move"])
        self._eval_font = tkfont.Font(root=r, font=f["text"])
        self.move_lbl = tk.Label(pair, text="", fg=ui.TEXT, bg=bg, font=self._move_font, padx=0, pady=0, bd=0)
        self.move_lbl.pack(side="left", anchor="s")
        self.eval_lbl = tk.Label(pair, text="", fg=ui.MUTED, bg=bg, font=self._eval_font, padx=0, pady=0, bd=0)
        self.eval_lbl.pack(side="left", anchor="s", padx=(8, 0))
        self.move_tip = ui.Tooltip(res, "", also=(pair, self.move_lbl, self.eval_lbl))

        idle = self.idle_face = tk.Frame(left, bg=bg)       # before the first suggestion
        idle.grid(row=0, column=0, sticky="nsew")
        state = tk.Frame(idle, bg=bg)
        state.pack(expand=True, anchor="w")
        self.idle_dot = tk.Label(state, text="●", bg=bg, font=f["small"], padx=0, pady=0, bd=0)
        self.idle_dot.pack(side="left")
        self.idle_lbl = tk.Label(state, text="", fg=ui.MUTED, bg=bg, font=f["text"], padx=0, pady=0, bd=0)
        self.idle_lbl.pack(side="left", padx=(6, 0))

        # 3) A note, shown only when there is something to say (a problem or a heads-up).
        self.status_lbl = tk.Label(r, text="", bg=bg, font=f["small"], wraplength=8 * SQ, justify="left",
                                   anchor="w", padx=0, pady=0, bd=0)

        # 4) Settings, opened with the gear: needed rarely, so kept out of the way.
        self.drawer = ui.Box(r)
        d = self.drawer.body
        d.grid_columnconfigure(1, weight=1)

        def setting(i, label, widget, tip):
            lbl = tk.Label(d, text=label, fg=ui.MUTED, bg=box, font=f["small"], anchor="w")
            lbl.grid(row=i, column=0, sticky="w", pady=3, padx=(0, 12))
            widget.grid(row=i, column=1, sticky="ew", pady=3)
            ui.Tooltip(lbl, tip)
            ui.Tooltip(widget, tip)

        self.color_seg = ui.Segmented(d, [("auto", "Auto"), ("white", "♔ White"), ("black", "♚ Black")],
                                      self.cfg["orientation"], self._set_orientation, bg=box,
                                      font=f["symbol"])  # draws the ♔ ♚ icons crisply
        setting(0, "I play", self.color_seg,
                "Which colour you're playing (your pieces are at the bottom of the board).\n"
                "Auto works it out by itself - choose White/Black only if it gets it wrong.")

        self.for_seg = ui.Segmented(d, [("me", "My move"), ("auto", "Whoever's turn")],
                                    self.cfg["suggest_for"], self._set_suggest_for, bg=box, font=f["small"])
        setting(1, "Suggest", self.for_seg,
                "My move: always suggests a move for you.\n"
                "Whoever's turn: uses the site's last-move highlight to tell whose turn it is "
                "(handy for analysing both sides).")

        self.think_seg = ui.Segmented(d, [(k, v[0]) for k, v in THINK_PRESETS.items()],
                                      self._think_preset(), self._set_think, bg=box, font=f["small"])
        setting(2, "Thinking", self.think_seg,
                "How long Stockfish thinks per move.\nFast 0.5 s · Normal 1 s · Deep 3 s.\n"
                "Normal is already far stronger than any human.")

        tk.Frame(d, bg=ui.LINE, height=1).grid(row=3, column=0, columnspan=2, sticky="ew", pady=(8, 7))
        info = tk.Frame(d, bg=box)
        info.grid(row=4, column=0, columnspan=2, sticky="ew")
        self.board_dot = tk.Label(info, text="●", bg=box, font=f["small"], padx=0, bd=0)
        self.board_dot.pack(side="left")
        self.board_lbl = tk.Label(info, text="", bg=box, font=f["small"])
        self.board_lbl.pack(side="left", padx=(4, 0))
        self.info_lbl = tk.Label(info, text="", fg=ui.MUTED, bg=box, font=f["small"], padx=0, bd=0)
        self.info_lbl.pack(side="right")
        ui.Tooltip(self.info_lbl, "How long the last suggestion took: reading the screen, then Stockfish thinking.")

        acts = tk.Frame(d, bg=box)
        acts.grid(row=5, column=0, columnspan=2, sticky="ew", pady=(8, 2))
        find = ui.RoundButton(acts, "Find board", self.find_board, font=f["small"], bg=box, fill=box,
                              outline=ui.LINE, pady=5, stretch=True)
        sel = ui.RoundButton(acts, "Select manually", self.manual_select, font=f["small"], bg=box, fill=box,
                             outline=ui.LINE, pady=5, stretch=True)
        for i, b in enumerate((find, sel)):
            acts.grid_columnconfigure(i, weight=1, uniform="act")
            b.grid(row=0, column=i, sticky="ew", padx=(0, 4) if i == 0 else (4, 0))
        ui.Tooltip(find, "Look for the chessboard on your screen again.\n"
                         "Use it after you move or resize the browser window.")
        ui.Tooltip(sel, "If 'Find board' can't find it: drag a box around the 64 squares yourself.")

        self.foot = tk.Frame(r, bg=bg, height=ui.PAD)       # bottom margin; notes and settings sit above it
        self.foot.pack(fill="x")

        self.draw_board(chess.Board(), None, True)

    def set_status(self, text: str, kind: str = "info"):
        """Show a note under the move row, or remove it when there is nothing to say."""
        if not text:
            self.status_lbl.pack_forget()
            return
        self.status_lbl.configure(text=text, fg={"warn": ui.WARN, "error": ui.ERROR}.get(kind, ui.MUTED))
        self.status_lbl.pack(fill="x", pady=(8, 0), padx=ui.PAD, after=self.row)

    def toggle_settings(self, show: bool | None = None):
        show = (not self._settings_open) if show is None else show
        if show == self._settings_open:
            return
        self._settings_open = show
        if show:
            self.drawer.pack(fill="x", pady=(8, 0), padx=ui.PAD, before=self.foot)
            self.gear_btn.restyle(ui.LINE, ui.LINE, fg=ui.TEXT)
        else:
            self.drawer.pack_forget()
            self.gear_btn.restyle(ui.BG, ui.HOVER, fg=ui.MUTED)

    def draw_board(self, board: chess.Board, move, white_bottom: bool, stale: bool = False):
        self._shown = (board, move, white_bottom)
        img = board_art.render(board, move, white_bottom, SQ, ui.BG, fade=0.6 if stale else 0.0)
        self._board_img = ImageTk.PhotoImage(img)
        self.canvas.delete("all")
        self.canvas.create_image(0, 0, image=self._board_img, anchor="nw")

    # ------------------------------------------------------------------ the move row
    def _refresh_idle(self):
        """Until the first suggestion, the row says whether the board is known."""
        self.idle_dot.configure(fg=ui.OK if self.rect else ui.WARN)
        self.idle_lbl.configure(text="Ready" if self.rect else "No board yet")
        if not self._has_result:
            self.idle_face.tkraise()

    def _set_reading(self, on: bool):
        """While a suggestion is worked out the button says so and stops looking clickable."""
        self._reading = on
        if on:
            dim = ui.mix(ui.ACCENT, ui.BG, 0.55)
            self.suggest_btn.restyle(dim, dim, fg=ui.mix("#FFFFFF", ui.BG, 0.35))
            self.suggest_btn.relabel("Reading…")
        else:
            self.suggest_btn.restyle(ui.ACCENT, ui.ACCENT_HOVER, ui.ACCENT_DOWN, fg="#FFFFFF")
            self.suggest_btn.relabel("Suggest", self.hk)

    def _fade_result(self):
        """Grey out the shown move while a new one is worked out, so it can't pass for the answer."""
        if not self._has_result:
            return
        self.move_lbl.configure(fg=ui.FAINT)
        self.eval_lbl.configure(fg=ui.FAINT)
        if self._shown:
            self.draw_board(*self._shown, stale=True)

    def _show_move(self, move: str, score: str = "", details: str = ""):
        """Put a fresh answer in the row; `details` is what hovering over it shows."""
        self._has_result = True
        self.move_lbl.configure(text=move, fg=ui.TEXT)
        self.eval_lbl.configure(text=score, fg=ui.MUTED)
        # A long move ("exd8=Q+") next to a long score must still fit beside the buttons.
        room = 8 * SQ - self.suggest_btn.winfo_reqwidth() - self.gear_btn.winfo_reqwidth() - 20
        for size in range(ui.fonts(self.root)["move"][1], 8, -1):
            self._move_font.configure(size=size)
            if self._move_font.measure(move) + 8 + self._eval_font.measure(score) <= room:
                break
        # Sit the small score on the same baseline as the larger move.
        drop = max(0, self._move_font.metrics("descent") - self._eval_font.metrics("descent"))
        self.eval_lbl.pack_configure(pady=(0, drop))
        self.move_tip.text = details
        self.result_face.tkraise()

    def _save_settings(self):
        self.save_config()

    def _set_orientation(self, value: str):
        self.cfg["orientation"] = value
        self.save_config()

    def _set_suggest_for(self, value: str):
        self.cfg["suggest_for"] = value
        self.save_config()

    def _think_preset(self) -> str:
        t = float(self.cfg.get("think_time", 1.0))
        return min(THINK_PRESETS, key=lambda k: abs(THINK_PRESETS[k][1] - t))

    def _set_think(self, key: str):
        self.cfg["think_time"] = THINK_PRESETS[key][1]
        self.save_config()

    def _update_board_status(self):
        if self.rect:
            self.board_dot.configure(fg=ui.OK)
            self.board_lbl.configure(text="Board ready", fg=ui.MUTED)
        else:
            self.board_dot.configure(fg=ui.WARN)
            self.board_lbl.configure(text="No board yet", fg=ui.WARN)
        self._refresh_idle()

    def save_config(self):
        self.cfg["board"] = self.rect.to_dict() if self.rect else None
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(self.cfg, f, indent=2)

    # ------------------------------------------------------------------ window position
    # The panel stays wherever the user puts it (remembered across restarts). The app
    # only places it itself once: beside the board, the first time a board is found.

    def _restore_position(self):
        pos = self.cfg.get("window")
        if not pos:
            return
        try:
            x, y = int(pos[0]), int(pos[1])
            import mss
            with mss.mss() as s:
                mons = s.monitors[1:]
            # Only if that spot is still on a connected monitor.
            if any(m["left"] <= x + 40 < m["left"] + m["width"] and m["top"] <= y + 10 < m["top"] + m["height"]
                   for m in mons):
                self.root.geometry(f"+{x}+{y}")
        except Exception:
            pass

    def _on_configure(self, event):
        if event.widget is not self.root or not self._track_pos:
            return
        if self._pos_job:
            self.root.after_cancel(self._pos_job)
        self._pos_job = self.root.after(700, self._remember_position)

    def _remember_position(self):
        self._pos_job = None
        if self._hidden or self.root.state() != "normal":
            return
        m = re.match(r"^\d+x\d+([+-]-?\d+)([+-]-?\d+)$", self.root.geometry())
        if m:
            pos = [int(m.group(1).lstrip("+")), int(m.group(2).lstrip("+"))]
            if pos != self.cfg.get("window"):
                self.cfg["window"] = pos
                self.save_config()

    def _hide_panel(self):
        """Make the panel invisible (not moved) so it can't end up in a screenshot."""
        self._hidden = True
        ui.Tooltip.hide_all()
        self.root.attributes("-alpha", 0.0)

    def _show_panel(self):
        self.root.attributes("-alpha", 1.0)
        self._hidden = False

    def _hide_from_capture(self):
        """Make the window invisible to screen-share / screen-recording tools."""
        ui.exclude_from_capture(self.root)

    # ------------------------------------------------------------------ engine + hotkey
    def _start_engine(self):
        def worker():
            path = find_stockfish(self.cfg.get("stockfish_path"))
            if not path:
                self.q.put(("engine_error", "Stockfish not found. Put stockfish*.exe in the 'engine' folder "
                                            "(run setup.ps1) or set stockfish_path in config.json."))
                return
            try:
                self.q.put(("engine_ready", Engine(path, self.cfg["threads"], self.cfg["hash_mb"])))
            except Exception as e:
                self.q.put(("engine_error", f"Could not start Stockfish: {e}"))
        threading.Thread(target=worker, daemon=True).start()

    def _start_hotkey(self) -> str | None:
        try:
            self.listener = keyboard.GlobalHotKeys({self.cfg["hotkey"]: lambda: self.q.put(("hotkey",))})
            self.listener.daemon = True
            self.listener.start()
            return None
        except Exception as e:
            self.listener = None
            return (f"Hotkey '{self.cfg['hotkey']}' could not be registered ({e}). "
                    "Fix 'hotkey' in config.json; the Suggest button still works.")

    def _poll(self):
        try:
            while True:
                msg = self.q.get_nowait()
                kind = msg[0]
                if kind == "hotkey":
                    self.suggest()
                elif kind == "engine_ready":
                    self.engine = msg[1]
                elif kind == "engine_error":
                    self.set_status(msg[1], "error")
                elif kind == "result":
                    self.show_result(msg[1])
                elif kind == "update_board":
                    # The board had moved or a different piece style matched - remember it.
                    self.rect, self.cal = msg[1], msg[2]
                    self.cal.save(CAL_PATH)
                    self.save_config()
                    self._update_board_status()
                elif kind == "show_panel":
                    if self._hidden:
                        self._show_panel()
                elif kind == "error":
                    self._set_reading(False)
                    self.set_status(msg[1], "error")
                elif kind == "done":
                    self.busy = False
                    if self._reading:
                        self._set_reading(False)
        except queue.Empty:
            pass
        self.root.after(50, self._poll)

    # ------------------------------------------------------------------ board setup
    def find_board(self):
        self._hide_panel()
        self.root.after(300, self._find_board_now)

    def _find_board_now(self, attempt: int = 0):
        try:
            img, (ox, oy) = bv.grab_screen()
        finally:
            self._show_panel()
        rect = bv.find_board(img)
        if rect is None and attempt == 0:
            # Something may have briefly covered the board (a toast, an animation) - retry once.
            self._hide_panel()
            self.root.after(500, lambda: self._find_board_now(1))
            return
        if rect is None:
            self.set_status("No chessboard found. Make sure the whole board is visible (not covered), "
                            "or use 'Select manually'.", "error")
            return
        self._use_board(img[rect.y:rect.y + rect.h, rect.x:rect.x + rect.w], rect.offset(ox, oy))

    def _use_board(self, board_img: np.ndarray, rect: bv.Rect):
        self.rect = rect
        self.save_config()
        self._update_board_status()
        try:
            # Starting position on screen -> learn this exact piece style.
            cal = bv.calibrate(board_img)
            how = "Learned your piece style from the starting position."
        except bv.VisionError:
            # Any other position -> recognise it with a saved / built-in piece style.
            candidates = ([("saved", self.cal)] if self.cal else []) + bv.builtin_sets()
            try:
                name, cal, _ = bv.choose_calibration(board_img, candidates)
            except bv.VisionError as e:
                self.set_status(f"Board found ({rect.w}×{rect.h}), but: {e}", "warn")
                self.place_beside_board()
                return
            how = ("Using the piece style learned earlier." if name == "saved"
                   else f"Recognised {bv.PIECE_SET_NAMES.get(name, name)} pieces.")
        self.cal = cal
        cal.save(CAL_PATH)
        self.set_status(f"Board found ({rect.w}×{rect.h}) ✓  {how}\nNow press {self.hk} on your turn.", "ok")
        self.place_beside_board()

    def place_beside_board(self):
        """First time only: put this window next to the board. Once the user has a
        remembered position, the window is never moved by the app again."""
        if not self.rect or self.cfg.get("window"):
            return
        self.root.update_idletasks()
        ww, wh = self.root.winfo_width(), self.root.winfo_height()
        b = self.rect
        try:
            import mss
            with mss.mss() as s:
                mons = s.monitors[1:]
        except Exception:
            return
        cx, cy = b.x + b.w // 2, b.y + b.h // 2
        mon = next((m for m in mons if m["left"] <= cx < m["left"] + m["width"]
                    and m["top"] <= cy < m["top"] + m["height"]), mons[0])
        y = max(mon["top"], min(b.y, mon["top"] + mon["height"] - wh - 40))
        if b.x + b.w + 16 + ww <= mon["left"] + mon["width"]:
            x = b.x + b.w + 16
        elif b.x - 16 - ww >= mon["left"]:
            x = b.x - 16 - ww
        else:
            return  # no room on either side; user can move it
        self.root.geometry(f"+{x}+{y}")
        self.cfg["window"] = [x, y]
        self.save_config()

    def window_rect(self) -> bv.Rect:
        return bv.Rect(self.root.winfo_rootx(), self.root.winfo_rooty(),
                       self.root.winfo_width(), self.root.winfo_height())

    def manual_select(self):
        self._hide_panel()
        self.root.after(300, self._open_selector)

    def _open_selector(self):
        try:
            img, (ox, oy) = bv.grab_screen()
        except Exception as e:
            self._show_panel()
            self.set_status(f"Screenshot failed: {e}", "error")
            return
        h, w = img.shape[:2]
        top = tk.Toplevel(self.root)
        top.overrideredirect(True)
        top.attributes("-topmost", True)
        top.geometry(f"{w}x{h}+{ox}+{oy}")
        ui.exclude_from_capture(top)   # like the panel, the selection screen stays out of screen shares
        photo = ImageTk.PhotoImage(Image.fromarray((img * 0.5).astype(np.uint8)))
        cv = tk.Canvas(top, width=w, height=h, highlightthickness=0, cursor="crosshair")
        cv.pack()
        cv.create_image(0, 0, image=photo, anchor="nw")
        cv.image = photo
        cv.create_text(-ox + 960, -oy + 60, text="Drag a box around the chessboard (just the 64 squares).  Esc = cancel",
                       fill="white", font=("Segoe UI", 18, "bold"))
        state = {"start": None, "box": None}

        def press(e):
            state["start"] = (e.x, e.y)
            if state["box"]:
                cv.delete(state["box"])
            state["box"] = cv.create_rectangle(e.x, e.y, e.x, e.y, outline="#FF4040", width=2)

        def drag(e):
            if state["start"]:
                x0, y0 = state["start"]
                cv.coords(state["box"], x0, y0, e.x, e.y)

        def release(e):
            if not state["start"]:
                return
            x0, y0 = state["start"]
            x1, y1 = e.x, e.y
            finish((min(x0, x1), min(y0, y1), abs(x1 - x0), abs(y1 - y0)))

        def finish(sel):
            top.destroy()
            self._show_panel()
            if not sel or sel[2] < 80 or sel[3] < 80:
                self.set_status("Selection cancelled.", "info")
                return
            x, y, sw, sh = sel
            # Try to snap to the exact grid inside a slightly larger area.
            m = int(0.06 * max(sw, sh))
            ax, ay = max(0, x - m), max(0, y - m)
            area = img[ay:min(h, y + sh + m), ax:min(w, x + sw + m)]
            rect = bv.find_board(area, min_size=60)
            if rect is not None and abs(rect.w - sw) < 0.2 * sw:
                rect = rect.offset(ax, ay)
            else:
                rect = bv.Rect(x, y, sw, sh)
            self._use_board(img[rect.y:rect.y + rect.h, rect.x:rect.x + rect.w], rect.offset(ox, oy))

        cv.bind("<ButtonPress-1>", press)
        cv.bind("<B1-Motion>", drag)
        cv.bind("<ButtonRelease-1>", release)
        top.bind("<Escape>", lambda e: finish(None))
        top.focus_force()

    # ------------------------------------------------------------------ suggestion
    def suggest(self):
        if self.busy:
            return
        if not self.rect:
            self.toggle_settings(True)
            self.set_status("First click 'Find board' while your chess board is visible on screen.", "warn")
            return
        if not self.engine:
            self.set_status("Stockfish is still starting - try again in a second.", "warn")
            return
        self._save_settings()
        self.busy = True
        self.set_status("")
        args = (self.rect, self.cal, self.window_rect(), self.cfg["think_time"],
                self.cfg["suggest_for"], self.cfg["orientation"])
        start = lambda: threading.Thread(target=self._suggest_worker, args=args, daemon=True).start()
        if self.window_rect().overlaps(self.rect):
            # The panel sits over the board: make it invisible for the screenshot
            # instead of moving it. It reappears right after the capture.
            self._hide_panel()
            self.root.after(150, start)
        else:
            start()
        # The capture is under way; now show that a new move is coming.
        self._set_reading(True)
        self._fade_result()

    @staticmethod
    def _save_debug(img: np.ndarray):
        try:
            os.makedirs(DEBUG_DIR, exist_ok=True)
            cv2.imwrite(os.path.join(DEBUG_DIR, "last_board.png"), img[:, :, ::-1])
        except Exception:
            pass

    def _read(self, img, cal, orientation, suggest_for):
        """One attempt: recognise the pieces with `cal` and build a legal position (or raise VisionError)."""
        reading = bv.read_squares(img, cal)
        if orientation == "auto":
            white_bottom = bv.guess_white_bottom(reading.grid, self.last_white_bottom)
        else:
            white_bottom = orientation == "white"
        my_color = chess.WHITE if white_bottom else chess.BLACK
        hl_turn = bv.turn_from_highlight(reading)
        turn = my_color if suggest_for == "me" or hl_turn is None else hl_turn

        board, notes = bv.build_board(reading, white_bottom, turn)
        if suggest_for == "me" and hl_turn is not None and hl_turn != board.turn:
            notes.append("Heads-up: the last-move highlight says it's your opponent's turn.")
        if reading.unknown:
            names = ", ".join(chess.square_name(bv.screen_to_square(r, c, white_bottom))
                              for r, c in reading.unknown)
            notes.append(f"Couldn't recognise {names} (treated as empty).")
        return board, notes, white_bottom, my_color

    def _locate_and_read(self, rect, cal, win, orientation, suggest_for):
        """Read the position at `rect`; fall back to the built-in piece styles, and if the
        board has moved, find it again. -> (board, notes, white_bottom, my_color, rect, cal)"""
        img = bv.grab_region(rect)
        self._save_debug(img)
        errors = []
        if cal is not None:
            try:
                return (*self._read(img, cal, orientation, suggest_for), rect, cal)
            except bv.VisionError as e:
                errors.append(e)
        try:
            _, cal2, _ = bv.choose_calibration(img, bv.builtin_sets())
            return (*self._read(img, cal2, orientation, suggest_for), rect, cal2)
        except bv.VisionError as e:
            errors.append(e)

        # Maybe the board moved (page scrolled, window resized) - look for it again,
        # ignoring this panel's own mini-board.
        scr, (ox, oy) = bv.grab_screen()
        x0, y0 = max(0, win.x - ox), max(0, win.y - oy)
        scr[y0:max(0, win.y - oy + win.h), x0:max(0, win.x - ox + win.w)] = 0
        found = bv.find_board(scr)
        if found is None:
            raise bv.VisionError(f"I can't see a chessboard on screen. Keep the board visible "
                                 f"(not covered by another window) when you press {self.hk}.")
        new_rect = found.offset(ox, oy)
        if new_rect != rect:
            img = scr[found.y:found.y + found.h, found.x:found.x + found.w]
            self._save_debug(img)
            candidates = ([("saved", cal)] if cal is not None else []) + bv.builtin_sets()
            try:
                _, cal3, _ = bv.choose_calibration(img, candidates)
                return (*self._read(img, cal3, orientation, suggest_for), new_rect, cal3)
            except bv.VisionError as e:
                errors.append(e)
        raise errors[0]

    def _suggest_worker(self, rect, cal, win, think, suggest_for, orientation):
        try:
            t0 = time.perf_counter()
            try:
                board, notes, white_bottom, my_color, used_rect, used_cal = self._locate_and_read(
                    rect, cal, win, orientation, suggest_for)
            finally:
                self.q.put(("show_panel",))  # screenshot taken - panel can be visible again
            t_read = time.perf_counter() - t0
            self.last_white_bottom = white_bottom
            if used_rect != rect or used_cal is not cal:
                self.q.put(("update_board", used_rect, used_cal))
            if board.is_game_over():
                self.q.put(("result", {"board": board, "lines": [], "white_bottom": white_bottom,
                                       "notes": notes, "t_read": t_read, "think": 0,
                                       "over": board.result(claim_draw=False)}))
                return
            t1 = time.perf_counter()
            lines = self.engine.best_lines(board, think, multipv=3)
            self.q.put(("result", {"board": board, "lines": lines, "white_bottom": white_bottom,
                                   "notes": notes, "t_read": t_read, "think": time.perf_counter() - t1,
                                   "over": None, "my_color": my_color}))
        except bv.VisionError as e:
            self.q.put(("error", f"{e}\n(What I saw is saved in debug\\last_board.png)"))
        except Exception as e:
            traceback.print_exc()
            self.q.put(("error", f"Unexpected error: {e}"))
        finally:
            self.q.put(("done",))

    def show_result(self, res: dict):
        self._set_reading(False)
        board: chess.Board = res["board"]
        side = "White" if board.turn == chess.WHITE else "Black"
        if res["over"]:
            self._show_move("Checkmate" if board.is_checkmate() else "Draw", res["over"],
                            "The game is over: there is no move to suggest.")
            self.draw_board(board, None, res["white_bottom"])
            self.set_status("")
            return
        lines = res["lines"]
        if not lines:
            self.set_status("Stockfish returned no move.", "error")
            return
        best = lines[0]
        whose = "you" if board.turn == res.get("my_color") else side
        details = [describe(board, best.move), f"{side} to move · eval {best.score_text} for {whose}"]
        if lines[1:]:
            details.append("Also good: " + " · ".join(f"{ln.san} {ln.score_text}" for ln in lines[1:3]))
        self._show_move(best.san, best.score_text, "\n".join(details))
        self.draw_board(board, best.move, res["white_bottom"])
        self.info_lbl.configure(text=f"Read {res['t_read'] * 1000:.0f} ms · Stockfish {res['think']:.1f} s")
        self.set_status(" ".join(res["notes"]), "warn")

    def close(self):
        try:
            self._save_settings()
        except Exception:
            pass
        if self.listener:
            self.listener.stop()
        if self.engine:
            self.engine.close()
        self.root.destroy()


_instance_mutex = None


def already_running() -> bool:
    """True if another copy is open (a second one would fight over the hotkey)."""
    global _instance_mutex
    try:
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        _instance_mutex = k32.CreateMutexW(None, False, f"Local\\{APP_NAME}SingleInstance")
        return ctypes.get_last_error() == 183  # ERROR_ALREADY_EXISTS
    except Exception:
        return False


def main():
    if already_running():
        tk.Tk().withdraw()
        messagebox.showinfo(APP_NAME, f"{APP_NAME} is already running - look for its window.")
        return
    root = tk.Tk()
    try:
        App(root)
    except Exception:
        messagebox.showerror(APP_NAME, traceback.format_exc())
        raise
    root.mainloop()


if __name__ == "__main__":
    main()
