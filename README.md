<p align="center">
  <img src="assets/logo.png" width="128" alt="GameHub Logo">
</p>

<h1 align="center">GameHub</h1>

<p align="center">
  A modern Windows game &amp; app launcher built with Python and PySide6.
</p>

## Features
- **Continue Playing Spotlight:** Quick-launch banner showing your last played title, source, and launch stats
- **Auto-Detection:** Scans Steam (`libraryfolders.vdf`), Epic Games, and Windows Registry automatically in the background
- **Dynamic Neon Cards:** Extracts dominant accent colors from each app icon with smooth hover glow, source badges, and play counts
- **Favorites & Views:** Star your top games (`Favorites`), browse `Library`, `Games`, `Apps`, or `Recently Played`
- **Sort & Filter:** Filter by source (`Steam`, `Epic`, `PC`, `Custom`), sort (`A → Z`, `Recent`, `Most Played`, `Source`), and search instantly (`Ctrl+F`)
- **Customizations:** Drag & drop `.exe` / `.lnk` shortcuts, rename any item, override `.exe`, and restore hidden items anytime

## Run from Source (Windows)
```powershell
pip install -r requirements.txt
python gamehub.py
```

## Build `.exe` Locally
Double-click `build.bat` (requires Python added to PATH). It embeds `icon.ico` + `assets/logo.png`, builds `dist/GameHub/GameHub.exe`, and adds a Desktop shortcut.

## Build Standalone `GameHub.exe` on GitHub
Create a Release tag (e.g. `v1.0.0`) or run the `build-exe` workflow in the **Actions** tab to automatically compile and attach `GameHub.exe` + `SHA256SUMS.txt`.
