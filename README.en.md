# CET Practice · 英语研习室

[简体中文](./README.md) | **English**

Practice with **168 past English exam papers** on Windows or macOS. Work through a reading passage today, pick up where you left off tomorrow, then compare translations and retry missed questions. Your progress stays on your computer.

## Download and launch

This repository is a fork of [o-Sakurajimamai-o/cet-practice](https://github.com/o-Sakurajimamai-o/cet-practice). The links below point to [upstream v1.5.0](https://github.com/o-Sakurajimamai-o/cet-practice/releases/tag/v1.5.0), which matches the code here. **Choose one ZIP file.** The packaged app needs no separate Python or Node.js installation.

| Computer | CET listening included · WithAudio | No recordings · NoAudio |
| --- | --- | --- |
| Windows x64 | [Download · 787.6 MiB](https://github.com/o-Sakurajimamai-o/cet-practice/releases/download/v1.5.0/CET-Practice-v1.5.0-Windows-x64-WithAudio.zip) | [Download · 44.4 MiB](https://github.com/o-Sakurajimamai-o/cet-practice/releases/download/v1.5.0/CET-Practice-v1.5.0-Windows-x64-NoAudio.zip) |
| macOS 14+ · Apple silicon (M series) | [Download · 787.5 MiB](https://github.com/o-Sakurajimamai-o/cet-practice/releases/download/v1.5.0/CET-Practice-v1.5.0-macOS-arm64-WithAudio.zip) | [Download · 44.2 MiB](https://github.com/o-Sakurajimamai-o/cet-practice/releases/download/v1.5.0/CET-Practice-v1.5.0-macOS-arm64-NoAudio.zip) |
| macOS 14+ · Intel | [Download · 788.3 MiB](https://github.com/o-Sakurajimamai-o/cet-practice/releases/download/v1.5.0/CET-Practice-v1.5.0-macOS-x86_64-WithAudio.zip) | [Download · 45.1 MiB](https://github.com/o-Sakurajimamai-o/cet-practice/releases/download/v1.5.0/CET-Practice-v1.5.0-macOS-x86_64-NoAudio.zip) |

For postgraduate exams or reading practice, **NoAudio** is enough. It still includes listening questions, transcripts, and explanations. Extract the entire ZIP before launching.

- **Windows** — Double-click `CET-Practice.exe` to open the practice page in your browser. Run `Stop.bat` to quit.
- **Mac** — Drag `CET-Practice.app` to Applications and open it. To quit, use **四六级 → 退出四六级研习室** in the menu bar. Apple has not notarized the app. See [Mac instructions (Chinese)](docs/MACOS.md) for first launch.

> If you choose the [latest upstream release](https://github.com/o-Sakurajimamai-o/cet-practice/releases/latest), follow the launch instructions for that version. On Windows, v1.6.0 uses `英语研习室.exe` for the desktop app and `Start-Web.bat` for the browser version.

## Exam coverage

| Exam | Papers | Coverage |
| --- | ---: | --- |
| College English Test Band 4 (CET-4) | 46 | July 2020 to June 2026 |
| College English Test Band 6 (CET-6) | 76 | June 2015 to June 2026 |
| China’s postgraduate entrance exam (考研英语) | 46 | 12 unified papers from 1998–2009, plus 17 each for English I and English II from 2010–2026 |

- **CET papers** come from third-party reformatted PDFs. Some CET-4 sets share listening or reading material. Check the notes in the paper library. Original papers are available in the [v1.1.0 Optional-PDF pack](https://github.com/o-Sakurajimamai-o/cet-practice/releases/tag/v1.1.0).
- **Postgraduate questions and answer keys** come from LazyNote (懒笔记). The collection omits grammar and vocabulary for 1998–2001 and listening for 2002–2004. You can download full postgraduate PDFs from the practice page with an internet connection.

## Try a reading passage and revisit mistakes

The interface is in Chinese. The labels below match the controls in the app.

1. **Choose a paper.** In the paper library (试卷库), choose CET-6 (英语六级), open a paper and select the first close reading section (仔细阅读一). If you leave midway, click Continue (继续) in the library to resume.
2. **Check your answers.** After submitting, switch to bilingual view (中英对照) where a translation is available. Highlight unfamiliar words or sentences, bookmark a question, or write down why you missed it. For listening practice, click a droplet on the playback bar to jump to that passage.
3. **Retry missed questions.** Open **复习空间 → 错题本** (Review → Mistakes), filter for questions you have yet to master (只看未掌握), and choose a few to retry. Each attempt is saved separately. You can also see how often you highlighted a word under **我的标记** (My highlights).

**Scoring** — The app grades objective questions with an answer key. Questions without a key are unscored. Assess your own writing and translations against the reference material. Some answer keys come from third parties. When sources disagree, check the question bank report (题库报告) for review notes.

## Upgrades and backups

Export your records under **备份与恢复** (Backup and restore) before upgrading. On Windows, extract the new version to a fresh folder and import the backup. On Mac, quit the old app before replacing it. Your records live in `~/Library/Application Support/CET-Practice/data`. Share the original release link with classmates to keep your practice history private.

## Source and credits

The source repository excludes the question database, audio, and original PDFs. To build the app, you need Python 3.12.10, Node.js 22, and a clean seed database from the matching release. See the [build guide (Chinese)](docs/BUILD.md).

Exam questions, explanations, recordings, and PDFs belong to their respective rights holders. See the [rights notice](LICENSE-NOTICE.md) and [third-party notices](THIRD_PARTY_NOTICES.md).

Thanks to the upstream author and the [Linux Do community](https://linux.do/). Good luck with your exams! If CET Practice helps you study, consider starring the project.
