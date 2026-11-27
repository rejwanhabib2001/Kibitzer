"""Create a built-in piece style from an image of a board in the STARTING position.

Usage:  python tools/make_piece_set.py <board_image> <name>
        -> writes pieces/<name>.npz, which the assistant then tries automatically.

The image may be just the board, or a screenshot that contains it.
"""
import os
import sys

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import board_vision as bv  # noqa: E402


def main(path: str, name: str) -> None:
    img = np.array(Image.open(path).convert("RGB"))
    rect = bv.find_board(img)
    if rect is not None:
        img = img[rect.y:rect.y + rect.h, rect.x:rect.x + rect.w]
    cal = bv.calibrate(img)
    os.makedirs(bv.PIECES_DIR, exist_ok=True)
    out = os.path.join(bv.PIECES_DIR, f"{name}.npz")
    cal.save(out)
    print(f"saved {out} ({len(cal.labels)} templates, white at bottom: {cal.white_bottom})")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2])
