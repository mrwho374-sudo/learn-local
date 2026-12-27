// Load once at the end of the lesson body. One active tab per lesson.
(() => {
  const root = document.createElement('section');
  root.innerHTML = '<div></div><form><label>回答或追问<br><textarea rows="3" required style="width:100%;box-sizing:border-box"></textarea></label><button>提交给老师</button> <output aria-live="polite"></output></form>';
  root.style.cssText = 'max-width:46rem;margin:2rem auto;padding:1rem;line-height:1.7';
  (document.querySelector('[data-lesson]') || document.body).append(root);
  const [log,form] = root.children;
  const field=form.querySelector('textarea'), button=form.querySelector('button'), note=form.querySelector('output');
  let snapshot={}, waiting=null, busy=false, queue=Promise.resolve(), last='';
  button.disabled=true;
  async function request(path,body){
    const r=await fetch(path,body?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{cache:'no-store'});
    if(!r.ok) throw Error(String(r.status));
    return r.json();
  }
  function post(path,body){
    const result=queue.then(()=>request(path,body));
    queue=result.catch(()=>{note.textContent='保存失败，请检查本地服务后重试。'});
    return result;
  }
  function render(data){
    const recent=data.answers.at(-1);
    const key=(recent?.id || '-')+'|'+(data.pending?.id || '');
    if(key!==last){
      log.replaceChildren();
      for(const item of [...data.answers,...(data.pending?[data.pending]:[])]){
        const p=document.createElement('p');
        p.style.whiteSpace='pre-wrap';
        p.textContent='你　'+item.question+(item.text?'\n老师　'+item.text:'');
        log.append(p);
      }
      last=key;
    }
    waiting=data.pending?.id;
    button.disabled=busy||!!waiting;
    note.textContent=waiting?'已存到本机。若会话已结束，可用 $learn-local 继续。':'';
  }
  async function sync(){
    try{
      const data=await request('_status');
      const answer=data.answers.find(a=>a.id===waiting);
      if(answer?.reload){ location.reload(); return; }
      render(data);
      if(answer) window.dispatchEvent(new CustomEvent('lessonreply',{detail:answer}));
    }catch{note.textContent='本地服务未连接，请在 Codex 续课。';}
    if(waiting) setTimeout(sync,1400);
  }
  const ready=request('_status').then(data=>{
    snapshot=data.state;
    render(data);
    if(waiting) setTimeout(sync,1400);
    return snapshot;
  }).catch(e=>{note.textContent='连接失败，请通过本地课程链接打开。'; throw e;});
  async function send(question,state){
    await ready;
    if(waiting||busy||!question.trim()) return false;
    busy=button.disabled=true;
    if(state!==undefined) snapshot=structuredClone(state);
    try{
      const r=await post('_ask',{state:snapshot,question});
      waiting=r.id;
      last='';
      busy=false;
      await sync();
      return true;
    }catch{busy=false; button.disabled=false; return false;}
  }
  form.onsubmit=async e=>{
    e.preventDefault();
    const value=field.value;
    if(await send(value) && field.value===value) field.value='';
  };
  window.lesson={ready,send,async save(state){
    await ready;
    snapshot=structuredClone(state);
    return post('_save',{state:snapshot});
  }};
})();