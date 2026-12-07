# 菜名误读 → 真实菜图转场模板

这套模板把 GTA/Lucia 风格的菜名字面误读镜头接到对应菜图。默认三道菜一条，每组 2.5 秒镜头 + 1.5 秒菜图，最后 4 秒为新版 SeEat 尾卡。输出 720×1280、30 fps 的 MP4。

## 获取媒体

脚本和配置在仓库中。媒体包（五个已加标题的 GTA 母版、十个 Lucia 镜头、39 张菜图、音乐和尾卡）在本仓库的 [Releases](https://github.com/zhanguo333/video-skill/releases/tag/v2026.12.07-video-templates) 中下载 [seeat-gta-media.zip](https://github.com/zhanguo333/video-skill/releases/download/v2026.12.07-video-templates/seeat-gta-media.zip)。将 ZIP 解压到本目录，确认得到 `media/` 文件夹。

## 运行

需要 Python 3、FFmpeg 和 ffprobe，均在 PATH 中可用。

```powershell
python make_videos.py --dry-run
python make_videos.py
```

Windows 也可双击 `run_all_windows.bat`。默认输出到本目录 `output/`；共生成 10 条 GTA 和 4 条 Lucia 视频。已有同名输出时需显式传入 `--overwrite`。

```powershell
python make_videos.py --series gta
python make_videos.py --series lucia
python make_videos.py --output-dir D:\成片
```

## 用自己的素材

编辑 `config.json` 的 `series.gta` 或 `series.lucia`。每道菜填写 `number`、`video`、`image` 和视频中的起点 `start`（独立镜头填 0）。路径相对本目录。新镜头应已包含菜名标题。脚本按列表顺序每三道菜分组，并自动处理最后不足三道的剩余素材。

**按菜名核对配对。** 包内 Lucia 37–46 对应菜图 30–39；Lucia 30–35 暂无对应菜图，36 是 Old Clothes 的旧版，使用 46 版。

完整操作流程也写在 [Skill](SKILL.md) 中。
