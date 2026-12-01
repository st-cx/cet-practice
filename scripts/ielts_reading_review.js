// Runs inside the IELTS workspace. Rendering uses text nodes for all personal notes and local OCR.
window.cetReadingEvidence = (() => {
  function el(tag,text) {
    const n=document.createElement(tag);
    if(text!=null)n.textContent=String(text);
    return n;
  }
  function field(parent,label,node) {
    const wrap=el('label',label); wrap.style.display='grid'; wrap.append(node); parent.append(wrap); return node;
  }
  function button(label,fn) {
    const b=el('button',label);b.type='button';b.className='u-btn secondary';b.addEventListener('click',fn);return b;
  }
  async function request(path,init) {
    const response=await fetch(path,init);
    const data=await response.json(); if(!response.ok)throw new Error(data.error||'无法读取阅读复盘'); return data;
  }
  async function open(attempt,no,refresh) {
    const path='/api/attempts/'+encodeURIComponent(attempt)+'/reading-evidence/'+Number(no);
    const d=await request(path), old=d.saved||{};
    const dialog=el('dialog'); dialog.setAttribute('aria-label','阅读证据与错因');
    Object.assign(dialog.style,{width:'min(720px,92vw)',maxHeight:'85vh',overflow:'auto',borderRadius:'14px',padding:'20px',boxSizing:'border-box'});
    dialog.append(el('h2','阅读证据与错因 · 第 '+no+' 题'),el('p',d.title+(d.passage?' · Passage '+d.passage:'')),
      el('p','当时作答　'+(d.choice||'未答')+'　　可接受答案　'+d.accepted.join(' / ')),el('p',d.diagnosis));
    const close=button('关闭阅读复盘',()=>dialog.close()); dialog.append(close);
    const anchor=d.anchor;
    if(anchor){
      const judgment=d.accepted.includes('NOT GIVEN');
      dialog.append(el('h3',anchor.kind==='checked'?(judgment?'已核对的相关上下文':'已核对的原文依据'):'原文检索线索'),
        el('p','原卷 PDF 第 '+anchor.page+' 页'),el('blockquote',anchor.quote),el('p',anchor.reason));
    }else dialog.append(el('p',d.passage?'已定位到本篇原卷。请对照题干，选出支持答案的原文。':'可查看本卷阅读原页。请找到题目所在篇目，选取自己的证据。'));
    const pages=field(dialog,'原卷 PDF 页码',el('select'));
    for(const p of d.pages){const opt=el('option','第 '+p.number+' 页');opt.value=p.number;pages.append(opt);}
    pages.value=String(old.source_page||anchor?.page||d.pages[0].number);
    const details=el('details');details.append(el('summary','展开原页图片和可复制文字'));
    const image=el('img');image.alt='所选原卷页';image.style.maxWidth='100%';
    const original=el('p');original.style.lineHeight='1.7';details.append(image,original);dialog.append(details);
    function showPage(){
      const p=d.pages.find(v=>String(v.number)===pages.value);
      original.textContent=p?.text||'本页以原卷图片为准。';
      if(p && details.open)image.src=p.image;
    }
    pages.onchange=showPage;details.ontoggle=showPage;showPage();
    const cause=field(dialog,'这次错在哪里',el('select'));
    cause.append(new Option('选择实际原因',''));for(const [k,v] of Object.entries(d.causes))cause.append(new Option(v,k));
    cause.value=old.cause_code||'';
    const quote=field(dialog,'我的原文证据',el('textarea'));quote.maxLength=1000;quote.value=old.evidence||'';
    if(anchor && anchor.quote.length<=1000)dialog.append(button('采用上面的原文',()=>{pages.value=String(anchor.page);quote.value=anchor.quote;showPage();}));
    const manual=el('input');manual.type='checkbox';manual.checked=old.evidence_mode==='transcribed';
    const check=el('label');check.append(manual,document.createTextNode(' 我已对照原页图片手录这句'));dialog.append(check);
    const note=field(dialog,'当时为什么这样选',el('textarea'));note.maxLength=1500;note.value=old.reading_note||(!old.cause_code&&old.cause)||'';
    const action=field(dialog,'下次怎么判断',el('textarea'));action.maxLength=500;action.value=old.correction||'';
    const status=el('p');status.setAttribute('role','status');
    let version=d.version;
    const submit=button('保存错因分析',async()=>{
      submit.disabled=true;
      try{
        const r=await request(path,{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({
          cause:cause.value,page:Number(pages.value),quote:quote.value,note:note.value,action:action.value,transcribed:manual.checked,version
        })});
        version=r.version;status.textContent='已保存到错题复练';await refresh();
      }catch(e){status.textContent=e.message;}finally{submit.disabled=false;}
    });
    const hide=async()=>{
      dialog.style.visibility='hidden';
      if(document.hidden)return;
      try{await request(path);if(!document.hidden)dialog.style.visibility='';}
      catch{dialog.close();}
    };
    dialog.append(submit,status);document.body.append(dialog);
    document.addEventListener('visibilitychange',hide);
    dialog.addEventListener('close',()=>{document.removeEventListener('visibilitychange',hide);dialog.remove();},{once:true});
    dialog.showModal();
  }
  function grading(container,a){
    if(a?.task!=='reading')return;
    for(const b of container.querySelectorAll('[data-error-review]'))b.textContent='阅读证据与错因';
  }
  function list(container,reviews,attempts,refresh) {
    if(!container.dataset.readingGuard){
      container.dataset.readingGuard='1';
      document.addEventListener('visibilitychange',async()=>{
        if(document.hidden){container.style.visibility='hidden';return;}
        try{await refresh();if(!document.hidden)container.style.visibility='';}
        catch{container.textContent='重新连接后可查看错题复练。';container.style.visibility='';}
      });
    }
    const reading=new Set(attempts.filter(a=>a.task==='reading').map(a=>a.id));
    const rows=Array.from(container.querySelectorAll('.u-list-item'));
    const counts=new Map();
    rows.forEach((row,i)=>{
      const r=reviews[i]; if(!r||!reading.has(r.attempt_id)||!/^\d+$/.test(String(r.question_number)))return;
      if(r.cause_code)counts.set(r.cause,(counts.get(r.cause)||0)+1);
      row.dataset.readingCause=r.cause||'';
      if(r.source_page)row.append(el('p','原卷 PDF 第 '+r.source_page+' 页 · '+(r.evidence_mode==='transcribed'?'按图手录':'摘录与本页文字相符')));
      row.querySelector('.u-row')?.append(button('打开阅读证据与错因',()=>open(r.attempt_id,r.question_number,refresh).catch(e=>{row.append(el('p',e.message));})));
    });
    if(counts.size){
      const filter=el('select');filter.append(new Option('全部错题',''));for(const [k,n] of counts)filter.append(new Option(k+'（'+n+'）',k));
      const label=el('label','按阅读错因筛选 ');label.append(filter);container.prepend(label);
      filter.onchange=()=>rows.forEach(row=>{row.hidden=!!filter.value && row.dataset.readingCause!==filter.value;});
    }
  }
  return {open,grading,list};
})();
