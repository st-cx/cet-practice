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
  function pageSelect(parent,label,pages) {
    const select=field(parent,label,el('select'));
    pages.forEach(p=>select.append(new Option('PDF 第 '+p.number+' 页',String(p.number))));
    return select;
  }

  function sourceViewer(dialog,pages,onManual) {
    const select=pageSelect(dialog,'原卷 PDF 页码',pages);
    const viewport=el('div');
    viewport.tabIndex=0;
    viewport.setAttribute('role','region');
    viewport.setAttribute('aria-label','原卷高亮区域');
    Object.assign(viewport.style,{overflow:'auto',height:'min(42vh,390px)',margin:'8px 0',border:'1px solid #aaa',background:'#fff'});
    const sheet=el('div');
    sheet.style.position='relative';
    const image=el('img');
    Object.assign(image.style,{width:'100%',display:'block',height:'auto',maxWidth:'none'});
    const marks=el('div');
    Object.assign(marks.style,{position:'absolute',inset:'0',pointerEvents:'none'});
    marks.setAttribute('aria-hidden','true');
    sheet.append(image,marks);
    viewport.append(sheet);
    const transcript=el('details');
    const copy=el('p');
    transcript.append(el('summary','查看本页可复制文字'),copy);
    const status=el('p');
    status.setAttribute('role','status');
    dialog.append(viewport,status,transcript);
    let active=null, current=null;
    function center() {
      if(!image.naturalWidth)return;
      viewport.scrollTop=active?.boxes?.length?Math.max(0,active.boxes[0][1]*image.clientHeight-viewport.clientHeight*.24):0;
    }
    function selectPage(number,ref,jump=false) {
      current=pages.find(p=>p.number===Number(number));
      if(!current)return;
      active=ref;
      select.value=String(current.number);
      copy.textContent=current.text||'本页可直接查看原卷图像。';
      marks.replaceChildren();
      for(const [x,y,right,bottom] of ref?.boxes||[]) {
        const rect=el('span');
        Object.assign(rect.style,{position:'absolute',left:x*100+'%',top:y*100+'%',width:(right-x)*100+'%',height:(bottom-y)*100+'%',
          background:'rgba(255,196,0,.30)',boxShadow:'inset 2px 0 #945b00'});
        marks.append(rect);
      }
      image.alt='原卷 PDF 第 '+number+' 页'+(marks.childElementCount?'，已标出本题证据行':'');
      status.textContent=marks.childElementCount?'黄色标出本题依据，可上下滚动查看前后文。':'';
      if(image.dataset.page!==String(number)){
        image.dataset.page=String(number);
        image.src=current.image;
      }
      requestAnimationFrame(center);
      if(jump)viewport.scrollIntoView({block:'nearest'});
    }
    image.addEventListener('load',center);
    image.addEventListener('error',()=>{status.textContent='原页图像未能加载，请重新打开本题。';});
    select.onchange=()=>{selectPage(Number(select.value),null);onManual();};
    return {selectPage,center,selection:()=>({current,active})};
  }

  function mistakeForm(dialog,d,path,viewer,refresh) {
    const old=d.saved||{};
    dialog.append(el('h3','我的错因分析'));
    const cause=field(dialog,'这次错在哪里',el('select'));
    cause.append(new Option('选择实际原因',''));
    for(const [k,v] of Object.entries(d.causes))cause.append(new Option(v,k));
    cause.value=old.cause_code||'';
    const source=pageSelect(dialog,'我的摘录来自哪一页',d.pages);
    source.value=String(old.source_page||d.anchor?.page||d.pages[0].number);
    const quote=field(dialog,'我的原文证据',el('textarea'));
    quote.maxLength=1000;quote.value=old.evidence||'';
    const manual=el('input');manual.type='checkbox';manual.checked=old.evidence_mode==='transcribed';
    if(d.anchor)dialog.append(button('采用当前高亮原文',()=>{
      const {current,active}=viewer.selection();
      if(!active?.quote || active.quote.length>quote.maxLength){
        status.textContent='请选择一处已核对的依据，或从本页文字中摘录。';return;
      }
      source.value=String(current.number);quote.value=active.quote;manual.checked=false;
    }));
    const check=el('label');check.append(manual,document.createTextNode(' 我已对照原页图片手录这句'));dialog.append(check);
    const note=field(dialog,'当时为什么这样选',el('textarea'));note.maxLength=1500;note.value=old.reading_note||(!old.cause_code&&old.cause)||'';
    const action=field(dialog,'下次怎么判断',el('textarea'));action.maxLength=500;action.value=old.correction||'';
    const status=el('p');status.setAttribute('role','status');
    let version=d.version;
    const submit=button('保存错因分析',async()=>{
      submit.disabled=true;
      try{
        const r=await request(path,{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({
          cause:cause.value,page:Number(source.value),quote:quote.value,note:note.value,action:action.value,transcribed:manual.checked,version
        })});
        version=r.version;status.textContent='已保存到错题复练';await refresh();
      }catch(e){status.textContent=e.message;}finally{submit.disabled=false;}
    });
    dialog.append(submit,status);
  }

  async function open(attempt,no,refresh) {
    const path='/api/attempts/'+encodeURIComponent(attempt)+'/reading-evidence/'+Number(no);
    const d=await request(path);
    const dialog=el('dialog');dialog.setAttribute('aria-label','阅读证据与错因');
    Object.assign(dialog.style,{width:'min(780px,95vw)',maxHeight:'90vh',overflow:'auto',borderRadius:'12px',padding:'clamp(12px,3vw,24px)',boxSizing:'border-box'});
    const close=button('关闭阅读复盘',()=>dialog.close());
    close.style.float='right';
    dialog.append(close,el('h2','阅读复盘 · 第 '+no+' 题'),el('p',d.title+(d.passage?' · Passage '+d.passage:'')),
      el('p','当时作答　'+(d.choice||'未答')+'　　交卷时可接受的答案　'+d.accepted.join(' / ')));
    if(d.format_note)dialog.append(el('p',d.format_note));
    if(d.diagnosis)dialog.append(el('p',d.diagnosis));
    const group=d.group||[];
    const chooser=el('div');
    if(group.length)dialog.append(el('p','第 '+group[0].number+'–'+group[group.length-1].number+' 题顺序不限，每项只能用一次。点选答案可分别核对。'),chooser);
    const analysis=el('section');
    const links=el('div');
    dialog.append(analysis,links);
    const viewer=sourceViewer(dialog,d.pages,()=>{
      excerpt.hidden=true;
      Array.from(links.children).forEach(b=>b.setAttribute('aria-pressed','false'));
    });
    const excerpt=el('details'), quote=el('blockquote');
    excerpt.append(el('summary','查看高亮处的提取文字'),quote); dialog.insertBefore(excerpt,links.nextSibling);
    function showAnchor(a) {
      analysis.replaceChildren(); links.replaceChildren();
      if(!a){
        analysis.append(el('p','这份原卷尚无逐题校订，以下是可查阅的原页。'));
        excerpt.hidden=true;viewer.selectPage(d.pages[0].number,null);return;
      }
      const refs=a.refs||[{page:a.page,quote:a.quote,boxes:[]}];
      analysis.append(el('h3','为什么选这个答案'),el('p',a.reason));
      if(a.trap)analysis.append(el('h3','容易错在哪'),el('p',a.trap));
      analysis.append(el('h3',d.accepted.includes('NOT GIVEN')?'相关原文与题干未交代的条件':'原卷证据'));
      function showRef(ref,jump) {
        excerpt.hidden=false;
        quote.textContent=ref.quote||'请核对下方标出的原卷位置。';
        viewer.selectPage(ref.page,ref,jump);
        Array.from(links.children).forEach((b,i)=>b.setAttribute('aria-pressed',String(refs[i]===ref)));
      }
      refs.forEach((r,i)=>{
        const b=button((refs.length>1?'依据 '+(i+1)+' · ':'')+'查看原卷 PDF 第 '+r.page+' 页',()=>showRef(r,true));
        links.append(b);
      });
      showRef(refs[0],false);
    }
    if(group.length) {
      const choice=String(d.choice||'').trim().toLowerCase();
      const first=group.find(x=>String(x.option).toLowerCase()===choice)||group.find(x=>x.number===Number(no));
      function choose(x) {
        Array.from(chooser.children).forEach((b,i)=>b.setAttribute('aria-pressed',String(group[i]===x)));
        showAnchor(x.anchor);
      }
      group.forEach(x=>chooser.append(button('核对 '+x.option,()=>choose(x))));
      choose(first||group[0]);
    } else showAnchor(d.anchor);
    if(!d.correct)mistakeForm(dialog,d,path,viewer,refresh);
    const hide=async()=>{
      dialog.style.visibility='hidden';
      if(document.hidden)return;
      try{await request(path);if(!document.hidden)dialog.style.visibility='';}
      catch{dialog.close();}
    };
    document.body.append(dialog);
    document.addEventListener('visibilitychange',hide);
    dialog.addEventListener('close',()=>{document.removeEventListener('visibilitychange',hide);dialog.remove();},{once:true});
    dialog.showModal();
    requestAnimationFrame(viewer.center);
  }
  function grading(container,a){
    if(a?.task!=='reading')return;
    for(const row of container.querySelectorAll('tbody tr')){
      const existing=row.querySelector('[data-error-review]');
      if(existing){existing.textContent='阅读证据与错因';continue;}
      const number=row.cells[0]?.textContent;
      if(!row.querySelector('.right')||!(/^\d+$/.test(number)))continue;
      const b=el('button','查看原卷证据');b.type='button';b.className='u-btn secondary';b.dataset.errorReview=number;
      row.cells[row.cells.length-1].append(b);
    }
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
