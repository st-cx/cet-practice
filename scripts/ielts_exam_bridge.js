// Companion for the local IELTS four-skill workspace. Each section uses its existing attempt store.
window.createCetIeltsRound = function ({loadMaterial, openAttempt, currentAttempts, tab, notice}) {
  const $ = id => document.getElementById(id);
  const query = new URLSearchParams(location.search);
  let paper = query.get('paper');
  let skill = query.get('skill');
  const tasks = [['L', 'listening', '听力'], ['R', 'reading', '阅读'], ['W1', 'w1', '写作 Task 1'],
                 ['W2', 'w2', '写作 Task 2'], ['S', 'speaking', '口语']];
  let full = false;
  let cycle = '';
  let panel;
  const records = () => currentAttempts().filter(a => a.cycle_id === cycle && a.material_id === paper);
  const remaining = () => tasks.find(([, task]) => !records().some(a => a.task === task && a.status === 'submitted'));

  function pendingRound(attempts) {
    return tasks.some(([,task])=>!attempts.some(a=>a.task===task && a.status==='submitted'));
  }

  function resultsLocked(a) {
    if(!a?.material_id)return false;
    const rounds=new Map();
    for(const row of currentAttempts().filter(row=>row.material_id===a.material_id)){
      if(row.id!==a.id && row.status==='draft' && ['exam','diagnostic'].includes(row.mode))return true;
      if(!String(row.cycle_id||'').startsWith('整卷 '+a.material_id+' / '))continue;
      if(!rounds.has(row.cycle_id))rounds.set(row.cycle_id,[]);
      rounds.get(row.cycle_id).push(row.id===a.id?a:row);
    }
    return Array.from(rounds.values()).some(pendingRound);
  }

  async function returnToWork(action,id,materials) {
    const unavailable=()=>notice('这条学习记录已变更，请返回雅思考试刷新学习档案。');
    const findButton=(selector,key)=>Array.from(document.querySelectorAll(selector)).find(b=>b.dataset[key]===id);
    if(action==='review'){
      const b=findButton('[data-review-complete]','reviewComplete');
      const source=b?.closest('.u-list-item')?.querySelector('[data-review-open]')?.dataset.reviewOpen;
      const a=currentAttempts().find(row=>row.id===source);
      if(!b||!a||resultsLocked(a))return unavailable();
      tab('reviews');
      b.click();
      b.closest('.u-list-item')?.scrollIntoView({block:'center'});
      return;
    }
    const a=currentAttempts().find(row=>row.id===id);
    if(!a)return unavailable();
    if(action==='round'){
      if(!a.material_id || !materials.some(m=>m.id===a.material_id) ||
         !String(a.cycle_id||'').startsWith('整卷 '+a.material_id+' / '))return unavailable();
      paper=a.material_id;skill='full';cycle=a.cycle_id;
      if(!remaining())return notice('这一轮整卷已完成，可从最近交卷打开作品。');
      full=true;tab('practice');lockSelection(true);await step(true);return;
    }
    if(action==='draft' && a.status==='draft'){
      if(String(a.cycle_id||'').startsWith('整卷 '+a.material_id+' / '))return returnToWork('round',id,materials);
      return openAttempt(a.id);
    }
    if(a.status!=='submitted'||resultsLocked(a))return unavailable();
    if(action==='result')return openAttempt(a.id);
    if(action==='feedback'){
      const b=findButton('[data-feedback-attempt]','feedbackAttempt');
      if(b){b.click();return;}
    }
    return unavailable();
  }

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
      if(query.has('entry'))return returnToWork(query.get('entry'),query.get('record'),materials);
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
    holdsResults(a) { return resultsLocked(a) || (full && a.cycle_id === cycle && a.material_id === paper && !!remaining()); },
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
