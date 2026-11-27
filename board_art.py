"""Draws the panel's mini board: flat slate squares with the suggested move marked in blue."""
from __future__ import annotations

import math
from functools import lru_cache

import chess
from PIL import Image, ImageDraw, ImageFont

from board_vision import screen_to_square

SS = 3            # everything is drawn 3x larger and shrunk, for smooth edges
RADIUS = 4        # corner radius of the board, in screen pixels
PIECE_FONT = r"C:\Windows\Fonts\seguisym.ttf"
LABEL_FONT = r"C:\Windows\Fonts\segoeuib.ttf"
SOLID = {chess.KING: "♚", chess.QUEEN: "♛", chess.ROOK: "♜",
         chess.BISHOP: "♝", chess.KNIGHT: "♞", chess.PAWN: "♟"}
HOLLOW = {chess.KING: "♔", chess.QUEEN: "♕", chess.ROOK: "♖",
          chess.BISHOP: "♗", chess.KNIGHT: "♘", chess.PAWN: "♙"}

LIGHT, DARK = (213, 218, 224), (124, 135, 148)              # squares
MARK_LIGHT, MARK_DARK = (169, 196, 245), (94, 143, 224)     # the two squares of the suggested move
ARROW = (31, 79, 176)
WHITE_PIECE, BLACK_PIECE = (255, 255, 255), (27, 29, 33)


def _rgb(color: str) -> tuple:
    return tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))


def _mix(a: tuple, b: tuple, t: float) -> tuple:
    return tuple(round(x + (y - x) * t) for x, y in zip(a, b))


@lru_cache(maxsize=4)
def _fonts(q: int):
    piece = ImageFont.truetype(PIECE_FONT, int(q * 0.80))
    boxes = [piece.getbbox(g) for g in (*SOLID.values(), *HOLLOW.values())]
    middle = (min(b[1] for b in boxes) + max(b[3] for b in boxes)) / 2   # all pieces share one baseline
    return piece, middle, ImageFont.truetype(LABEL_FONT, max(8, int(q * 0.25)))


@lru_cache(maxsize=4)
def _corners(size: int) -> Image.Image:
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, size - 1, size - 1], radius=RADIUS * SS, fill=255)
    return mask


def _arrow_mask(size: int, q: int, start: tuple, end: tuple) -> Image.Image:
    (x1, y1), (x2, y2) = start, end
    angle = math.atan2(y2 - y1, x2 - x1)
    ux, uy = math.cos(angle), math.sin(angle)
    px, py = -uy, ux
    x1, y1 = x1 + ux * q * 0.24, y1 + uy * q * 0.24      # start off-centre: the moving piece stays readable
    tx, ty = x2 + ux * q * 0.08, y2 + uy * q * 0.08      # tip just past the middle of the target square
    half, head, wing = q * 0.065, q * 0.38, q * 0.19
    nx, ny = tx - ux * head, ty - uy * head              # where the head begins
    mask = Image.new("L", (size, size), 0)
    d = ImageDraw.Draw(mask)
    ink = 217                                            # slightly see-through, so a captured piece still shows
    d.polygon([(x1 - px * half, y1 - py * half), (nx - px * half, ny - py * half),
               (nx - px * wing, ny - py * wing), (tx, ty), (nx + px * wing, ny + py * wing),
               (nx + px * half, ny + py * half), (x1 + px * half, y1 + py * half)], fill=ink)
    d.ellipse([x1 - half, y1 - half, x1 + half, y1 + half], fill=ink)
    return mask


def render(board: chess.Board, move: chess.Move | None, white_bottom: bool, sq: int, bg: str,
           fade: float = 0.0) -> Image.Image:
    """The board as an image 8*sq pixels square; its rounded corners show `bg`.
    `fade` (0..1) washes it out towards `bg`, for a position that is no longer current."""
    q = sq * SS
    size = 8 * q
    img = Image.new("RGB", (size, size))
    d = ImageDraw.Draw(img)
    piece_font, middle, label_font = _fonts(q)
    marked = {move.from_square, move.to_square} if move else set()
    centre = {}
    for r in range(8):
        for c in range(8):
            s = screen_to_square(r, c, white_bottom)
            light = (r + c) % 2 == 0
            if s in marked:
                colour = MARK_LIGHT if light else MARK_DARK
            else:
                colour = LIGHT if light else DARK
            x0, y0 = c * q, r * q
            d.rectangle([x0, y0, x0 + q - 1, y0 + q - 1], fill=colour)
            ink = _mix(colour, DARK if light else LIGHT, 0.75)
            if c == 0:
                d.text((x0 + q * 0.07, y0 + q * 0.03), str(chess.square_rank(s) + 1), font=label_font, fill=ink)
            if r == 7:
                d.text((x0 + q * 0.93, y0 + q * 0.97), chess.FILE_NAMES[chess.square_file(s)],
                       font=label_font, fill=ink, anchor="rd")
            centre[s] = (x0 + q / 2, y0 + q / 2)
    for s, (cx, cy) in centre.items():
        p = board.piece_at(s)
        if not p:
            continue
        solid = SOLID[p.piece_type]
        left, _, right, _ = piece_font.getbbox(solid)
        xy = (cx - (left + right) / 2, cy - middle)
        if p.color == chess.WHITE:
            d.text(xy, solid, font=piece_font, fill=WHITE_PIECE)
            d.text(xy, HOLLOW[p.piece_type], font=piece_font, fill=BLACK_PIECE)
        else:
            d.text(xy, solid, font=piece_font, fill=BLACK_PIECE)
    if move:
        img.paste(ARROW, mask=_arrow_mask(size, q, centre[move.from_square], centre[move.to_square]))

    back = Image.new("RGB", (size, size), _rgb(bg))
    back.paste(img, (0, 0), _corners(size))
    out = back.resize((8 * sq, 8 * sq), Image.LANCZOS)
    if fade:
        out = Image.blend(out, Image.new("RGB", out.size, _rgb(bg)), fade)
    return out


def icon(px: int = 64) -> Image.Image:
    """The window icon: a white knight on a blue tile."""
    s = px * 4
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([0, 0, s - 1, s - 1], radius=s * 0.18, fill=(76, 141, 246, 255))
    font = ImageFont.truetype(PIECE_FONT, int(s * 0.74))
    left, top, right, bottom = font.getbbox("♞")
    d.text((s / 2 - (left + right) / 2, s / 2 - (top + bottom) / 2), "♞", font=font, fill=WHITE_PIECE)
    return img.resize((px, px), Image.LANCZOS)
