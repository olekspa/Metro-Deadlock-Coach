# Metro Deadlock Coach installation runbook

## 1. Inspect before execution

Use PowerShell on the target Windows x64 PC. Check Git, free disk space, default playback/recording devices and whether Steam Deadlock is installed. Use a short writable path outside OneDrive and Program Files. Never overwrite an existing checkout. For a new install use

```powershell
git clone https://github.com/olekspa/Metro-Deadlock-Coach.git
Set-Location Metro-Deadlock-Coach
git remote -v
git status --short --branch
git rev-parse HEAD
```

For an existing checkout verify the remote and inspect changes. Use `git pull --ff-only` only for an authorized update with a clean tree. Never reset the user's changes. Review [the security notes](../SECURITY.md), SetupLocal.ps1, setup_portraits.py, setup_check.py, setup_devices.py, both requirements files and launchers. Do not use the private development repository. No external model token is expected.

## 2. Install unattended

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\SetupLocal.ps1 -NonInteractive
if ($LASTEXITCODE -ne 0) { throw "Setup incomplete. Inspect the first error above." }
```

This policy applies only to that process. Use no elevation. Setup provisions Python 3.12 with uv, .venv for observation and Codex communication, .venv-fast for speech recognition, and private/tools for local tools. It prefers existing codex.exe when available. Pass -PortableCodex to provision the pinned CLI locally if the installed CLI is incompatible. No CUDA runtime or local speech synthesis weights are needed.

If sign-in is required, pause for the user. They should run `.\private\tools\codex.exe login` if that executable exists, otherwise `codex.exe login`, and sign in with ChatGPT. Never copy tokens, authentication files or a developer profile. Rerun setup after authentication. A failed model startup can mean their plan or CLI lacks the configured model. Report the failing check instead of substituting a billed API.

## 3. Verify without live capture

```powershell
.\.venv\Scripts\python.exe setup_devices.py
.\.venv\Scripts\python.exe -m unittest discover
.\.venv-fast\Scripts\python.exe setup_check.py
.\Coach.cmd status
git status --short
```

Check each exit code. Expect portrait checks for 88 files, Base and Tiny Whisper readiness, synthetic HUD checks, vision imports and a Codex startup success message. A private replay test may skip. Catalog sync can warn without failing setup. Inspect catalog status separately. If unavailable, verify the installed game and retry `.\Coach.cmd sync`. Treat outdated game facts as uncertain. Report the exact failure and any unverified dependency.

Use setup_devices.py to inventory displays and Windows defaults. Respect the user's preferred monitor. Normalization uses the actual game window, with 3840x2160 as the reference. Prefer native 1920x1080, 2560x1440 or 3840x2160 at 16:9 with standard HUD. On ultrawide or letterboxed setups suggest a supported 16:9 game window on that monitor. Do not change desktop resolution, scaling or audio defaults without permission. For missing audio, review Windows microphone privacy and default devices with the user. Never infer a working microphone from enumeration.

## 4. Separate private practice acceptance

Only when expressly requested for a confirmed private bot match, read docs/coach-instructions.md, explain the data flow and run the following in a retained PowerShell session after the player opens the game.

```powershell
'M' | & '.\Start CoachMetro.cmd'
```

Use S only for a requested mic-off session. Use Start CoachMetro Text Only.cmd for captions without speech. Do not use legacy local voice flags. In another terminal check `.\Coach.cmd state` twice. Require live=true, the same session, an increasing sample, and a readable clock. Check the launcher for automatic readiness and MIC LIVE True with the correct device. Verify a real question, a relevant reply and actual audio with the player. A separate integrated coach field can be idle. If built-in speech fails, inspect captions and report it. If the HUD stays unreadable, check the window and standard HUD before retrying. Do not open a second observer.

Stop with `.\Coach.cmd stop`, then verify `.\Coach.cmd state` and process exit. Never leave capture running outside private practice.

## 5. Handoff and removal

Report the local checkout, commit, setup exit, test counts, detected display/audio choices, catalog status and untested live features. Provide paths to the two start commands. To update, review changes, fast-forward and rerun setup. To uninstall, stop the session, close local workers, back up any desired private settings and remove only this checkout. Shared Hugging Face caches and the user's Codex account remain outside the project.
