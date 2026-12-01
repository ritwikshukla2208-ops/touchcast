# TouchCast — Real-Time Phone Display Mirror & Touch Remote

Mirror your Windows laptop display to your phone in real time and control every click, drag, scroll, and keystroke straight from your phone screen—with **zero mobile app installation** and **100% local Wi-Fi streaming**.

## Download & Install (Windows 10 / 11)

Grab the latest installers from **[GitHub Releases](https://github.com/ritwikshukla2208-ops/touchcast/releases/latest)**:

| File | Best For |
|---|---|
| **`TouchCastSetup.exe`** | Standard Windows installer wizard with license agreement, Desktop & Start Menu shortcuts, and Windows Uninstaller (`Uninstall.exe`) |
| **`TouchCast.exe`** | Standalone single-file executable (double-click and run immediately, zero installation) |
| **`TouchCast-v1.0.0-Portable.zip`** | Portable ZIP bundle with `TouchCast.exe`, `LICENSE.txt`, `EULA.txt`, `THIRD_PARTY_NOTICES.txt`, and `README.md` |

## Quick Start

1. Make sure your **phone and laptop are on the same Wi-Fi network** (or connect your laptop to your phone's hotspot).
2. Run **`TouchCast.exe`** (or install via **`TouchCastSetup.exe`**).
3. If Windows Defender SmartScreen prompts on first launch from a shared download, click **More info → Run anyway** (standard for unsigned open-source executables).
4. If Windows Defender Firewall prompts, click **Allow** on **Private networks**.
5. Scan the **QR code** shown in the TouchCast desktop window with your phone camera (or type the shown URL & 4-digit PIN in Chrome/Safari).

## Phone Touch Controls

| Gesture | Action |
|---|---|
| **Single Tap** | Left Click at that exact spot |
| **Double Tap** | Double Click (native Windows double-click) |
| **Long Press (~0.4s)** or **2-Finger Tap** | Right Click |
| **1-Finger Press & Slide** | Left-Button Drag & Drop (or Cursor Move in Trackpad mode) |
| **2-Finger Slide** | Smooth Vertical / Horizontal Scroll |
| **Pinch (2 Fingers)** | Zoom in/out on small UI targets + Pan |
| **Dock Buttons** | Switch `Direct Touch / Trackpad`, `Right Click`, `2× Click`, `Keyboard`, `Display 1/2/All`, `Quality`, `Fullscreen` |

## Run or Build from Source

```powershell
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

Run tests:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Rebuild `.exe` installers & portable ZIP:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\build_release.ps1
```

## CLI Mode (Optional)

```powershell
TouchCast.exe --cli --preset balanced --monitor 1 --port 8765
```

- `--cli`: Run in terminal mode instead of the desktop GUI window.
- `--preset ultra_fast|balanced|crisp`: Adjust resolution, JPEG quality, and FPS.
- `--monitor 0|1|2`: Choose primary (`1`), secondary (`2`), or all displays (`0`).
- `--no-pin` or `--pin 1234`: Disable PIN or set a fixed PIN.

## License

Licensed under the **MIT License** (`LICENSE.txt`). See `EULA.txt` for the local-network privacy notice and `THIRD_PARTY_NOTICES.txt` for open-source attributions.
