"""Attach paper selection and whole-paper rounds to a compatible local IELTS v9 web/app.js."""
import argparse
from pathlib import Path
import shutil
import tempfile

BEGIN = "/* CET IELTS bridge start */\n"
END = "/* CET IELTS bridge end */\n"
HOOKS = (
    ("async function connect() {", "const cetRound = window.createCetIeltsRound({loadMaterial,openAttempt,currentAttempts,tab,notice});\nasync function connect() {"),
    ("notice('学习档案已连接到本机。选择今天的任务，或先完成首次诊断。');",
     "notice('学习档案已连接到本机。选择今天的任务，或先完成首次诊断。');\n    await cetRound.prepare(S.materials);"),
    ("()=>busy('uStart',()=>startSession())", "()=>busy('uStart',()=>cetRound.start(startSession))"),
    ("const payload=readSession();payload.status=submit?'submitted':'draft';",
     "const payload={...readSession(),status:submit?'submitted':'draft'};"),
    ("if(result.grading)renderGrading(", "if(result.grading && !cetRound.holdsResults(payload))renderGrading("),
    ("if(a.status!=='draft' && a.grading)renderGrading(", "if(a.status!=='draft' && a.grading && !cetRound.holdsResults(a))renderGrading("),
    ("    return S.session;\n  } finally {S.saving=false;}", "    if(submit)await cetRound.submitted(payload);\n    return S.session;\n  } finally {S.saving=false;}"),
)


def install(path):
    original = path.read_text(encoding="utf-8")
    body = original
    if body.startswith(BEGIN):
        prefix, separator, body = body.partition(END)
        if not separator:
            raise ValueError("现有集成文件不完整")
    for before, after in HOOKS:
        if after in body: continue
        if body.count(before) != 1: raise ValueError("此雅思工作台版本与接入点不匹配")
        body = body.replace(before, after, 1)
    result = BEGIN + Path(__file__).with_name("ielts_exam_bridge.js").read_text(encoding="utf8") + "\n" + END + body
    if result == original: return
    backup = path.with_suffix(path.suffix + ".before-cet")
    if not backup.exists(): shutil.copy2(path, backup)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf8", dir=path.parent, delete=False) as f:
        f.write(result)
    Path(f.name).replace(path)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--app", type=Path, required=True)
    install(p.parse_args().app)
