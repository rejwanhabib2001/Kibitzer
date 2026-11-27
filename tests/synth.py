"""Render fake chessboards / screens for testing the vision code offline."""
import os
import sys

import chess
import numpy as np
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from board_vision import screen_to_square  # noqa: E402

FONT = r"C:\Windows\Fonts\seguisym.ttf"
LABEL_FONT = r"C:\Windows\Fonts\arial.ttf"
GLYPH = {chess.KING: "♚", chess.QUEEN: "♛", chess.ROOK: "♜",
         chess.BISHOP: "♝", chess.KNIGHT: "♞", chess.PAWN: "♟"}
# light, dark, highlighted light, highlighted dark
THEMES = {
    "green": ((235, 236, 208), (119, 149, 86), (245, 246, 130), (185, 202, 67)),
    "brown": ((240, 217, 181), (181, 136, 99), (205, 210, 106), (170, 162, 58)),
    "blue": ((222, 227, 230), (140, 162, 173), (195, 216, 135), (151, 172, 102)),
}


def render(board, sq=80, white_bottom=True, theme="green", last_move=None, labels=True, size=None):
    img = Image.new("RGB", (8 * sq, 8 * sq))
    d = ImageDraw.Draw(img)
    font = ImageFont.truetype(FONT, int(sq * 0.82))
    small = ImageFont.truetype(LABEL_FONT, max(8, int(sq * 0.17)))
    light, dark, hl_light, hl_dark = THEMES[theme]
    hl = {last_move.from_square, last_move.to_square} if last_move else set()
    for r in range(8):
        for c in range(8):
            s = screen_to_square(r, c, white_bottom)
            is_light = (r + c) % 2 == 0
            col = (hl_light if is_light else hl_dark) if s in hl else (light if is_light else dark)
            d.rectangle([c * sq, r * sq, (c + 1) * sq - 1, (r + 1) * sq - 1], fill=col)
            if labels:
                lab = dark if is_light else light
                if c == 0:
                    d.text((c * sq + 3, r * sq + 2), str(chess.square_rank(s) + 1), font=small, fill=lab)
                if r == 7:
                    d.text(((c + 1) * sq - 3, (r + 1) * sq - 2), chess.FILE_NAMES[chess.square_file(s)],
                           font=small, fill=lab, anchor="rd")
            p = board.piece_at(s)
            if p:
                fill, stroke = ((248, 248, 248), (40, 40, 40)) if p.color else ((60, 58, 56), (20, 20, 20))
                d.text((c * sq + sq / 2, r * sq + sq * 0.53), GLYPH[p.piece_type], font=font, fill=fill,
                       anchor="mm", stroke_width=max(1, sq // 30), stroke_fill=stroke)
    if size:
        img = img.resize((size, size), Image.LANCZOS)
    return np.array(img)


def fake_screen(board_img, x=300, y=140, w=1920, h=1080):
    """Paste a board into a busy, chess-site-like screen."""
    scr = Image.new("RGB", (w, h), (49, 46, 43))
    d = ImageDraw.Draw(scr)
    d.rectangle([0, 0, w, 40], fill=(32, 32, 32))                     # browser bar
    d.rectangle([x + board_img.shape[1] + 40, y, x + board_img.shape[1] + 440, y + 600], fill=(38, 36, 33))
    for i in range(25):
        d.text((x + board_img.shape[1] + 60, y + 20 + i * 22), f"{i + 1}. e4 e5 Nf3 Nc6 Bb5 a6", fill=(200, 200, 200))
    d.rectangle([x - 30, y, x - 10, y + board_img.shape[0]], fill=(255, 255, 255))   # eval bar
    d.rectangle([x - 30, y, x - 10, y + board_img.shape[0] // 3], fill=(64, 61, 57))
    scr = np.array(scr)
    scr[y:y + board_img.shape[0], x:x + board_img.shape[1]] = board_img
    return scr


def random_position(rng, plies):
    board = chess.Board()
    last = None
    for _ in range(plies):
        moves = list(board.legal_moves)
        if not moves:
            break
        last = moves[rng.integers(len(moves))]
        board.push(last)
    return board, last
