# Builds the ready-to-run Windows package:  dist\Kibitzer-windows.zip
# People who download it need no Python: they unzip it and double-click Kibitzer.exe.
#
# Needs (once):  python -m pip install pyinstaller      and Stockfish in .\engine (run install.bat)
# Run:           powershell -ExecutionPolicy Bypass -File build.ps1
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$name = "Kibitzer"
$work = Join-Path $env:TEMP "$name-build"     # the large temporary files stay out of the project folder
if (Test-Path $work) { Remove-Item $work -Recurse -Force }

if (-not (Get-ChildItem -Path "engine" -Recurse -Filter "stockfish*.exe" -ErrorAction SilentlyContinue)) {
    throw "Stockfish is missing from .\engine - run install.bat first."
}

python tools\make_icon.py
if ($LASTEXITCODE -ne 0) { throw "Could not make the icon." }

python -m PyInstaller --noconfirm --clean --windowed --name $name `
    --icon "$PSScriptRoot\assets\kibitzer.ico" `
    --add-data "$PSScriptRoot\pieces;pieces" `
    --hidden-import pynput.keyboard._win32 --hidden-import pynput.mouse._win32 `
    --distpath "$work\dist" --workpath "$work\work" --specpath $work `
    assistant.py
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed." }

# Beside the .exe: the engine (its folder includes Stockfish's licence and source), our licence, and a short guide.
$stage = "$work\dist\$name"
Copy-Item "engine" "$stage\engine" -Recurse
Copy-Item "LICENSE" "$stage\LICENSE.txt"
@"
KIBITZER - quick start
======================

1. Open your chess game so the whole board is visible on screen.
2. Double-click Kibitzer.exe. A small panel opens and stays on top.
   (If Windows says "Windows protected your PC", click "More info", then "Run anyway".
   The app is simply not signed.)
3. The first time, click "Find board" in the panel.
4. On your turn, press F8. The best move appears as an arrow on the small board,
   with the move written under it. Hover over the move for details.
5. The gear button opens the settings (your colour, thinking time, finding the board).

Fair play: do not use this in live games against other people. Chess sites forbid
engine help, detect it from the moves, and close accounts. Use it against the
computer, on puzzles, for practice and for analysis.

Kibitzer is free software under the GNU GPL version 3 (see LICENSE.txt).
It includes the Stockfish chess engine (engine\stockfish, also GPL version 3).
Full instructions and source code: see the project's page where you downloaded this.
"@ | Set-Content -Path "$stage\QUICK START.txt" -Encoding ascii

New-Item -ItemType Directory -Force "dist" | Out-Null
$zip = "dist\$name-windows.zip"
if (Test-Path $zip) { Remove-Item $zip }
Compress-Archive -Path $stage -DestinationPath $zip
Write-Host ("Built {0} ({1:N0} MB). The unpacked app is in {2}" -f $zip, ((Get-Item $zip).Length / 1MB), $stage)
