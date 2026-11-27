"""Write assets/kibitzer.ico (the icon of the packaged .exe) from the drawing the window itself uses.

Usage:  python tools/make_icon.py
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import board_art  # noqa: E402

out = os.path.join(ROOT, "assets", "kibitzer.ico")
os.makedirs(os.path.dirname(out), exist_ok=True)
board_art.icon(256).save(out, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
print("saved", out)
