#!/usr/bin/env python3
"""Render SeEat montages from a reviewed shot manifest. Requires FFmpeg."""

import argparse
import json
import re
import subprocess
from pathlib import Path

FRAMES = (99, 99, 99, 96, 93, 99, 102, 99, 102)
FPS = 30
SAMPLE_RATE = 48000
TRANSITION_FRAMES = 24
TOTAL_FRAMES = sum(FRAMES) + len(FRAMES) * TRANSITION_FRAMES
ROOT = Path(__file__).resolve().parent.parent


def run(args):
    return subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace")


def duration_of(path):
    result = run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(path)])
    if result.returncode or not result.stdout.strip():
        raise ValueError(f"无法读取视频时长：{path}\n{result.stderr}")
    return float(result.stdout.strip())


def audio_gain(path, start, seconds):
    result = run(["ffmpeg", "-hide_banner", "-nostats", "-ss", str(start), "-i", str(path), "-t", str(seconds), "-vn", "-af", "volumedetect", "-f", "null", "-"])
    match = re.search(r"mean_volume: ([-\d.inf]+) dB", result.stderr)
    if result.returncode or not match:
        raise ValueError(f"所选区间无法读取音轨：{path.name} @ {start}s")
    mean = float(match.group(1))
    if mean < -45:
        raise ValueError(f"所选区间几乎静音：{path.name} @ {start}s ({mean:.1f} dB)，请换镜头")
    return max(-12, min(16, -18 - mean)), mean


def source_file(source_dir, filename):
    if not isinstance(filename, str) or not filename.lower().endswith(".mp4") or Path(filename).name != filename:
        raise ValueError(f"file 必须是原片文件夹中的 MP4 文件名：{filename!r}")
    path = source_dir / filename
    if not path.is_file():
        raise ValueError(f"缺少原片：{path}")
    return path


def validate(data, source_dir):
    videos = data.get("videos")
    if not isinstance(videos, list) or not videos:
        raise ValueError("清单必须包含非空 videos 列表")
    previous = data.get("previously_used", [])
    if not isinstance(previous, list) or any(not isinstance(x, str) for x in previous):
        raise ValueError("previously_used 必须是文件名列表")
    used = set(previous)
    planned = []
    names = set()
    for video in videos:
        name = video.get("name")
        if not isinstance(name, str) or not name or Path(name).name != name or name.lower().endswith(".mp4"):
            raise ValueError("每条视频的 name 须为不带路径和扩展名的文件名")
        if name in names:
            raise ValueError(f"成片名称重复：{name}")
        names.add(name)
        shots = video.get("shots")
        if not isinstance(shots, list) or len(shots) != 9:
            raise ValueError(f"{name} 必须正好有 9 个镜头")
        checked = []
        for index, (shot, frames) in enumerate(zip(shots, FRAMES), 1):
            filename = shot.get("file")
            path = source_file(source_dir, filename)
            if filename in used:
                raise ValueError(f"源文件重复或以前用过：{filename}")
            used.add(filename)
            start = shot.get("start")
            if isinstance(start, bool) or not isinstance(start, (float, int)) or start < 0:
                raise ValueError(f"{name} 第 {index} 段的 start 无效")
            seconds = frames / FPS
            if start + seconds > duration_of(path) + 0.02:
                raise ValueError(f"{name} 第 {index} 段超出原片时长：{filename}")
            gain, mean = audio_gain(path, start, seconds)
            x = shot.get("sticker_x", 70 if index in (1, 4, 7) or index % 2 == 0 else 700)
            y = shot.get("sticker_y", 1510)
            if any(isinstance(v, bool) or not isinstance(v, int) for v in (x, y)) or not (0 <= x <= 780 and 0 <= y <= 1720):
                raise ValueError(f"{name} 第 {index} 段的贴纸坐标无效")
            checked.append({"path": path, "start": start, "event": shot.get("event", ""), "frames": frames, "gain": gain, "source_mean_db": mean, "x": x, "y": y})
        planned.append((name, checked))
    return planned, set(previous), used


def render(name, shots, assets_dir, output_dir):
    sticker = assets_dir / "seeat-sticker.png"
    transition = assets_dir / "seeat-transition-try.png"
    alarm = assets_dir / "transition-alarm-0800s.wav"
    for path in (sticker, transition, alarm):
        if not path.is_file():
            raise ValueError(f"缺少模板资产：{path}")
    inputs = []
    for shot in shots:
        inputs += ["-i", str(shot["path"])]
    inputs += ["-loop", "1", "-framerate", str(FPS), "-i", str(sticker)]
    inputs += ["-loop", "1", "-framerate", str(FPS), "-i", str(transition)]
    inputs += ["-i", str(alarm)]
    filters = [
        "[9:v]scale=300:200,format=rgba,split=9" + "".join(f"[s{i}]" for i in range(9)),
        "[10:v]scale=1080:1920:force_original_aspect_ratio=decrease,pad=1080:1920:(ow-iw)/2:(oh-ih)/2:black,format=yuv420p,trim=end_frame=24,setpts=PTS-STARTPTS,split=9" + "".join(f"[b{i}]" for i in range(9)),
        "[11:a]volume=-9dB,aresample=48000,aformat=channel_layouts=stereo,atrim=end_sample=38400,asetpts=PTS-STARTPTS,asplit=9" + "".join(f"[w{i}]" for i in range(9)),
    ]
    order, timeline, cursor = [], [], 0
    for i, shot in enumerate(shots):
        frames = shot["frames"]
        seconds = frames / FPS
        filters.append(f"[{i}:v]trim=start={shot['start']}:duration={seconds + .2},setpts=PTS-STARTPTS,fps=30,trim=end_frame={frames},setpts=PTS-STARTPTS,scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,setsar=1,format=yuv420p[v{i}]")
        filters.append(f"[v{i}][s{i}]overlay=x={shot['x']}:y={shot['y']}:shortest=1,format=yuv420p[ov{i}]")
        filters.append(f"[{i}:a]atrim=start={shot['start']}:duration={seconds},asetpts=PTS-STARTPTS,aresample=48000,aformat=channel_layouts=stereo,volume={shot['gain']:.2f}dB,alimiter=limit=0.84:level=0,afade=t=in:st=0:d=0.003,afade=t=out:st={seconds - .003:.3f}:d=0.003,apad,atrim=end_sample={frames * 1600},asetpts=PTS-STARTPTS[a{i}]")
        order.append(f"[ov{i}][a{i}][b{i}][w{i}]")
        timeline.append({"order": i + 1, "file": shot["path"].name, "source_start_s": shot["start"], "content_frames": frames, "output_content_frames": [cursor, cursor + frames], "event": shot["event"], "source_mean_db": round(shot["source_mean_db"], 1), "gain_db": round(shot["gain"], 1), "sticker_xy": [shot["x"], shot["y"]]})
        cursor += frames + TRANSITION_FRAMES
    assert cursor == TOTAL_FRAMES
    filters.append("".join(order) + "concat=n=18:v=1:a=1[vout][amix]")
    filters.append("[amix]apad,atrim=end_sample=1766400,asetpts=PTS-STARTPTS[aout]")
    output = output_dir / f"{name}.mp4"
    command = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", *inputs, "-filter_complex", ";".join(filters), "-map", "[vout]", "-map", "[aout]", "-t", "36.8", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-profile:v", "high", "-level:v", "4.2", "-pix_fmt", "yuv420p", "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709", "-color_range", "tv", "-r", "30", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2", "-movflags", "+faststart", str(output)]
    print(f"导出 {output.name}", flush=True)
    result = run(command)
    if result.returncode:
        raise RuntimeError(f"导出失败：{output.name}\n{result.stderr[-3000:]}")
    (output_dir / f"{name}.json").write_text(json.dumps(timeline, ensure_ascii=False, indent=2), encoding="utf-8")
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", required=True, type=Path)
    parser.add_argument("--source-dir", required=True, type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    parser.add_argument("--assets-dir", type=Path, default=ROOT / "assets")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    if not args.source_dir.is_dir():
        parser.error(f"原片文件夹不存在：{args.source_dir}")
    data = json.loads(args.manifest.read_text(encoding="utf-8"))
    planned, previous, used = validate(data, args.source_dir)
    all_source = {p.name for p in args.source_dir.glob("*.mp4")}
    unused = sorted(all_source - used)
    print(f"已检查 {len(planned)} 条视频、{sum(map(lambda item: len(item[1]), planned))} 个不重复镜头；源文件 {len(all_source)} 个，未用 {len(unused)} 个。")
    if args.dry_run:
        return
    args.output_dir.mkdir(parents=True, exist_ok=True)
    outputs = [render(name, shots, args.assets_dir, args.output_dir) for name, shots in planned]
    report = {"source_dir": str(args.source_dir.resolve()), "source_count": len(all_source), "previously_used_count": len(previous), "newly_used_count": sum(len(shots) for _, shots in planned), "unused_count": len(unused), "unused_files": unused, "outputs": [str(p) for p in outputs]}
    (args.output_dir / "batch-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"完成，报告：{args.output_dir / 'batch-report.json'}")


if __name__ == "__main__":
    main()
