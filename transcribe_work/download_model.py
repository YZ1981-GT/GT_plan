# -*- coding: utf-8 -*-
"""Download faster-whisper-large-v3 files directly with curl (bypasses hub metadata issues)."""
import subprocess, sys, os, time

OUT_DIR = r"D:\java\GT_plan\transcribe_work\models\faster-whisper-large-v3"
os.makedirs(OUT_DIR, exist_ok=True)
BASE = "https://huggingface.co/Systran/faster-whisper-large-v3/resolve/main"
files = ["config.json", "preprocessor_config.json", "tokenizer.json", "vocabulary.json", "model.bin"]

for name in files:
    dest = os.path.join(OUT_DIR, name)
    if os.path.exists(dest) and os.path.getsize(dest) > 0:
        print(f"skip existing {name}", flush=True)
        continue
    url = f"{BASE}/{name}?download=true"
    print(f"downloading {name} ...", flush=True)
    t0 = time.time()
    r = subprocess.run(
        ["curl.exe", "-x", "http://127.0.0.1:7892", "-L", "--fail", "--retry", "5",
         "--retry-delay", "3", "--connect-timeout", "20",
         "--speed-time", "60", "--speed-limit", "10000",
         "-o", dest, url],
        capture_output=True, text=True,
    )
    if r.returncode != 0:
        print(f"FAILED {name}: {r.stderr[-500:]}", flush=True)
        sys.exit(1)
    size_mb = os.path.getsize(dest) / 1e6
    print(f"OK {name}: {size_mb:.1f} MB in {time.time()-t0:.0f}s", flush=True)

print("ALL FILES DOWNLOADED", flush=True)
