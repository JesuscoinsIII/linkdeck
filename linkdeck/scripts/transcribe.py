"""transcribe.py FILE: print the speech in an audio file as one line of text.

Run with an interpreter that has faster-whisper installed (LINKDECK_VOICE_PYTHON).
"""
import os
import subprocess
import sys
import tempfile
import wave

import numpy as np
from faster_whisper import WhisperModel

src = sys.argv[1]
with tempfile.TemporaryDirectory() as d:
    wav = os.path.join(d, "a.wav")
    r = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", src,
                        "-ac", "1", "-ar", "16000", wav], capture_output=True, timeout=120)
    if r.returncode != 0 or not os.path.exists(wav):
        sys.exit("could not read the recording")
    # hand the samples over directly, so the library's own audio decoder is not needed
    with wave.open(wav, "rb") as w:
        audio = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0

model = WhisperModel(os.environ.get("LINKDECK_VOICE_MODEL", "base.en"), device="cpu", compute_type="int8", cpu_threads=4)
segments, _info = model.transcribe(audio, language="en", vad_filter=True, beam_size=5)
print(" ".join(s.text.strip() for s in segments).strip().replace("\n", " "))
