"""Validate a video breakdown and render a standalone, local HTML report."""

import argparse
import json
import math
import os
import subprocess
import sys
import tempfile
from html import escape
from pathlib import Path
from string import Template


ASSETS = Path(__file__).resolve().parents[1] / "assets"
SOURCES = {"platform": "平台字幕", "asr": "语音识别", "screen": "屏幕文案"}
BOUNDARY_TOLERANCE = 0.1  # Allow rounding at the head, tail and between scene boundaries.
EPSILON = 1e-6


class InvalidAnalysis(ValueError):
    pass


def require(condition, path, message):
    if not condition:
        raise InvalidAnalysis(f"{path} {message}")


def get(obj, key, path):
    require(isinstance(obj, dict) and key in obj, f"{path}.{key}", "缺少字段")
    return obj[key]


def string(value, path):
    require(isinstance(value, str) and value.strip(), path, "须为非空文本")
    return value


def number(value, path):
    require(type(value) in (int, float) and math.isfinite(value) and value >= 0, path,
            "须为有限的非负秒数")
    return value


def array(value, path, required=False):
    require(isinstance(value, list), path, "须为数组")
    require(not required or value, path, "须至少包含一项")
    return value


def choice(value, options, path):
    string(value, path)
    require(value in options, path, "须为 " + " / ".join(options))


def validate(data):
    string(get(data, "title", "analysis"), "title")
    duration = number(get(data, "duration", "analysis"), "duration")
    require(duration > 0, "duration", "须大于零")
    feedback = get(data, "feedback", "analysis")
    for field in ("summary", "diagnosis", "optimization", "understanding"):
        string(get(feedback, field, "feedback"), f"feedback.{field}")

    previous_time = 0
    for i, row in enumerate(array(get(data, "transcript", "analysis"), "transcript")):
        path = f"transcript[{i}]"
        time = number(get(row, "time", path), f"{path}.time")
        require(previous_time <= time < duration, path, "时间须递增或相同，并位于视频内")
        previous_time = time
        string(get(row, "content", path), f"{path}.content")
        choice(get(row, "source", path), SOURCES, f"{path}.source")

    scenes = array(get(data, "scenes", "analysis"), "scenes", required=True)
    chapter_lines = {}
    previous_end = 0
    for i, scene in enumerate(scenes):
        path = f"scenes[{i}]"
        sequence = get(scene, "sequence", path)
        require(type(sequence) is int and sequence == i + 1, f"{path}.sequence", "须从 1 起连续编号")
        for field in ("section", "title", "shot_type", "camera_type", "camera_angle",
                      "camera_motion", "visual_desc"):
            string(get(scene, field, path), f"{path}.{field}")
        sound = get(scene, "sound_desc", path)
        if sound is not None:
            string(sound, f"{path}.sound_desc")
        start = number(get(scene, "start", path), f"{path}.start")
        end = number(get(scene, "end", path), f"{path}.end")
        require(previous_end - EPSILON <= start <= previous_end + BOUNDARY_TOLERANCE + EPSILON,
                f"{path}.start", "须承接上一镜结束时间，首镜从零开始")
        require(start < end <= duration + EPSILON, f"{path}.end", "须晚于开始时间并在视频时长内")
        previous_end = end
        lines = chapter_lines.setdefault(scene["section"], [])
        previous_line_start = start
        for j, line in enumerate(array(get(scene, "scripts", path), f"{path}.scripts")):
            sub = f"{path}.scripts[{j}]"
            first = number(get(line, "start", sub), f"{sub}.start")
            last = number(get(line, "end", sub), f"{sub}.end")
            require(first + EPSILON >= previous_line_start and first < last <= end + EPSILON,
                    sub, "台词须按开始时间排序，且完整落在该分镜内")
            previous_line_start = first
            choice(get(line, "type", sub), ("speech", "lyrics"), f"{sub}.type")
            speaker = get(line, "speaker", sub)
            if speaker is not None:
                string(speaker, f"{sub}.speaker")
            lines.append(string(get(line, "content", sub), f"{sub}.content"))
    require(duration - previous_end <= BOUNDARY_TOLERANCE + EPSILON, "scenes", "最后一镜须覆盖到片尾")

    structure = get(data, "decomposition", "analysis")
    toc = array(get(structure, "toc", "decomposition"), "decomposition.toc", required=True)
    require(toc == list(chapter_lines), "decomposition.toc", "须与各章节在分镜中首次出现的顺序一致")
    chapters = array(get(structure, "breakdown", "decomposition"), "decomposition.breakdown")
    require(len(chapters) == len(toc), "decomposition.breakdown", "数量须与章节导航一致")
    for i, chapter in enumerate(chapters):
        path = f"decomposition.breakdown[{i}]"
        section = get(chapter, "section", path)
        require(section == toc[i], f"{path}.section", "须与章节导航一致")
        string(get(chapter, "analysis", path), f"{path}.analysis")
        reference = get(chapter, "reference", path)
        lines = chapter_lines[section]
        if not lines:
            require(reference is None, f"{path}.reference", "本章无可引用台词，应为 null")
            continue
        for quote in array(reference, f"{path}.reference", required=True):
            string(quote, f"{path}.reference")
            require(any(quote in line for line in lines), f"{path}.reference",
                    "须逐字引用同章节某条分镜台词")


def stamp(seconds, pad=False):
    minutes, remainder = divmod(math.floor(seconds), 60)
    return f"{minutes:02d}:{remainder:02d}" if pad else f"{minutes}:{remainder:02d}"


def seek_button(seconds, label):
    return (f'<button class="seek" type="button" data-time="{seconds}" '
            f'aria-label="跳至 {stamp(seconds, True)}">{label}</button>')


def transcript_panel(rows):
    used = dict.fromkeys(row["source"] for row in rows)
    legend = "".join(f'<span class="origin {key}">{SOURCES[key]}</span>' for key in used)
    chunks = [f'<p class="panel-note">文案来源<span class="legend">{legend}</span></p>',
              '<ol class="transcript">']
    for row in rows:
        source = row["source"]
        jump = seek_button(row["time"], stamp(row["time"], True))
        chunks.append(f'<li class="entry {source}" title="{SOURCES[source]}">{jump}'
                      f'<span><span class="sr">{SOURCES[source]}，</span>{escape(row["content"])}</span></li>')
    return "".join(chunks) + "</ol>"


def scene_panel(scenes):
    cards = []
    for scene in scenes:
        start, end = scene["start"], scene["end"]
        jump = seek_button(start, f"{stamp(start)} – {stamp(end)}")
        camera = (("景别", "shot_type"), ("设备／机位类型", "camera_type"),
                  ("拍摄角度", "camera_angle"), ("镜头运动", "camera_motion"))
        chips = "".join(f'<span class="chip" title="{label}"><span class="sr">{label}，</span>'
                        f'{escape(scene[key])}</span>' for label, key in camera)
        speech = "".join(f'<p>{escape(line["content"])}</p>' for line in scene["scripts"])
        dialogue = f'<div class="speech" aria-label="原声台词">{speech}</div>' if speech else ""
        sound = (f'<p class="description">声音：{escape(scene["sound_desc"])}</p>'
                 if scene["sound_desc"] else "")
        cards.append(f'<article class="card"><header class="scene-head">{jump}'
                     f'<h2>{escape(scene["title"])}</h2><span class="stage">{escape(scene["section"])}</span>'
                     f'</header><div class="chips">{chips}</div><p class="description">{escape(scene["visual_desc"])}</p>'
                     f'{sound}{dialogue}</article>')
    return "".join(cards)


def structure_panel(structure):
    chain = " <span class=\"arrow\" aria-hidden=\"true\">→</span> ".join(
        f'<span class="stage">{escape(section)}</span>' for section in structure["toc"])
    cards = [f'<div class="chain" aria-label="章节顺序">{chain}</div>']
    for chapter in structure["breakdown"]:
        quotes = "".join(f"<blockquote>{escape(text)}</blockquote>" for text in chapter["reference"] or [])
        cards.append(f'<article class="card chapter"><h2>{escape(chapter["section"])}</h2>{quotes}'
                     f'<p class="description">{escape(chapter["analysis"])}</p></article>')
    return "".join(cards)


def render(data):
    panels = []
    if data["transcript"]:
        panels.append(("script", "脚本文案", transcript_panel(data["transcript"])))
    panels.extend((("scenes", "分镜", scene_panel(data["scenes"])),
                   ("chapters", "内容结构", structure_panel(data["decomposition"]))))
    buttons, content = [], []
    for i, (key, label, panel) in enumerate(panels):
        selected = "true" if i == 0 else "false"
        hidden = "" if i == 0 else " hidden"
        buttons.append(f'<button type="button" role="tab" id="tab-{key}" aria-controls="panel-{key}" '
                       f'aria-selected="{selected}" tabindex="{0 if i == 0 else -1}">{label}</button>')
        content.append(f'<section class="panel" role="tabpanel" id="panel-{key}" '
                       f'aria-labelledby="tab-{key}" tabindex="0"{hidden}>{panel}</section>')
    template = Template((ASSETS / "report.html").read_text(encoding="utf-8"))
    return template.substitute(title=escape(data["title"]), duration=stamp(data["duration"], True),
                               counts=f'{len(data["scenes"])} 个分镜', tabs="".join(buttons),
                               panels="".join(content))


def check_media(run, duration):
    media = run / "media.mp4"
    require(media.is_file() and media.stat().st_size, str(media), "缺少可播放的原片")
    probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type:format=duration",
                            "-of", "json", str(media)], capture_output=True, timeout=30)
    require(probe.returncode == 0, "media.mp4", "无法读取媒体")
    info = json.loads(probe.stdout)
    require(any(s.get("codec_type") == "video" for s in info.get("streams", [])), "media.mp4", "缺少视频轨")
    actual = float(info["format"]["duration"])
    require(abs(actual - duration) <= BOUNDARY_TOLERANCE + EPSILON, "duration",
            f"与 media.mp4 实际时长 {actual:.3f} 秒不一致")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_dir", type=Path)
    run = parser.parse_args().run_dir.resolve()
    try:
        data = json.loads((run / "analysis.json").read_text(encoding="utf-8-sig"))
        validate(data)
        check_media(run, data["duration"])
        html = render(data)
        file = tempfile.NamedTemporaryFile("w", dir=run, suffix=".html.tmp", delete=False, encoding="utf-8")
        temp = Path(file.name)
        try:
            with file:
                file.write(html)
            os.replace(temp, run / "report.html")
        finally:
            temp.unlink(missing_ok=True)
        print(run / "report.html")
        return 0
    except (ValueError, KeyError, OSError, subprocess.TimeoutExpired) as exc:
        print(f"报告未生成：{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
