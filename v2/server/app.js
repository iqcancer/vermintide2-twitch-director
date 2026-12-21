const $=id=>document.getElementById(id), say=t=>$('notice').textContent=t
let rev=0, terms=[], edit='', conf={}, expires=0
const node=(tag,text)=>{let n=document.createElement(tag);n.textContent=text;return n}
function action(el,fn){el.onclick=async()=>{say('');try{await fn()}catch(e){say(e.message)}}}
function button(text,fn){let b=node('button',text);action(b,fn);return b}
async function call(path,method='GET',body,expected=rev){
 const r=await fetch(path=='login'?'/login':'/api/v2/'+path,{method,headers:{'Content-Type':'application/json','X-Director':'1','If-Match':'"'+expected+'"','Idempotency-Key':crypto.randomUUID()},body:JSON.stringify(body)})
 const data=await r.json()
 if(!r.ok)throw Error(r.status==401?'请从服务端窗口重新打开管理页':data.message)
 return data
}
async function write(path,m,b={}){
 const data=await call(path,m,b);rev=data.revision
 say(data.pending?.length?'保存成功。监听待应用 '+data.pending.join(' / '):'已保存 · 版本 '+rev)
 return data
}
for(let [id,section] of [['dash','show'],['words','dict'],['prefs','settings']]){
 action($(id),()=>{for(let s of document.querySelectorAll('section'))s.hidden=s.id!=section
 for(let b of document.querySelectorAll('nav button'))b.classList.toggle('active',b.id==id)})
}
$('dash').click()
for(let tag of ['#A','#B','#C','#D','#E'])$('votes').append(button(tag,async()=>{await call('vote','POST',{vote:tag});await statusNow()}))
action($('pair'),async()=>{let data=await call('pairings','POST',{});expires=Date.now()+120000;$('code').textContent=data.code})
action($('revoke'),async()=>{if(confirm('撤销此设备的上报权限？')){await write('pairings/current','DELETE');expires=0}})
let adding=false, lastHistory=''
async function collect(name,polarity,expected){
 if(adding)return
 adding=true
 try{
   const data=await call('keywords','POST',{name,polarity,weight:3,enabled:true,note:'现场快速收编'},expected)
   if(rev===expected)rev=data.revision
   await list()
   say('已收编「'+name+'」 · '+(polarity==='good'?'有利 +3':'不利 −3')+'，下轮生效')
 }finally{
   adding=false
   lastHistory=''
   await statusNow()
 }
}
function renderHistory(s){
 const key=JSON.stringify([s.revision,s.history])
 if(adding||key===lastHistory)return
 const known=new Set(terms.filter(t=>!t.hidden).map(t=>t.name.trim().toLowerCase()))
 $('log').replaceChildren(...s.history.map(i=>{
   const row=node('div',''),details=node('div','')
   row.className='decision'
   row.append(node('p',i.time+'　'+i.choice+' · '+i.source+' · 写出 '+i.delivered+'　'+i.reason))
   for(const [index,o] of (i.options||[]).entries()){
     if(index)details.append(' | ')
     const name=(o.text||'').trim()
     const part=node('span',o.tag+' '+(name||'〔无文字〕')+'('+(o.score>0?'+':'')+o.score+')')
     if(name&&o.score===0){
       if(known.has(name.toLowerCase()))part.append(node('small',' 已收录'))
       else for(const [polarity,label] of [['good','+有利'],['bad','+不利']]){
         const b=button(label,()=>collect(name,polarity,s.revision))
         b.className='collect '+polarity
         b.title='将「'+name+'」加入词典，权重 3'
         part.append(b)
       }
     }
     details.append(part)
   }
   if(!details.childNodes.length)details.textContent='本轮无可用解析'
   row.append(details)
   return row
 }))
 lastHistory=key
}
async function statusNow(){
 try{
 let s=await call('status')
 $('signal').className=s.irc.length&&!s.error?'good':''
 $('signal').textContent=[s.irc.length?'IRC 已连接 '+s.irc.join(' '):'IRC 未加入频道 · 请在游戏内连接或重新连接 Twitch',s.error,s.warning,s.revision!=rev?'配置已变化，请重新加载后编辑':''].filter(Boolean).join('\n')
 $('stats').textContent='Helix '+s.http+'　 OCR '+s.language+'　图片 '+s.frames+'　上报 '+(s.age==null?'等待中':s.age+' 秒前')
 $('hp').textContent=s.hp;$('ocr').textContent=s.text
 $('pin').textContent=s.pin
 $('address').textContent=Object.entries(s.live).map(([key,v])=>key+' '+v.join(':')).join('　')+(s.paired?'　已配对':'　未配对')+'　SHA-256 ↓'
 renderHistory(s)
 if(Date.now()>expires)$('code').textContent=''
 }catch(e){$('signal').textContent='管理连接已断开 · '+e.message}
}
const labels={enabled:'自动决策',personality:'性格',vote_cooldown_sec:'冷却秒数',min_options:'最少选项',vote_repeat:'重复票数',bind_ip:'绑定 IPv4',api_port:'Helix 端口',irc_port:'IRC 端口',ingest_port:'收图端口',llm_enabled:'纯文本模型',base_url:'模型地址',model:'模型名',timeout_sec:'超时秒数'}
async function load(){
 let s=await call('config');conf=s.config;rev=s.revision
 $('fields').replaceChildren();$('secret').placeholder=s.has_key?'已保存密钥':'未设置'
 for(let [k,t] of Object.entries(labels)){
 let label=node('label',t), i=node(k=='personality'?'select':'input','')
 if(k=='personality') for(let [v,n] of Object.entries({mischievous:'调皮',merciful:'心软',cruel:'黑心',chaos:'随机'}))i.add(new Option(n,v))
 else i.type=typeof conf[k]=='boolean'?'checkbox':typeof conf[k]=='number'?'number':'text'
 i.id='cfg'+k;i.checked=!!conf[k];i.value=conf[k];label.append(i);$('fields').append(label)
 }
 await list();await statusNow()
}
action($('reload'),load)
action($('config'),async()=>{
 let b={};for(let k in labels){let i=$('cfg'+k);b[k]=i.type=='checkbox'?i.checked:i.type=='number'?Number(i.value):i.value}
 await write('config','PATCH',b);await load()
})
action($('apply'),async()=>{if(confirm('应用已保存的监听变更？如 IRC 断开请在游戏内重连。')){await write('listeners/apply','POST',{ack_disconnect:true});await statusNow()}})
action($('key'),async()=>{if($('secret').value){await write('llm/key','PUT',{key:$('secret').value});$('secret').value='';await load()}})
action($('erase'),async()=>{await write('llm/key','DELETE');await load()})
function form(t={name:'',weight:3,enabled:true,note:'',polarity:'good'}){
 edit=t.id||'';$('editor').textContent=edit?'编辑 · '+t.name:'新词条'
 for(let k of ['name','weight','note','polarity'])$(k).value=t[k]
 $('enabled').checked=t.enabled
}
function draft(){return {name:$('name').value.trim(),weight:Number($('weight').value),note:$('note').value,polarity:$('polarity').value,enabled:$('enabled').checked}}
action($('clear'),()=>form())
action($('save'),async()=>{await write('keywords'+(edit?'/'+edit:''),edit?'PATCH':'POST',draft());form();await list()})
action($('preview'),async()=>{let r=(await call('keywords/preview','POST',{id:edit,draft:$('name').value?draft():{},text:$('test').value})).result;$('result').textContent='分值 '+r.score+' · '+r.kind+'　'+r.matched.join(' / ')})
async function list(){let d=await call('keywords');terms=d.items.concat(d.hidden.map(x=>({...x,hidden:true})));lastHistory='';render()}
function render(){
 let rows=[]
 for(let t of terms){
 let scope=$('scope').value
 if(!(t.name+t.note).toLowerCase().includes($('filter').value.toLowerCase())||scope&&(scope=='off'?t.enabled:scope!=t.source))continue
 let row=node('div','');row.className='row'
 row.append(node('span',t.name+'　'+(t.polarity=='good'?'+':'−')+t.weight+'　'+(t.hidden?'已隐藏':t.note)))
 async function change(m,b,extra=''){await write('keywords/'+t.id+extra,m,b);if(edit==t.id)form();await list()}
 if(!t.hidden)row.append(button('编辑',()=>{form(t);window.scrollTo(0,0)}),button(t.enabled?'禁用':'启用',()=>change('PATCH',{enabled:!t.enabled})),button('删除',async()=>{if(confirm('删除 '+t.name+'？'))await change('DELETE',{})}))
 if(t.source=='builtin')row.append(button('重置',()=>change('POST',{},'/reset')))
 rows.push(row)
 }
 $('table').replaceChildren(...rows)
}
$('scope').onchange=$('filter').oninput=render
async function init(){if(location.hash){let ticket=location.hash.slice(1);history.replaceState(null,'','/');await call('login','POST',{ticket})}await load();setInterval(statusNow,1500)}
init().catch(e=>say(e.message))
