# 英语研习室 · CET Practice

在本机做四级、六级、考研英语和雅思。打开「学习安排」可以续做昨天的题、重测到期错题、练同题型的新篇目，或修改交过的作文和翻译。雅思四项接入本机的四项学习档案，可以接着上次的整卷、草稿或批改结果练习。

本 README 对应 `codex/cet-workbench-upgrade` 分支。四、六级可做整套与专项训练，考研题库涵盖英语一、英语二和早年统考卷，实际套数以导入的题库为准。

## 今天从哪里开始

1. 打开主导航「学习安排」，选「英语四级」「英语六级」或「考研英语」。准备考研时可再选英语一、英语二或早年统考。设一个每日独立作答目标（5、10、20 或 30 题），也可填目标日期。设置按考试和卷种保存在当前浏览器。
2. 有未交卷的练习，点「回到作答」接着做。第一次练，点「练一组新题 → 开始专项训练」。某题型近 30 天已有至少 3 道独立作答记录时，「换篇练薄弱题型」优先选正确率较低题型中尚未练过的一组真题。
3. 交卷后回到「学习安排」。当天同一道有参考答案的客观题只计一次，交卷前查看解析的题另外计数。「近 7 天独立练习」可打开最近交卷，「近 30 天分题型表现」列出各题型独立答对了多少题。
4. 在「到期复练」点「重做」后先独立答，再交卷。答错或看过解析的题可立即重做，独立答对后依次隔 **1 天、3 天、7 天**复测。提前答对会保留原定日期，再次答错或借助解析会重新开始。

### 考研按篇做，写作与翻译按题改

在「试卷库」选择考研卷别，或搜索「2024 英一」。打开一套卷的「专项测试」，勾选阅读理解，在「阅读范围」点要做的 Text，再按需勾选翻译或写作。确认自动判分和自评的题数后，点「开始或继续测试」。例如 2024 英一的 Text 2 加翻译为 5 道客观题、5 道翻译自评题，2024 英二的 Text 3 加翻译为 5 道客观题、1 道整篇翻译自评题。缺少参考答案的题会单列。

四级、六级和考研写译均可交卷后订正。在交卷页点「写作与翻译改稿」，选中具体题目，对照「交卷原稿」和本题参考文本，填写「我的二稿」和「修改理由」，点「保存二稿」。例如修改一处否定的范围，把原来误译的分句和改法写进理由。下次可从「学习安排 → 继续专项学习」订正原稿或回看二稿。原稿和本次成绩保留，二稿随学习记录备份。

## 雅思考试

从「学习安排 → 雅思四项」或「试卷库 → 雅思考试」进入。在「在线作答」选册次、卷号，再选「按整卷作答」或一项专项练习。整卷依次完成听力、阅读、写作 Task 1、写作 Task 2 和口语，两篇写作共用 60 分钟。听读各按 40 题核分，写作保留原稿，口语保留录音。

接入四项服务后，在「我的雅思学习」按自己上次做到的位置进入。

| 上次做到了哪里 | 本次怎么接着做 |
| --- | --- |
| 整套只交了听力，或单项中途保存了草稿 | 点「继续整卷」进入该轮下一项，或在对应草稿旁点「继续作答」。 |
| 想核对听力或阅读 | 在「最近交卷」点「查看交卷结果」。阅读可回到该题的原卷证据。 |
| 写作或口语已经交卷 | 点该条记录的「批改与修改」，接续这次提交对应的批改或修改。 |
| 想复练一道错题 | 在「错题复练」看复习日期，点「开始复练」回到那道题，记录证据和下一次复练。 |

同卷的限时任务进行中，可以继续作答，结果与错题复练在完成后开放。回到入口可点「刷新档案」更新记录。

「原书与录音」可以跳转到学术类原卷的各科题页，播放四段录音，做完再展开听读答案。页码按 PDF 指纹匹配。题页有裁切、缺页或答案存在争议的版本会显示提示。「官方资料」收录学术类和培训类分项样题、剑桥样卷包、在线模拟与出版目录。[IELTS 官方样题](https://ielts.org/take-a-test/preparation-resources/sample-test-questions) · [Cambridge English 备考资料](https://www.cambridgeenglish.org/exams-and-tests/ielts/preparation/)

### 接入自己的材料

官方页面在全新安装中即可打开。可下载附件保存在本机，公开仓库仅提供程序、页码索引与来源目录。先在项目根目录运行以下命令，可将更新命令交给自己的定时任务。

```shell
python scripts/refresh_ielts.py --output resources/ielts
python scripts/index_ielts_library.py --books "<剑桥书籍目录>" --output resources/ielts
```

索引器查找 `Cambridge_IELTS_XX.pdf`，按录音文件名里的实际 Test 和 Section 编号配套。默认搜索书籍目录的「音频」子目录，其他位置用 `--audio` 指定。需要 PyMuPDF，使用 FFprobe 验证音轨，有 FFmpeg 时会生成方便浏览器播放的 WMA 听力副本。启动工作台前将环境变量 `CET_IELTS_BOOKS` 指向同一个书籍目录。使用了 `--audio` 时，同步设置 `CET_IELTS_AUDIO`。可用 `CET_IELTS_LIBRARY` 自定义索引与官方缓存位置。

已有兼容的 IELTS 四项 v9 工作台时，给索引命令追加 `--engine "<雅思四项目录>"`，再执行 `python scripts/install_ielts_bridge.py --app "<雅思四项目录>/web/app.js"`。安装器检查接入点并保留原脚本备份。启动该服务，将 `CET_IELTS_ENGINE_ROOT` 设为其目录、`CET_IELTS_ENGINE_URL` 设为其本机 HTTP 地址，然后启动本工作台。在线作答使用原有雅思学习档案。未接入四项服务时仍可查原书、听录音和使用官方材料。

## 阅读证据与错因

四、六级交卷后，在做错的阅读题下点「阅读证据与错因」，也可从「复习空间 → 错题本」打开。仔细阅读会把题库解析中的英文定位对回本篇原文，展示当时所选项的解释。选词填空定位到该空所在的句子，段落匹配可比较答案段和自己选的段落。本机原卷能核对出唯一页码时，可直接跳到 PDF 对应页。

在「我的错因分析」选择这次实际遇到的问题，例如没认出同义改写、忽略限定或推断错误。可采用提示中的引文或自己从上下文摘一句，再写下当时为什么选错、下次如何判断。错因随每次作答保存，错题本可按错因筛选并重做，备份和恢复会保留这些记录。同一套卷的阅读正在严格模考时，交卷后才开放复盘。

剑桥雅思第 9、14、18 册共 12 套、36 篇、480 道阅读题，每题都有中文选答理由和具体易错点。交卷后，错题点「阅读证据与错因」，答对但没把握的题点「查看原卷证据」。打开即看到本机原卷的高亮行。跨页依据可分别点开，顺序不限的成组题可逐项核对。NOT GIVEN 题会讲清原文说到了哪里，以及题干额外增加了哪个条件。

错题可点「采用当前高亮原文」，选择自己的错因，写下下次如何判断，然后从「错题复练」按错因回看。整卷模考须完成本轮所有部分，同卷限时阅读须交卷后才能查证据。

为本地雅思四项服务生成阅读索引时，需要 PyMuPDF，扫描本还会用到本机的 Tesseract 英文识别。先按上方说明安装雅思接入脚本，再运行下面的命令，最后重启四项服务。索引和本机摘录都保存在个人材料目录。

```shell
python scripts/index_ielts_reading.py --engine "<雅思四项目录>" --cache "<个人缓存目录>" --output "<雅思四项目录>/assets/reading-evidence" --align-judgments
```

第 9 册 Test 1 第 21–26 题、Test 2 第 32–37 题、Test 3 第 1–8 题，本地题面与书末答案的判断词不同。`--align-judgments` 为这三组新作答增补相应的 TRUE / FALSE 写法，首次修改时备份原判分目录。程序会核验 PDF 和答案目录版本。仓库提供定位坐标与中文解析，原页图像和英文摘录由本地材料产生。

## 打开试卷后怎么用

| 想做什么 | 从哪里开始 |
| --- | --- |
| **完整模拟四、六级考试** | 试卷库中打开「全真模考」。四级限时 125 分钟、六级 130 分钟，依次进入写作、听力、阅读与翻译。交卷后开放解析，到点自动交卷。入口需要题目齐全且本机有该卷听力。 |
| **专练某一个题型** | 在一套卷的「专项测试」中勾选一个或多个题型。普通专项会记录首次查看解析的时间，交卷后可在「练习历史」核对。 |
| **给专项练习设硬性限时** | 在「专项测试」里勾选「严格模考」并设置分钟数。开考后锁定解析，关闭页面仍会计时。工作台服务在运行时到点自动交卷。 |
| **控制普通练习节奏** | 在作答页切换「正计时 / 倒计时」。普通倒计时可设置目标用时，到点提醒后可以继续答题。模考切换计时显示时仍按原定截止时间交卷。 |
| **写草稿、画重点** | 点作答页右下角的「草稿记录」，按本次作答和题型自动保存。选中文字可标成黄、蓝、粉三色，选中一个英文单词可加入「生词本」。 |
| **回看生词和听力错题** | 在「复习空间」从生词回到原题，或定位关联错题。打开听力错题后，已对齐的句子可单句播放或循环，也可播放整段录音。 |
| **逐句听写并重练错句** | 在有音频的试卷点「听力精听」，或从一道听力错题点「开始逐句听写」。选择篇目，听原声后输入英文，核对漏写、多写和写错的词。本轮结束可只重练错句。已对齐的句子可听写，其余篇目可按篇回听。 |
| **用真题练自己的生词** | 在四、六级「复习空间 → 生词本」点「真题例句填词」。可以先搜索缩小范围，练习会从标记所在的题目或材料里找同词例句。模考中的对应题型在交卷后可练。 |
| **12 天过一遍四级高频词** | 选「英语四级 → 复习空间 → 生词本 → 四级高频词 · 12 天」。每天 30 词，按中文释义默写，可继续未测词、重练错词，以及复测前一天和前三天的词。 |
| **在纸上作答** | 在试卷库打开「原卷与答题纸」。已配置的原卷可查看或下载，A4 练习答题纸可直接打印或另存为 PDF。 |

客观题按题库中的参考答案判分。写作和翻译可对照参考内容自评。

## 准备题库和音频

从原项目的发布页选择对应系统的便携包。Windows 选 `Windows-x64`，Apple 芯片 Mac 选 `macOS-arm64`，Intel Mac 选 `macOS-x86_64`。需要听力时选 `WithAudio`，仅练习题目和看解析可选 `NoAudio`。可先直接运行便携包体验原版。[原项目发布页](https://github.com/o-Sakurajimamai-o/cet-practice/releases/latest) · [Mac 使用说明](docs/MACOS.md)

运行本分支时，从解压的便携包取出公开题库 `seed/cet6.db`，复制到源码目录下的同名位置。需要听力时，同样取出 `resources/`，保留其中的目录结构。Windows 便携包内的资源可能位于 `_internal/`。四六级原 PDF 可按需准备对应的补充包。[原项目 PDF 补充包](https://github.com/o-Sakurajimamai-o/cet-practice/releases/tag/v1.1.0)

## 运行本分支

按构建说明准备 Python 3.12.10 和 Node.js 22。克隆后先按上节放好题库，再在源码根目录运行各系统的命令。[源码与打包说明](docs/BUILD.md)

```sh
git clone --branch codex/cet-workbench-upgrade https://github.com/st-cx/cet-practice.git
cd cet-practice
```

### Windows · PowerShell

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/requirements.txt
npm.cmd --prefix frontend ci
npm.cmd --prefix frontend run build
$env:CET6_SEED_DB = (Resolve-Path .\seed\cet6.db).Path
.\.venv\Scripts\python.exe -c "import mimetypes, uvicorn; mimetypes.add_type('text/javascript', '.js'); mimetypes.add_type('text/javascript', '.mjs'); uvicorn.run('app.main:app', app_dir='backend', host='127.0.0.1', port=8765)"
```

### macOS · 终端

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r backend/requirements.txt
npm --prefix frontend ci
npm --prefix frontend run build
export CET6_SEED_DB="$PWD/seed/cet6.db"
python -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8765
```

服务启动后用浏览器打开本地工作台。退出时回到启动终端，按 `Ctrl+C`。[打开本地工作台](http://127.0.0.1:8765)

## 配置资源与迁移记录

| 配置项 | 用途 |
| --- | --- |
| `CET6_SEED_DB` | 公开题库种子的路径，首次启动时导入题库。 |
| `CET6_DB_PATH` | 个人作答数据库的路径，默认是源码目录里的 `data/cet6.db`。 |
| `CET_RESOURCE_ROOT` | 音频及相关资料的目录，默认是 `resources/`。使用无音频版时可将 `CET_AUDIO_EDITION` 设为 `NoAudio`。 |
| `CET_PRINT_PAPERS` | 已整理的原卷 PDF 目录，默认是 `resources/print-papers/`。按试卷标识命名，例如 `cet4-2025-12-2.pdf`。 |
| `CET_LISTENING_TIMINGS` | 听力逐句时间索引目录，默认是 `resources/listening-timings/`。索引须与该套卷的音频匹配。 |

换电脑或升级旧工作台前，可在「备份与恢复」导出学习记录，再在新工作台导入。保持公开题库种子和个人作答数据库使用各自的文件。

12 天词卡的学习日和掌握情况保存在当前浏览器。换设备时，在词卡的「进度迁移与词表来源」导出和导入词卡进度。原离线版也可在「词表来源和用法」里导出已有标记。个人生词填词、听写的首答与重练统计按本轮显示。

需要为有音频的试卷生成时间索引时，可准备带 `faster-whisper` 的 Python 环境和本地 `faster-whisper-medium` 模型缓存。将 `CET_ALIGNMENT_PYTHON` 指向该环境的 Python，并将 `CET_ALIGNMENT_SCRIPT` 指向 `scripts/align_cet_listening.py`，即可从听力错题页发起本地对齐。[听力对齐脚本](scripts/align_cet_listening.py)

## 可借鉴的练习方式

- 整理其他册次的真题时，按第 9、14、18 册的方式核对题面、书末答案和原页依据，并记录校对差异。[ShepiTT 真题系统与校对记录](https://github.com/ShepiTT/CET_practice_questions)
- 练写作时保留首稿，每次重写明确一个修改理由，再用相同标准检查二稿。[Cambridge Write & Improve 的修订流程](https://help.writeandimprove.com/en/articles/1104439-how-can-write-improve-help-me-improve-my-english-writing)

## 项目来源与许可

本分支基于原作者的 CET Practice。感谢原项目贡献者和 Linux Do 社区。[上游仓库](https://github.com/o-Sakurajimamai-o/cet-practice) · [Linux Do 社区](https://linux.do/)

试题、音频、解析及 PDF 的权利归各自权利人。[权利与许可](LICENSE-NOTICE.md) · [第三方许可](THIRD_PARTY_NOTICES.md)

12 天词表按 2021–2025 年四级真题的跨卷词频筛选，音标与释义来自 CETVocabulary。筛选、重排后的 360 词数据使用 CC BY-NC-SA 4.0。[真题词频](https://github.com/yiyisheh/CET4-vocabulary) · [词典来源](https://github.com/exam-data/CETVocabulary) · [词表许可](https://creativecommons.org/licenses/by-nc-sa/4.0/)
