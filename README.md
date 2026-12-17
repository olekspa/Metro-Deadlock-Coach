# Metro Deadlock Coach

A Windows companion for **private Deadlock bot practice**. Ask questions through your headset while the coach watches the game window. It tracks hero identity, lane opponents, map pressure and recent mistakes, then offers short tactical calls. The default style includes profanity and sarcastic roasts.

**Public edition** · Local Whisper transcription · Codex gameplay analysis · Built-in OpenAI speech or text captions

Unofficial fan project. No affiliation with Valve, OpenAI or Metro. The coach is AI-generated. This edition includes no cloned voice, personal recordings, cached voice clips or private match history. The voice will sound different from the developer's private build.

## Give this to your coding agent

> Install https://github.com/olekspa/Metro-Deadlock-Coach on my Windows gaming PC. Clone the public source using HTTPS, read AGENTS.md and review the installer, downloads and data flows before running anything. Follow docs/AGENT-SETUP.md, check my display and audio devices, run the noninteractive installer and verify the result. Leave sign-in to me. Do not start a match, capture my screen or open my microphone during setup.

**No GitHub login required.** Your agent needs local Windows terminal access. You need Windows x64, Git for cloning, internet, Deadlock through Steam and your own ChatGPT account with compatible Codex access. Built-in voice availability varies. No dedicated NVIDIA GPU is required. Text output still uses Codex for coaching.

## Install yourself

In PowerShell, from a writable folder, run

```powershell
git clone https://github.com/olekspa/Metro-Deadlock-Coach.git
Set-Location Metro-Deadlock-Coach
```

Review [the setup script](SetupLocal.ps1) and [data handling](SECURITY.md). Double-click **Setup CoachMetro.cmd**. Follow the official Codex sign-in flow if prompted. Setup downloads tools, Python packages, speech recognition weights and hero templates. No administrator privileges should be needed.

## First private match

1. Start Deadlock yourself. Use a private bot match and the standard 16:9 HUD in borderless mode.
2. Run **Start CoachMetro.cmd**. Press **M** or Enter for the default mic, **S** for no microphone, or **Q** to cancel. Nearby speech may be transcribed. Game images and question text go to Codex under your plan.
3. Wait for the HUD and automatic coaching readiness. With the mic enabled, look for `MIC LIVE True` and the right headset. Ask “Who am I playing?” Check the reply against your highlighted portrait.
4. For captions without speech, run **Start CoachMetro Text Only.cmd** instead. Captions appear in the terminal and the latest line is written to `private/fast/live-coach.txt`. This launcher still offers a mic choice.
5. Stop with `.\Coach.cmd stop` from a second PowerShell window in the project. Confirm `.\Coach.cmd state` reports inactive before leaving practice. Sessions are limited to 30 minutes.

Use only in private practice. Recognition is experimental. Obscured icons, layout changes, simultaneous speech and network delays can cause incorrect or late advice. Optional hand-cropped HUD and kill/assist badge templates from private recordings are omitted. Recognition can differ from the developer build.

[Agent runbook and troubleshooting](docs/AGENT-SETUP.md) · [Privacy, downloads and review checklist](SECURITY.md) · [Agent instructions](AGENTS.md)
