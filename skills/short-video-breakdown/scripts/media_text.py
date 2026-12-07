"""Recover original timed text from subtitles or a completely local Whisper model."""

import html
import json
import math
import os
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlsplit


def language_code(value):
    primary = (value or "").lower().split("-")[0].split("_")[0]
    return {"eng": "en", "zho": "zh", "chi": "zh", "jpn": "ja", "kor": "ko",
            "spa": "es", "fra": "fr", "fre": "fr", "deu": "de", "ger": "de",
            "por": "pt", "ita": "it", "rus": "ru", "ara": "ar", "hin": "hi",
            "ind": "id", "tha": "th", "vie": "vi", "und": ""}.get(primary, primary)


def untranslated_formats(formats):
    return [f for f in formats if "tlang" not in parse_qs(urlsplit(f.get("url") or "").query)]


def original_audio(info):
    for fmt in info.get("formats") or []:
        if fmt.get("language_preference") == 10 and fmt.get("language") and fmt.get("acodec") != "none":
            return fmt["language"]
    return info.get("language")


def choose_track(info, language=None):
    """Never pick a translated track just because it matches the chat language."""
    language = language_code(language or original_audio(info))
    choices = []
    for group in ("subtitles", "automatic_captions"):
        for key, formats in (info.get(group) or {}).items():
            if key in {"live_chat", "comments"} or not formats:
                continue
            usable = untranslated_formats(formats)
            if not usable:
                continue
            names = " ".join(f.get("name") or "" for f in usable).lower()
            original = key.endswith("-orig") or "(original)" in names
            code = language_code(key)
            if language and code != language:
                continue
            if language or original:
                choices.append((group == "automatic_captions", not original, key, group, code))
    if choices:
        _, _, key, group, code = min(choices)
        return key, group, code
    return None


STAMP = re.compile(r"(?:(\d+):)?(\d+):(\d{2})[.,](\d{1,3})")


def seconds(stamp):
    match = STAMP.fullmatch(stamp)
    if not match:
        raise ValueError("Unsupported subtitle timestamp: " + stamp)
    hour, minute, second, fraction = match.groups()
    return int(hour or 0)*3600 + int(minute)*60 + int(second) + int(fraction)/10**len(fraction)


def parse_vtt(path, duration):
    cues = []
    previous_lines, previous_end = [], -1
    # YouTube uses a single-space line as an empty row inside a rolling cue.
    for block in re.split(r"\n\n+", path.read_text(encoding="utf-8-sig").replace("\r", "").strip()):
        lines = block.splitlines()
        ix = next((i for i, line in enumerate(lines) if "-->" in line), None)
        if ix is None:
            continue
        left, right = lines[ix].split("-->", 1)
        start, end = seconds(left.strip()), seconds(right.strip().split()[0])
        content = [html.unescape(re.sub(r"<[^>]+>", "", line)).strip() for line in lines[ix+1:]]
        content = [line for line in content if line]
        if not content or start >= duration or end <= start:
            continue
        # Rolling captions often carry the previous displayed line into the new cue.
        new_lines = content
        rolling = (len(content) > 1 or len(previous_lines) > 1 or start < previous_end - 0.01
                   or end-start <= 0.05)
        if rolling and previous_lines and start <= previous_end + 0.03:
            for overlap in range(min(len(content), len(previous_lines)), 0, -1):
                if previous_lines[-overlap:] == content[:overlap]:
                    new_lines = content[overlap:]
                    break
        previous_lines, previous_end = content, end
        if new_lines:
            cues.append({"start": start, "end": min(end, duration), "text": " ".join(new_lines)})
        elif cues:
            cues[-1]["end"] = max(cues[-1]["end"], min(end, duration))
    return cues


def model_dir(explicit=None):
    if explicit:
        path = Path(explicit).expanduser()
        if (path / "model.bin").is_file():
            return path
        raise ValueError(f"Whisper model.bin missing in {path}")
    hub = Path(os.environ.get("HF_HUB_CACHE") or Path(os.environ.get("HF_HOME") or
               Path.home()/".cache"/"huggingface")/"hub")
    for name in ("small", "medium", "large-v3", "base", "tiny"):
        for model in sorted((hub/f"models--Systran--faster-whisper-{name}"/"snapshots").glob("*/model.bin")):
            if (model.parent/"tokenizer.json").is_file():
                return model.parent
    raise ValueError("No local faster-whisper model found; use --model <CTranslate2-model-directory>.")


def whisper_python(explicit=None):
    candidates = [explicit] if explicit else [sys.executable,
        Path.home()/"Documents/Video/.tools/openmontage/.venv/Scripts/python.exe"]
    for exe in candidates:
        if exe and Path(exe).is_file():
            check = subprocess.run([str(exe), "-c", "import faster_whisper"], capture_output=True, timeout=45)
            if check.returncode == 0:
                return str(exe)
    raise ValueError("faster-whisper cannot be imported; use --asr-python <python-executable>.")


def transcribe(media, duration, python=None, model=None, language=None):
    try:
        worker = [whisper_python(python), str(Path(__file__).resolve()), str(media), str(model_dir(model))]
        if language:
            worker.append(language_code(language))
        proc = subprocess.run(worker, encoding="utf-8", errors="replace", capture_output=True,
                              timeout=max(180, math.ceil(duration*8)), env=dict(os.environ, PYTHONIOENCODING="utf-8",
                              HF_HUB_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1"))
        if proc.returncode:
            raise ValueError(proc.stderr.strip().splitlines()[-1] if proc.stderr.strip() else "ASR worker failed.")
        track = json.loads(proc.stdout)
        for line in track["segments"]:
            line["end"] = min(line["end"], duration)
        track["segments"] = [s for s in track["segments"] if s["end"] > s["start"]]
        track["status"] = "completed" if track["segments"] else "no_speech_detected"
        return track
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        return {"source":"local_asr", "language":None, "status":"failed", "segments":[], "detail":str(exc)}


if __name__ == "__main__":
    from faster_whisper import WhisperModel
    engine = WhisperModel(sys.argv[2], device="cpu", compute_type="int8", local_files_only=True,
                          cpu_threads=min(4, os.cpu_count() or 1))
    segments, info = engine.transcribe(sys.argv[1], language=sys.argv[3] if len(sys.argv)>3 else None,
        vad_filter=True, word_timestamps=True, condition_on_previous_text=False)
    result = [{"start":s.start, "end":s.end, "text":s.text.strip(),
               "words":[{"start":w.start, "end":w.end, "text":w.word} for w in s.words or []]}
              for s in segments if s.text.strip()]
    print(json.dumps({"source":"local_asr", "language": info.language if result else None,
                      "segments":result}, ensure_ascii=False))
