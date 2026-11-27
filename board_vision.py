"""Find a chessboard on the screen and read which piece stands on each square.

Pipeline
  1. find_board()   - locate the 8x8 grid in a screenshot. Between a light and a
                      dark square there is always a colour edge, so the board shows
                      up as 7+ long, evenly spaced, equally long vertical lines and
                      the same horizontally. That pattern is very rare elsewhere.
  2. calibrate()    - from a screenshot of the STARTING position, learn what every
                      piece looks like in the user's piece set. Each square is
                      turned into a background-free silhouette + brightness map,
                      so it doesn't matter which square colour (or highlight) a
                      piece stands on.
  3. read_squares() - classify all 64 squares against the learned templates.
  4. build_board()  - turn that into a python-chess Board (orientation, side to
                      move, castling rights, en passant).
"""
from __future__ import annotations

import glob
import os
import threading
from dataclasses import dataclass, field

import chess
import cv2
import numpy as np

FEAT = 40                      # every square is resized to FEAT x FEAT pixels
INSET = 0.04                   # trim this fraction off each square edge (grid jitter)
EDGE_THRESH = 14               # min colour step (0-255) that counts as an edge
FG_THRESH = 40.0               # colour distance from square background = "piece pixel"
HIGHLIGHT_THRESH = 30.0        # square background this far from normal = highlighted
_SHIFTS = [(dy, dx) for dy in (-1, 0, 1) for dx in (-1, 0, 1)]

_RING = np.zeros((FEAT, FEAT), bool)
_RING[:2] = _RING[-2:] = True
_RING[:, :2] = _RING[:, -2:] = True
_LUMA = np.array([0.299, 0.587, 0.114], np.float32)


class VisionError(Exception):
    """Raised with a user-readable message when the board can't be read."""


# --------------------------------------------------------------------------- capture

_tls = threading.local()


def _sct():
    import mss  # imported lazily so the vision code can be tested without a screen

    if not hasattr(_tls, "sct"):
        _tls.sct = mss.mss()
    return _tls.sct


def grab_screen() -> tuple[np.ndarray, tuple[int, int]]:
    """The whole virtual desktop (all monitors) as RGB, plus its top-left origin."""
    mon = _sct().monitors[0]
    img = np.asarray(_sct().grab(mon))[:, :, 2::-1]  # BGRA -> RGB
    return np.ascontiguousarray(img), (mon["left"], mon["top"])


def grab_region(rect: "Rect") -> np.ndarray:
    shot = _sct().grab({"left": rect.x, "top": rect.y, "width": rect.w, "height": rect.h})
    return np.ascontiguousarray(np.asarray(shot)[:, :, 2::-1])


# --------------------------------------------------------------------------- board finding

@dataclass
class Rect:
    x: int
    y: int
    w: int
    h: int

    def to_dict(self) -> dict:
        return {"x": self.x, "y": self.y, "w": self.w, "h": self.h}

    @classmethod
    def from_dict(cls, d: dict) -> "Rect":
        return cls(int(d["x"]), int(d["y"]), int(d["w"]), int(d["h"]))

    def offset(self, dx: int, dy: int) -> "Rect":
        return Rect(self.x + dx, self.y + dy, self.w, self.h)

    def overlaps(self, other: "Rect") -> bool:
        return not (self.x + self.w <= other.x or other.x + other.w <= self.x
                    or self.y + self.h <= other.y or other.y + other.h <= self.y)


def _runs(mask: np.ndarray, min_len: int) -> np.ndarray:
    """Runs of True along axis 0, per column. Returns rows of (column, start, end)."""
    m = mask.T.astype(np.int8)
    pad = np.zeros((m.shape[0], 1), np.int8)
    d = np.diff(np.hstack([pad, m, pad]), axis=1)
    starts = np.argwhere(d == 1)   # sorted by (column, position) -> pairs with ends
    ends = np.argwhere(d == -1)
    length = ends[:, 1] - starts[:, 1]
    keep = length >= min_len
    return np.column_stack([starts[keep, 0], starts[keep, 1], ends[keep, 1]])


def _merge_close(positions: np.ndarray, gap: float = 2.5) -> np.ndarray:
    """Anti-aliased lines show up in 2 adjacent columns - merge them into one."""
    merged, cluster = [], [positions[0]]
    for p in positions[1:]:
        if p - cluster[-1] <= gap:
            cluster.append(p)
        else:
            merged.append(np.mean(cluster))
            cluster = [p]
    merged.append(np.mean(cluster))
    return np.array(merged)


def _aligned(positions: np.ndarray, origin: float, length: float) -> int:
    """How many of the 9 grid lines origin + k*length/8 (k = 0..8) are present."""
    r = (positions - origin) / (length / 8.0)
    k = np.round(r)
    ok = (np.abs(r - k) < 0.12) & (k >= 0) & (k <= 8)
    return len(np.unique(k[ok]))


def _grid_lines(positions: np.ndarray, length: float) -> int:
    """Best number of evenly spaced grid lines, trying every line as the origin."""
    return max(_aligned(positions, p, length) for p in positions)


def _line_groups(edge: np.ndarray, min_len: int):
    """Groups of long lines (along axis 0) that start and end at the same place
    and are spaced like chessboard files. Yields (start, end, positions)."""
    mask = (edge > EDGE_THRESH).astype(np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((9, 1), np.uint8))
    runs = _runs(mask, min_len)
    if len(runs) == 0:
        return
    runs = runs[np.lexsort((runs[:, 2], runs[:, 1]))]
    used = np.zeros(len(runs), bool)
    for i in range(len(runs)):
        if used[i]:
            continue
        s, e = runs[i, 1], runs[i, 2]
        sel = (~used) & (np.abs(runs[:, 1] - s) <= 4) & (np.abs(runs[:, 2] - e) <= 4)
        used |= sel
        members = runs[sel]
        if len(members) < 6:
            continue
        start, end = int(np.median(members[:, 1])), int(np.median(members[:, 2]))
        positions = _merge_close(np.sort(members[:, 0]).astype(float) + 1.0)
        if _grid_lines(positions, end - start) >= 6:
            yield start, end, positions


def find_board(rgb: np.ndarray, min_size: int = 120) -> Rect | None:
    """Locate the largest chessboard in an RGB screenshot (pixel coordinates)."""
    f = rgb.astype(np.int16)
    dx = np.abs(np.diff(f, axis=1)).max(axis=2)   # vertical edges   (H, W-1)
    dy = np.abs(np.diff(f, axis=0)).max(axis=2)   # horizontal edges (H-1, W)
    vertical = list(_line_groups(dx, min_size))        # (y0, y1, x positions)
    horizontal = list(_line_groups(dy.T, min_size))    # (x0, x1, y positions)
    best, best_area = None, 0
    for y0, y1, xs in vertical:
        for x0, x1, ys in horizontal:
            w, h = x1 - x0, y1 - y0
            if abs(w - h) > 0.04 * max(w, h):
                continue
            # The file lines must sit on the grid spanned by the rank lines and vice
            # versa (other long edges nearby, e.g. an eval bar, are simply ignored).
            if _aligned(xs, x0, w) < 6 or _aligned(ys, y0, h) < 6:
                continue
            if w * h > best_area:
                best, best_area = Rect(x0, y0, w, h), w * h
    return best


# --------------------------------------------------------------------------- square features

def board_squares(board_rgb: np.ndarray) -> np.ndarray:
    """Split a board image into (8, 8, FEAT, FEAT, 3); row 0 is the top of the screen."""
    h, w = board_rgb.shape[:2]
    out = np.empty((8, 8, FEAT, FEAT, 3), np.uint8)
    for r in range(8):
        for c in range(8):
            y0, y1 = r * h / 8, (r + 1) * h / 8
            x0, x1 = c * w / 8, (c + 1) * w / 8
            iy, ix = (y1 - y0) * INSET, (x1 - x0) * INSET
            crop = board_rgb[int(round(y0 + iy)):int(round(y1 - iy)),
                             int(round(x0 + ix)):int(round(x1 - ix))]
            out[r, c] = cv2.resize(crop, (FEAT, FEAT), interpolation=cv2.INTER_AREA)
    return out


def _fill_holes(mask: np.ndarray) -> np.ndarray:
    """Pixels not reachable from the border through background become foreground,
    so a piece's outline turns into a solid silhouette whatever its fill colour."""
    padded = np.pad((1 - mask).astype(np.uint8), 1, constant_values=1)
    cv2.floodFill(padded, None, (0, 0), 2)
    return (padded[1:-1, 1:-1] != 2).astype(np.float32)


def square_features(sq: np.ndarray):
    """-> (silhouette 0/1, luminance 0..1, background RGB) for one FEAT x FEAT square."""
    f = sq.astype(np.float32)
    bg = np.median(f[_RING], axis=0)
    dist = np.sqrt(((f - bg) ** 2).sum(axis=2))
    sil = _fill_holes((dist > FG_THRESH).astype(np.uint8))
    lum = (f @ _LUMA) / 255.0
    return sil, lum, bg


def _vector(sil: np.ndarray, lum: np.ndarray) -> np.ndarray:
    s = cv2.GaussianBlur(sil, (5, 5), 0)
    a = cv2.GaussianBlur(sil * lum, (5, 5), 0)
    return np.concatenate([s.ravel(), a.ravel()])


def screen_to_square(r: int, c: int, white_bottom: bool) -> int:
    """Screen row/col (row 0 = top) -> python-chess square index."""
    return chess.square(c, 7 - r) if white_bottom else chess.square(7 - c, r)


# --------------------------------------------------------------------------- calibration

@dataclass
class Calibration:
    templates: np.ndarray        # (N, D) feature vectors (incl. 1-px shifted copies)
    labels: list                 # piece symbol for each template row ("P", "n", ...)
    empty_frac: float            # silhouette area below this = empty square
    max_dist: float              # worse match than this = "not a piece"
    light_bg: np.ndarray         # normal colour of light / dark squares
    dark_bg: np.ndarray
    white_bottom: bool           # orientation seen during calibration
    t_norm: np.ndarray = field(init=False, repr=False)

    def __post_init__(self):
        self.t_norm = (self.templates ** 2).sum(axis=1)

    def save(self, path: str) -> None:
        np.savez_compressed(path, templates=self.templates, labels=np.array(self.labels),
                            empty_frac=self.empty_frac, max_dist=self.max_dist,
                            light_bg=self.light_bg, dark_bg=self.dark_bg,
                            white_bottom=self.white_bottom)

    @classmethod
    def load(cls, path: str) -> "Calibration":
        z = np.load(path)
        return cls(z["templates"], [str(x) for x in z["labels"]], float(z["empty_frac"]),
                   float(z["max_dist"]), z["light_bg"], z["dark_bg"], bool(z["white_bottom"]))

    def nearest(self, vecs: np.ndarray):
        d = (vecs ** 2).sum(axis=1)[:, None] + self.t_norm[None, :] - 2.0 * vecs @ self.templates.T
        d /= self.templates.shape[1]
        idx = d.argmin(axis=1)
        return idx, d[np.arange(len(vecs)), idx]


def calibrate(board_rgb: np.ndarray) -> Calibration:
    """Learn the piece set from a board showing the standard starting position."""
    sqs = board_squares(board_rgb)
    feats = [[square_features(sqs[r, c]) for c in range(8)] for r in range(8)]
    frac = np.array([[f[0].mean() for f in row] for row in feats])
    occ_min = frac[[0, 1, 6, 7]].min()
    empty_max = frac[2:6].max()
    if occ_min < 0.04 or occ_min < 2.0 * empty_max:
        raise VisionError(
            "The board isn't showing the starting position. Set up a new game "
            "(or open an analysis board) so I can learn your piece style, then try again.")

    def piece_lum(r, c):
        sil, lum, _ = feats[r][c]
        return float((sil * lum).sum() / max(sil.sum(), 1.0))

    bottom = np.mean([piece_lum(r, c) for r in (6, 7) for c in range(8)])
    top = np.mean([piece_lum(r, c) for r in (0, 1) for c in range(8)])
    white_bottom = bottom > top

    start = chess.Board()
    templates, labels, base = [], [], []
    for r in (0, 1, 6, 7):
        for c in range(8):
            sil, lum, _ = feats[r][c]
            symbol = start.piece_at(screen_to_square(r, c, white_bottom)).symbol()
            base.append((_vector(sil, lum), symbol))
            for dy, dx in _SHIFTS:
                templates.append(_vector(np.roll(sil, (dy, dx), (0, 1)), np.roll(lum, (dy, dx), (0, 1))))
                labels.append(symbol)

    light = [feats[r][c][2] for r in range(2, 6) for c in range(8) if (r + c) % 2 == 0]
    dark = [feats[r][c][2] for r in range(2, 6) for c in range(8) if (r + c) % 2 == 1]

    # How far apart different pieces are -> a "this is not a piece at all" cut-off.
    vecs = np.stack([v for v, _ in base])
    syms = [s for _, s in base]
    d = ((vecs[:, None, :] - vecs[None, :, :]) ** 2).mean(axis=2)
    other = np.array([[syms[i] != syms[j] for j in range(len(syms))] for i in range(len(syms))])
    inter = np.where(other, d, np.inf).min(axis=1)
    max_dist = float(np.median(inter) * 1.5)

    return Calibration(np.stack(templates).astype(np.float32), labels,
                       empty_frac=float(max(empty_max * 1.5, occ_min * 0.4)),
                       max_dist=max_dist,
                       light_bg=np.median(light, axis=0), dark_bg=np.median(dark, axis=0),
                       white_bottom=bool(white_bottom))


# --------------------------------------------------------------------------- reading

@dataclass
class Reading:
    grid: list                   # 8x8 screen-ordered piece symbols or None
    highlighted: list            # [(row, col)] squares whose colour is highlighted
    unknown: list                # [(row, col)] squares with something unrecognisable
    dists: list = field(default_factory=list)  # match distance / max_dist per piece (lower = surer)


def read_squares(board_rgb: np.ndarray, cal: Calibration) -> Reading:
    sqs = board_squares(board_rgb)
    feats = [[square_features(sqs[r, c]) for c in range(8)] for r in range(8)]
    # Normal light/dark square colours, taken from this very board (works for any theme;
    # only the 2-3 highlighted squares differ from the median).
    normal = {p: np.median([feats[r][c][2] for r in range(8) for c in range(8) if (r + c) % 2 == p], axis=0)
              for p in (0, 1)}
    grid = [[None] * 8 for _ in range(8)]
    highlighted, unknown, dists, vecs, where = [], [], [], [], []
    for r in range(8):
        for c in range(8):
            sil, lum, bg = feats[r][c]
            if np.linalg.norm(bg - normal[(r + c) % 2]) > HIGHLIGHT_THRESH:
                highlighted.append((r, c))
            if sil.mean() > cal.empty_frac:
                vecs.append(_vector(sil, lum))
                where.append((r, c))
    if vecs:
        idx, dist = cal.nearest(np.stack(vecs).astype(np.float32))
        for (r, c), i, d in zip(where, idx, dist):
            if d <= cal.max_dist:
                grid[r][c] = cal.labels[i]
                dists.append(float(d / cal.max_dist))
            else:
                unknown.append((r, c))
    return Reading(grid, highlighted, unknown, dists)


# --------------------------------------------------------------------------- built-in piece sets

PIECES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "pieces")
PIECE_SET_NAMES = {"chesscom_neo": "chess.com (neo)", "lichess_cburnett": "lichess (cburnett)"}


def builtin_sets() -> list:
    """[(name, Calibration)] for the piece styles shipped in ./pieces."""
    out = []
    for path in sorted(glob.glob(os.path.join(PIECES_DIR, "*.npz"))):
        try:
            out.append((os.path.splitext(os.path.basename(path))[0], Calibration.load(path)))
        except Exception:
            pass
    return out


def _quality(reading: Reading):
    """Lower = better match. None if the reading can't be a real chess position."""
    pieces = [p for row in reading.grid for p in row if p]
    if pieces.count("K") != 1 or pieces.count("k") != 1:
        return None
    if any(p and p in "Pp" for p in reading.grid[0] + reading.grid[7]):
        return None
    if len(reading.unknown) > 1:
        return None
    return len(reading.unknown) + (float(np.mean(reading.dists)) if reading.dists else 1.0)


def choose_calibration(board_rgb: np.ndarray, candidates: list):
    """Try [(name, Calibration)] on this board; return (name, cal, reading) of the best fit."""
    best = None
    for name, cal in candidates:
        reading = read_squares(board_rgb, cal)
        q = _quality(reading)
        if q is not None and (best is None or q < best[0]):
            best = (q, name, cal, reading)
    if best is None:
        raise VisionError("I can see the board but don't recognise this piece style yet. Show the "
                          "starting position (new game or analysis board) and click 'Find board' once "
                          "so I can learn it.")
    return best[1], best[2], best[3]


def guess_white_bottom(grid, default: bool) -> bool:
    """Kings and pawns usually sit on their own half - tells us which way up the board is."""
    score = 0.0
    for r in range(8):
        for c in range(8):
            p = grid[r][c]
            if p and p.upper() in "KP":
                weight = 3.0 if p.upper() == "K" else 1.0
                score += (1 if p.isupper() else -1) * weight * (r - 3.5)
    if abs(score) < 2.0:
        return default
    return score > 0


def turn_from_highlight(reading: Reading):
    """chess.com / lichess colour the from- and to-square of the last move.
    The piece on the to-square moved last, so the other side is to move."""
    hl = reading.highlighted
    occupied = [(r, c) for r, c in hl if reading.grid[r][c]]
    if len(hl) == 2 and len(occupied) == 1:
        r, c = occupied[0]
        return chess.BLACK if reading.grid[r][c].isupper() else chess.WHITE
    return None


def build_board(reading: Reading, white_bottom: bool, turn: bool) -> tuple[chess.Board, list]:
    """-> (board, notes). Raises VisionError if the position can't be legal."""
    notes = []
    board = chess.Board(None)
    for r in range(8):
        for c in range(8):
            p = reading.grid[r][c]
            if p:
                board.set_piece_at(screen_to_square(r, c, white_bottom), chess.Piece.from_symbol(p))

    # Castling rights: assume still available while king and rook are on their home squares.
    rights = ""
    for color, king_sq, (rook_k, rook_q), (fk, fq) in (
            (chess.WHITE, chess.E1, (chess.H1, chess.A1), ("K", "Q")),
            (chess.BLACK, chess.E8, (chess.H8, chess.A8), ("k", "q"))):
        if board.piece_at(king_sq) == chess.Piece(chess.KING, color):
            if board.piece_at(rook_k) == chess.Piece(chess.ROOK, color):
                rights += fk
            if board.piece_at(rook_q) == chess.Piece(chess.ROOK, color):
                rights += fq
    board.set_castling_fen(rights or "-")
    board.turn = turn

    # En passant: last move (from highlight) was a pawn double step.
    squares = [screen_to_square(r, c, white_bottom) for r, c in reading.highlighted]
    if len(squares) == 2:
        a, b = squares
        for frm, to in ((a, b), (b, a)):
            pawn = board.piece_at(to)
            if (pawn and pawn.piece_type == chess.PAWN and board.piece_at(frm) is None
                    and chess.square_file(frm) == chess.square_file(to)
                    and abs(chess.square_rank(frm) - chess.square_rank(to)) == 2
                    and pawn.color != turn):
                board.ep_square = (frm + to) // 2

    status = board.status()
    if status & chess.STATUS_INVALID_EP_SQUARE:
        board.ep_square = None
        status = board.status()
    if status & chess.STATUS_OPPOSITE_CHECK:
        # The side we thought had just moved is in check - so it's actually their move.
        board.turn = not turn
        board.ep_square = None
        notes.append("Side to move was switched: the other king is in check.")
        status = board.status()

    if status != chess.STATUS_VALID:
        problems = []
        if status & (chess.STATUS_NO_WHITE_KING | chess.STATUS_NO_BLACK_KING):
            problems.append("a king is missing")
        if status & (chess.STATUS_TOO_MANY_KINGS):
            problems.append("too many kings")
        if status & chess.STATUS_PAWNS_ON_BACKRANK:
            problems.append("pawn on the first/last rank")
        if status & (chess.STATUS_TOO_MANY_WHITE_PIECES | chess.STATUS_TOO_MANY_BLACK_PIECES
                     | chess.STATUS_TOO_MANY_WHITE_PAWNS | chess.STATUS_TOO_MANY_BLACK_PAWNS):
            problems.append("too many pieces")
        if status & chess.STATUS_OPPOSITE_CHECK:
            problems.append("both kings in check")
        raise VisionError("Board read looks wrong (" + (", ".join(problems) or "illegal position")
                          + f"). Read as: {board.board_fen()}")
    return board, notes
