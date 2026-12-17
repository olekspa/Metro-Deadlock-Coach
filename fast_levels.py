"""One speech level for 24 kHz mono clips and primed Qwen streams."""
import numpy as np

TARGET = 0.043


def active(pcm):
    # Ignore pauses and measure strong syllables in 50 ms windows.
    a = np.asarray(pcm, dtype=np.float32).reshape(-1)
    if not a.size or not np.isfinite(a).all():
        raise ValueError("Invalid voice samples")
    blocks = np.pad(a, (0, -len(a) % 1200)).reshape(-1, 1200)
    rms = np.sqrt(np.mean(blocks * blocks, axis=1))
    voiced = rms[rms > max(0.002, float(rms.max()) * 0.12)]
    return float(np.percentile(voiced, 75)) if voiced.size else 0.0


def gain(pcm):
    level = active(pcm)
    return min(2.0, TARGET / level) if level else 1.0


def levelled(pcm, scale=None):
    out = np.asarray(pcm, dtype=np.float32) * np.float32(gain(pcm) if scale is None else scale)
    # Soft knee only for exceptional transients, including late stream peaks.
    hot = np.abs(out) > 0.75
    if hot.any():
        out[hot] = np.sign(out[hot]) * (0.75 + 0.15 * np.tanh((np.abs(out[hot]) - 0.75) / 0.15))
    return out


def stream(pending, remaining):
    from itertools import chain
    # Hold one gain for the utterance, never pump the volume between chunks.
    scale = gain(np.concatenate(pending))
    for block in chain(pending, remaining):
        yield levelled(block, scale)
