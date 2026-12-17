"""Offline voice-path self-test after STT model provisioning. No mic or playback."""
from contextlib import closing

import numpy as np
import soundfile as sf
from huggingface_hub.errors import LocalEntryNotFoundError
from faster_whisper import WhisperModel
import sys
import fast_coach, fast_tactics, fast_auto, fast_memory, fast_opening
import fast_parallel, fast_objectives

from faster_whisper.vad import get_vad_model

get_vad_model()(np.zeros(16384, dtype=np.float32))

for model in ("base.en", "tiny.en"):
    try:
        stt = WhisperModel(model, device="cpu", compute_type="int8", cpu_threads=4,
                           local_files_only=True)
    except (OSError, ValueError, LocalEntryNotFoundError):
        stt = WhisperModel(model, device="cpu", compute_type="int8", cpu_threads=4)
    del stt
    print("Ready:", model, flush=True)
import codex_speech
print("Whisper ready. Built-in voice availability is checked during practice.")
