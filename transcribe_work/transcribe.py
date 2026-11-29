# -*- coding: utf-8 -*-
"""Transcribe the WeChat call recording with faster-whisper (CPU, int8)."""
import os, sys, time, json

MODEL_DIR = r"D:\java\GT_plan\transcribe_work\models\faster-whisper-large-v3"
AUDIO = r"C:\Users\Administrator\Desktop\微信A-科技 张敬妍_20261128_154623.m4a"
OUT = r"D:\java\GT_plan\transcribe_work\transcript.txt"
OUT_JSON = r"D:\java\GT_plan\transcribe_work\transcript.json"

os.environ.setdefault("OMP_NUM_THREADS", "16")

from faster_whisper import WhisperModel

t0 = time.time()
print("loading model...", flush=True)
model = WhisperModel(MODEL_DIR, device="cpu", compute_type="int8", cpu_threads=16)
print(f"model loaded in {time.time()-t0:.0f}s", flush=True)

t0 = time.time()
segments, info = model.transcribe(
    AUDIO,
    language="zh",
    vad_filter=True,
    vad_parameters={"min_silence_duration_ms": 700, "max_speech_duration_s": 25},
    beam_size=1,
    temperature=0.0,
    condition_on_previous_text=False,
    no_repeat_ngram_size=6,
    compression_ratio_threshold=1.8,
    log_prob_threshold=-1.0,
)
print(f"detected lang={info.language} p={info.language_probability:.2f}", flush=True)

lines = []
segs = []
for seg in segments:
    line = f"[{int(seg.start//60):02d}:{int(seg.start%60):02d}] {seg.text.strip()}"
    lines.append(line)
    segs.append({"start": round(seg.start, 2), "end": round(seg.end, 2), "text": seg.text.strip()})
    print(line, flush=True)

with open(OUT, "w", encoding="utf-8") as f:
    f.write("\n".join(lines))
with open(OUT_JSON, "w", encoding="utf-8") as f:
    json.dump(segs, f, ensure_ascii=False, indent=1)
print(f"TRANSCRIPTION DONE in {time.time()-t0:.0f}s, {len(segs)} segments", flush=True)
