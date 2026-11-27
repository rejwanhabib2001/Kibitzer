"""Thin wrapper around the Stockfish chess engine (via python-chess)."""
from __future__ import annotations

import glob
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass

import chess
import chess.engine

# The engine folder sits beside the script, or beside the .exe when run as the packaged app.
HERE = os.path.dirname(sys.executable if getattr(sys, "frozen", False) else os.path.abspath(__file__))

PIECE_NAMES = {chess.PAWN: "Pawn", chess.KNIGHT: "Knight", chess.BISHOP: "Bishop",
               chess.ROOK: "Rook", chess.QUEEN: "Queen", chess.KING: "King"}


def find_stockfish(configured: str | None = None) -> str | None:
    if configured and os.path.isfile(configured):
        return configured
    found = sorted(glob.glob(os.path.join(HERE, "engine", "**", "stockfish*.exe"), recursive=True))
    if found:
        return found[0]
    return shutil.which("stockfish")


@dataclass
class Line:
    move: chess.Move
    san: str                 # e.g. "Nf3"
    pv: str                  # e.g. "1. Nf3 d5 2. g3 ..."
    score: chess.engine.Score  # from the point of view of the side to move

    @property
    def score_text(self) -> str:
        if self.score.is_mate():
            m = self.score.mate()
            return f"Mate in {m}" if m > 0 else f"Mated in {-m}"
        return f"{self.score.score() / 100:+.2f}"


def describe(board: chess.Board, move: chess.Move) -> str:
    """'Knight g1 → f3', 'King e1 → g1 (castles)', 'Pawn e7 → e8 = Queen'."""
    piece = board.piece_at(move.from_square)
    text = f"{PIECE_NAMES[piece.piece_type]} {chess.square_name(move.from_square)} → {chess.square_name(move.to_square)}"
    if board.is_castling(move):
        text += " (castles)"
    elif board.is_capture(move):
        text += " (captures)"
    if move.promotion:
        text += f" = {PIECE_NAMES[move.promotion]}"
    return text


class Engine:
    def __init__(self, path: str, threads: int = 4, hash_mb: int = 256):
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        self._engine = chess.engine.SimpleEngine.popen_uci(path, creationflags=flags)
        self._engine.configure({"Threads": threads, "Hash": hash_mb})
        self.name = self._engine.id.get("name", "Stockfish")

    def best_lines(self, board: chess.Board, seconds: float = 1.0, multipv: int = 3) -> list[Line]:
        infos = self._engine.analyse(board, chess.engine.Limit(time=seconds), multipv=multipv)
        lines = []
        for info in infos:
            pv = info.get("pv")
            if not pv:
                continue
            lines.append(Line(move=pv[0], san=board.san(pv[0]),
                              pv=board.variation_san(pv[:8]),
                              score=info["score"].pov(board.turn)))
        return lines

    def close(self) -> None:
        try:
            self._engine.quit()
        except Exception:
            pass
