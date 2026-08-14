# Move Applications to D: Drive Guide

## Goal
- **C:** = Windows OS only (~35 GB)
- **D:** = All applications & user data
- **V:** = Jarvis/Anora project only

## Already Done ✅
- Roo/Cline tasks (18.8 GB) moved to `D:\VSCodeData\roo-cline-tasks` with junction
- Google AI bloatware removed (4.7 GB)
- Caches cleaned (3.4 GB)
- **Total freed on C: = ~27 GB** (39 GB → 66 GB free)

---

## Step 1: Set Default Install Location to D: (Run as Admin)

Open **PowerShell as Administrator** and run:

```powershell
# Set default new app install location for Microsoft Store apps
Set-ItemProperty -Path "HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Appx" -Name "PackageRoot" -Value "D:\WindowsApps" -ErrorAction SilentlyContinue

# Create directories on D:
New-Item -Path "D:\Program Files" -ItemType Directory -Force
New-Item -Path "D:\Program Files (x86)" -ItemType Directory -Force
```

Then go to **Settings → System → Storage → Change where new content is saved** and set:
- New apps: **D:**
- New documents: **D:**
- New music/pictures/videos: **D:**

---

## Step 2: Apps Safe to Move to D: (via Reinstall)

These apps on C: can be reinstalled to D: to free space:

| App | Size | How to Move |
|-----|------|-------------|
| Microsoft Office | 5.9 GB | Reinstall, choose D:\Program Files |
| Norton | 3.1 GB | Reinstall, choose D:\Program Files |
| Git | 399 MB | Reinstall, choose D:\Program Files\Git |
| Oracle (Java) | 327 MB | Reinstall, choose D: |
| Wireshark | 274 MB | Reinstall, choose D: |
| Node.js | 98 MB | Reinstall, choose D: |
| Cisco Packet Tracer | 48 MB | Reinstall, choose D: |

**DO NOT MOVE these (must stay on C:):**
- Windows Defender / Windows Defender ATP
- NVIDIA Corporation (GPU drivers)
- Hyper-V
- Windows system components
- Common Files

---

## Step 3: Move VS Code to D:

VS Code is currently at `C:\Users\stoja\AppData\Local\Programs\Microsoft VS Code`

1. Download VS Code "System Installer" from https://code.visualstudio.com
2. Uninstall current VS Code (settings are preserved)
3. Install to `D:\Program Files\Microsoft VS Code`

---

## Step 4: Move User AppData to D: (Advanced)

The biggest space saver. Move these with junctions (like we did for Roo tasks):

```powershell
# Move Ollama models to D: (1.8 GB)
robocopy "C:\Users\stoja\AppData\Local\Ollama" "D:\AppData\Ollama" /E /R:1 /W:1 /MT:8
Remove-Item "C:\Users\stoja\AppData\Local\Ollama" -Recurse -Force
cmd /c mklink /J "C:\Users\stoja\AppData\Local\Ollama" "D:\AppData\Ollama"

# Move Microsoft Local data to D: (3.4 GB)
robocopy "C:\Users\stoja\AppData\Local\Microsoft" "D:\AppData\Microsoft" /E /R:1 /W:1 /MT:8
Remove-Item "C:\Users\stoja\AppData\Local\Microsoft" -Recurse -Force
cmd /c mklink /J "C:\Users\stoja\AppData\Local\Microsoft" "D:\AppData\Microsoft"

# Move Windows Store packages to D: (1.6 GB)
robocopy "C:\Users\stoja\AppData\Local\Packages" "D:\AppData\Packages" /E /R:1 /W:1 /MT:8
Remove-Item "C:\Users\stoja\AppData\Local\Packages" -Recurse -Force
cmd /c mklink /J "C:\Users\stoja\AppData\Local\Packages" "D:\AppData\Packages"
```

---

## Step 5: Prevent Future Bloat

1. **Chrome AI**: Already blocked via registry policies ✅
2. **Windows Update**: Run Disk Cleanup monthly
3. **VS Code extensions**: Periodically clean `CachedExtensionVSIXs` folder
4. **Always install new apps to D:** when given the choice

---

## Estimated Space After Full Migration

| Drive | Current | After Migration |
|-------|---------|-----------------|
| C: | 66 GB free | ~90+ GB free |
| D: | 211 GB free | ~190 GB free |
| V: | 148 GB free | 148 GB free (Jarvis only) |

---

## Quick Cleanup Command (Run Monthly)

```powershell
# Quick cleanup script - run in PowerShell
Remove-Item "$env:TEMP\*" -Recurse -Force -ErrorAction SilentlyContinue
Remove-Item "C:\Windows\Temp\*" -Recurse -Force -ErrorAction SilentlyContinue
Remove-Item "$env:LOCALAPPDATA\Google\Chrome\User Data\Default\Cache\*" -Recurse -Force -ErrorAction SilentlyContinue
Remove-Item "$env:APPDATA\Code\CachedExtensionVSIXs\*" -Recurse -Force -ErrorAction SilentlyContinue
Remove-Item "$env:APPDATA\Code\CachedData\*" -Recurse -Force -ErrorAction SilentlyContinue
Remove-Item "$env:APPDATA\Code\Crashpad\*" -Recurse -Force -ErrorAction SilentlyContinue
Write-Host "Cleanup complete!"
```
