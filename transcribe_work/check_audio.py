# -*- coding: utf-8 -*-
"""Sanity-check the audio: decode via PyAV, measure energy per 10s block."""
import av, numpy as np

AUDIO = r"C:\Users\Administrator\Desktop\微信A-科技 张敬妍_20261128_154623.m4a"
container = av.open(AUDIO)
stream = container.streams.audio[0]
resampler = av.AudioResampler(format="s16", layout="mono", rate=16000)

chunks = []
for frame in container.decode(stream):
    for f in resampler.resample(frame):
        chunks.append(f.to_ndarray().reshape(-1))
audio = np.concatenate(chunks).astype(np.float32) / 32768.0
print(f"total samples: {len(audio)} = {len(audio)/16000:.1f}s")
# energy per 10s
for i in range(0, len(audio), 160000):
    seg = audio[i:i+160000]
    rms = float(np.sqrt((seg ** 2).mean()))
    peak = float(np.abs(seg).max())
    print(f"{i//16000:6.0f}s rms={rms:.4f} peak={peak:.3f}")
