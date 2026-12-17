# Security and privacy review

Public source makes inspection possible. It is not a guarantee of safety. Inspect the revision you will run. This is an unofficial project for private practice.

| Phase | What happens |
|---|---|
| Installation | SetupLocal.ps1 downloads uv and optionally Codex from their GitHub releases. It checks archive SHA-256 hashes before extracting executables. uv obtains managed Python and binary Python packages. Direct dependency versions are pinned, transitive dependencies are resolved at install time. |
| Models and assets | faster-whisper obtains Base English and Tiny English weights from Hugging Face when missing. setup_portraits.py uses Windows curl and checks 88 image hashes in portraits.json against the Deadlock API asset server. Model downloads are not independently hash-pinned by this project. |
| Local voice | The full installer downloads audio.cpp and CUDA runtime archives from GitHub and a quantized Qwen3-TTS model from Hugging Face. See setup_assets.py for pinned hashes. The local worker communicates with a loopback synthesis server. The cloned voice and cached reactions are stored locally. |
| Device and catalog checks | setup_devices.py enumerates monitors and default audio devices. Coach.cmd sync checks installed game metadata, Deadlock API and Steam news. Setup checks existing Codex sign-in and starts a model session. No game capture or mic recording is required for setup. |
| Private practice | practice.py receives the game window via Windows capture. Local analysis processes HUD and minimap crops. Selected frames may show player names, chat and overlays. fast_coach.py transcribes opted-in mic audio locally, including nearby speech. Questions, coaching context and selected images go to Codex using the user's account. Subscription limits apply. |
| Audio and text | In fallback modes fast_light.py routes generated text to captions and optionally codex_speech.py for OpenAI speech. Text mode disables spoken output only. Mic-off disables mic input only. Neither option makes model analysis offline. |
| Storage | Only the explicitly bundled voice files under private/fast/lab and private/fast/reactions-v2 are public. Treat all other private/ contents as sensitive. It can contain runtime state, image buffers, match observations, coaching lines, logs and optional calibration data. Codex and Hugging Face may maintain their own files outside this directory. Do not share unredacted logs, images or credentials. |

Never disable antivirus, bypass a failed digest, paste a token into chat or run with administrator rights to resolve setup issues. Inspect new downloads and source changes before updating. Do not upload private match material in public issues. The public repository includes voice reference recordings and synthetic audio. Do not misrepresent synthetic lines as genuine speech.
