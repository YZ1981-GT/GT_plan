"""Transcribe the meeting recording to text with faster-whisper (GPU preferred)."""
import os
import site
import sys
import time

# Make cuDNN/cuBLAS DLLs visible to ctranslate2: PATH prepend is required
# (os.add_dll_directory is not honored by ctranslate2's LoadLibrary calls)
sp = os.path.join(site.getsitepackages()[0], "Lib", "site-packages")
if not os.path.isdir(os.path.join(sp, "nvidia")):
    sp = site.getsitepackages()[0]
for rel in [r"nvidia\cudnn\bin", r"nvidia\cublas\bin"]:
    d = os.path.join(sp, rel)
    if os.path.isdir(d):
        os.environ["PATH"] = d + os.pathsep + os.environ["PATH"]

AUDIO = r"C:\Users\Administrator\Desktop\作业平台相关工作沟通.m4a"
OUT_DIR = r"D:\java\GT_plan\.transcribe"
OUT_TXT = os.path.join(OUT_DIR, "transcript.txt")
MODELS_DIR = os.path.join(OUT_DIR, "models")
INITIAL_PROMPT = "以下是关于公司工作平台项目的技术沟通对话，普通话，涉及Java、Python、架构、系统、数据库、开发等内容。"


def fmt_ts(sec: float) -> str:
    m, s = divmod(int(sec), 60)
    h, m = divmod(m, 60)
    return f"{h:02d}:{m:02d}:{s:02d}"


def run(device: str, compute: str, model_name: str):
    from faster_whisper import WhisperModel

    print(f"loading model={model_name} device={device} compute={compute} ...", flush=True)
    t0 = time.time()
    model = WhisperModel(
        model_name,
        device=device,
        compute_type=compute,
        download_root=MODELS_DIR,
    )
    print(f"model loaded in {time.time() - t0:.1f}s", flush=True)

    segments, info = model.transcribe(
        AUDIO,
        language="zh",
        beam_size=5,
        vad_filter=True,
        vad_parameters={"min_silence_duration_ms": 500},
        condition_on_previous_text=False,
        initial_prompt=INITIAL_PROMPT,
    )
    print(f"language={info.language} p={info.language_probability:.2f} duration={info.duration / 60:.1f}min", flush=True)

    n = 0
    t_start = time.time()
    with open(OUT_TXT, "w", encoding="utf-8") as f:
        for seg in segments:
            n += 1
            f.write(f"[{fmt_ts(seg.start)} -> {fmt_ts(seg.end)}] {seg.text.strip()}\n")
            f.flush()
            if n % 25 == 0:
                elapsed = time.time() - t_start
                eta = elapsed / max(seg.end, 1) * (info.duration - seg.end)
                print(
                    f"progress {seg.end / 60:.1f}/{info.duration / 60:.1f} min | segs={n} | "
                    f"elapsed={elapsed:.0f}s eta={eta:.0f}s",
                    flush=True,
                )
    print(f"DONE segments={n} total_time={time.time() - t_start:.0f}s", flush=True)


if __name__ == "__main__":
    try:
        run("cuda", "int8_float16", "large-v3")
    except Exception as exc:  # GPU path failed -> CPU fallback
        print(f"GPU transcription failed: {exc}", flush=True)
        print("falling back to CPU medium int8 ...", flush=True)
        run("cpu", "int8", "medium")
