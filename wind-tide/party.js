/* Surge party: voice and text with up to 6 people, like a console party chat.
   Uses PeerJS (peerjs.min.js, loaded first) for WebRTC. The party leader's
   phone keeps the member list and passes text messages on; voice goes
   directly between every pair of people. */
{
const MAX=6;
const $=id=>document.getElementById(id);
const ls={get(k){try{return localStorage.getItem('surge:'+k)}catch(e){return null}},set(k,v){try{localStorage.setItem('surge:'+k,v)}catch(e){}}};
const P={peer:null,host:false,code:'',name:'',stream:null,muted:false,conns:new Map(),hostConn:null,roster:[],calls:new Map(),audio:new Map(),ac:null,meters:new Map(),timer:0};
const ALPH='ABCDEFGHJKMNPQRSTUVWXYZ23456789';
const newCode=()=>Array.from({length:6},()=>ALPH[Math.floor(Math.random()*ALPH.length)]).join('');
const cleanCode=s=>String(s||'').toUpperCase().replace(/[^A-Z0-9]/g,'').slice(0,6);
const pid=c=>'surge-party-'+c;

const panel=$('party'),btn=$('partyBtn');
function open(){panel.hidden=false;document.body.classList.add('sheet');(P.peer?$('pMsg'):$('pName')).focus({preventScroll:true})}
function close(){panel.hidden=true;document.body.classList.remove('sheet');btn.focus({preventScroll:true})}
btn.addEventListener('click',()=>panel.hidden?open():close());
$('pClose').addEventListener('click',close);
panel.addEventListener('keydown',e=>{if(e.key==='Escape')close()});
$('pName').value=ls.get('name')||'';
const say=t=>{$('pStatus').textContent=t};

function view(){
  const inP=!!P.peer&&!!P.code;
  $('pStart').hidden=inP;$('pIn').hidden=!inP;
  btn.textContent=inP?`🎧 Party · ${Math.max(1,P.roster.length)}`:'🎧 Party';
  btn.classList.toggle('live',inP);
  if(!inP)return;
  $('pCode').textContent=P.code;
  $('pMute').textContent=P.muted?'Unmute':'Mute';
  $('pMute').setAttribute('aria-pressed',String(P.muted));
  const me=P.peer.id;
  $('pPeople').innerHTML='';
  for(const m of P.roster){
    const li=document.createElement('li');li.dataset.id=m.id;
    const dot=document.createElement('i');dot.className='talk';li.append(dot);
    const n=document.createElement('span');n.textContent=m.name+(m.id===me?' (you)':'')+(m.host?' · leader':'');li.append(n);
    if(m.muted){const s=document.createElement('small');s.textContent='muted';li.append(s)}
    $('pPeople').append(li);
  }
}
function line(name,text,kind){
  const li=document.createElement('li');li.className=kind||'';
  if(name){const b=document.createElement('b');b.textContent=name;li.append(b,' ')}
  const s=document.createElement('span');s.textContent=text;li.append(s);
  const log=$('pLog');log.append(li);while(log.children.length>120)log.firstChild.remove();
  log.scrollTop=log.scrollHeight;
  if(panel.hidden&&kind!=='sys')btn.classList.add('ping');
}
btn.addEventListener('click',()=>btn.classList.remove('ping'));

/* ---------- audio ---------- */
async function mic(){
  try{
    P.stream=await navigator.mediaDevices.getUserMedia({audio:{echoCancellation:true,noiseSuppression:true,autoGainControl:true},video:false});
    return true;
  }catch(e){
    // No mic: join with a silent stream so you can still hear everyone.
    try{const ac=actx(),d=ac.createMediaStreamDestination();P.stream=d.stream}catch(_){P.stream=null}
    return false;
  }
}
function actx(){if(!P.ac){const A=window.AudioContext||window.webkitAudioContext;P.ac=new A()}if(P.ac.state==='suspended')P.ac.resume();return P.ac}
function meter(id,stream){
  try{
    const ac=actx(),src=ac.createMediaStreamSource(stream),an=ac.createAnalyser();an.fftSize=512;src.connect(an);
    P.meters.set(id,{an,buf:new Uint8Array(an.fftSize)});
    if(!P.timer)P.timer=setInterval(tick,150);
  }catch(e){}
}
function tick(){
  for(const [id,m] of P.meters){
    m.an.getByteTimeDomainData(m.buf);let s=0;for(const v of m.buf){const x=(v-128)/128;s+=x*x}
    const loud=Math.sqrt(s/m.buf.length)>.04&&!(id===P.peer?.id&&P.muted);
    const li=$('pPeople').querySelector(`li[data-id="${CSS.escape(id)}"]`);if(li)li.classList.toggle('on',loud);
  }
}
function play(id,stream){
  let a=P.audio.get(id);
  if(!a){a=document.createElement('audio');a.autoplay=true;a.playsInline=true;a.setAttribute('playsinline','');$('pAudio').append(a);P.audio.set(id,a)}
  a.srcObject=stream;a.play().catch(()=>say('Tap anywhere to hear the party.'));
  meter(id,stream);
}
document.addEventListener('pointerdown',()=>{if(P.ac)P.ac.resume();for(const a of P.audio.values())if(a.paused)a.play().catch(()=>{})},true);
function drop(id){
  const c=P.calls.get(id);P.calls.delete(id);try{c?.close()}catch(e){}
  const a=P.audio.get(id);if(a){a.srcObject=null;a.remove();P.audio.delete(id)}
  P.meters.delete(id);
}
function wireCall(c){
  P.calls.set(c.peer,c);
  c.on('stream',s=>play(c.peer,s));
  c.on('close',()=>drop(c.peer));
  c.on('error',()=>drop(c.peer));
}

/* ---------- peer setup ---------- */
function makePeer(id){
  return new Promise((res,rej)=>{
    const p=id?new Peer(id,{debug:0}):new Peer({debug:0});
    const t=setTimeout(()=>rej(new Error('timeout')),15000);
    p.on('open',()=>{clearTimeout(t);res(p)});
    p.on('error',e=>{clearTimeout(t);rej(e)});
  });
}
function common(p){
  p.on('call',c=>{if(!P.stream)return;c.answer(P.stream);wireCall(c)});
  p.on('disconnected',()=>{if(P.peer===p&&!p.destroyed){say('Connection dropped, reconnecting…');try{p.reconnect()}catch(e){}}});
  p.on('error',e=>{if(P.peer!==p)return;if(e.type==='peer-unavailable'){if(!P.host&&!P.roster.length){leave(true,'No party with that code. Check it and try again.')}}else say("Party connection problem. If it keeps happening, leave and join again.")});
}
function myName(){const n=$('pName').value.trim().slice(0,24)||'Mate';ls.set('name',n);P.name=n;return n}

async function start(){
  if(typeof Peer==='undefined'){say("The party feature needs the internet to load. Check your connection.");return}
  myName();say('Starting your party…');$('pGo').disabled=true;
  const hasMic=await mic();
  for(let i=0;i<4;i++){
    const code=newCode();
    try{
      const p=await makePeer(pid(code));
      P.peer=p;P.host=true;P.code=code;common(p);
      P.roster=[{id:p.id,name:P.name,host:true,muted:false}];
      if(P.stream)meter(p.id,P.stream);
      p.on('connection',hostConn);
      setHash();view();$('pLog').innerHTML='';
      line('','Party started. Send your mates the invite link.','sys');
      say(hasMic?'':'Your mic is off, so you can listen and text. Allow the microphone in Settings to talk.');
      $('pGo').disabled=false;return;
    }catch(e){if(e.type!=='unavailable-id'){say("Couldn't start a party right now. Check your connection and try again.");break}}
  }
  $('pGo').disabled=false;
}
function hostConn(c){
  c.on('open',()=>{
    if(P.roster.length>=MAX){c.send({t:'full'});setTimeout(()=>c.close(),500);return}
    const name=String(c.metadata?.name||'Mate').slice(0,24);
    P.conns.set(c.peer,c);
    P.roster.push({id:c.peer,name,host:false,muted:false});
    sendRoster();line('',`${name} joined`,'sys');view();
  });
  c.on('data',d=>{
    if(!d||typeof d!=='object')return;
    const m=P.roster.find(x=>x.id===c.peer);if(!m)return;
    if(d.t==='msg'){const text=String(d.text||'').slice(0,300);if(!text)return;bcast({t:'msg',name:m.name,text,kind:d.kind==='wx'?'wx':''});line(m.name,text,d.kind==='wx'?'wx':'')}
    else if(d.t==='state'){m.muted=!!d.muted;sendRoster();view()}
  });
  const gone=()=>{if(!P.conns.has(c.peer))return;P.conns.delete(c.peer);const m=P.roster.find(x=>x.id===c.peer);P.roster=P.roster.filter(x=>x.id!==c.peer);drop(c.peer);sendRoster();if(m)line('',`${m.name} left`,'sys');view()};
  c.on('close',gone);c.on('error',gone);
}
const bcast=o=>{for(const c of P.conns.values())if(c.open)c.send(o)};
const sendRoster=()=>bcast({t:'roster',list:P.roster});

async function join(raw){
  const code=cleanCode(raw);
  if(code.length!==6){say('Party codes are 6 letters and numbers.');return}
  if(typeof Peer==='undefined'){say("The party feature needs the internet to load. Check your connection.");return}
  myName();say('Joining…');$('pJoin').disabled=true;
  const hasMic=await mic();
  try{
    const p=await makePeer();
    P.peer=p;P.host=false;P.code=code;common(p);
    if(P.stream)meter(p.id,P.stream);
    const c=p.connect(pid(code),{reliable:true,metadata:{name:P.name}});
    P.hostConn=c;let first=true;
    const fail=P.fail=setTimeout(()=>{if(P.peer===p&&!P.roster.length)leave(true,'No party with that code, or it has ended.')},12000);
    c.on('data',d=>{
      if(!d||typeof d!=='object')return;
      if(d.t==='full'){clearTimeout(fail);leave(true,'That party is full (6 people).');return}
      if(d.t==='roster'&&Array.isArray(d.list)){
        clearTimeout(fail);
        const ids=new Set(d.list.map(x=>x.id));
        for(const id of [...P.calls.keys()])if(!ids.has(id))drop(id);
        P.roster=d.list.map(x=>({id:String(x.id),name:String(x.name||'Mate').slice(0,24),host:!!x.host,muted:!!x.muted}));
        if(first){first=false;setHash();$('pLog').innerHTML='';line('','You joined the party.','sys');say(hasMic?'':'Your mic is off, so you can listen and text. Allow the microphone in Settings to talk.');
          if(P.stream)for(const m of P.roster)if(m.id!==p.id&&!P.calls.has(m.id)){const call=p.call(m.id,P.stream,{metadata:{name:P.name}});if(call)wireCall(call)}}
        view();
      }
      else if(d.t==='msg')line(String(d.name||''),String(d.text||'').slice(0,300),d.kind==='wx'?'wx':'');
      else if(d.t==='end'){line('','The leader ended the party.','sys');leave(true,'The party has ended.')}
    });
    c.on('close',()=>{if(P.hostConn===c&&P.peer){line('','The party ended.','sys');leave(true,'The party has ended.')}});
  }catch(e){leave(true,"Couldn't reach the party service. Check your connection and try again.")}
  $('pJoin').disabled=false;
}

function send(text,kind){
  text=String(text||'').trim().slice(0,300);if(!text||!P.peer)return;
  if(P.host){bcast({t:'msg',name:P.name,text,kind});line(P.name,text,kind)}
  else if(P.hostConn?.open){P.hostConn.send({t:'msg',text,kind})}
}
function leave(quiet,msg){
  clearTimeout(P.fail);if(P.host)bcast({t:'end'});
  const p=P.peer;P.peer=null;
  for(const id of [...P.calls.keys(),...P.audio.keys()])drop(id);
  P.stream?.getTracks().forEach(t=>t.stop());P.stream=null;
  for(const c of [...P.conns.values(),P.hostConn])try{c?.close()}catch(e){}
  P.conns.clear();P.hostConn=null;P.roster=[];P.code='';P.host=false;P.muted=false;P.meters.clear();clearInterval(P.timer);P.timer=0;
  setTimeout(()=>{try{p?.destroy()}catch(e){}},300);
  if(location.hash.startsWith('#party-'))history.replaceState(null,'',location.pathname+location.search);
  view();if(msg)say(msg);else if(!quiet)say('');
}
function setHash(){history.replaceState(null,'',location.pathname+location.search+'#party-'+P.code)}
const invite=()=>location.origin+location.pathname+'#party-'+P.code;

$('pGo').addEventListener('click',start);
$('pJoinForm').addEventListener('submit',e=>{e.preventDefault();join($('pJoinCode').value)});
$('pChat').addEventListener('submit',e=>{e.preventDefault();send($('pMsg').value);$('pMsg').value=''});
$('pWx').addEventListener('click',()=>{const s=window.surgeNow?.();if(s)send(s,'wx');else say('The forecast is still loading.')});
$('pMute').addEventListener('click',()=>{P.muted=!P.muted;P.stream?.getAudioTracks().forEach(t=>t.enabled=!P.muted);
  if(P.host){const me=P.roster.find(x=>x.id===P.peer.id);if(me)me.muted=P.muted;sendRoster()}else if(P.hostConn?.open)P.hostConn.send({t:'state',muted:P.muted});view()});
$('pLeave').addEventListener('click',()=>leave(false));
$('pInvite').addEventListener('click',async()=>{
  const url=invite(),text=`Join my Surge party, code ${P.code}`;
  if(navigator.share){try{await navigator.share({title:'Surge party',text,url});return}catch(e){if(e.name==='AbortError')return}}
  try{await navigator.clipboard.writeText(url);say('Invite link copied.')}catch(e){say(`Send your mates the code ${P.code}.`)}
});
addEventListener('pagehide',()=>{if(P.peer)leave(true)});
// The app waits to install an update while you're in a party, so the party isn't cut off.
window.surgePartyLive=()=>!!P.peer;

// Opened from an invite link: fill in the code and show the party sheet.
const m=location.hash.match(/^#party-([A-Za-z0-9]{6})$/);
if(m){$('pJoinCode').value=cleanCode(m[1]);open();say('Add your name, then tap Join.')}
view();
}
