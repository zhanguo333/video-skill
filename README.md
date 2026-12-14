# SeEat 视频模板与技能库

这里收录可复用的视频剪辑脚本、制作规范和 Agent Skill。按需要选择模板：

| 内容 | 用途 | 入口 |
|---|---|---|
| 做饭翻车混剪 | 九段失误画面与 Try 品牌转场 | [现有模板](#做饭翻车混剪模板)、[Skill](SKILL.md) |
| 菜名误读转真实菜图 | GTA/Lucia 镜头按菜名配图，每三道菜一条，使用新版尾卡 | [模板和 Skill](templates/menu-to-dish/README.md) |
| 短视频拆解 | 逐镜分析短视频，生成可播放的 HTML 报告 | [Skill](skills/short-video-breakdown/SKILL.md) |
| TikTok 对标账号调研 | 采集账号数据、筛选热门视频，保存原片链接与证据 | [Skill](skills/tiktok-benchmark-research/SKILL.md) |
| 对标原片到 SeEat 脚本 | 先逐镜还原原片，再单独改编成可拍的 SeEat 分镜 | [Skill](skills/seeat-video-adaptation/SKILL.md) |
| SeEat AI 视频制作 | 生成人物口播或剧情镜头，接入真实产品录屏与声音 | [Skill](skills/seeat-ai-video-production/SKILL.md) |

菜名转场可直接下载 [脚本包](https://github.com/zhanguo333/video-skill/releases/download/v2026.12.07-video-templates/seeat-gta-scripts.zip) 和 [媒体包](https://github.com/zhanguo333/video-skill/releases/download/v2026.12.07-video-templates/seeat-gta-media.zip)，解压到同一目录使用。源码和完整依赖说明见 [模板文档](templates/menu-to-dish/README.md)。

## 做饭翻车混剪模板

给剪辑师和 AI 助手共用的制作规范、提示词、品牌素材与批量导出脚本。目标是稳定制作竖屏做饭翻车短片，同时记录每条视频用了哪些原片。

## 一条成片的规格

- 9 段做饭或烘焙失误画面，每段后接 0.8 秒 `Try` 品牌转场，包括片尾。
- 1080×1920、30 fps、1104 帧、36.8 秒，MP4（H.264 + AAC）。
- 开头 3 秒内出现能看懂的失误或强烈反应。镜头保留动作、失误和结果。
- 保留现场原声；转场使用包内警报音。批量制作时，原片文件尽量不重复。

完整取舍标准见 [剪辑规范](docs/剪辑规范.md)，可复制的任务指令见 [制作提示词](docs/制作提示词.md)。`SKILL.md` 可供支持技能文件的 AI 助手读取。

## 同事如何采集新素材

按 [素材采集流程](docs/素材采集流程.md) 使用关键词生成候选，再把人工选中的公开视频链接下载到暂存区。查看抽帧和重复报告，确认保留的素材后导入自己的 Pixcall 视频文件夹。`scripts/collect_media.py`、`scripts/make_contact_sheet.py`、`scripts/audit_media.py` 分别负责检索与下载、预览、检查与导入；本仓库不包含采集的视频和个人 Pixcall 配置。

同事可以直接克隆仓库并在仓库目录运行下文命令。要让 Codex 把它识别为本地 Skill，可克隆到自己的技能目录：

```powershell
git clone https://github.com/zhanguo333/video-skill.git "$env:USERPROFILE\.codex\skills\seeat-video-montage"
```

已经在其他位置克隆的同事，也可以从那个目录直接运行脚本；更新时在克隆目录执行 `git pull`。每人自行配置 Pixcall 本地文件夹路径，API key 不放进仓库。

## 同事如何使用

1. 安装 FFmpeg，并确认终端能运行 `ffmpeg` 和 `ffprobe`；使用 Python 3.10 或更新版本。
2. 准备有使用权的原始视频。先人工或借助 AI 看完候选，确定每段失误的起点和结果。
3. 复制 [示例清单](examples/manifest.example.json)，填写每条视频的 9 个镜头。`file` 填原始文件名，`start` 填该文件中的起点秒数。
4. 先检查，再导出：

```powershell
python scripts/render_batch.py --manifest my-manifest.json --source-dir D:\素材\原片 --output-dir D:\素材\成片 --dry-run
python scripts/render_batch.py --manifest my-manifest.json --source-dir D:\素材\原片 --output-dir D:\素材\成片
```

脚本会生成 MP4、同名镜头时间轴 JSON 和 `batch-report.json`。报告会列出源文件总数、已用文件及未用文件数。导出后仍需人工观看每条成片，检查失误是否清楚、贴纸有无遮挡、音频是否正常。

## 清单规则

每条视频必须正好 9 个镜头，按播放顺序排列。每个镜头至少包含 `file`、`start` 和 `event`。`sticker_x`、`sticker_y` 可以选填，用来避开动作主体。`previously_used` 可记录以前成片用过的源文件；批量脚本会阻止这批视频内部重复，以及与该列表重复。

脚本不自动判断画面是否精彩。剪辑师负责选镜，脚本负责固定时长、画面和声音处理，以及复用检查。

## 仓库中的媒体

`assets/` 包含本模板使用的 SeEat 贴纸、Try 转场图和警报音。原始 Dailymotion 素材、参考成片及批量成片不纳入仓库。把视频放到 GitHub 之前，应先确认该视频和相关品牌素材的分享或使用条件；网页上能看到视频不等于有转载或广告使用授权。

本仓库尚未添加开源许可证。如果团队要公开发布或允许外部改编，先由素材和品牌权利方确定许可范围。
