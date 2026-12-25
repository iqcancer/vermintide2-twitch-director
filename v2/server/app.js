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
for(let tag of ['#A','#B','#C','#D','#E','#F','#G','#H'])$('votes').append(button(tag,async()=>{await call('vote','POST',{vote:tag});await statusNow()}))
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
   if(i.data_source==='mod'){
     row.append(node('small',['Mod 直读',i.map_name,i.template_id].filter(Boolean).join(' · ')))
     if(i.target_player_names?.length)row.append(node('p','目标：'+i.target_player_names.join('、')+'（选'+i.target_count+'人）'))
     if(i.comment)row.append(node('div',i.comment))
   }
   const parts=i.event_title?[{tag:'事件',text:i.event_title,score:i.event_score,kind:i.event_kind},...i.options]:i.options||[]
   for(const [index,o] of parts.entries()){
     if(index)details.append(' | ')
     const name=(o.text||'').trim()
     if(o.category==='deus_level'||o.template_id?.startsWith('twitch_vote_deus_select_level_')){
       const value=o.dynamic_score
       const score=Number.isFinite(value)?'动态 '+(value>0?'+':'')+value.toFixed(1):''
       const note=[score,o.node_summary].filter(Boolean).join(' · ')||'暂无节点信息'
       details.append(node('span',o.tag+' '+(name||'荒原路线')+' ['+note+']'))
       continue
     }
     const part=node('span',i.event_title&&!name?o.tag:o.tag+' '+(name||'〔无文字〕')+'('+(o.score>0?'+':'')+o.score+')')
     if(o.tag==='事件')part.className='event '+o.kind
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
const pct=v=>Math.round(100*(v||0))+'%'
function renderBattle(s){
 const live=s.data_source==='mod',m=s.map_info,c=s.combat_info
 const endpoint=s.live.mod_port
 $('source').textContent=live?'Mod 直读 · '+s.mod_age+' 秒前':s.data_source==='ocr'?'OCR':'等待上报'
 $('source').className=live?'online':''
 $('modAddress').textContent='Mod 直连　'+(endpoint?'http://'+endpoint.join(':'):'未监听')+'　·　仅限可信私网'
 $('mapInfo').textContent=live?[m.name,m.difficulty,'推进 '+pct(m.progress),'红书 '+m.grimoires,'绿书 '+m.tomes].join('　'):'Mod 上报后显示地图、战况与玩家状态。'
 const bosses=Array.isArray(c.alive_bosses)?c.alive_bosses.join('、')||'0':c.alive_bosses
 $('combatInfo').textContent=live?['Boss '+bosses,c.boss_event_running?'首领战':'',c.has_horde?'鼠潮中':'无鼠潮','特感 '+c.alive_specials_count,'强度 '+pct(c.pacing_intensity),'突变 '+(c.active_mutators.join('、')||'无')].filter(Boolean).join(' · '):''
 $('players').replaceChildren(...s.players.map(p=>{
   const card=node('div',''), head=node('div','')
   card.className='player'
   const flags=Object.entries({dead:'死亡',downed:'倒地',disabled:'被控',wounded:'黑白血',surrounded:'被围',has_grimoire:'红书',has_tome:'绿书'}).filter(([k])=>p[k]).map(([,v])=>v)
   head.className='line'
   head.append(node('strong',p.name),node('em',flags.join(' · ')))
   const hp=node('meter','');hp.min=0;hp.max=100;hp.value=Math.round(p.perm_hp_ratio*100);hp.title='永久生命'
   card.append(head,hp,node('div','绿 '+pct(p.perm_hp_ratio)+'　白 '+pct(p.temp_hp_ratio)+(p.ammo_ratio==null?'':'　弹药 '+pct(p.ammo_ratio))),
     node('small',['医疗 '+(p.slots.healthkit||'空'),'药水 '+(p.slots.potion||'空'),'炸弹 '+(p.slots.grenade||'空')].join(' · ')),
     node('div','Buff　'+(p.buffs.join('、')||'无')))
   if(p.coins!=null)card.append(node('div','朝圣硬币 '+p.coins))
   return card
 }))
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
 renderBattle(s)
 renderHistory(s)
 if(Date.now()>expires)$('code').textContent=''
 }catch(e){$('signal').textContent='管理连接已断开 · '+e.message}
}
const labels={enabled:'自动决策',personality:'性格',decision_mode:'决策模式',multi_target_threshold:'双目标人数门槛',mod_broadcast:'允许 Mod 播报',mod_port:'Mod HTTP 端口',vote_cooldown_sec:'冷却秒数',min_options:'最少选项',vote_repeat:'重复票数',bind_ip:'绑定 IPv4',api_port:'Helix 端口',irc_port:'IRC 端口',ingest_port:'收图端口',llm_enabled:'纯文本模型',base_url:'模型地址',model:'模型名',timeout_sec:'超时秒数'}
const speechKeys=['good','bad','neutral','deus']
let defaultSpeech={},speechDirty=false
function fillSpeech(pools){
 for(const key of speechKeys)$('speech-'+key).value=pools[key].join('\n')
}
function speechLines(key){
 const lines=$('speech-'+key).value.split('\n').map(s=>s.trim()).filter(Boolean)
 if(lines.length>50||lines.some(s=>[...s].length>120||/[\x00-\x1f]/.test(s))){
   $('speech-'+key).focus()
   throw Error('每组最多 50 句，每句最多 120 字，不能含制表符等控制字符。')
 }
 return lines
}
for(const key of speechKeys){
 const field=$('speech-'+key)
 field.onfocus=()=>{$('speechPool').value=key}
 field.oninput=()=>{
   speechDirty=true
   $('speechPool').value=key
   $('speechPreview').textContent='台词尚未保存，可先抽一句预览。'
 }
}
action($('previewSpeech'),async()=>{
 const pool=$('speechPool').value
 const result=await call('speech/preview','POST',{pool,lines:speechLines(pool)})
 $('speechPreview').textContent=result.comment||'示例战局中没有对应的占位符内容。'
})
action($('saveSpeech'),async()=>{
 const pools=Object.fromEntries(speechKeys.map(key=>[key,speechLines(key)]))
 await write('config','PATCH',{speech_templates:pools})
 conf.speech_templates=pools
 fillSpeech(pools)
 speechDirty=false
 $('speechPreview').textContent='台词模板已保存，下一轮规则决策生效。'
})
action($('resetSpeech'),()=>{
 fillSpeech(defaultSpeech)
 speechDirty=true
 $('speechPreview').textContent='已回填默认台词，点击「保存台词模板」后生效。'
})
async function load(keepDraft=false){
 let s=await call('config');conf=s.config;rev=s.revision
 defaultSpeech=s.default_speech_templates
 // A running source installation can serve new assets before its API is upgraded.
 $('speech').hidden=!(defaultSpeech&&conf.speech_templates)
 if(!$('speech').hidden&&(!keepDraft||!speechDirty)){fillSpeech(conf.speech_templates);speechDirty=false}
 $('fields').replaceChildren();$('secret').placeholder=s.has_key?'已保存密钥':'未设置'
 for(let [k,t] of Object.entries(labels)){
 let label=node('label',t), i=node(['personality','decision_mode'].includes(k)?'select':'input','')
 if(k=='personality') for(let [v,n] of Object.entries({mischievous:'调皮',merciful:'心软',cruel:'黑心',chaos:'随机'}))i.add(new Option(n,v))
 else if(k=='decision_mode')for(let [v,n] of [['smart','智能战局 (Smart)'],['classic','经典规则 (Classic)']])i.add(new Option(n,v))
 else i.type=typeof conf[k]=='boolean'?'checkbox':typeof conf[k]=='number'?'number':'text'
 if(k==='multi_target_threshold'){i.min=5;i.max=16}
 if(k.endsWith('_port')){i.min=1;i.max=65535}
 i.id='cfg'+k;i.checked=!!conf[k];i.value=conf[k];label.append(i);$('fields').append(label)
 }
 templates=(await call('templates')).items
 await list();await statusNow()
}
action($('reload'),load)
action($('config'),async()=>{
 let b={};for(let k in labels){let i=$('cfg'+k);b[k]=i.type=='checkbox'?i.checked:i.type=='number'?Number(i.value):i.value}
 await write('config','PATCH',b);await load(true)
})
action($('apply'),async()=>{if(confirm('应用已保存的监听变更？如 IRC 断开请在游戏内重连。')){await write('listeners/apply','POST',{ack_disconnect:true});await statusNow()}})
action($('key'),async()=>{if($('secret').value){await write('llm/key','PUT',{key:$('secret').value});$('secret').value='';await load(true)}})
action($('erase'),async()=>{await write('llm/key','DELETE');await load(true)})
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
let templates=[]
function renderTemplates(){
 const needle=$('templateFilter').value.trim().toLowerCase()
 $('templateCount').textContent=templates.length
 $('templateList').replaceChildren(...templates.filter(t=>[t.template_id,t.zh_name,t.en_name,t.category,t.effect_zh].join(' ').toLowerCase().includes(needle)).map(t=>{
   const existing=terms.find(k=>!k.hidden&&k.name.trim().toLowerCase()===t.template_id)
   const el=node('div',''),heading=node('div','')
   heading.className='line'
   const score=t.default_score>0?'+'+t.default_score:t.default_score
   heading.append(node('strong',t.zh_name+' · '+t.en_name+' ('+score+')'),button(existing?'编辑覆盖':'新建覆盖',()=>{
     form(existing||{name:t.template_id,weight:Math.abs(t.default_score),polarity:t.default_score>0?'good':'bad',note:t.zh_name,enabled:true})
     $('test').value=t.template_id
     $('name').focus();window.scrollTo(0,0)
   }))
   el.append(heading,node('code',t.template_id),node('p',t.effect_zh+' · '+t.category+' · 成本 '+t.native_cost+(t.multiple_choice?' · 指定玩家':'')))
   return el
 }))
}
$('templateFilter').oninput=renderTemplates
function render(){
 renderTemplates()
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
