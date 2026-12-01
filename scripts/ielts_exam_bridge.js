// Companion for the local IELTS four-skill workspace. Each section uses its existing attempt store.
window.createCetIeltsRound = function ({loadMaterial, openAttempt, currentAttempts, tab, notice}) {
  const $ = id => document.getElementById(id);
  const query = new URLSearchParams(location.search);
  const paper = query.get('paper');
  const skill = query.get('skill');
  const tasks = [['L', 'listening', '听力'], ['R', 'reading', '阅读'], ['W1', 'w1', '写作 Task 1'],
                 ['W2', 'w2', '写作 Task 2'], ['S', 'speaking', '口语']];
  let full = false;
  let cycle = '';
  let panel;
  const records = () => currentAttempts().filter(a => a.cycle_id === cycle && a.material_id === paper);
  const remaining = () => tasks.find(([, task]) => !records().some(a => a.task === task && a.status === 'submitted'));

  function status(message) {
    if (!panel) {
      panel = document.createElement('p');
      panel.className = 'u-tag';
      panel.setAttribute('role', 'status');
      $('uMaterial').closest('.u-card').prepend(panel);
    }
    panel.textContent = message;
  }

  function lockSelection(locked) {
    for (const id of ['uMaterial','uSkill','uMode','uLimit','uWritingPair','uCycle','uNewCycle']) $(id).disabled = locked;
  }

  async function step(recover = false) {
    const next = remaining();
    if (!next) {
      status('整卷已完成 · 听力、阅读、两篇写作和口语均已交卷。可在作品档案中查看分项结果。');
      full = false;
      lockSelection(false);
      $('uStart').textContent = '开始本次练习';
      $('uStart').hidden = false;
      return;
    }
    $('uMaterial').value = paper;
    $('uSkill').value = next[0];
    $('uMode').value = 'exam';
    $('uCycle').value = cycle;
    $('uWritingPair').checked = true;
    await loadMaterial();
    const draft = records().find(a => a.task === next[1] && a.status === 'draft');
    const num = tasks.indexOf(next) + 1;
    status('整卷作答 · '+num+' / 5 · '+next[2]+'。两篇写作共用 60 分钟，口语可稍后完成。');
    $('uStart').textContent = draft ? '继续本部分' : '开始'+next[2];
    $('uSession').hidden = true;
    $('uStart').hidden = false;
    if (draft && recover) {
      await openAttempt(draft.id);
      $('uStart').hidden = true;
    }
  }

  return {
    async prepare(materials) {
      if (!paper || !materials.some(m => m.id === paper) || !['full', ...tasks.map(t => t[0])].includes(skill)) return;
      $('uMaterial').value = paper;
      tab('practice');
      if (skill !== 'full') {
        $('uSkill').value = skill;
        $('uMode').value = 'practice';
        await loadMaterial();
        notice('已打开所选试卷和科目。点击「开始本次练习」后计时。');
        return;
      }
      full = true;
      const prefix = '整卷 '+paper+' / ';
      const previous = currentAttempts().filter(a => a.material_id === paper && a.cycle_id?.startsWith(prefix));
      const last = previous.sort((a,b)=>String(b.created_at).localeCompare(String(a.created_at)))[0];
      cycle = last?.cycle_id || '';
      if (!cycle || !remaining()) cycle = prefix + crypto.randomUUID();
      lockSelection(true);
      await step(true);
      notice('本轮四项作答保存在同一份学习档案。重新从这套卷进入可继续未完成的部分。');
    },
    async start(startSession) {
      if (!full) return startSession();
      const next = remaining();
      if (!next) return;
      const draft = records().find(a => a.task === next[1] && a.status === 'draft');
      if (draft) await openAttempt(draft.id);
      else {
        // Recover the original shared writing deadline if the tab closed between the two writing tasks.
        const w1 = next[0] === 'W2' && records().find(a => a.task === 'w1' && a.status === 'submitted');
        await startSession(w1 ? {skipReserve:true, pair:{writing_pair:true, pair_id:w1.conditions.pair_id,
          pair_started_at:w1.conditions.pair_started_at}, deadline_at:w1.deadline_at} : {skipReserve:records().length > 0});
      }
      if (!$('uSession').hidden) $('uStart').hidden = true;
    },
    holdsResults(a) { return full && a.cycle_id === cycle && a.material_id === paper && !!remaining(); },
    async submitted(a) {
      if (!full || a.cycle_id !== cycle || a.material_id !== paper) return;
      if (a.task === 'w1' && a.conditions.writing_pair) {
        status('整卷作答 · 4 / 5 · 写作 Task 2。继续使用 Task 1 开始时的计时。');
        return;
      }
      await step();
      if (full) notice('本部分已提交。可以开始下一部分。');
    }
  };
};
