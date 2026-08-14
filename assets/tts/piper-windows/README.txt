Windows Piper binary — drop location
=====================================

This folder is where Setup-Anora.ps1 looks for (and, if missing, tries to
auto-download) the Windows build of the Piper neural TTS engine, used for
the Dutch and French voices.

The voice model files themselves (*.onnx / *.onnx.json) do NOT go here —
they already live in assets/tts/piper/ and are shared across Linux and
Windows unchanged. Only the piper.exe binary + its DLLs are OS-specific.

WHAT SETUP-ANORA.PS1 DOES AUTOMATICALLY
----------------------------------------
On a machine with normal internet access, Setup-Anora.ps1 downloads
piper_windows_amd64.zip from the official Piper GitHub releases page and
extracts it here automatically. Nothing to do manually in that case.

IF THE AUTOMATIC DOWNLOAD FAILS
--------------------------------
(offline machine, corporate firewall, proxy blocking githubusercontent.com,
etc.) — do this once, manually:

1. On any machine with internet access, download:
   https://github.com/rhasspy/piper/releases/latest
   → look for the asset named "piper_windows_amd64.zip"

2. Extract the zip.

3. Copy everything from inside it into this folder
   (assets\tts\piper-windows\), so you end up with:
     assets\tts\piper-windows\piper.exe
     assets\tts\piper-windows\*.dll
     assets\tts\piper-windows\espeak-ng-data\  (folder)

4. Re-run Setup-Anora.ps1 (or just start Anora — it re-checks this
   folder every time). It will detect piper.exe here and wire the
   config automatically. No internet needed once the files are in place.

If this folder is empty, Anora still works fine on Windows — it just
falls back to the built-in Windows SAPI voice instead of the Piper
neural Dutch/French voices.
