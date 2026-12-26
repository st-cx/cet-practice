# 英语研习室 · CET Practice

**简体中文** | [English](./README.en.md)

在 Windows 或 Mac 上练习 **168 套四六级与考研英语真题**。今天做完一篇阅读，明天接着做。交卷后可以对照译文、重做错题，练习记录保存在本机。

## 下载和启动

本仓库 fork 自 [o-Sakurajimamai-o/cet-practice](https://github.com/o-Sakurajimamai-o/cet-practice)。下表直达与本仓库代码对应的 [上游 v1.5.0 发布包](https://github.com/o-Sakurajimamai-o/cet-practice/releases/tag/v1.5.0)。**只需下载一个 ZIP**，无需安装 Python 或 Node.js。

| 电脑 | 练四六级听力 · WithAudio | 不含音频 · NoAudio |
| --- | --- | --- |
| Windows x64 | [下载 · 787.6 MiB](https://github.com/o-Sakurajimamai-o/cet-practice/releases/download/v1.5.0/CET-Practice-v1.5.0-Windows-x64-WithAudio.zip) | [下载 · 44.4 MiB](https://github.com/o-Sakurajimamai-o/cet-practice/releases/download/v1.5.0/CET-Practice-v1.5.0-Windows-x64-NoAudio.zip) |
| macOS 14+ · Apple 芯片（M 系列） | [下载 · 787.5 MiB](https://github.com/o-Sakurajimamai-o/cet-practice/releases/download/v1.5.0/CET-Practice-v1.5.0-macOS-arm64-WithAudio.zip) | [下载 · 44.2 MiB](https://github.com/o-Sakurajimamai-o/cet-practice/releases/download/v1.5.0/CET-Practice-v1.5.0-macOS-arm64-NoAudio.zip) |
| macOS 14+ · Intel 芯片 | [下载 · 788.3 MiB](https://github.com/o-Sakurajimamai-o/cet-practice/releases/download/v1.5.0/CET-Practice-v1.5.0-macOS-x86_64-WithAudio.zip) | [下载 · 45.1 MiB](https://github.com/o-Sakurajimamai-o/cet-practice/releases/download/v1.5.0/CET-Practice-v1.5.0-macOS-x86_64-NoAudio.zip) |

只练考研或阅读，选 **NoAudio** 即可，听力题目、原文和解析都还在。下载后请完整解压。

- **Windows** 双击 `CET-Practice.exe`，浏览器会打开练习页。退出时运行 `Stop.bat`。
- **Mac** 把 `CET-Practice.app` 拖到「应用程序」并打开。退出时点菜单栏「四六级 → 退出四六级研习室」。应用尚未通过 Apple 公证，首次打开请看 [Mac 使用说明](docs/MACOS.md)。

> 如果下载的是 [上游最新版](https://github.com/o-Sakurajimamai-o/cet-practice/releases/latest)，请按该版本的发布说明启动。例如 v1.6.0 的 Windows 桌面版用 `英语研习室.exe`，浏览器版用 `Start-Web.bat`。

## 试卷范围

| 考试 | 套数 | 收录范围 |
| --- | ---: | --- |
| 四级 | 46 | 2020 年 7 月至 2026 年 6 月 |
| 六级 | 76 | 2015 年 6 月至 2026 年 6 月 |
| 考研英语 | 46 | 1998–2009 年统考 12 套，2010–2026 年英语一、英语二各 17 套 |

- **四六级** 根据第三方重排 PDF 整理。部分四级试卷共用听力或阅读，选卷时可查看提示。原卷另见 [v1.1.0 的 Optional-PDF 补充包](https://github.com/o-Sakurajimamai-o/cet-practice/releases/tag/v1.1.0)。
- **考研** 题目与参考答案来自懒笔记。1998–2001 年缺语法与词汇，2002–2004 年缺听力。考研整卷 PDF 可在练习页联网下载。

## 从第一篇阅读到错题重练

1. **选卷。** 在「试卷库」选六级，打开一套试卷，切到「仔细阅读一」。中途离开后，回到试卷库点「继续」即可接着做。
2. **核对。** 交卷后，有译文的文章可以切到「中英对照」。把看不懂的词句划出来，收藏题目或记下错因。练听力时，点击进度条上的水滴标记可跳到对应篇目。
3. **重做。** 打开「复习空间 → 错题本」，勾选「只看未掌握」，挑几道题重做。新记录会单独保存，原来的作答仍可回看。「我的标记」里还可以查看划词统计。

**哪些题会自动判分？** 有参考答案的客观题自动判分，缺少答案的题不计分，写作和翻译自行对照参考内容评估。第三方参考答案有时存在分歧，可在「题库报告」查看核对记录。

## 升级与备份

升级前先在「备份与恢复」导出记录。Windows 新版请解压到新目录，再导入备份。Mac 先退出旧版再替换应用，个人记录位于 `~/Library/Application Support/CET-Practice/data`。向同学推荐时，请分享原始发布页链接，避免把自己的练习记录一起发出去。

## 源码与致谢

源码仓库不含题库数据库、听力音频或原卷 PDF。自行构建需要 Python 3.12.10、Node.js 22 和对应版本的干净题库，具体步骤见 [构建说明](docs/BUILD.md)。

试题、解析、音频与 PDF 的权利归各自权利人所有。详见 [权利与许可说明](LICENSE-NOTICE.md) 和 [第三方许可](THIRD_PARTY_NOTICES.md)。

感谢上游作者和 [Linux Do 社区](https://linux.do/)。祝大家考出理想成绩！如果英语研习室帮到了你，欢迎给项目点个 Star。
