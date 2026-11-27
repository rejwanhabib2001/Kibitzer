# Kibitzer

*In chess, a kibitzer is the onlooker who watches a game and can't help suggesting a move.*

Kibitzer is a small always-on-top panel for Windows. Press **F8** while a chess board is on your
screen. It takes a screenshot, reads the position, asks the [Stockfish](https://stockfishchess.org)
engine, and shows the best move: an arrow on a small board, and the move in chess notation.

<p>
  <img src="docs/kibitzer.png" alt="Kibitzer showing the move Nxe4 with an arrow on the board" width="318">
  <img src="docs/kibitzer-settings.png" alt="Kibitzer with its settings open" width="318">
</p>

> [!WARNING]
> **Do not use Kibitzer in matches against other people. You can get banned.**
> Chess.com, lichess and every other chess site forbid engine help in live games. They detect it
> from the moves themselves and close accounts.
>
> Kibitzer is a learning tool. It gives you a suggestion so you can see where you are making
> mistakes. Use it against the computer, on puzzles, and to go over your own games afterwards.

## What it does

- **Works with what is on your screen.** chess.com, lichess and most chess programs with a flat 2D
  board. No browser extension and no account.
- **Runs entirely on your PC.** No online service; nothing is uploaded. Stockfish runs locally.
- **Finds the board by itself**, also after you scroll or resize the window, and on a second monitor.
- **One key.** F8 from any window, or the Suggest button.
- **Small.** A board, the move, one button. Settings stay behind the gear.

## Install

### The easy way: download the app (no Python needed)

1. Download **`Kibitzer-windows.zip`** (about 150 MB, Stockfish included) from the **Releases**
   page of this repository.
2. Unzip it anywhere, for example on the Desktop.
3. Open the `Kibitzer` folder and double-click **`Kibitzer.exe`**.

The first time, Windows may say "Windows protected your PC" because the app is not signed.
Click **More info**, then **Run anyway**.

To remove it, delete the folder. Nothing is installed elsewhere.

### From source (for developers)

Needs Windows 10 or 11 and Python 3.10 or newer (tested on 3.12).

1. Download or clone this repository.
2. Double-click **`install.bat`**. It installs the Python packages and downloads Stockfish (about 100 MB).
3. Double-click **`start.bat`** (or run `python assistant.py` to see error output).

## First use

1. Open your chess game so the whole board is visible. Any position works.
2. Start Kibitzer. The first time, its settings are open: click **Find board**.
   - chess.com and lichess default pieces are recognised in any position.
   - For any other piece style, click **Find board** once while the board shows the
     **starting position**, so Kibitzer can learn that style.
   - If it can't find the board, click **Select manually** and drag a box around the 64 squares.

If the board moves later (you scroll or resize the window), F8 finds it again by itself.

## Playing

On your turn, press **F8** from any window, including your browser.

| You see | Meaning |
|---|---|
| Board with a blue arrow | The position as it was read, with the move drawn on it |
| **Nf3** | The best move in standard chess notation |
| **+0.35** beside it | Who is better: + is good for the side to move, − is bad. "Mate in 3" is a forced mate |
| Hover over the move | Which piece goes from which square to which, whose turn it is, and the 2nd and 3rd best moves |
| A greyed-out move | The old move: a new one is being worked out, or the last read failed |
| A line under the move | Appears only when there is a problem or a heads-up |

**Notation reminder:** K = King, Q = Queen, R = Rook, B = Bishop, N = Knight, no letter = pawn.
`x` = capture, `+` = check, `#` = checkmate, `O-O` = castle short, `O-O-O` = castle long.

## Settings

Click the **gear** next to the Suggest button (click it again to close):

- **I play**: *Auto* works out whether you are White or Black. Pick one only if it gets it wrong.
- **Suggest**: *My move* always suggests a move for your side.
  *Whoever's turn* uses the site's last-move highlight to work out whose turn it is.
- **Thinking**: how long Stockfish thinks: *Fast* 0.5 s, *Normal* 1 s, *Deep* 3 s.
  Normal is already far stronger than any human.
- **Find board** / **Select manually**: point Kibitzer at the board again.

More options are in `config.json`, next to the app (created after the first run; edit it while
Kibitzer is closed):

| Key | Default | Meaning |
|---|---|---|
| `hotkey` | `"<f8>"` | The shortcut, for example `"<f9>"` or `"<ctrl>+<alt>+s"` |
| `threads`, `hash_mb` | `4`, `256` | CPU threads and memory (MB) for Stockfish |
| `stockfish_path` | `null` | Full path to another Stockfish build, instead of the one in `engine\` |
| `hide_from_screen_share` | `true` | Keeps the panel out of screenshots, recordings and screen shares. It stays visible on your own monitor. Set to `false` to make it capturable |

## How it works

1. **Screenshot.** Normally only the board area is captured. The whole screen is looked at only
   to find the board (the first time, or after it moved).
2. **Find the grid.** The board is located by its long, evenly spaced lines between squares.
3. **Read the pieces.** Each square's piece outline is compared with known piece shapes.
   Sets for chess.com and lichess are built in; other styles are learned from the starting position.
4. **Build the position.** Which side you play, castling rights and en passant are worked out
   from what is on the board.
5. **Ask Stockfish**, which runs on your PC, and draw its best move.

The only picture kept is the last board that was read, in `debug\last_board.png`. It is
overwritten each time, so it never grows.

## Troubleshooting

- **"I can't see a chessboard"**: the board was covered by another window when you pressed F8.
  Bring the chess window to the front and press F8 again.
- **The position was read wrong**: look at `debug\last_board.png` to see what Kibitzer saw.
  With a non-default piece style, show the starting position once and click **Find board**.
- **F8 does nothing**: on a laptop, try **Fn + F8**, or change `hotkey` in `config.json`.
- Don't press the hotkey while a piece is mid-animation or being dragged.
- 3D boards are not supported.
- The panel stays wherever you put it, even over the board: it turns invisible for the
  instant of the screenshot.

## Building the Windows package

```powershell
python -m pip install pyinstaller
powershell -ExecutionPolicy Bypass -File build.ps1
```

This writes `dist\Kibitzer-windows.zip`, the file to attach to a release.

## Files

| File | What it is |
|---|---|
| `assistant.py` | The app (panel, hotkey, setup) |
| `ui_widgets.py` | The panel's colours, fonts and buttons |
| `board_art.py` | Draws the small board in the panel |
| `board_vision.py` | Finds the board on screen and recognises the pieces |
| `engine.py` | Talks to Stockfish |
| `pieces\` | Built-in piece shapes for chess.com and lichess |
| `install.bat`, `setup.ps1` | One-time setup when running from source |
| `build.ps1` | Builds the downloadable Windows package |
| `tools\make_piece_set.py` | Adds a built-in piece style from a picture of a starting position |
| `tests\test_vision.py` | Offline recognition test (`python tests\test_vision.py`) |

## Licence and credits

Kibitzer is free software under the **GNU General Public License, version 3** (see `LICENSE`).

It stands on other people's work:

- [Stockfish](https://stockfishchess.org), the chess engine (GPL v3). The downloadable package
  includes it, with its licence and source, in `engine\stockfish`.
- [python-chess](https://python-chess.readthedocs.io) by Niklas Fiekas (GPL v3 or later).
- mss, NumPy, OpenCV, Pillow and pynput.
