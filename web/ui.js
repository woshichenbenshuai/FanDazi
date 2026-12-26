"use strict";
const $=id=>document.getElementById(id);
const shapes={
 sliders:'M3 7h5m4 0h9M3 17h10m4 0h4M8 5v4h4V5zM13 15v4h4v-4z',
 link:'M10 13a5 5 0 0 0 7.5.5l3-3a5 5 0 0 0-7-7l-1.8 1.7M14 11a5 5 0 0 0-7.5-.5l-3 3a5 5 0 0 0 7 7l1.8-1.7',
 image:'M5 3h14q2 0 2 2v14q0 2-2 2H5q-2 0-2-2V5q0-2 2-2ZM3 17l5-5 4 4 4-5 5 6M9 8a1 1 0 1 1-2 0 1 1 0 1 1 2 0Z',
 film:'M5 4h14q2 0 2 2v12q0 2-2 2H5q-2 0-2-2V6q0-2 2-2Zm5 5 5 3-5 3Z',
 file:'M6 2h8l5 5v14H5V2Zm8 0v6h5M8 12h7m-7 4h5',
 paste:'M9 5H5v16h14V5h-4M9 3h6v4H9ZM9 12h6m-6 4h4',
 bookmark:'M5 5q0-2 2-2h10q2 0 2 2v16l-7-4-7 4ZM12 7v6m-3-3h6',
 right:'m9 5 7 7-7 7',close:'M6 6l12 12M6 18 18 6',logout:'M10 3H4v18h6m-1-9h12m-5-5 5 5-5 5',
 magic:'M11 3Q10 12 2 13q8 1 9 9 1-8 9-9-8-1-9-10ZM19 2v6m-3-3h6',
 upload:'M12 16V3m-6 6 6-6 6 6M4 15v5h16v-5',
 lock:'M6 10h12v11H6zM8 10V7a4 4 0 0 1 8 0v3m-4 5v2',
 mic:'M9 5a3 3 0 0 1 6 0v7a3 3 0 0 1-6 0ZM5 11v1a7 7 0 0 0 14 0v-1m-7 8v3m-3 0h6',
 search:'M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0Zm-2 5 6 6',
 bowl:'M3 11h18Q20 20 12 20T3 11Zm5 10h8M9 8l9-6m-4 6 7-3'
};
function icon(name){
 const i=document.createElement('i');
 i.innerHTML='<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="'+shapes[name]+'"/></svg>';
 return i;
}
document.querySelectorAll('[data-icon]').forEach(el=>el.replaceWith(icon(el.dataset.icon)));
$('settings').setAttribute('aria-label','模型设置');
function el(tag,text='',cls=''){const e=document.createElement(tag);e.textContent=text;e.className=cls;return e}
function button(name,click,cls='light'){const b=el('button',name,cls);b.type='button';b.onclick=click;return b}
let state,mode='text',toastTimer;
function toast(text){clearTimeout(toastTimer);$('toast').textContent=text;$('toast').hidden=false;toastTimer=setTimeout(()=>$('toast').hidden=true,3400)}
function showLogin(){
 $('dialog').close();$('login').hidden=false;
 for(const id of ['nav','app','controls'])$(id).hidden=true;
}
async function api(path,method='GET',data){
 const headers={'X-FanDazi':'1'};
 if(data&&!(data instanceof FormData)){headers['Content-Type']='application/json';data=JSON.stringify(data)}
 const r=await fetch('/api/'+path,{method,headers,body:data});
 if(r.status===401){showLogin();throw Error('请登录')}
 const obj=await r.json().catch(()=>({message:'服务暂时无法响应，请稍后重试。'}));
 if(!r.ok)throw Object.assign(Error(obj.message||obj.detail||'请求未完成'),{status:r.status});
 return obj;
}
function modal(title){
 $('modalTitle').textContent=title;
 const body=$('modalBody');body.replaceChildren();
 if(!$('dialog').open)$('dialog').showModal();
 $('dialog').scrollTop=0;
 return body;
}
$('close').onclick=()=>$('dialog').close();
$('dialog').onclick=e=>{if(e.target===$('dialog')&&(e.clientX<$('dialog').getBoundingClientRect().left||e.clientX>$('dialog').getBoundingClientRect().right))$('dialog').close()};
function view(book){
 $('dashboard').hidden=book;document.querySelector('.hero').hidden=book;$('book').hidden=!book;
 $('homeTab').classList.toggle('on',!book);$('bookTab').classList.toggle('on',book);window.scrollTo(0,0)
}
$('homeTab').onclick=()=>view(false);
$('all').onclick=$('bookTab').onclick=()=>{view(true);$('search').value='';renderList()};
function recipeButton(r,card){
 const b=button('',()=>detail(r.id),'recipe'+(card?' card':''));
 const pic=el('span','','plate');
 if(['home','linyi'].includes(r.id)){const img=el('img');img.src='/static/'+r.id+'.svg';img.alt='';pic.classList.add(r.id);pic.append(img)}else pic.append(icon('bowl'));
 const desc=el('span');desc.append(el('b',r.title),el('small',r.source+'  ·  '+r.count+' 步'));
 b.append(pic,desc,icon('right'));return b;
}
function renderList(){
 const q=$('search').value.trim().toLowerCase();
 const list=state.items.filter(x=>[x.title,x.source,x.author,...x.tags].join(' ').toLowerCase().includes(q));
 $('list').replaceChildren(...list.map(r=>recipeButton(r,true)));
 if(!list.length)$('list').append(el('p','没找到这道菜，换个菜名或来源试试。','hint'));
}
$('search').oninput=renderList;
async function refresh(){
 state=await api('library');
 $('login').hidden=true;
 for(const id of ['app','controls','nav'])$(id).hidden=false;
 $('logout').hidden=state.local;
 $('count').textContent=state.items.length;
 $('recent').replaceChildren(...state.items.slice(0,2).map(r=>recipeButton(r,false)));
 $('modelStatus').classList.toggle('ready',state.model.configured);
 $('modelName').textContent=state.model.configured?state.model.model:'设置解析模型';
 const drafts=$('drafts');
 drafts.hidden=!state.drafts?.length;
 drafts.replaceChildren(el('b','待校对 · 保存时不会再次调用模型'));
 for(const d of state.drafts||[]){
  const label=[d.title||d.author||'未命名教程',d.source].filter(Boolean).join(' · ');
  const b=button(label,()=>reviewDraft(d));b.append(icon('right'));drafts.append(b);
 }
 syncVisualOption();
 renderList()
}
$('loginForm').onsubmit=async e=>{
 e.preventDefault();try{await api('login','POST',{password:$('password').value});$('password').value='';await resume()}catch(e){$('loginError').textContent=e.message}
};
$('logout').onclick=async()=>{await api('logout','POST');location.reload()};
function message(id,s,tone='error'){
 const box=$(id);box.textContent=s;box.hidden=!s;box.dataset.tone=tone;
 if(id==='uploadMessage')$('supplement').hidden=true;
}
function syncVisualOption(){
 const show=state?.model?.configured&&state.model.provider!=='qwen'&&state.model.audio_model&&
   (mode==='video'||(mode==='text'&&/https?\\?:\/\//i.test($('text').value)));
 $('visualOption').hidden=!show;
 if(!show)$('visualOnly').checked=false;
}
function choose(next){
 mode=next;
 for(const b of $('modes').children){b.classList.toggle('on',b.dataset.mode===mode);b.setAttribute('aria-pressed',String(b.dataset.mode===mode))}
 $('drop').hidden=mode==='text';$('example').hidden=mode!=='text';
 document.querySelector('.compose').classList.toggle('hasMedia',mode!=='text');
 $('text').placeholder=mode==='text'?'粘贴小红书、抖音、B 站等分享链接，或直接输入菜谱做法…':'补充原链接、口播或用量（选填）';
 $('files').value='';$('fileList').textContent='';$('files').accept=mode+'/*';$('files').multiple=mode==='image';
 $('dropTitle').textContent=mode==='image'?'选择或拖入教程截图':'选择或拖入视频、录屏';
 $('dropHint').textContent=mode==='image'?'最多 9 张 · JPG / PNG / HEIC · 总计 96 MB':'MP4 / MOV / WebM · 最多 10 分钟，96 MB';
 message('uploadMessage','');
 syncVisualOption();
}
for(const b of $('modes').children)b.onclick=()=>choose(b.dataset.mode);
for(const b of $('supplement').children)b.onclick=()=>{choose(b.dataset.file);$('files').click()};
choose('text');
$('files').onchange=()=>{
 const items=[...$('files').files];
 $('fileList').textContent=items.map(f=>f.name).join('、');$('clear').hidden=false;
};
$('drop').ondragover=e=>{e.preventDefault();$('drop').classList.add('drag')};
$('drop').ondragleave=()=>$('drop').classList.remove('drag');
$('drop').ondrop=e=>{e.preventDefault();$('drop').classList.remove('drag');$('files').files=e.dataTransfer.files;$('files').onchange()};
$('text').oninput=()=>{$('clear').hidden=!$('text').value&&!$('files').files.length;message('uploadMessage','');syncVisualOption()};
$('clear').onclick=()=>{choose(mode);$('text').value='';$('text').oninput()};
$('example').onclick=()=>{
 if($('text').value&&!confirm('用示例替换当前文字？'))return;
 $('text').value='番茄炒蛋\n食材：番茄2个、鸡蛋3个、食用油15毫升、盐适量\n1. 番茄洗净切块，鸡蛋打散。\n2. 锅中热油，倒入蛋液，炒至凝固盛出。\n3. 番茄炒出汁，倒回鸡蛋，加盐炒匀。';
 $('text').oninput();
};
$('paste').onclick=async()=>{try{$('text').value=(await navigator.clipboard.readText()).slice(0,20000);$('text').oninput()}catch{$('text').focus();message('uploadMessage','请长按输入框粘贴，电脑上也可以使用 Ctrl + V。')}};
function busy(active){
 for(const b of document.querySelectorAll('.upload button,.upload input,.upload textarea'))b.disabled=active;
 $('save').querySelector('span').textContent=active?'正在整理…':'解析并收藏'
}
async function watch(job){
 busy(true);
 try{
  let retries=0;
  while(true){
   let r;
   try{r=await api('jobs/'+job);retries=0}
   catch(e){
    if(e.status===400){sessionStorage.removeItem('job');await refresh();throw e}
    if(!$('login').hidden||++retries>6)throw Error('连接中断，请刷新页面查看进度，无需重新提交。');
    message('uploadMessage','连接中断，正在重新查询进度…','working');
    await new Promise(resolve=>setTimeout(resolve,2500));continue;
   }
   message('uploadMessage',r.message,r.state==='working'?'working':r.state==='done'?'success':'error');
   if(r.state!=='working'){
    sessionStorage.removeItem('job');
    if(r.state==='review'){
     await refresh();
     const d=state.drafts.find(x=>x.id===r.draft_id);
     if(d)await reviewDraft(d)
    }else if(r.state==='done'){
     $('clear').onclick();await refresh();await detail(r.recipe.id,r.message)
    }else if(mode==='text'&&r.supplement){
     $('supplement').hidden=false;
    }
    break
   }
   await new Promise(resolve=>setTimeout(resolve,1300))
  }
 }catch(e){message('uploadMessage',e.message)}finally{busy(false)}
}
async function reviewDraft(info){
 try{
  const draft=await api('drafts/'+info.id);
  const dish={title:'',tags:[],ingredients:[],steps:[],notes:'',...draft.fields};
  dish.author=draft.author||dish.author||'';
  edit(dish,{...draft,...info})
 }catch(e){toast(e.message)}
}
$('save').onclick=async()=>{
 const files=[...$('files').files],text=$('text').value.trim();
 if(mode!=='text'&&!files.length)return message('uploadMessage','请先选择要上传的素材。');
 if(!text&&!files.length)return message('uploadMessage','请先粘贴链接、输入做法或选择文件。');
 if(files.some(f=>!f.type.startsWith(mode+'/'))||files.length>(mode==='video'?1:9)||files.reduce((n,f)=>n+f.size,0)>96*1024*1024)return message('uploadMessage','请检查素材类型、数量和大小。');
 if(!state.model.configured&&(files.length||!/^食材[：:]/m.test(text))){
  message('uploadMessage','请先设置解析服务。也可以填入示例，按相同格式免密钥导入文字。');settings();return;
 }
 const fd=new FormData();fd.append('text',text);for(const file of files)fd.append('files',file);
 if(!$('visualOption').hidden&&$('visualOnly').checked)fd.append('visual_only','1');
 busy(true);message('uploadMessage','正在上传素材…','working');
 try{const r=await api('collect','POST',fd);$('visualOnly').checked=false;sessionStorage.setItem('job',r.job);await watch(r.job)}
 catch(e){busy(false);message('uploadMessage',e.message)}
};
function settings(){
 const body=modal('模型设置');body.append($('modelTemplate').content.cloneNode(true));
 const form=$('modelForm'),f=form.elements;
 const preset={openai:['https://api.openai.com/v1','gpt-5.4-mini','gpt-transcribe'],relay:['','',''],qwen:['','qwen3.8-omni-flash','']};
 function update(){
  const service=f.provider.value;
  $('audioRow').hidden=service==='qwen';
  $('modelHelp').textContent=service==='qwen'?'填写百炼工作空间的兼容接口地址，含 /compatible-mode/v1。千问直接分析压缩后的视频和声音。':service==='relay'?'需支持 /chat/completions 和图像输入。若支持 /audio/transcriptions，填入转写模型以使用口播，否则仅分析抽帧画面。':'视频先抽帧，再用语音转写模型提取口播。留空转写模型时只看画面。';
  f.base.readOnly=service==='openai';
  f.base.placeholder=service==='qwen'?'https://工作空间ID.cn-beijing.maas.aliyuncs.com/compatible-mode/v1':'https://你的中转站/v1';
  f.key.placeholder=state.model.configured&&service===state.model.provider?'已加密保存 · 地址不变时可留空':'输入所选服务的 API Key';
  $('forget').hidden=!state.model.configured;
 }
 for(const k of ['provider','base','model','audio_model'])f[k].value=state.model[k];
 f.provider.onchange=()=>{
  const p=f.provider.value;
  [f.base.value,f.model.value,f.audio_model.value]=p===state.model.provider?[state.model.base,state.model.model,state.model.audio_model]:preset[p];
  f.key.value='';update();message('modelMsg','')
 };
 update();
 async function submit(test){
  if(!form.reportValidity())return;
  $('test').disabled=$('apply').disabled=true;
  message('modelMsg',test?'正在测试文字接口…':'正在保存…','working');
  try{
   const result=await api(test?'model/test':'model',test?'POST':'PUT',Object.fromEntries(new FormData(form)));
   if(test) message('modelMsg',result.message,'success');
   else{f.key.value='';await refresh();$('dialog').close();toast('模型设置已保存');message('uploadMessage','')}
  }catch(e){message('modelMsg',e.message)}finally{if($('test'))$('test').disabled=$('apply').disabled=false}
 }
 $('test').onclick=()=>submit(true);form.onsubmit=e=>{e.preventDefault();submit(false)};
 $('forget').onclick=async()=>{if(confirm('移除保存的模型配置和密钥？')){await api('model','DELETE');await refresh();$('dialog').close();toast('已清除模型配置')}};
}
$('settings').onclick=$('modelStatus').onclick=settings;
async function detail(id,notice){
 try{
  const d=await api('recipes/'+id);
  const content=el('div','','detail');modal(d.title).append(content);
  content.append(el('p',[d.source,d.author,d.count+' 步'].filter(Boolean).join(' · ')));
  if(notice)content.append(el('p',notice,'notice'));
  if(d.url){const a=el('a','查看原教程 ↗');a.target='_blank';a.rel='noreferrer';a.href=d.url;content.append(a)}
  if(d.tags.length)content.append(el('p',d.tags.map(t=>'#'+t).join('  ')));
  if(d.feedback)content.append(el('p','我的口味 · '+d.feedback,'notice'));
  content.append(el('h3','食材与调料'));
  for(const i of d.ingredients){
   const p=el('p',i.name+'　'+(i.original||(i.amount?i.amount+i.unit:'原教程未说明')));
   if(i.suggestion)p.append(el('small','参考建议 · '+i.suggestion));
   content.append(p)
  }
  const steps=el('ol');content.append(el('h3','制作步骤'),steps);
  for(const s of d.steps){
   const li=el('li',s.action);
   const extra=[s.seconds==null?'':Math.floor(s.seconds/60)+':'+String(s.seconds%60).padStart(2,'0'),s.heat,s.duration,s.done,s.tip].filter(Boolean);
   if(extra.length)li.append(el('small',extra.join(' · ')));steps.append(li)
  }
  if(d.notes)content.append(el('p',d.notes));
  const row=el('div','','row');row.append(button('校对菜谱',()=>edit(d)),button('连接语音 AI',connect,'primary'));content.append(row)
 }catch(e){toast(e.message)}
}
function edit(d,draft){
 const form=el('form','','form');modal(draft?'校对并收藏':'校对菜谱').append(form);
 if(draft){
  const expires=new Date(draft.expires*1000).toLocaleString('zh-CN');
  form.append(el('p','请对照原教程校对，保存时不会再次调用模型。草稿保留至 '+expires+'。','hint'));
  if(draft.notice)form.append(el('p',draft.notice,'notice'));
  const reply=el('details');reply.open=!d.title;
  reply.append(el('summary','查看模型原回复'),el('pre',draft.answer));form.append(reply);
 }
 function field(parent,label,obj,key,max=400,multi=false,required=false){
  const l=el('label',label),input=el(multi?'textarea':'input');
  input.maxLength=max;input.required=required;input.value=obj[key]??'';
  input.oninput=()=>obj[key]=input.value.trim();l.append(input);parent.append(l);
  return input;
 }
 field(form,'菜名',d,'title',60,false,true);field(form,'原作者',d,'author',60);
 const tags={value:d.tags.join('、')};field(form,'标签（用顿号分隔）',tags,'value');
 function group(label,rows,limit,render){
  const list=el('div','','form');
  const add=button('添加'+label,()=>{rows.push({});draw();list.lastChild.querySelector('input,textarea').focus()});
  function draw(){
   list.replaceChildren();add.disabled=rows.length>=limit;
   rows.forEach((row,index)=>{
    const box=el('fieldset');list.append(box);
    render(box,row,index);
    if(rows.length>1)box.append(button('移除此项',()=>{rows.splice(index,1);draw()},''));
   });
  }
  if(!rows.length)rows.push({});
  draw();form.append(list,add);
 }
 group('食材',d.ingredients,100,(box,i)=>{
  field(box,'食材',i,'name',50,false,true);
  field(box,'原始用量（如 15毫升、适量）',i,'original',100);
  if(i.suggestion)field(box,'参考建议',i,'suggestion',120);
 });
 group('步骤',d.steps,60,(box,s,j)=>{
  field(box,'第 '+(j+1)+' 步',s,'action',260,true,true);
  const extra=el('details');extra.append(el('summary','火候、时间和提示'));box.append(extra);
  field(extra,'火候',s,'heat');field(extra,'烹饪时长',s,'duration');
  field(extra,'完成标志',s,'done');field(extra,'提示',s,'tip');
  const offset=field(extra,'原视频位置（秒）',s,'seconds');
  offset.type='number';offset.min='0';offset.max='86400';offset.step='1';
  offset.oninput=()=>s.seconds=offset.value===''?null:offset.valueAsNumber;
  offset.oninvalid=()=>extra.open=true;
 });
 field(form,'注意事项',d,'notes',400,true);
 const msg=el('p','','hint'),save=el('button',draft?'保存到我的菜谱':'保存校对','primary');
 msg.setAttribute('role','alert');form.append(msg,save);
 if(draft)form.append(button('丢弃草稿',async()=>{
  if(!confirm('丢弃后无法恢复，重新解析可能产生费用。确认丢弃？'))return;
  try{await api('drafts/'+draft.id,'DELETE');await refresh();$('dialog').close();message('uploadMessage','')}
  catch(e){msg.textContent=e.message}
 }));
 form.onsubmit=async e=>{
  e.preventDefault();
  d.tags=tags.value.split(/[、,，]/).map(s=>s.trim()).filter(Boolean);
  for(const i of d.ingredients){
   const m=(i.original||'').match(/^(\d+(?:\.\d+)?)\s*([\u4e00-\u9fffa-zA-Z]{1,16})$/);
   i.amount=m&&Number(m[1])>0?Number(m[1]):null;i.unit=i.amount?m[2]:'';
  }
  for(const s of d.steps)s.uses=d.ingredients.filter(i=>s.action.includes(i.name)||s.uses?.includes(i.name)).map(i=>i.name).slice(0,40);
  save.disabled=true;
  try{
   const r=draft?await api('drafts/'+draft.id+'/review','POST',d):await api('recipes/'+d.id,'PUT',d);
   if(draft)message('uploadMessage','');
   await refresh();await detail(draft?r.recipe.id:d.id,'校对已保存。')
  }catch(e){msg.textContent=e.message}finally{save.disabled=false}
 };
}
function copyButton(label,value){
 const b=button(label,async()=>{try{await navigator.clipboard.writeText(value);b.textContent='已复制'}catch{b.textContent='请长按文字复制'}});return b;
}
async function connect(){
 await refresh();
 const body=modal('连接语音 AI'),box=el('div','','detail');body.append(box);
 if(state.local)box.append(el('p','当前仅本机可用。手机和云端 AI 需要先将饭搭子部署到独立的 HTTPS 地址。','notice'));
 else {
  box.append(el('p','豆包可下载个人插件包。Kimi 可用自定义插件入口添加下方服务。'),
    button('下载豆包插件包',async()=>{
     const r=await fetch('/api/doubao.zip',{headers:{'X-FanDazi':'1'}});
     if(!r.ok){box.append(el('p','请重新登录后下载。'));return}
     const a=el('a');a.download='fandazi-doubao.zip';a.href=URL.createObjectURL(await r.blob());a.click();setTimeout(()=>URL.revokeObjectURL(a.href),30000)
    }))
 }
 box.append(el('h3','1　添加远程 MCP 服务'),el('p','在支持自定义工具的 AI 中，选择 Streamable HTTP 和 OAuth。'),el('p',state.mcp,'connectUri'),copyButton('复制地址',state.mcp),
 el('h3','2　使用私人密码授权'),el('p','核对回调地址后授权。不要把密码或模型密钥发到聊天中。'),
 el('h3','3　开始语音通话'),el('p','试着说「饭搭子，找一下炒鸡」「开始做家常葱香炒鸡」「下一步」「生抽什么时候放」。部分应用只在文字模式下支持工具，需实测确认。'),
 el('p','若应用支持自定义说明，可粘贴跟做规则。'),copyButton('复制跟做规则',state.instructions));
 if(state.clients.length)box.append(el('h3','已授权的应用'));
 for(const c of state.clients){
  const row=el('div','','row');
  row.append(el('span',c.name),button('取消授权',async()=>{await api('disconnect','POST',{client:c.id});connect()}));box.append(row)
 }
}
$('connect').onclick=connect;
async function resume(){await refresh();const job=sessionStorage.getItem('job');if(job)await watch(job)}
resume().catch(e=>{if($('login').hidden)toast(e.message)});
