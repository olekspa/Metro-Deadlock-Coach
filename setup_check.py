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
lite = "--lite" in sys.argv
for model in ("base.en", "tiny.en"):
    try:
        stt = WhisperModel(model, device="cpu", compute_type="int8", cpu_threads=4,
                           local_files_only=True)
    except (OSError, ValueError, LocalEntryNotFoundError):
        stt = WhisperModel(model, device="cpu", compute_type="int8", cpu_threads=4)
    del stt
    print("Ready:", model, flush=True)
if lite:
    import codex_speech
    print("Lite mode verified without local TTS. OpenAI voice availability is checked on connection.")
    raise SystemExit(0)
from version_d import LocalVoice, LAB
from verify_qwen_cache import verify, verify_references
verify_references()
verify(LAB.parent / "reactions-v2")
from fast_auto import ReactionCache, DELIVERY
from fast_reactions import BANK, GREETING
from fast_light import LocalVoiceUnavailable


def reject_missing(line):
    raise RuntimeError("Bundled reaction missing. Restore the tracked voice files.")


reactions = ReactionCache(reject_missing, LAB.parent)
if not reactions.cached(GREETING, 2) or any(
    not reactions.cached(text, DELIVERY.get(event, 2))
    for event, lines in BANK.items() for text in lines
):
    raise RuntimeError("Voice cache does not match the current event vocabulary")
print("Verified cached greeting and all", sum(map(len, BANK.values())), "event lines", flush=True)
del reactions

try:
    with closing(LocalVoice()) as engine:
        pcm = np.concatenate(list(engine.render({"level":2, "text":"Check the wave before you leave."})))
        if not np.isfinite(pcm).all() or abs(pcm).max() < .005 or len(pcm) < 8400:
            raise RuntimeError("Speech synthesis check failed")
        print("Speech verified:", engine.gpu, engine.engine.profile, flush=True)
except LocalVoiceUnavailable as exc:
    print("Qwen unavailable:", exc, "OpenAI speech will be checked on connection. Text remains available.")
