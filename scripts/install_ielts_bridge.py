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


READING_HOOKS = (
    ("}\nfunction renderAttempts() {", "  window.cetReadingEvidence.grading($('uGradeResult'),S.session);\n}\nfunction renderAttempts() {"),
    ("}\nasync function addReview() {", "  window.cetReadingEvidence.list($('uReviews'),list,currentAttempts(),refresh);\n}\nasync function addReview() {"),
    ("    if(b.dataset.errorReview){", "    if(b.dataset.errorReview && S.session?.task==='reading'){await window.cetReadingEvidence.open(S.session.id,b.dataset.errorReview,refresh);return;}\n    if(b.dataset.errorReview){"),
)
SERVER_POINT = "        store = self.app.store\n        if self.command in ('GET', 'HEAD'):"
SERVER_REPLACEMENT = """        store = self.app.store
        reading = re.fullmatch(r'/api/attempts/([^/]+)/reading-evidence/([1-9]|[1-3][0-9]|40)', path)
        if reading:
            from cet_reading_review import dispatch
            return dispatch(self, reading[1], int(reading[2]))
        if self.command in ('GET', 'HEAD'):"""
BOOTSTRAP_POINT = "                return self.respond(store.bootstrap(self.app.public_settings()))"
BOOTSTRAP_REPLACEMENT = """                from cet_reading_review import visible_reviews
                return self.respond(visible_reviews(store.bootstrap(self.app.public_settings())))"""


def replace_file(path, result):
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf8", dir=path.parent, delete=False) as f:
        f.write(result)
    Path(f.name).replace(path)


def install(path, server=None):
    original = path.read_text(encoding="utf-8")
    body = original
    if body.startswith(BEGIN):
        prefix, separator, body = body.partition(END)
        if not separator:
            raise ValueError("现有集成文件不完整")
    server=server or path.parent.parent/"server.py"
    reading=server.is_file()
    if not reading and any(after in body for _, after in READING_HOOKS):
        raise ValueError("此作答页已接入阅读复盘，请用 --server 指定配套的 server.py")
    for before, after in HOOKS + (READING_HOOKS if reading else ()):
        if after in body: continue
        if body.count(before) != 1: raise ValueError("此雅思工作台版本与接入点不匹配")
        body = body.replace(before, after, 1)
    scripts=["ielts_exam_bridge.js"]+(["ielts_reading_review.js"] if reading else [])
    result = BEGIN + "\n".join(Path(__file__).with_name(n).read_text(encoding="utf8") for n in scripts) + "\n" + END + body
    if reading:
        server_body=server.read_text(encoding="utf8")
        patched=server_body
        for before,after in ((SERVER_POINT,SERVER_REPLACEMENT),(BOOTSTRAP_POINT,BOOTSTRAP_REPLACEMENT)):
            if after in patched: continue
            if patched.count(before)!=1: raise ValueError("雅思后端版本与阅读复盘不匹配")
            patched=patched.replace(before,after,1)
        plugin=server.with_name("cet_reading_review.py")
        content=Path(__file__).with_name("ielts_reading_review.py").read_text(encoding="utf8")
        if not plugin.exists() or plugin.read_text(encoding="utf8")!=content: replace_file(plugin,content)
        health_point = "            if path == '/api/health':"
        progress_hook = ("            if path == '/api/study-progress':\n"
                         "                from cet_study_progress import study_progress\n"
                         "                return self.respond(study_progress(store))\n" + health_point)
        if progress_hook not in patched:
            if patched.count(health_point) != 1:
                raise ValueError("雅思后端版本与学习档案不匹配")
            patched = patched.replace(health_point, progress_hook, 1)
        progress_module = server.with_name("cet_study_progress.py")
        progress_code = Path(__file__).with_name("ielts_study_progress.py").read_text(encoding="utf8")
        if not progress_module.exists() or progress_module.read_text(encoding="utf8") != progress_code:
            replace_file(progress_module, progress_code)
        if patched != server_body:
            backup=server.with_suffix(".py.before-reading")
            if not backup.exists(): shutil.copy2(server,backup)
            replace_file(server,patched)
    if result == original: return
    backup = path.with_suffix(path.suffix + ".before-cet")
    if not backup.exists(): shutil.copy2(path, backup)
    replace_file(path,result)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--app", type=Path, required=True)
    p.add_argument("--server", type=Path, help="Compatible IELTS v9 server.py (auto-detected next to web/)")
    args=p.parse_args()
    install(args.app,args.server)
