'use strict';
const $=id=>document.getElementById(id);
const icons={home:'M3 10 12 3l9 7M5 9v12h14V9M9 21v-7h6v7',search:'M21 21l-5-5M18 10a8 8 0 1 1-16 0 8 8 0 0 1 16 0',box:'m3 7 9-4 9 4v11l-9 4-9-4V7m0 0 9 5 9-5M12 12v10',camera:'M3 7h4l2-3h6l2 3h4v14H3V7m13 7a4 4 0 1 1-8 0 4 4 0 0 1 8 0',device:'M6 3h12v18H6V3m4 15h4M9 7h6',mic:'M9 4a3 3 0 0 1 6 0v8a3 3 0 0 1-6 0V4m-3 6v2a6 6 0 0 0 12 0v-2M12 18v4m-4 0h8'};
function icon(name){const s=document.createElementNS('http://www.w3.org/2000/svg','svg');s.setAttribute('viewBox','0 0 24 24');s.setAttribute('class','icon');s.setAttribute('aria-hidden','true');const p=document.createElementNS(s.namespaceURI,'path');p.setAttribute('d',icons[name]||icons.box);s.append(p);return s;}
document.querySelectorAll('[data-icon]').forEach(e=>e.append(icon(e.dataset.icon)));
function node(tag,text,cls){const e=document.createElement(tag);if(text!==undefined)e.textContent=text;if(cls)e.className=cls;return e;}
function button(text,fn,cls='secondary'){const e=node('button',text,cls);e.type='button';e.onclick=fn;return e;}
function empty(title,message,link){const e=node('div',undefined,'empty');e.append(icon('box'),node('h3',title),node('p',message));if(link){const a=node('a','실시간 촬영하기','button secondary');a.href='#observe';e.append(a);}return e;}
function displayName(item){return item.label||item.target;}
function date(value){return value?new Date(value).toLocaleString('ko-KR',{month:'long',day:'numeric',hour:'2-digit',minute:'2-digit'}):'시각 정보 없음';}
function ago(value){const m=Math.max(0,Math.floor((Date.now()-new Date(value))/60000));return m<1?'방금 전':m<60?m+'분 전':m<1440?Math.floor(m/60)+'시간 전':Math.floor(m/1440)+'일 전';}
function symbol(item){const symbols={'cell phone':'▯',remote:'⌁',book:'▤',cup:'♧',laptop:'▱',backpack:'♙',handbag:'♙',umbrella:'☂',clock:'◷'};return node('span',symbols[item.target]||'◇','item-symbol');}
let toastTimer;function toast(text){$('toast').textContent=text;$('toast').hidden=false;clearTimeout(toastTimer);toastTimer=setTimeout(()=>$('toast').hidden=true,4500);}
function errorText(e){return e.name==='AbortError'?'응답이 늦어지고 있어요. 잠시 후 다시 시도해 주세요.':e.message;}
async function api(url,options={},timeout=30000){const c=new AbortController(),timer=setTimeout(()=>c.abort(),timeout);try{const r=await fetch(url,{...options,signal:c.signal});const d=await r.json();if(!r.ok){const msg=d.error||d.detail;throw Error(typeof msg==='string'?msg:Array.isArray(msg)?msg.map(x=>String(x.msg||'입력값을 확인해 주세요.').replace(/^Value error, /,'')).join(' '):'입력값을 확인하거나 잠시 후 다시 시도해 주세요.');}return d;}finally{clearTimeout(timer);}}
const json=(method,data)=>({method,headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});
let overview={items:[],rooms:[],total:0},device={name:'집 안 카메라',ip:'',location:''},onlyFavorites=false,page='home';
const pages={home:['대시보드','A LITTLE LESS SEARCHING'],find:['기록 검색','FIND YOUR EVERYDAY'],items:['촬영 기록','EVERYTHING HAS A PLACE'],observe:['실시간 촬영','REMEMBER THIS MOMENT'],devices:['기기 연결','CONNECTED TO YOUR HOME']};
function route(){const next=location.hash.slice(1).split('?')[0];page=pages[next]?next:'home';for(const key of Object.keys(pages))$('page-'+key).hidden=key!==page;document.querySelectorAll('[data-page]').forEach(a=>{a.classList.toggle('active',a.dataset.page===page);if(a.dataset.page===page)a.setAttribute('aria-current','page');else a.removeAttribute('aria-current');});$('pageTitle').textContent=pages[page][0];$('pageEyebrow').textContent=pages[page][1];document.title=pages[page][0]+' · Homefinder';if(page!=='find'&&voiceOn)stopVoice();if(page==='items'){renderItems();refresh().catch(e=>{$('itemCount').textContent='목록 갱신 실패 · '+errorText(e);});}if(page==='devices')fillDevice();}
window.addEventListener('hashchange',route);
let overviewRequest=null,overviewSignature='';
function refresh(){
 if(overviewRequest)return overviewRequest;
 overviewRequest=(async()=>{
  const next=await api('/api/home/overview');const signature=JSON.stringify(next);
  overview=next;device=overview.device;
  if(signature!==overviewSignature){overviewSignature=signature;renderHome();renderFilters();renderItems();}
  $('serviceStatus').textContent='서버 연결됨';$('globalMessage').hidden=true;
 })().finally(()=>{overviewRequest=null;});
 return overviewRequest;
}

function renderHome(){$('statItems').textContent=overview.total;$('statRooms').textContent=overview.rooms.length;$('statFavorites').textContent=overview.favorite_count;const recent=$('recentItems');recent.replaceChildren();const recentKinds=new Map();for(const item of overview.items){const previous=recentKinds.get(item.target);if(!previous||new Date(item.last_seen)>new Date(previous.last_seen))recentKinds.set(item.target,item);}for(const item of [...recentKinds.values()].sort((a,b)=>new Date(b.last_seen)-new Date(a.last_seen)).slice(0,4)){const row=button('',()=>detail(item.id),'recent-row');row.append(symbol(item));const copy=node('span',undefined,'recent-copy');copy.append(node('strong',displayName(item)),node('small',item.location));row.append(copy,node('span',ago(item.last_seen),'time'));recent.append(row);}if(!recent.children.length)recent.append(empty('기록 없음','',true));const rooms=$('roomList');rooms.replaceChildren();for(const room of overview.rooms.slice(0,4)){const b=button('',()=>{$('roomFilter').value=room.location;location.hash='items';renderItems();},'room-row');b.append(icon('home'),node('span',room.location),node('small',room.count+'개  ›'));rooms.append(b);}if(!rooms.children.length)rooms.append(empty('공간 없음',''));}
function renderFilters(){const value=$('roomFilter').value;$('roomFilter').replaceChildren(new Option('모든 공간',''));$('knownRooms').replaceChildren();for(const r of overview.rooms){$('roomFilter').append(new Option(r.location,r.location));$('knownRooms').append(new Option(r.location,r.location));}$('roomFilter').value=value;}
function captureTitle(record){
 let detections=record.detections;
 if(typeof detections==='string'){try{detections=JSON.parse(detections);}catch{detections=[];}}
 const candidates=(Array.isArray(detections)?detections:[]).filter(d=>(d.label||d.class)&&Number.isFinite(Number(d.confidence))&&d.confidence!==null);
 const top=candidates.reduce((best,d)=>!best||Number(d.confidence)>Number(best.confidence)?d:best,null);
 if(top)return {label:top.label||top.class,confidence:Math.round(Number(top.confidence)*100)+'%'};
 return {label:record.detection_status==='recorded'?'탐지 없음':record.detection_status==='error'?'탐지 실패':'촬영 기록',confidence:''};
}
function localRecordDay(offset=0){const d=new Date();d.setDate(d.getDate()+offset);return new Intl.DateTimeFormat('sv-SE',{timeZone:'Asia/Seoul'}).format(d);}
let recordDay=localRecordDay(),recordNext=null,recordBusy=false,recordLoaded=false,recordMax=0,recordEpoch=0,recordShown=0;
async function renderItems(more=false){
 if(page!=='items'||recordBusy)return;
 recordBusy=true;const epoch=recordEpoch;
 $('recordsMore').disabled=true;
 try{
  const checking=recordLoaded&&!more;
  const params={limit:checking?1:30,...(recordDay?{day:recordDay}:{}),...(recordLoaded?{max_id:recordMax,after_id:recordMax}:{}),...(more&&recordNext?recordNext:{})};
  const d=await api('/api/home/capture-records?'+new URLSearchParams(params));
  if(epoch!==recordEpoch)return;
  if(checking){$('recordsNew').hidden=!d.new_count;$('recordsNew').textContent='새 기록 '+d.new_count+'개';return;}
  const grid=$('itemGrid');if(!more){grid.replaceChildren();recordShown=0;recordMax=d.max_id;$('recordsNew').hidden=true;}
  recordLoaded=true;recordNext=d.next;
  for(const record of d.records){
   const card=node('article',undefined,'item-card');
   if(record.photo){const img=node('img');img.src=record.photo;img.alt='촬영 기록 사진';img.loading='lazy';card.append(img);}else card.append(node('div','사진 없음','empty compact'));
   const title=captureTitle(record),head=node('div',undefined,'capture-card-title');head.append(node('h3',title.label));if(title.confidence)head.append(node('span',title.confidence,'pill'));card.append(head,node('p',(record.location||'장소 미지정')+' · '+new Date(record.created_at).toLocaleString('ko-KR',{hour12:false})),button('상세 보기',()=>captureDetail(record.id)));grid.append(card);recordShown++;
  }
  $('itemCount').textContent=recordShown+' / '+d.total+'개 기록';$('recordsMore').hidden=!recordNext;
  if(!recordShown){const e=empty('촬영 기록 없음','');e.style.gridColumn='1/-1';grid.append(e);}
 }catch(e){$('itemCount').textContent=errorText(e);}finally{recordBusy=false;$('recordsMore').disabled=false;if(epoch!==recordEpoch)renderItems();}
}
function resetRecordList(day=recordDay){recordDay=day;recordEpoch++;recordLoaded=false;recordNext=null;recordMax=0;$('recordDate').value=day;$('recordsNew').hidden=true;document.querySelectorAll('[data-record-day]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.recordDay==='all'?!day:day===localRecordDay(Number(b.dataset.recordDay)))));renderItems();}
$('itemFilter').oninput=renderItems;$('roomFilter').onchange=renderItems;$('favoriteFilter').onclick=()=>{onlyFavorites=!onlyFavorites;$('favoriteFilter').setAttribute('aria-pressed',String(onlyFavorites));$('favoriteFilter').textContent=onlyFavorites?'★ 즐겨찾기만':'☆ 즐겨찾기만';renderItems();};
let detailGeneration=0;
async function detail(id){
 const gen=++detailGeneration,wrap=$('itemDetail');wrap.replaceChildren(node('p','불러오는 중…','muted'));
 if(!$('itemDialog').open)$('itemDialog').showModal();
 try{
 const d=await api('/api/home/items/'+encodeURIComponent(id));if(gen!==detailGeneration)return;
 const item=d.item,header=node('div',undefined,'capture-detail-heading');
 header.append(node('h2',displayName(item)),node('p',item.location+' · 마지막 관측 '+date(item.last_seen),'muted'));wrap.replaceChildren(header);
 if(item.photo){
  const link=node('a',undefined,'capture-detail-photo');link.href=item.photo;link.target='_blank';link.rel='noopener';link.setAttribute('aria-label','사진 크게 보기');
  const image=node('img');image.src=item.photo;image.alt=displayName(item)+' 관측 사진';link.append(image);wrap.append(link,node('p','사진 촬영 · '+date(item.photo_at),'capture-detail-meta'));
 }else wrap.append(node('div','사진 없음','capture-detail-empty'));
 const detected=node('section',undefined,'capture-detail-section');detected.append(node('h3','관측 정보'));
 const detection=item.detection||{},row=node('div',undefined,'capture-detection');row.append(node('strong',displayName(item)),node('span',item.location),node('small',Number.isFinite(Number(detection.confidence))?Math.round(Number(detection.confidence)*100)+'%':''));detected.append(row);wrap.append(detected);
 appendPhotoDescription(wrap,item,gen);
 const owners=overview.items.filter(x=>x.owned&&x.target===item.target&&x.id!==item.id);
if(!item.owned&&owners.length){const mergeForm=node('form',undefined,'name-form'),select=node('select');select.setAttribute('aria-label','이미 등록한 같은 물건');select.append(new Option('같은 물건이라면 선택해 주세요',''));select.required=true;for(const owner of owners)select.append(new Option(displayName(owner)+' · '+owner.location,owner.id));const mergeButton=node('button','같은 물건으로 연결');mergeForm.append(select,mergeButton);mergeForm.onsubmit=async e=>{e.preventDefault();if(!select.value)return;mergeButton.disabled=true;try{await api('/api/items/'+encodeURIComponent(select.value)+'/confirm',json('POST',{candidate_id:item.id}));toast('선택한 물건의 이력에 연결했어요.');await refresh();await detail(select.value);}catch(err){toast(errorText(err));mergeButton.disabled=false;}};wrap.append(node('p','중복 기록 병합','small muted'),mergeForm);}
const history=node('section',undefined,'capture-detail-section'),historyHead=node('div',undefined,'section-head');historyHead.append(node('h3','관측 이력'),node('span',d.history.length+'건','pill'));history.append(historyHead);
 const list=node('ol',undefined,'record-history');for(const event of d.history){const li=node('li');li.append(node('strong',event.location),node('time',date(event.first_seen)+(event.first_seen!==event.last_seen?' → '+date(event.last_seen):'')));list.append(li);}history.append(list);if(!d.history.length)history.append(node('p','이력 없음','muted'));wrap.append(history);
 }catch(e){if(gen===detailGeneration)$('itemDetail').replaceChildren(node('p',errorText(e)));}}
$('closeDialog').onclick=()=>{detailGeneration++;$('itemDialog').close();};$('itemDialog').addEventListener('close',()=>detailGeneration++);
let searchGeneration=0,searchBusy=false;
async function search(text,fromVoice=false){text=text.trim();if(!text)return;const gen=++searchGeneration;searchBusy=true;$('findQuery').value=text;location.hash='find';$('searchSubmit').disabled=true;$('searchChoices').replaceChildren();$('searchResult').replaceChildren(empty('기록을 살펴보고 있어요','저장된 물건의 마지막 장소를 확인합니다.'));try{const d=await api('/api/search',json('POST',{text}));if(gen!==searchGeneration)return;renderSearch(d,text,gen);for(const c of d.candidates||[]){$('searchChoices').append(button(c.label,()=>search(c.label)));}if(fromVoice)api('/api/home/device/feedback',json('POST',{found:!!d.last_seen}),6000).catch(()=>{$('voiceStatus').textContent='검색은 완료됐지만 기기 표시를 보내지 못했어요.';});}catch(e){if(gen===searchGeneration)$('searchResult').replaceChildren(empty('기록을 불러오지 못했어요',errorText(e)));}finally{if(gen===searchGeneration){searchBusy=false;$('searchSubmit').disabled=false;}}}
function renderSearch(d,text,gen){
 const host=$('searchResult');host.replaceChildren();
 if(!d.last_seen){host.append(empty('검색 결과 없음',d.message));return;}
 const r=d.last_seen,card=node('article',undefined,'search-record-card');
 const header=node('div',undefined,'search-record-header'),heading=node('div');
 heading.append(node('p','최근 관측','eyebrow'),node('h2',r.label||r.target));header.append(heading,node('span',(r.count||1)+'개','pill'));card.append(header);
 const summary=node('div',undefined,'search-record-summary'),facts=node('dl',undefined,'search-record-facts');
 for(const [label,value] of [['장소',r.location],['관측 시각',new Date(r.seen_at).toLocaleString('ko-KR',{hour12:false})]]){const group=node('div');group.append(node('dt',label),node('dd',value));facts.append(group);}
 const info=node('div',undefined,'search-record-info');info.append(facts,node('p','마지막 관측 기준 · '+ago(r.seen_at),'small muted'));
 const match=d.item||overview.items.find(x=>x.target===r.target&&x.location===r.location);
 if(r.capture_record_id)info.append(button('상세 보기',()=>captureDetail(r.capture_record_id)));
 else if(match)info.append(button('상세 보기',()=>detail(match.id)));
 else if(r.id)info.append(button('상세 보기',()=>captureDetail(r.id,'observation')));
 summary.append(info);
 if(r.photo){const link=node('a',undefined,'search-record-photo');link.href=r.photo;link.target='_blank';link.rel='noopener';link.setAttribute('aria-label','관측 사진 크게 보기');const img=node('img');img.src=r.photo;img.alt='관측 당시 사진';link.append(img);summary.append(link);}card.append(summary);
 const answer=node('section',undefined,'search-ai-panel'),answerHead=node('div',undefined,'search-ai-header');
 const status=node('span','작성 중…','answer-status is-loading');status.setAttribute('role','status');answerHead.append(node('h3','AI 답변'),status);answer.append(answerHead);
 const answerText=node('p','', 'search-ai-text');answerText.hidden=true;answer.append(answerText);card.append(answer);host.append(card);
 appendSearchHistory(host,r.target);
 api('/api/search-answer',json('POST',{text}),120000).then(a=>{
  if(gen!==searchGeneration||!card.isConnected)return;
  answerText.hidden=false;answerText.textContent=a.message;status.classList.remove('is-loading');status.textContent=a.generated?'완료':'저장 기록 기준';
 }).catch(()=>{if(gen!==searchGeneration||!card.isConnected)return;status.classList.remove('is-loading');status.textContent='응답 실패';answerText.hidden=false;answerText.textContent=d.message;});
}
$('homeSearch').onsubmit=e=>{e.preventDefault();search($('homeQuery').value);};$('findForm').onsubmit=e=>{e.preventDefault();search($('findQuery').value);};document.querySelectorAll('[data-query]').forEach(b=>b.onclick=()=>search(b.dataset.query));
function fillDevice(){$('deviceName').value=device.name;$('deviceIp').value=device.ip;$('deviceLocation').value=device.location;}
$('deviceForm').onsubmit=async e=>{e.preventDefault();const b=e.submitter;b.disabled=true;try{stopVoice();if(capture.running&&capture.source==='pi')stopCapture();device=await api('/api/home/device',json('PUT',{name:$('deviceName').value,ip:$('deviceIp').value,location:$('deviceLocation').value}));$('deviceMessage').textContent='설정을 저장했어요. 연결 확인을 눌러 주세요.';$('deviceStatus').textContent='확인 전';toast('기기 연결을 저장했어요.');}catch(err){$('deviceMessage').textContent=errorText(err);}finally{b.disabled=false;}};
async function controlDevice(enabled){
 const buttons=[$('checkDevice'),$('disconnectDevice')];buttons.forEach(b=>b.disabled=true);
 if(!enabled){stopVoice();if(capture.running&&capture.source==='pi')stopCapture();}
 $('deviceStatus').textContent=enabled?'연결 중':'해제 중';
 try{const r=await api('/api/home/device/'+(enabled?'connect':'disconnect'),{method:'POST'},15000);$('deviceStatus').textContent=r.connected?'연결됨':'카메라·마이크 꺼짐';$('deviceMessage').textContent=r.message;}
 catch(e){$('deviceStatus').textContent='상태 확인 필요';$('deviceMessage').textContent=errorText(e)+(enabled?'':' 웹 수신은 중단했지만 Pi 카메라·마이크 종료는 확인되지 않았어요.');}
 finally{buttons.forEach(b=>b.disabled=false);}
}
$('checkDevice').onclick=()=>controlDevice(true);
$('disconnectDevice').onclick=()=>controlDevice(false);
// One camera source and one observation request at a time. Stopping invalidates every pending frame.
let capture={generation:0,running:false,stream:null,session:null,timer:null,controller:null,url:null,lastFrame:0,source:'local',location:''};
let observeBusy=false;
let previewTimer=null,previewBusy=false;
function closeSession(id){if(id)fetch('/api/camera-sessions/'+encodeURIComponent(id),{method:'DELETE',keepalive:true}).catch(()=>{});}
function stopCapture(){renderLiveDetections();clearTimeout(snapshotTimer);snapshotAbort?.abort();$('photoSaveStatus').textContent='';clearTimeout(previewTimer);window.HomefinderDetectionOverlay.clear();capture.generation++;capture.running=false;clearTimeout(capture.timer);capture.controller?.abort();capture.controller=null;capture.stream?.getTracks().forEach(t=>t.stop());capture.stream=null;closeSession(capture.session);capture.session=null;if(capture.url)URL.revokeObjectURL(capture.url);capture.url=null;capture.lastFrame=0;$('cameraVideo').srcObject=null;$('cameraVideo').hidden=true;$('cameraImage').hidden=true;$('cameraImage').removeAttribute('src');$('cameraEmpty').hidden=false;$('startCapture').disabled=false;$('stopCapture').disabled=true;$('cameraSource').disabled=false;$('captureLocation').disabled=false;$('savePhotos').disabled=false;$('recordingBanner').hidden=true;$('captureBadge').textContent='기록 종료';}
$('globalStop').onclick=$('stopCapture').onclick=()=>{stopCapture();$('captureStatus').textContent='기록을 종료했어요. 저장된 물건은 촬영 기록에서 확인하세요.';};
$('cameraSource').onchange=()=>{if($('cameraSource').value==='pi'&&device.location)$('captureLocation').value=device.location;};
$('startCapture').onclick=async()=>{const place=$('captureLocation').value.trim(),source=$('cameraSource').value;if(!place){toast('지금 있는 장소를 입력해 주세요.');$('captureLocation').focus();return;}if(source==='pi'&&!device.ip){toast('기기 연결에서 카메라 주소를 먼저 저장해 주세요.');location.hash='devices';return;}stopCapture();const gen=capture.generation;capture.running=true;capture.source=source;capture.location=place;capture.ip=device.ip;capture.savePhotos=$('savePhotos').checked;$('startCapture').disabled=true;$('stopCapture').disabled=false;$('cameraSource').disabled=true;$('captureLocation').disabled=true;$('savePhotos').disabled=true;$('captureBadge').textContent='연결 중';$('captureStatus').textContent='카메라를 연결하고 있어요…';$('sceneDescription').textContent='사진 설명은 촬영 기록에서 저장 사진으로 따로 요청할 수 있어요.';try{if(source==='local'){const stream=await navigator.mediaDevices.getUserMedia({video:{width:{ideal:1280}},audio:false});if(gen!==capture.generation){stream.getTracks().forEach(t=>t.stop());return;}capture.stream=stream;$('cameraVideo').srcObject=stream;$('cameraVideo').hidden=false;stream.getVideoTracks().forEach(t=>t.onended=()=>{if(gen===capture.generation)stopCapture();});await $('cameraVideo').play();}const session=await api('/api/camera-sessions',{method:'POST'});if(gen!==capture.generation){closeSession(session.session_id);return;}capture.session=session.session_id;$('recordingPlace').textContent=place;$('recordingBanner').hidden=false;$('captureBadge').textContent='기록 중';if(source==='pi')piStream(gen);else $('cameraEmpty').hidden=true;window.HomefinderDetectionOverlay.clear('화면에서 물건을 찾고 있어요…');preview(gen);tick(gen);snapshotLoop(gen);}catch(e){if(gen===capture.generation){stopCapture();$('captureStatus').textContent=e.name==='NotAllowedError'?'카메라 권한을 허용한 뒤 다시 시작해 주세요.':errorText(e);}}};
async function piStream(gen){while(capture.running&&gen===capture.generation){const c=new AbortController();capture.controller=c;let timer=setTimeout(()=>c.abort(),12000);try{const response=await fetch('/device/api/camera-stream?ip='+encodeURIComponent(capture.ip),{signal:c.signal});if(!response.ok||!response.body)throw Error('camera');const reader=response.body.getReader();let buffer=new Uint8Array();while(gen===capture.generation){const {value,done}=await reader.read();if(done)throw Error('stream ended');clearTimeout(timer);timer=setTimeout(()=>c.abort(),12000);const merged=new Uint8Array(buffer.length+value.length);merged.set(buffer);merged.set(value,buffer.length);buffer=merged;let start=-1,end=-1;for(let i=0;i<buffer.length-1;i++){if(start<0&&buffer[i]===255&&buffer[i+1]===216)start=i;else if(start>=0&&buffer[i]===255&&buffer[i+1]===217){end=i+2;break;}}while(start>=0&&end>start){const blob=new Blob([buffer.slice(start,end)],{type:'image/jpeg'});const url=URL.createObjectURL(blob);const image=new Image();image.src=url;try{await image.decode();if(gen!==capture.generation){URL.revokeObjectURL(url);return;}const old=capture.url;capture.url=url;$('cameraImage').src=url;$('cameraImage').hidden=false;$('cameraEmpty').hidden=true;capture.lastFrame=Date.now();if(old)URL.revokeObjectURL(old);$('captureBadge').textContent='기록 중';}catch{URL.revokeObjectURL(url);}buffer=buffer.slice(end);start=-1;end=-1;for(let i=0;i<buffer.length-1;i++){if(start<0&&buffer[i]===255&&buffer[i+1]===216)start=i;else if(start>=0&&buffer[i]===255&&buffer[i+1]===217){end=i+2;break;}}}if(buffer.length>4*1024*1024)throw Error('frame too large');}}catch(e){if(gen!==capture.generation)return;capture.lastFrame=0;window.HomefinderDetectionOverlay.clear();renderLiveDetections();$('cameraImage').hidden=true;$('cameraEmpty').hidden=false;$('captureBadge').textContent='재연결 중';$('captureStatus').textContent='카메라 연결이 끊겼어요. 연결을 다시 확인하고 있어요.';}finally{clearTimeout(timer);c.abort();}await new Promise(r=>setTimeout(r,2500));}}
async function frame(maxWidth=1280,quality=.85){const source=capture.source==='local'?$('cameraVideo'):$('cameraImage');if(capture.source==='pi'&&Date.now()-capture.lastFrame>5000)throw Error('새 카메라 화면을 기다리고 있어요.');const width=source.videoWidth||source.naturalWidth,height=source.videoHeight||source.naturalHeight;if(!width)throw Error('카메라 화면을 준비하고 있어요.');const c=document.createElement('canvas'),scale=Math.min(1,maxWidth/width);c.width=Math.round(width*scale);c.height=Math.round(height*scale);c.getContext('2d').drawImage(source,0,0,c.width,c.height);const capturedAt=Date.now();return new Promise((resolve,reject)=>c.toBlob(b=>{if(!b){reject(Error('화면을 기록하지 못했어요.'));return;}b.frameInfo={width:c.width,height:c.height,capturedAt};resolve(b);},'image/jpeg',quality));}
function renderLiveDetections(detections=[]){
 const counts=new Map();
 for(const x of detections){const name=x.label||x.class;counts.set(name,(counts.get(name)||0)+1);}
 $('detections').replaceChildren();$('detectionCount').textContent=String(detections.length);
 for(const [name,count] of counts){const row=node('div',undefined,'detection-row');row.append(node('span',name),node('span',count+'개'));$('detections').append(row);}
 if(!counts.size)$('detections').textContent='탐지 없음';
}
async function preview(gen){
 if(gen!==capture.generation||!capture.running)return;
 if(previewBusy){previewTimer=setTimeout(()=>preview(gen),250);return;}
 previewBusy=true;
 try{
  const body=await frame();
  if(gen!==capture.generation)return;
  const result=await api('/api/yolo-detect',{method:'POST',body},15000);
  if(gen!==capture.generation||!capture.running)return;
  window.HomefinderDetectionOverlay.render(result.detections,body.frameInfo);
  renderLiveDetections(result.detections||[]);
 }catch(error){
  if(gen===capture.generation){window.HomefinderDetectionOverlay.clear('탐지 대기 · '+errorText(error));renderLiveDetections();}
 }finally{
  previewBusy=false;
  if(gen===capture.generation&&capture.running)previewTimer=setTimeout(()=>preview(gen),500);
 }
}
async function tick(gen){if(gen!==capture.generation||!capture.running)return;if(observeBusy){capture.timer=setTimeout(()=>tick(gen),1000);return;}observeBusy=true;try{const body=await frame();if(gen!==capture.generation)return;const d=await api('/api/observe?'+new URLSearchParams({location:capture.location,session_id:capture.session,save_photos:String(capture.savePhotos)}),{method:'POST',body},90000);if(gen!==capture.generation)return;const counts={size:(d.detections||[]).length};$('captureStatus').textContent=date(new Date().toISOString())+' · '+(counts.size?'관측한 물건을 기록했어요.':'기존 기록은 그대로 유지돼요.');await refresh();}catch(e){if(gen===capture.generation){$('captureStatus').textContent=errorText(e)+' 연결된 동안 다시 시도합니다.';}}finally{observeBusy=false;if(gen===capture.generation&&capture.running)capture.timer=setTimeout(()=>tick(gen),4000);}}
let voiceOn=false,voiceSeq=null,voiceGeneration=0,voiceTimer=null;
function stopVoice(){voiceOn=false;voiceGeneration++;clearTimeout(voiceTimer);voiceSeq=null;$('voiceToggle').textContent='기기 음성으로 찾기';$('voiceStatus').textContent='Pi의 PTT 버튼으로 질문할 수 있어요.';}
$('voiceToggle').onclick=()=>{if(voiceOn){stopVoice();return;}if(!device.ip){toast('기기 주소를 먼저 저장해 주세요.');location.hash='devices';return;}voiceOn=true;voiceSeq=null;const gen=++voiceGeneration;$('voiceToggle').textContent='음성 수신 끄기';pollVoice(gen);};
async function pollVoice(gen){if(!voiceOn||gen!==voiceGeneration)return;try{const d=await api('/device/api/voice-poll?ip='+encodeURIComponent(device.ip),{},5000);if(gen!==voiceGeneration)return;$('voiceStatus').textContent='PTT 버튼을 누른 채 물건 이름을 말해 주세요.';if(voiceSeq===null||d.seq<voiceSeq){voiceSeq=d.seq;}else if(d.seq>voiceSeq&&!searchBusy){voiceSeq=d.seq;if(d.text.trim()){toast('들었어요: '+d.text);await search(d.text,true);}}}catch(e){if(gen===voiceGeneration)$('voiceStatus').textContent='기기 음성 연결을 다시 확인하고 있어요. 직접 입력도 가능해요.';}finally{if(gen===voiceGeneration&&voiceOn)voiceTimer=setTimeout(()=>pollVoice(gen),1500);}}
window.addEventListener('pagehide',()=>{stopVoice();stopCapture();});
route();refresh().then(fillDevice).catch(e=>{$('serviceStatus').textContent='연결 확인 필요';$('globalMessage').textContent='기록을 불러오지 못했어요. '+errorText(e);$('globalMessage').hidden=false;});

function appendPhotoDescription(parent,item,gen){
 const descriptionUrl=item.descriptionUrl||'/api/home/items/'+encodeURIComponent(item.id)+'/photo-description';
 const box=node('section',undefined,'vlm-panel');const header=node('div',undefined,'vlm-panel-header');header.append(node('h3','VLM 장면 설명'));box.append(header);
 const text=node('p',item.photo?'':'저장 사진 없음','vlm-panel-text');text.setAttribute('aria-live','polite');box.append(text);parent.append(box);
 if(!item.photo)return;
 const run=button('사진 설명하기',()=>start());header.append(run);
 
 const current=()=>gen===detailGeneration&&box.isConnected;
 function show(result){
  if(!current())return;
  if(result.photo!==item.photo){text.textContent='사진 변경됨 · 다시 열기';run.disabled=true;return;}
  run.disabled=result.status==='pending'||result.status==='done';
  run.textContent=result.status==='done'?'분석 완료':result.status==='pending'?'분석 중…':'사진 설명하기';
  text.textContent=result.status==='pending'?'사진 분석 중…':result.description||'';
  if(result.status==='pending')setTimeout(()=>poll(result.id),1800);
 }
 async function poll(id){if(!current())return;try{show(await api('/api/home/photo-descriptions/'+encodeURIComponent(id)));}catch(e){if(current()){text.textContent=errorText(e);run.disabled=false;run.textContent='상태 다시 확인';}}}
 async function start(){run.disabled=true;try{show(await api(descriptionUrl,{method:'POST'}));}catch(e){if(current()){text.textContent=errorText(e);run.disabled=false;}}}
 api(descriptionUrl).then(show).catch(e=>{if(current())text.textContent=errorText(e);});
}

let snapshotTimer, snapshotAbort;
async function snapshotLoop(gen){
 if(gen!==capture.generation||!capture.running )return;
 const started=performance.now();const controller=new AbortController();snapshotAbort=controller;
 const timeout=setTimeout(()=>controller.abort(),10000);
 try{
  const body=await frame(640,.85);
  if(gen!==capture.generation)return;
  const response=await fetch('/api/camera-snapshots?'+new URLSearchParams({session_id:capture.session,location:capture.location,save_photo:String(capture.savePhotos)}),{method:'POST',body,signal:controller.signal});
  if(!response.ok){const error=await response.json().catch(()=>({}));throw Error(error.detail||'사진 저장 실패');}
  const saved=await response.json();
  if(gen===capture.generation)$('photoSaveStatus').textContent=!saved.saved?'탐지 없음 · 저장 대기':capture.savePhotos?'기록·사진 저장 중 · 1초':'기록 저장 중 · 사진 꺼짐';
 }catch(e){if(gen===capture.generation)$('photoSaveStatus').textContent=errorText(e)+' · 재시도 중';}
 finally{clearTimeout(timeout);if(snapshotAbort===controller)snapshotAbort=null;if(gen===capture.generation&&capture.running)snapshotTimer=setTimeout(()=>snapshotLoop(gen),Math.max(0,1000-(performance.now()-started)));}
}


setInterval(()=>{if(page==='items'&&!document.hidden)refresh().catch(()=>{$('serviceStatus').textContent='목록 연결 확인 필요';});},2000);
window.addEventListener('focus',()=>{if(page==='items')refresh().catch(()=>{});});

$('recordDate').value=recordDay;
$('recordDate').onchange=()=>resetRecordList($('recordDate').value);
document.querySelectorAll('[data-record-day]').forEach(b=>b.onclick=()=>resetRecordList(b.dataset.recordDay==='all'?'':localRecordDay(Number(b.dataset.recordDay))));
$('recordsMore').onclick=()=>{if(recordNext)renderItems(true);};
$('recordsNew').onclick=()=>{resetRecordList();$('page-items').scrollIntoView({behavior:'smooth'});};
$('recordsTop').onclick=()=>$('page-items').scrollIntoView({behavior:'smooth'});
function updateRecordsTop(){$('recordsTop').hidden=page!=='items'||window.scrollY<400;}
window.addEventListener('scroll',updateRecordsTop,{passive:true});window.addEventListener('hashchange',updateRecordsTop);
setInterval(()=>{if(page==='items'&&!document.hidden)renderItems();},2000);


async function captureDetail(id,source='capture'){
 const base='/api/home/'+(source==='observation'?'observation-records':'capture-records')+'/'+encodeURIComponent(id);
 const gen=++detailGeneration,wrap=$('itemDetail');wrap.replaceChildren(node('p','불러오는 중…','muted'));
 if(!$('itemDialog').open)$('itemDialog').showModal();
 try{
  const record=await api(base);if(gen!==detailGeneration)return;
  const header=node('div',undefined,'capture-detail-heading');header.append(node('h2',captureTitle(record).label),node('p',(record.location||'장소 미지정')+' · '+new Date(record.created_at).toLocaleString('ko-KR',{hour12:false}),'muted'));wrap.replaceChildren(header);
  if(record.photo){
   const link=node('a',undefined,'capture-detail-photo');link.href=record.photo;link.target='_blank';link.rel='noopener';link.setAttribute('aria-label','사진 크게 보기');
   const image=node('img');image.src=record.photo;image.alt='탐지 결과가 표시된 촬영 사진';link.append(image);wrap.append(link);
   if(record.image_size)wrap.append(node('p',record.image_size.width+' × '+record.image_size.height+' · '+(record.bytes/1024).toFixed(1)+' KB','capture-detail-meta'));
  }else wrap.append(node('div','사진 없음','capture-detail-empty'));
  const section=node('section',undefined,'capture-detail-section'),head=node('div',undefined,'section-head');head.append(node('h3','탐지 결과'));
  if(record.detection_status==='recorded')head.append(node('span',record.detections.length+'개','pill'));section.append(head);
  if(record.detection_status==='recorded'&&record.detections.length){
   const groups=new Map();for(const d of record.detections){const label=d.label||d.class;if(!groups.has(label))groups.set(label,[]);groups.get(label).push(d.confidence);}
   for(const [label,scores] of groups){const row=node('div',undefined,'capture-detection');row.append(node('strong',label),node('span',scores.length+'개'),node('small',scores.filter(x=>Number.isFinite(Number(x))).map(x=>Math.round(Number(x)*100)+'%').join(' · ')));section.append(row);}
  }else section.append(node('p',record.detection_status==='recorded'?'탐지 없음':record.detection_status==='error'?'탐지 실패':'탐지 정보 없음','muted'));
  wrap.append(section);
  appendPhotoDescription(wrap,{id:record.id,photo:record.photo,photo_at:record.photo_at||record.created_at,descriptionUrl:base+'/photo-description'},gen);
 }catch(e){if(gen===detailGeneration)wrap.replaceChildren(node('p',errorText(e)));}
}

function appendSearchHistory(parent,target){
 const section=node('section',undefined,'search-history');
 const toggle=button('펼치기',()=>{const opened=toggle.getAttribute('aria-expanded')!=='true';toggle.setAttribute('aria-expanded',String(opened));toggle.textContent=opened?'접기':'펼치기';content.hidden=!opened;if(opened&&!loaded)load();});
 toggle.setAttribute('aria-expanded','false');
 const content=node('div'),list=node('div',undefined,'search-history-list'),status=node('p','','small muted');content.hidden=true;status.setAttribute('role','status');
 const more=button('더 보기',()=>load());more.hidden=true;content.append(list,status,more);const historyHead=node('div',undefined,'search-history-header');historyHead.append(node('h3','과거 기록'),toggle);section.append(historyHead,content);parent.append(section);
 let cursor=null,loaded=false,busy=false;
 async function load(){
  if(busy)return;busy=true;more.disabled=true;status.textContent='기록 불러오는 중…';
  try{
   const d=await api('/api/home/search-history?'+new URLSearchParams({target,limit:30,...(cursor||{})}));if(!section.isConnected)return;
   for(const record of d.records){
    const row=button('',()=>captureDetail(record.record_id,record.source),'search-history-row');
    if(record.photo){const image=node('img');image.src=record.photo;image.alt='관측 사진';image.loading='lazy';row.append(image);}else row.append(node('span','사진 없음','history-no-photo'));
    const copy=node('span',undefined,'search-history-copy');copy.append(node('strong',record.location||'장소 미지정'),node('span',new Date(record.created_at).toLocaleString('ko-KR',{hour12:false})),node('small',d.label+' '+record.count+'개'));row.append(copy,node('span','보기 ›'));list.append(row);
   }
   loaded=true;cursor=d.next;more.hidden=!cursor;status.textContent=list.children.length?'':'이전 기록 없음';
  }catch(e){status.textContent=errorText(e);more.hidden=false;more.textContent='다시 시도';}finally{busy=false;more.disabled=false;}
 }
}
