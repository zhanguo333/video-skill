"""Gather independently verifiable short-video evidence for the Codex skill."""

import argparse
import concurrent.futures
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

from media_text import choose_track, language_code, original_audio, parse_vtt, transcribe, untranslated_formats


class CommandFailure(ValueError):
    def __init__(self, program, diagnostic):
        self.no_output_frames = "No filtered frames for output stream" in diagnostic
        super().__init__(f"{program} failed: {diagnostic[-1300:]}")


def run(args, timeout=120):
    executable = shutil.which(str(args[0]))
    if not executable:
        raise ValueError(f"Missing executable: {args[0]}")
    try:
        process = subprocess.run([executable, *map(str, args[1:])], stdin=subprocess.DEVNULL,
                                 capture_output=True, encoding="utf-8", errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired:
        raise ValueError(f"{args[0]} timed out after {timeout} seconds.") from None
    if process.returncode:
        error = (process.stderr or process.stdout).strip()
        # CDN URLs can include long-lived or short-lived signatures.
        error = re.sub(r"https?://[^\s?]+\?\S+", "[media URL]", error)
        raise CommandFailure(args[0],error)
    return process


def ffmpeg(args, *, verbose=False, timeout=180):
    return run(["ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "info" if verbose else "error",
                "-y", *args], timeout)


def inspect(path):
    data = json.loads(run(["ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", path]).stdout)
    streams = data["streams"]
    video = next((s for s in streams if s["codec_type"] == "video" and not s["disposition"].get("attached_pic")), None)
    if not video:
        raise ValueError("Source has no video track.")
    audio = sorted((s for s in streams if s["codec_type"] == "audio"),
                   key=lambda s: -int(s["disposition"].get("default", 0)))
    duration = float(data["format"].get("duration") or video.get("duration") or 0)
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError("Source has no measurable duration.")
    return video, next(iter(audio), None), streams, duration


def normalize(source, target):
    video, audio, streams, duration = inspect(source)
    cmd = ["-i", source, "-map", f"0:{video['index']}"]
    if audio:
        cmd += ["-map", f"0:{audio['index']}"]
    if video["codec_name"] == "h264" and video.get("pix_fmt") in ("yuv420p", "yuvj420p"):
        cmd += ["-c:v", "copy"]
    else:
        cmd += ["-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                "-preset", "veryfast", "-crf", "20"]
    if audio:
        cmd += ["-c:a", "copy"] if audio["codec_name"] == "aac" else ["-c:a", "aac", "-b:a", "160k"]
    ffmpeg([*cmd, "-map_metadata", "-1", "-map_chapters", "-1", "-movflags", "+faststart", target],
           timeout=max(240, math.ceil(duration*6)))
    return streams, audio


def platform(url):
    parsed = urlsplit(url)
    if parsed.scheme != "https" or parsed.username or parsed.password or parsed.port not in (None, 443):
        raise ValueError("Use a public HTTPS TikTok, Instagram Reel or YouTube Shorts URL.")
    host, path = (parsed.hostname or "").lower(), parsed.path
    if host in {"vm.tiktok.com","vt.tiktok.com"} and re.fullmatch(r"/[\w-]+/?", path):
        return "TikTok"
    if host in {"www.tiktok.com","tiktok.com","m.tiktok.com"} and re.fullmatch(r"/(?:@[^/]+/video/\d+|t/[\w-]+|v/\d+\.html)/?", path):
        return "TikTok"
    if host in {"www.instagram.com","instagram.com","m.instagram.com"} and re.fullmatch(r"/(?:reel|reels|share/reel)/[\w-]+/?", path):
        return "Instagram Reels"
    if host in {"www.youtube.com","youtube.com","m.youtube.com"} and re.fullmatch(r"/shorts/[\w-]{11}/?", path):
        return "YouTube Shorts"
    raise ValueError("Expected a single TikTok video/share link, Instagram Reel, or YouTube Shorts URL.")


def downloader(explicit):
    root = Path(os.environ.get("CODEX_HOME") or Path.home()/".codex")/"skill-runtimes/short-video-breakdown"
    executable = explicit or next((p for p in (root/"Scripts/yt-dlp.exe",root/"bin/yt-dlp") if p.is_file()), "yt-dlp")
    return [executable, "--ignore-config", "--no-cache-dir", "--no-playlist", "--no-progress",
            "--socket-timeout", "18", "--retries", "2", "--extractor-retries", "1"]


def download(url, temp, language, executable):
    name = platform(url)
    cli = downloader(executable)
    # TikTok's extractor only populates its subtitle dictionary when asked for it.
    raw = run([*cli, "--simulate", "--write-subs", "--write-auto-subs", "-J", "--", url], timeout=150).stdout
    info = json.loads(raw)
    if info.get("entries") is not None or info.get("is_live") or info.get("_type") == "playlist":
        raise ValueError("The link does not resolve to a single recorded video.")
    # Reuse the extraction for downloads; the temporary JSON can contain signed URLs.
    details = temp / "resolved.json"
    details.write_text(raw, encoding="utf-8")
    cached = [*cli, "--load-info-json", details]
    formats = "bv*[height<=1920]+ba/b[height<=1920]/bv*+ba/b/bv"
    original = language or original_audio(info)
    if original and re.fullmatch(r"[a-zA-Z0-9-]+", original):
        # A default dubbed track may otherwise outrank the source language.
        formats = f"bv[height<=1920]+ba[language={original}]/b[language={original}]/" + formats
    run([*cached, "--abort-on-unavailable-fragments", "-f", formats, "--merge-output-format", "mkv",
         "-o", temp/"source.%(ext)s"], timeout=max(300, math.ceil(float(info.get("duration") or 60)*6)))
    paths = [p for p in temp.glob("source.*") if p.is_file() and len(p.suffixes)==1 and p.suffix not in {".part",".ytdl"}]
    if len(paths) != 1:
        raise ValueError("Download did not produce a single complete media file.")
    result = {"kind":name, "url":url, "title":info.get("title") or str(info.get("id") or name),
              "id":str(info.get("id") or ""), "author":info.get("uploader") or info.get("creator")}
    return paths[0], result, info


def fetch_subs(info, track, temp, executable, duration):
    key, group, code = track
    origin = "platform_auto" if group == "automatic_captions" else "platform"
    # Filter the formats themselves too: one language key can contain translated URLs.
    details = temp / "selected-captions.json"
    selected = {**info,"subtitles":{},"automatic_captions":{}}
    selected[group][key] = untranslated_formats(info[group][key])
    selected.pop("requested_subtitles", None)
    details.write_text(json.dumps(selected,ensure_ascii=False),encoding="utf-8")
    try:
        run([*downloader(executable),"--load-info-json",details,"--skip-download",
             "--write-auto-subs" if group == "automatic_captions" else "--write-subs",
             "--sub-langs",re.escape(key),"--sub-format","vtt/srt/best","--convert-subs","vtt",
             "-o",temp/"captions.%(ext)s"],timeout=120)
        vtt = next(temp.glob("captions.*.vtt"),None)
        if not vtt:
            raise ValueError("Selected platform subtitles could not be converted to WebVTT.")
        segments = parse_vtt(vtt,duration)
        return {"source":origin,"language":code,"status":"completed" if segments else "empty","segments":segments}
    except (OSError,ValueError) as exc:
        return empty_track("failed",source=origin,detail=str(exc))


def embedded_text(source, streams, audio, language, temp):
    lang = language_code(language or ((audio or {}).get("tags") or {}).get("language"))
    for stream in streams:
        if stream["codec_type"] != "subtitle" or stream["disposition"].get("forced"):
            continue
        tags = stream.get("tags") or {}
        code = language_code(tags.get("language"))
        if (not lang or code != lang) and not (not lang and stream["disposition"].get("original")):
            continue
        if stream["codec_name"] not in ("mov_text","webvtt","srt","subrip","ass","ssa","text"):
            continue
        dest = temp/"embedded.vtt"
        ffmpeg(["-i", source, "-map", f"0:{stream['index']}", "-c:s", "webvtt", dest])
        return dest, code or None, "embedded"
    return None


def cut_times(media, duration):
    logs = ffmpeg(["-i", media, "-map", "0:v:0", "-an", "-vf", "scale=320:-2,scdet=t=10",
                   "-f", "null", "-"], verbose=True, timeout=max(120, math.ceil(duration*2))).stderr
    return sorted({float(s) for s in re.findall(r"lavfi\.scd\.time:\s*([\d.]+)", logs) if 0 < float(s) < duration})


def sample_times(duration, cuts, frame_step):
    last = max(0, duration-frame_step)
    wanted = {0, last}
    wanted.update(x/2 for x in range(4, math.ceil(last*2), 4))
    for a, b in zip([0, *cuts], [*cuts, duration]):
        wanted.add((a+b)/2)
    for cut in cuts:
        wanted.update((cut-frame_step, cut+frame_step))
    return sorted({round(max(0, min(t, last)), 4) for t in wanted})


def extract_frames(folder, times):
    target = folder/"frames"
    target.mkdir(exist_ok=True)
    def extract(t):
        relative = f"frames/{round(t*1000000):012d}.jpg"
        try:
            stderr = ffmpeg(["-ss",f"{t:.6f}","-copyts","-i", folder/"media.mp4","-an","-frames:v","1",
                             "-vf","showinfo,scale=w='min(800,iw)':h=-2","-fps_mode","passthrough",
                             "-pix_fmt","yuvj420p","-q:v","3","-threads","1",folder/relative],verbose=True).stderr
        except CommandFailure as exc:
            if exc.no_output_frames and t > 0:
                return None
            raise
        first = re.search(r"\bn:\s*0\s+pts:.*?pts_time:\s*([0-9.eE+-]+)",stderr)
        if not (folder/relative).is_file() or not first:
            return None  # A seek into a VFR file's final held frame may be past the last packet.
        return {"time":round(float(first.group(1)), 6), "path":relative}
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        found = [f for f in pool.map(extract,times) if f]
    return found


def contact_sheets(folder, frames):
    sheets = []
    font = "font=sans-serif"
    if os.name == "nt":
        windows_font = Path(os.environ.get("WINDIR","C:/Windows"))/"Fonts/arial.ttf"
        if windows_font.is_file():
            font = "fontfile=" + windows_font.as_posix().replace(":", r"\\:")
    for start in range(0, len(frames), 9):
        batch = frames[start:start+9]
        args, filters = [], []
        for i, frame in enumerate(batch):
            args += ["-i", folder/frame["path"]]
            stamp = f"{frame['time']:.3f} s"
            filters.append(f"[{i}:v]scale=220:240:force_original_aspect_ratio=decrease,"
                           f"pad=224:272:(ow-iw)/2:(240-ih)/2:color=0x171717,"
                           f"drawtext={font}:text='{stamp}':fontcolor=white:fontsize=17:x=8:y=247[v{i}]")
        if len(batch) > 1:
            layout = "|".join(f"{i%3*224}_{i//3*272}" for i in range(len(batch)))
            filters.append("".join(f"[v{i}]" for i in range(len(batch)))+
                           f"xstack=inputs={len(batch)}:layout={layout}:fill=black[out]")
        out = f"sheets/sheet-{start//9+1:03d}.jpg"
        (folder/"sheets").mkdir(exist_ok=True)
        ffmpeg([*args,"-filter_complex_threads","1","-filter_complex",";".join(filters),
                "-map","[out]" if len(batch)>1 else "[v0]","-frames:v","1","-q:v","3",folder/out])
        sheets.append(out)
    return sheets


def make_visual(folder, duration, video):
    media = folder/"media.mp4"
    cuts = cut_times(media, duration)
    rate = video.get("avg_frame_rate", "0/1").split("/")
    step = int(rate[1])/int(rate[0]) if len(rate)==2 and int(rate[0]) and int(rate[1]) else 1/30
    visual_length = min(duration,float(video.get("duration") or duration))
    frames = extract_frames(folder, sample_times(visual_length, cuts, step))
    if not frames:
        raise ValueError("Could not decode any frames from the downloaded video.")
    by_pts = {f["time"]:f for f in frames}
    frames = [by_pts[t] for t in sorted(by_pts)]
    return {"cuts":cuts, "frames":frames, "sheets":contact_sheets(folder, frames)}


def empty_track(status, *, source=None, detail=None):
    track = {"status":status,"source":source,"language":None,"segments":[]}
    if detail:
        track["detail"] = detail
    return track


def prepare(args, folder, temp):
    source = args.source
    remote = None
    if re.match(r"^[A-Za-z][\w+.-]*://", source):
        path, info, remote = download(source,temp,args.language,args.yt_dlp)
    else:
        path = Path(source).expanduser().resolve()
        if not path.is_file():
            raise ValueError("Local video file does not exist.")
        info = {"kind":"local", "title":path.stem, "id":None, "url":None}
    media = folder/"media.mp4"
    streams, input_audio = normalize(path, media)
    video, audio, _, duration = inspect(media)
    audio_language = args.language or original_audio(remote or {}) or language_code(
        ((input_audio or {}).get("tags") or {}).get("language"))
    track = choose_track(remote or {},audio_language)
    captions = fetch_subs(remote,track,temp,args.yt_dlp,duration) if track else empty_track("unavailable")
    if not captions["segments"]:
        try:
            embedded = embedded_text(path,streams,input_audio,audio_language,temp)
            if embedded:
                vtt, lang, origin = embedded
                segments = parse_vtt(vtt, duration)
                captions = {"source":origin,"language":lang,"status":"completed" if segments else "empty","segments":segments}
        except (OSError, ValueError) as exc:
            captions = empty_track("failed",source="embedded",detail=str(exc))
    asr = empty_track("no_audio" if audio is None else "skipped", source="local_asr")
    if audio and (args.asr == "always" or args.asr == "auto" and not captions["segments"]):
        asr = transcribe(media,duration,args.asr_python,args.model,args.language)
        # An unmarked subtitle in a single language may still be a translation. When
        # metadata cannot identify the source language, use the actual audio to choose.
        if remote and not track and not captions["segments"] and asr["language"]:
            track = choose_track(remote,asr["language"])
            if track:
                captions = fetch_subs(remote,track,temp,args.yt_dlp,duration)
    visual = make_visual(folder, duration, video)
    return {"source":info, "media":{"path":"media.mp4","duration":duration,"has_audio":audio is not None},
            "captions":captions,"asr":asr,"visual":visual}


@contextmanager
def lock(folder):
    path = folder/".prepare.lock"
    try:
        handle = path.open("x", encoding="utf-8")
    except FileExistsError:
        raise ValueError(f"Another preparation is using {folder}. Choose a new --out directory.") from None
    try:
        with handle:
            yield
    finally:
        path.unlink(missing_ok=True)


def write_json(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf-8")
    tmp.replace(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source",nargs="?")
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--language",help="Known original audio language, e.g. en (not report language)")
    parser.add_argument("--asr",choices=["auto","always","off"],default="auto")
    parser.add_argument("--asr-python",help="Python executable that can import faster_whisper")
    parser.add_argument("--yt-dlp",help="Override the yt-dlp executable for link input")
    parser.add_argument("--model",help="Local faster-whisper CTranslate2 model directory")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--frames",nargs="+",type=float,help="Add full frames at these seconds to existing evidence")
    mode.add_argument("--transcribe",action="store_true",help="Add/retry ASR in an existing run")
    mode.add_argument("--audio",nargs=2,type=float,metavar=("START","END"),help="Extract a WAV for audio review")
    args = parser.parse_args()
    if bool(args.source) == bool(args.frames or args.transcribe or args.audio):
        parser.error("provide a SOURCE for a fresh run, or one evidence refinement option for an existing run")
    folder = args.out.expanduser().resolve()
    if args.source:
        folder.mkdir(parents=True, exist_ok=True)
    if not folder.is_dir():
        raise ValueError("Evidence directory does not exist.")
    with lock(folder):
        manifest = folder/"evidence.json"
        if args.source:
            if any(p.name != ".prepare.lock" for p in folder.iterdir()):
                raise ValueError("For a fresh run, --out must be new or empty.")
            with tempfile.TemporaryDirectory(dir=folder) as staging, tempfile.TemporaryDirectory(dir=folder) as raw:
                stage = Path(staging)
                data = prepare(args, stage, Path(raw))
                for child in stage.iterdir():
                    child.rename(folder/child.name)
                write_json(manifest, data)
        else:
            data = json.loads(manifest.read_text(encoding="utf-8"))
            duration = data["media"]["duration"]
            if args.transcribe:
                if data["media"]["has_audio"]:
                    data["asr"] = transcribe(folder/"media.mp4",duration,args.asr_python,args.model,args.language)
            elif args.frames:
                if any(not math.isfinite(t) or t < 0 or t >= duration for t in args.frames):
                    raise ValueError("Frame times must fall inside the media duration.")
                more = extract_frames(folder,sorted(set(args.frames)))
                if not more:
                    raise ValueError("No frame available at the requested times. Try an earlier timestamp.")
                merged = {f["time"]:f for f in [*data["visual"]["frames"],*more]}
                frames = [merged[t] for t in sorted(merged)]
                data["visual"].update(frames=frames,sheets=contact_sheets(folder,frames))
            elif args.audio:
                start, end = args.audio
                if not (0 <= start < end <= duration and data["media"]["has_audio"]):
                    raise ValueError("Audio review requires an audio track and 0 <= START < END <= duration.")
                name = f"audio-{start:.3f}-{end:.3f}.wav"
                ffmpeg(["-ss",str(start),"-i",folder/"media.mp4","-t",str(end-start),"-vn",
                        "-ac","1","-ar","16000","-c:a","pcm_s16le",folder/name])
                print(folder/name)
                return
            write_json(manifest, data)
        print(manifest)
        if data["asr"]["status"] == "failed":
            print("Offline ASR failed: " + data["asr"]["detail"],file=sys.stderr)


if __name__ == "__main__":
    try:
        main()
    except (OSError,ValueError) as error:
        print(str(error),file=sys.stderr)
        sys.exit(1)
