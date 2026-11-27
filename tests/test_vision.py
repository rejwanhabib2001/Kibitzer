"""Offline accuracy test for board_vision using rendered boards.

Run:  python tests/test_vision.py
"""
import os
import sys
import time

import chess
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import board_vision as bv  # noqa: E402
from synth import fake_screen, random_position, render  # noqa: E402

CASES = [
    # name, square px, final size, white at bottom, theme
    ("green 80px", 80, None, True, "green"),
    ("green flipped", 80, None, False, "green"),
    ("brown 523px (fractional squares)", 90, 523, True, "brown"),
    ("blue 60px flipped", 60, None, False, "blue"),
    ("brown 100px", 100, None, True, "brown"),
]
POSITIONS = 40


def run_case(name, sq, size, white_bottom, theme, rng):
    start_img = render(chess.Board(), sq, white_bottom, theme, size=size)
    screen = fake_screen(start_img)
    t = time.perf_counter()
    rect = bv.find_board(screen)
    t_find = time.perf_counter() - t
    true_w = start_img.shape[1]
    assert rect is not None, f"{name}: board not found"
    err = max(abs(rect.x - 300), abs(rect.y - 140), abs(rect.w - true_w), abs(rect.h - true_w))
    assert err <= 2, f"{name}: board rect off by {err}px: {rect}"

    crop = screen[rect.y:rect.y + rect.h, rect.x:rect.x + rect.w]
    cal = bv.calibrate(crop)
    assert cal.white_bottom == white_bottom, f"{name}: orientation wrong"

    wrong_sq = wrong_pos = wrong_turn = 0
    t_read = 0.0
    for _ in range(POSITIONS):
        board, last = random_position(rng, int(rng.integers(4, 90)))
        img = render(board, sq, white_bottom, theme, last_move=last, size=size)
        scr = fake_screen(img)
        crop = scr[rect.y:rect.y + rect.h, rect.x:rect.x + rect.w]
        t = time.perf_counter()
        reading = bv.read_squares(crop, cal)
        t_read += time.perf_counter() - t
        wb = bv.guess_white_bottom(reading.grid, cal.white_bottom)
        bad = 0
        for r in range(8):
            for c in range(8):
                truth = board.piece_at(bv.screen_to_square(r, c, white_bottom))
                got = reading.grid[r][c]
                if (truth.symbol() if truth else None) != got:
                    bad += 1
        wrong_sq += bad
        turn = bv.turn_from_highlight(reading)
        if turn != board.turn:
            wrong_turn += 1
        try:
            built, _ = bv.build_board(reading, wb, turn if turn is not None else board.turn)
            if built.board_fen() != board.board_fen() or built.turn != board.turn:
                wrong_pos += 1
        except bv.VisionError:
            wrong_pos += 1
    print(f"{name:34s} find {t_find * 1000:5.0f} ms | read {t_read / POSITIONS * 1000:4.0f} ms | "
          f"wrong squares {wrong_sq}/{POSITIONS * 64} | wrong positions {wrong_pos}/{POSITIONS} | "
          f"wrong turn {wrong_turn}/{POSITIONS} | max_dist {cal.max_dist:.4f}")
    return wrong_pos


def main():
    rng = np.random.default_rng(1)
    total = sum(run_case(*case, rng) for case in CASES)
    print("ALL OK" if total == 0 else f"FAILED POSITIONS: {total}")
    return total


if __name__ == "__main__":
    sys.exit(1 if main() else 0)
