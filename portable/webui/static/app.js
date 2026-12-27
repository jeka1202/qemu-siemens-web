const $ = (id) => document.getElementById(id);
let configData = null;
let statusData = null;
let screenBusy = false;
let statusTimer = null;
let screenTimer = null;
let activeKeys = new Set();
let patchStates = [];
let selectedPatchId = null;
let patchBusy = false;
let patchMode = 'repo';
let repoCatalog = null;
let repoPatches = [];
let selectedRepoId = null;
let repoDetail = null;
let repoBusy = false;
let repoManualTarget = false;
let fileProfile = null;
let fileStatus = null;
let phonePath = "";
let phoneDrive = "0";
let phoneDrives = [];
let pcPath = "";
let phoneItems = [];
let pcItems = [];
let selectedPhoneItem = null;
let selectedPcItem = null;
let editorTarget = null;

const CODE_TO_KEY = {
  ArrowUp:'up',ArrowDown:'down',ArrowLeft:'left',ArrowRight:'right',
  Enter:'center',NumpadEnter:'center',F1:'left_soft',F2:'right_soft',F3:'send',F4:'end',Escape:'end',
  F5:'music',F6:'play',F7:'ptt',F8:'camera',F9:'browser',Backspace:'clear',
  NumpadAdd:'vol_up',NumpadSubtract:'vol_down',
  Digit0:'0',Digit1:'1',Digit2:'2',Digit3:'3',Digit4:'4',Digit5:'5',Digit6:'6',Digit7:'7',Digit8:'8',Digit9:'9',
  Numpad0:'0',Numpad1:'1',Numpad2:'2',Numpad3:'3',Numpad4:'4',Numpad5:'5',Numpad6:'6',Numpad7:'7',Numpad8:'8',Numpad9:'9',
  NumpadMultiply:'star',Backquote:'star',NumpadDivide:'hash',Slash:'hash'
};

async function api(path, options={}) {
  const res = await fetch(path, {cache:'no-store', ...options});
  const ct = res.headers.get('content-type') || '';
  const data = ct.includes('application/json') ? await res.json() : await res.text();
  if (!res.ok || data?.ok === false) throw new Error(data?.error || `${res.status} ${res.statusText}`);
  return data;
}
function post(path, body={}) { return api(path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}); }
function action(text, cls='') { const e=$('actionStatus'); e.textContent=text; e.className='action-status '+cls; }
function showPatch(text, ok=null) {
  const e=$('patchResult');
  if(!e) return;
  e.textContent=text ?? '';
  let cls='patch-result';
  if(ok===true) cls+=' ok';
  else if(ok===false) cls+=' bad';
  else if(!text) cls+=' empty';
  e.className=cls;
}
function fmtUptime(sec){sec=Math.max(0,Math.floor(sec||0));const m=Math.floor(sec/60),s=sec%60,h=Math.floor(m/60);return h?`${h}ч ${m%60}м ${s}с`:`${m}м ${s}с`;}

function populateSelect(sel, items, selected, textFn, idKey='id') {
  sel.innerHTML='';
  for(const item of items){const o=document.createElement('option');o.value=item[idKey];o.textContent=textFn(item);sel.appendChild(o);}
  if(selected && [...sel.options].some(o=>o.value===selected)) sel.value=selected;
}

async function loadConfig(preserve=true){
  const oldFlash=preserve?$('flashSelect').value:'';
  configData=await api('/api/config');
  const d=configData.defaults;
  const transparent=$('transparentProxyCheck');
  if(transparent){
    transparent.disabled=!configData.transparent_proxy_supported;
    if(!preserve || transparent.disabled) transparent.checked=!!configData.transparent_proxy_supported;
  }
  populateSelect($('flashSelect'),configData.fullflashes,oldFlash||d.flash,x=>`${x.name} — ${x.size_mib} MiB`);
  populateSelect($('boardSelect'),configData.boards,$('boardSelect').value||d.board,x=>`${x.vendor?x.vendor+' ':''}${x.model} (${x.id.replace('.toml','')})`,'id');
  if(!$('otp0Input').value) $('otp0Input').value=d.otp0;
  if(!$('otp1Input').value) $('otp1Input').value=d.otp1;
  if(!preserve){$('simSelect').value=d.sim;$('startupSelect').value=d.startup;$('timingSelect').value=d.timing;$('operatorInput').value=d.operator;$('headlessCheck').checked=d.headless;$('persistentCheck').checked=d.persistent!==false;$('writableCheck').checked=!!d.writable;$('mmcCheck').checked=!!d.mmc_enabled;$('serialBackendSelect').value=d.serial_backend||'webui_tcp';$('serialQemuDeviceInput').value=d.serial_qemu_device||'COM8';$('serialWebuiDeviceInput').value=d.serial_webui_device||'COM9';$('serialBaudrateSelect').value=String(d.serial_baudrate||115200);}
  syncSerialControls();
  syncStorageChecks();
  updateBoardDebug();
}

function selectedBoard(){const v=$('boardSelect').value;const actual=(v==='auto' && statusData?.running && statusData.config?.source_flash===$('flashSelect').value)?statusData.config.board:v;return configData?.boards.find(b=>b.id===actual)||null;}
function updateBoardDebug(){
  const b=selectedBoard(); if(!b)return;
  const avail=new Set(b.available_phone_keys||[]);
  const endFallback=b.end_mode==='volume_down_fallback';

  document.querySelectorAll('.phone-key[data-key]').forEach(btn=>{
    const key=btn.dataset.key;
    const usable=avail.has(key) || (key==='end' && endFallback);
    btn.classList.toggle('unavailable',!usable);
    btn.classList.toggle('compat',key==='end' && endFallback);
    if(key==='end' && endFallback){
      btn.title='Красная: совместимый Back/Cancel — отправляется как VOL− / KP_SUBTRACT';
    }else{
      btn.title=avail.has(key)?`Board: ${key}`:`${key}: отсутствует в keyboard map выбранного board`;
    }
  });

  const end=document.querySelector('.phone-key[data-key="end"]');
  if(end) end.classList.toggle('unsupported',endFallback);
  const warning=$('boardKeyWarning');
  warning.textContent=b.warning||'';
  warning.classList.toggle('hidden',!b.warning);
  syncStorageChecks();

  const rows=Object.entries(b.raw_keyboard||{}).map(([name,v])=>`<tr><td>${escapeHtml(name)}</td><td>KP_IN ${v[0]}</td><td>KP_OUT ${v.slice(1).join(', ')}</td></tr>`).join('');
  $('keyMatrix').innerHTML=`<table class="matrix-table"><thead><tr><th>Key</th><th>Input</th><th>Output(s)</th></tr></thead><tbody>${rows||'<tr><td colspan=3>Нет данных</td></tr>'}</tbody></table>`;
  $('debugDump').textContent=JSON.stringify({
    board:b.id,
    model:b.model,
    available_phone_keys:b.available_phone_keys,
    end_mode:b.end_mode,
    end_fallback_key:b.end_fallback_key,
    peripheral_keys:b.peripheral_keys,
    warning:b.warning,
    raw_keyboard:b.raw_keyboard
  },null,2);
}
function escapeHtml(s){return String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));}

function syncStorageChecks(){
  const persistent=$('persistentCheck')?.checked!==false;
  if($('writableCheck')){$('writableCheck').disabled=persistent;if(persistent)$('writableCheck').checked=false;}
  const b=selectedBoard();
  if($('mmcCheck')){
    $('mmcCheck').disabled=!b?.supports_mmc;
    if(!b?.supports_mmc)$('mmcCheck').checked=false;
    $('mmcCheck').parentElement.title=b?.supports_mmc?'Board содержит MMC/SD линии. Подключение зависит от реализации MMCI в QEMU.':'У выбранного board не найдено MMC/SD линий.';
  }
}
$('persistentCheck')?.addEventListener('change',syncStorageChecks);

function syncSerialControls(){
  const com=$('serialBackendSelect').value==='virtual_com';
  for(const id of ['serialQemuDeviceInput','serialWebuiDeviceInput','serialBaudrateSelect']) $(id).disabled=!com;
  for(const id of ['serialQemuDeviceLabel','serialWebuiDeviceLabel','serialBaudrateLabel']) $(id).hidden=!com;
}
$('serialBackendSelect')?.addEventListener('change',syncSerialControls);

function collectStartConfig(){return {flash:$('flashSelect').value,board:$('boardSelect').value,sim:$('simSelect').value,startup:$('startupSelect').value,timing:$('timingSelect').value,operator:$('operatorInput').value,otp0:$('otp0Input').value,otp1:$('otp1Input').value,headless:$('headlessCheck').checked,packet_trace:$('packetTraceCheck').checked,transparent_proxy:!$('transparentProxyCheck').disabled&&$('transparentProxyCheck').checked,persistent:$('persistentCheck').checked,writable:$('writableCheck').checked,mmc_enabled:$('mmcCheck').checked,serial_backend:$('serialBackendSelect').value,serial_qemu_device:$('serialQemuDeviceInput').value.trim(),serial_webui_device:$('serialWebuiDeviceInput').value.trim(),serial_baudrate:Number($('serialBaudrateSelect').value)||115200};}

async function refreshStatus(){
  try{const s=await api('/api/status');statusData=s;renderStatus(s);}catch(e){console.warn(e);}
}
let detectedBoardRendered='';
function renderStatus(s){
  const key=s.running?(s.config?.board||''):'';
  if(key!==detectedBoardRendered){detectedBoardRendered=key;updateBoardDebug();}
  const r=!!s.running; const badge=$('runBadge');badge.classList.toggle('running',r);badge.classList.toggle('stopped',!r);badge.querySelector('span:last-child').textContent=r?'QEMU работает':'QEMU остановлен';
  $('startBtn').disabled=r;$('stopBtn').disabled=!r;$('resetBtn').disabled=!r;$('pauseBtn').disabled=!r;$('resumeBtn').disabled=!r;
  $('pidVal').textContent=s.pid??'—';$('uptimeVal').textContent=r?fmtUptime(s.uptime):'—';$('qmpVal').textContent=s.qmp||'—';$('currentFlash').textContent=s.config?.flash||'—';$('sourceFlashVal').textContent=s.config?.source_flash||'—';$('profileVal').textContent=s.config?.profile_id||'—';$('currentBoard').textContent=s.config?.board||'—';
  const sb=s.serial_bridge||{};
  $('serialBackendVal').textContent=sb.backend==='serial'?`${s.config?.serial_qemu_device||'?'} ↔ ${sb.device||'?'} @ ${sb.baudrate||115200}`:`TCP ${sb.host||'127.0.0.1'}:${sb.port||4457}`;
  if(s.last_key){
    const fb=s.last_key.fallback?` → ${s.last_key.effective_key}`:'';
    $('lastKey').textContent=`${s.last_key.key}${fb} ${s.last_key.down?'DOWN':'UP'}`;
    $('lastQcode').textContent=s.last_key.qcode;
  }
  if(!r){$('phoneScreen').style.display='none';$('screenPlaceholder').style.display='flex';}
  else {$('screenPlaceholder').style.display='none';}
}

async function refreshScreen(){
  if(screenBusy||!statusData?.running)return;screenBusy=true;
  try{
    const res=await fetch('/api/screen.png?t='+Date.now(),{cache:'no-store'});
    if(!res.ok)throw new Error(await res.text());
    const blob=await res.blob(),url=URL.createObjectURL(blob),img=$('phoneScreen');
    const old=img.dataset.url;img.onload=()=>{img.style.display='block';if(old)URL.revokeObjectURL(old);};img.src=url;img.dataset.url=url;
  }catch(e){console.debug('screen',e);}finally{screenBusy=false;}
}

async function sendKey(key,down){
  const btn=document.querySelector(`.phone-key[data-key="${CSS.escape(key)}"]`);
  if(btn)btn.classList.toggle('pressed',down);
  $('lastKey').textContent=`${key} ${down?'DOWN':'UP'}`;
  $('lastQcode').textContent=configData?.phone_to_qcode?.[key]||'—';
  try{
    const r=await post('/api/key',{key,down});
    const ev=r.event||{};
    const fb=ev.fallback?` → ${ev.effective_key}`:'';
    $('lastKey').textContent=`${ev.key||key}${fb} ${ev.down?'DOWN':'UP'}`;
    $('lastQcode').textContent=ev.qcode||'—';
  }catch(e){
    if(statusData?.running)action(`Клавиша ${key}: ${e.message}`,'error');
  }
}
function keyDown(key){if(activeKeys.has(key))return;activeKeys.add(key);sendKey(key,true);}
function keyUp(key){if(!activeKeys.has(key))return;activeKeys.delete(key);sendKey(key,false);}

document.querySelectorAll('.phone-key[data-key]').forEach(btn=>{
  const key=btn.dataset.key;
  btn.addEventListener('pointerdown',e=>{e.preventDefault();btn.setPointerCapture?.(e.pointerId);keyDown(key);});
  const up=e=>{e.preventDefault();keyUp(key)};
  btn.addEventListener('pointerup',up);btn.addEventListener('pointercancel',up);btn.addEventListener('lostpointercapture',()=>keyUp(key));
});
window.addEventListener('keydown',e=>{const key=CODE_TO_KEY[e.code];if(!key||e.repeat||['INPUT','SELECT','TEXTAREA'].includes(document.activeElement?.tagName))return;e.preventDefault();keyDown(key);});
window.addEventListener('keyup',e=>{const key=CODE_TO_KEY[e.code];if(!key)return;e.preventDefault();keyUp(key);});
window.addEventListener('blur',()=>{for(const k of [...activeKeys])keyUp(k);});

$('startBtn').onclick=async()=>{try{action('Запускаю QEMU…');const r=await post('/api/start',collectStartConfig());renderStatus(r.status);action('QEMU запущен, QMP подключён.','ok');if(document.querySelector('.tab[data-tab="patches"]')?.classList.contains('active'))refreshActivePatchView();}catch(e){action(e.message,'error');refreshStatus();}};
$('stopBtn').onclick=async()=>{try{action('Останавливаю…');const r=await post('/api/stop');renderStatus(r.status);action('QEMU остановлен.','ok');if(document.querySelector('.tab[data-tab="patches"]')?.classList.contains('active'))refreshActivePatchView();}catch(e){action(e.message,'error');}};
for(const [id,command] of [['resetBtn','reset'],['pauseBtn','pause'],['resumeBtn','resume']]) $(id).onclick=async()=>{try{await post('/api/control',{command});action(`${command}: OK`,'ok');}catch(e){action(e.message,'error');}};
$('boardSelect').onchange=()=>{updateBoardDebug();if(!repoManualTarget&&document.querySelector('.tab[data-tab="patches"]')?.classList.contains('active')&&patchMode==='repo')loadRepoCatalog(false,selectedRepoId);};
$('flashSelect').onchange=()=>{repoManualTarget=false;selectedRepoId=null;fileProfile=null;if(document.querySelector('.tab[data-tab="patches"]')?.classList.contains('active')) refreshActivePatchView();if(document.querySelector('.tab[data-tab="files"]')?.classList.contains('active')) refreshFileManager();};
function updateLcdLayout(){
 const img=$('phoneScreen'),sel=$('scaleSelect'),root=document.documentElement;
 const w=img.naturalWidth||132,h=img.naturalHeight||176,n=Number(sel.value);
 root.style.setProperty('--lcd-ratio',w+'/'+h);root.style.setProperty('--lcd-ratio-number',String(w/h));
 root.style.setProperty('--lcd-target',sel.value==='auto'?'100%':(w*n)+'px');
}
$('scaleSelect').onchange=()=>{localStorage.setItem('siemens.lcdScale', $('scaleSelect').value);updateLcdLayout();};
const savedScale=localStorage.getItem('siemens.lcdScale');
if([...$('scaleSelect').options].some(o=>o.value===savedScale))$('scaleSelect').value=savedScale;
$('phoneScreen').addEventListener('load',updateLcdLayout);
$('phoneFocusBtn').onclick=()=>{
 const on=document.body.classList.toggle('phone-focus');
 $('phoneFocusBtn').setAttribute('aria-pressed',String(on));
 $('phoneFocusBtn').textContent=on?'Вернуть панели':'Телефон крупно';
 updateLcdLayout();
};
$('viewPanelsBtn').onclick=()=>{const on=document.body.classList.toggle('mobile-controls');document.body.classList.remove('phone-focus');$('phoneFocusBtn').setAttribute('aria-pressed','false');$('phoneFocusBtn').textContent='Телефон крупно';$('viewPanelsBtn').setAttribute('aria-pressed',String(on));$('viewPanelsBtn').textContent=on?'Телефон':'Панели';};
updateLcdLayout();

function currentPatchTarget(){
  const selected=$('flashSelect').value||'';
  const cfg=statusData?.config||{};
  if(statusData?.running && cfg.flash)return cfg.flash;
  if(cfg.persistent && cfg.flash && cfg.source_flash===selected)return cfg.flash;
  const board=$('boardSelect').value;
  const normal=p=>String(p||'').replace(/\\/g,'/').toLowerCase();
  const matches=(configData?.profiles||[]).filter(p=>normal(p.source).endsWith('/'+normal(selected))&&(board==='auto'||p.board===board));
  if(matches.length===1)return matches[0].phone;
  return selected;
}
function updatePatchTargetBox(){
  const source=currentPatchTarget();
  const flash=configData?.fullflashes.find(f=>f.id===source);
  $('patchTargetName').textContent=flash?.name || source || '—';
  $('patchTargetHint').textContent=statusData?.running
    ? 'Используется FullFlash запущенного QEMU. При изменении патча QEMU будет остановлен автоматически.'
    : 'QEMU остановлен. Используется FullFlash, выбранный на вкладке «Эмулятор».';
}
function patchStateText(state){
  return ({
    applied:'Применён',
    not_applied:'Не применён',
    partial:'Частично',
    conflict:'Конфликт',
    neutral:'Без изменений',
    error:'Ошибка',
    cloud:'Не скачан',
    local:'Локально'
  })[state] || state || '—';
}
function patchStateClass(state){
  if(state==='not_applied') return 'not-applied';
  if(state==='applied') return 'applied';
  if(state==='cloud'||state==='local') return state;
  if(state==='partial'||state==='conflict'||state==='neutral') return 'conflict';
  return 'error';
}
function setModeButtons(){
  $('patchModeRepoBtn').classList.toggle('active',patchMode==='repo');
  $('patchModeLocalBtn').classList.toggle('active',patchMode==='local');
  $('patchRepoPane').classList.toggle('active',patchMode==='repo');
  $('patchLocalPane').classList.toggle('active',patchMode==='local');
}
async function setPatchMode(mode){
  patchMode=mode;
  setModeButtons();
  localStorage.setItem('patch-mode',mode);
  await refreshActivePatchView();
}
function refreshActivePatchView(force=false){
  updatePatchTargetBox();
  return patchMode==='repo' ? loadRepoCatalog(force,selectedRepoId) : refreshPatchStates(selectedPatchId);
}

/* ------------------------- local patch library ------------------------- */
function patchById(id){return patchStates.find(p=>p.id===id)||null;}
function setPatchBusy(busy){
  patchBusy=busy;
  $('patchRefreshBtn').disabled=busy||repoBusy;
  $('patchUploadBtn').disabled=busy;
  renderSelectedPatch();
}
async function refreshPatchStates(selectId=null){
  if(patchBusy) return;
  updatePatchTargetBox();
  const source=currentPatchTarget();
  if(!source){
    patchStates=[];selectedPatchId=null;renderPatchList();renderSelectedPatch();return;
  }
  $('patchList').innerHTML='<div class="patch-list-empty">Проверяю состояния VKP…</div>';
  try{
    const r=await post('/api/patch/states',{source});
    patchStates=r.states||[];
    if(selectId && patchStates.some(p=>p.id===selectId)) selectedPatchId=selectId;
    else if(selectedPatchId && !patchStates.some(p=>p.id===selectedPatchId)) selectedPatchId=null;
    if(!selectedPatchId && patchStates.length) selectedPatchId=patchStates[0].id;
    renderPatchList();
    renderSelectedPatch();
  }catch(e){
    patchStates=[];
    $('patchList').innerHTML=`<div class="patch-list-empty error-text">${escapeHtml(e.message)}</div>`;
    showPatch(e.message,false);
  }
}
function renderPatchList(){
  const host=$('patchList');
  if(!host) return;
  if(!patchStates.length){host.innerHTML='<div class="patch-list-empty">Нет локальных VKP-патчей.</div>';return;}
  host.innerHTML='';
  for(const p of patchStates){
    const item=document.createElement('button');
    item.type='button';
    item.className=`patch-item ${patchStateClass(p.state)}${p.id===selectedPatchId?' selected':''}`;
    item.dataset.patchId=p.id;
    const isKibab=p.origin==='kibab';
    const patchName=isKibab?(p.title||p.name):(p.name||p.title||'Без имени');
    const sub=isKibab?`💾 Kibab #${p.remote_id||'?'} • ${p.name}`:((p.title&&p.title!==patchName)?p.title:'');
    item.innerHTML=`<span class="patch-status-dot"></span><span class="patch-item-text"><b>${escapeHtml(patchName)}</b>${sub?`<small>${escapeHtml(sub)}</small>`:''}</span><span class="patch-item-state">${escapeHtml(patchStateText(p.state))}</span>`;
    item.onclick=()=>{selectedPatchId=p.id;renderPatchList();renderSelectedPatch();};
    host.appendChild(item);
  }
  fitRepoPatchListToViewport();
}
function renderSelectedPatch(){
  const p=patchById(selectedPatchId);
  $('patchDetailEmpty').classList.toggle('hidden',!!p);
  $('patchDetailBody').classList.toggle('hidden',!p);
  if(!p) return;
  $('patchDetailTitle').textContent=p.origin==='kibab'?(p.title||p.name):(p.name||p.title);
  $('patchDetailFile').textContent=p.origin==='kibab'?`Kibab #${p.remote_id||'?'} • ${p.name}`:((p.title&&p.title!==p.name)?p.title:'');
  const badge=$('patchDetailState');
  badge.textContent=patchStateText(p.state);
  badge.className=`patch-state-badge ${patchStateClass(p.state)}`;
  $('patchWrites').textContent=p.write_count??'—';
  $('patchBytes').textContent=p.total_patch_bytes??'—';
  $('patchRange').textContent=p.first_address_hex&&p.last_address_hex?`${p.first_address_hex} … ${p.last_address_hex}`:'—';
  $('patchApplySelectedBtn').disabled=patchBusy || p.state!=='not_applied';
  $('patchRevertSelectedBtn').disabled=patchBusy || p.state!=='applied';

  if(p.state==='conflict'||p.state==='partial'||p.state==='error'){
    const details=p.error || (p.conflicts||[]).slice(0,4).map(c=>`${c.address_hex||''}: ${c.reason||'mismatch'}`).join('\n');
    showPatch(`${patchStateText(p.state)}. Патч нельзя безопасно применить/снять, пока байты не соответствуют OLD или NEW.\n${details}`.trim(),false);
  }else if(!patchBusy){
    showPatch(p.state==='applied'?'Этот патч уже установлен. Можно снять его кнопкой «Снять патч».':'Патч не установлен и совместим с выбранным FullFlash.',true);
  }
}
async function manageSelectedPatch(actionName){
  const p=patchById(selectedPatchId);
  const source=currentPatchTarget();
  if(!p||!source) return;
  const applying=actionName==='apply';
  const expected=applying?'not_applied':'applied';
  if(p.state!==expected){showPatch(`Операция недоступна: состояние патча — ${patchStateText(p.state)}.`,false);return;}
  const restart=$('patchRestartCheck').checked;
  setPatchBusy(true);
  const wasRunning=!!statusData?.running;
  showPatch(wasRunning
    ? `${applying?'Применяю':'Снимаю'} патч…\n1. Останавливаю QEMU\n2. Изменяю FullFlash${restart?'\n3. Запускаю QEMU снова':''}`
    : `${applying?'Применяю':'Снимаю'} патч к остановленному FullFlash…`,null);
  try{
    const r=await post('/api/patch/manage',{source,patch:p.id,action:actionName,restart});
    statusData=r.status||statusData;
    if(r.status) renderStatus(r.status);
    await refreshPatchStates(p.id);
    let msg=applying?'Патч применён.':'Патч снят.';
    if(r.was_running && r.restarted) msg+=' QEMU автоматически перезапущен.';
    else if(r.was_running && !restart) msg+=' QEMU оставлен выключенным.';
    else if(r.restart_error) msg+=` Патч изменён, но QEMU не удалось запустить: ${r.restart_error}`;
    msg+=`\nСтраховочная копия: ${r.backup}`;
    showPatch(msg,!r.restart_error);
  }catch(e){
    showPatch(e.message,false);
    await refreshStatus();
    await refreshPatchStates(p.id);
  }finally{
    setPatchBusy(false);
  }
}

/* --------------------------- Kibab repository --------------------------- */
function showRepo(text,ok=null){
  const e=$('repoResult'); if(!e)return;
  e.textContent=text??'';
  let cls='patch-result';
  if(ok===true)cls+=' ok';else if(ok===false)cls+=' bad';else if(!text)cls+=' empty';
  e.className=cls;
}
function setRepoBusy(busy){
  repoBusy=busy;
  $('patchRefreshBtn').disabled=busy||patchBusy;
  $('repoSyncBtn').disabled=busy;
  $('repoAutoBtn').disabled=busy;
  $('repoModelSelect').disabled=busy;
  $('repoSwSelect').disabled=busy;
  $('repoTypeSelect').disabled=busy;
  renderRepoDetail();
}
function repoPatchById(id){return repoPatches.find(p=>String(p.id)===String(id))||null;}
function fillSimpleSelect(sel,values,current,placeholder){
  sel.innerHTML='';
  const first=document.createElement('option'); first.value=''; first.textContent=placeholder; sel.appendChild(first);
  for(const v of values){const o=document.createElement('option');o.value=String(v.value??v);o.textContent=String(v.name??v);sel.appendChild(o);}
  if(current && [...sel.options].some(o=>o.value===String(current)))sel.value=String(current);
}
function repoStateForItem(p){return p.local?(p.state||'error'):'cloud';}


function currentUiZoom(){
  const raw=getComputedStyle(document.body).zoom;
  const z=parseFloat(raw);
  return Number.isFinite(z)&&z>0?z:1;
}
function fitActiveTabToViewport(){
 const panel=document.querySelector('.tab-panel.active');
 if(panel){panel.style.removeProperty('height');panel.style.removeProperty('min-height');panel.style.removeProperty('max-height');panel.style.removeProperty('--tab-fit-height');}
}
function fitRepoPatchListToViewport(){
 const host=$('repoPatchList');if(host)host.style.removeProperty('max-height');
}
window.addEventListener('resize',()=>{fitActiveTabToViewport();fitRepoPatchListToViewport();});

function renderRepoList(){
  const host=$('repoPatchList');
  const query=($('repoSearchInput').value||'').trim().toLocaleLowerCase('ru');
  const visible=repoPatches.filter(p=>!query || `${p.id} ${p.title||''} ${p.credits||''}`.toLocaleLowerCase('ru').includes(query));
  if(!visible.length){host.innerHTML=`<div class="patch-list-empty">${repoPatches.length?'По фильтру ничего не найдено.':'В каталоге нет патчей.'}</div>`;fitRepoPatchListToViewport();return;}
  host.innerHTML='';
  for(const p of visible){
    const state=repoStateForItem(p);
    const item=document.createElement('button');
    item.type='button';
    item.className=`patch-item repo-patch-item ${patchStateClass(state)}${String(p.id)===String(selectedRepoId)?' selected':''}`;
    item.innerHTML=`<span class="patch-status-dot"></span><span class="patch-item-text"><b>${escapeHtml(p.title||`Patch ${p.id}`)}</b><small>#${escapeHtml(p.id)}</small></span><span class="repo-item-right"><span class="repo-storage-icon ${p.local?'local':'cloud'}" title="${p.local?'Скачан локально':'В облаке'}">${p.local?'💾':'☁'}</span><span class="patch-item-state">${escapeHtml(patchStateText(state))}</span></span>`;
    item.onclick=async()=>{selectedRepoId=String(p.id);renderRepoList();await loadRepoDetail(p.id);};
    host.appendChild(item);
  }
}
function updateRepoSelectors(target,categories,preserveCategory=true){
  const currentModel=$('repoModelSelect').value;
  const currentSw=$('repoSwSelect').value;
  const currentType=preserveCategory?$('repoTypeSelect').value:'';
  fillSimpleSelect($('repoModelSelect'),(target?.available_models||[]).map(x=>({value:x,name:x})),target?.model||currentModel,'Авто');
  fillSimpleSelect($('repoSwSelect'),(target?.available_versions||[]).map(x=>({value:x,name:'v'+x})),target?.sw||currentSw,'Авто');
  const cat=(categories||[]).map(x=>({value:x.value,name:x.name}));
  fillSimpleSelect($('repoTypeSelect'),cat,currentType,'Все типы');
}
async function loadRepoCatalog(force=false,preserveId=null,opts={}){
  if(repoBusy)return;
  updatePatchTargetBox();
  const source=currentPatchTarget();
  if(!source){repoCatalog=null;repoPatches=[];$('repoPatchList').innerHTML='<div class="patch-list-empty">Сначала выбери FullFlash.</div>';return;}
  setRepoBusy(true);
  $('repoPatchList').innerHTML='<div class="patch-list-empty">Получаю каталог patches.kibab.com…</div>';
  const body={source,board:(statusData?.running?statusData.config?.board:$('boardSelect').value)||'',force};
  const model=opts.model!==undefined?opts.model:(repoManualTarget?$('repoModelSelect').value:'');
  const sw=opts.sw!==undefined?opts.sw:(repoManualTarget?$('repoSwSelect').value:'');
  const category=opts.category!==undefined?opts.category:$('repoTypeSelect').value;
  if(model)body.model=model;
  if(sw)body.sw=sw;
  if(category)body.category=category;
  try{
    const r=await post('/api/repo/kibab/catalog',body);
    repoCatalog=r;
    repoPatches=r.patches||[];
    updateRepoSelectors(r.target,r.categories||[],true);
    const t=r.target||{};
    const label=t.label||[t.model,t.sw?`v${t.sw}`:''].filter(Boolean).join('');
    let info='';
    if(t.resolved){
      info=`${t.detected_from==='auto'?'Автоматически определено':'Выбрано'}: ${label}. В базе: ${r.reported_count??repoPatches.length} патчей.`;
      if(r.catalog_stale||r.phone_index_stale)info+=' Используется кеш каталога.';
    }else if(t.model && !t.sw){
      info=`Определена модель ${t.model}. Выбери версию прошивки.`;
    }else if(t.model && t.sw){
      info=`Для ${t.model} v${t.sw} точного раздела в базе не найдено. Можно выбрать модель/SW вручную.`;
    }else{
      info='Не удалось автоматически определить модель/SW. Выбери их вручную.';
    }
    if(r.warning)info+=` ${r.warning}`;
    $('repoTargetInfo').textContent=info;
    if(r.official_url){$('repoOfficialLink').href=r.official_url;}
    if(preserveId && repoPatches.some(p=>String(p.id)===String(preserveId)))selectedRepoId=String(preserveId);
    else if(selectedRepoId && !repoPatches.some(p=>String(p.id)===String(selectedRepoId)))selectedRepoId=null;
    if(!selectedRepoId&&repoPatches.length)selectedRepoId=String(repoPatches[0].id);
    renderRepoList();
    if(selectedRepoId)await loadRepoDetail(selectedRepoId,force);
    else {repoDetail=null;renderRepoDetail();}
  }catch(e){
    repoCatalog=null;repoPatches=[];repoDetail=null;
    $('repoPatchList').innerHTML=`<div class="patch-list-empty error-text">${escapeHtml(e.message)}</div>`;
    $('repoTargetInfo').textContent='Не удалось получить онлайн-каталог. Локальные патчи продолжают работать.';
    renderRepoDetail();
  }finally{setRepoBusy(false);}
}
async function loadRepoDetail(id,force=false){
  const source=currentPatchTarget(); if(!id)return;
  selectedRepoId=String(id);
  $('repoDetailEmpty').textContent='Загружаю описание…';
  $('repoDetailEmpty').classList.remove('hidden');$('repoDetailBody').classList.add('hidden');
  try{
    const r=await post('/api/repo/kibab/detail',{id:String(id),source,force});
    repoDetail=r.detail;
    renderRepoDetail();
  }catch(e){
    repoDetail=null;
    $('repoDetailEmpty').textContent=e.message;
    $('repoDetailEmpty').classList.remove('hidden');$('repoDetailBody').classList.add('hidden');
  }
}
function renderRepoDetail(){
  const d=repoDetail;
  $('repoDetailEmpty').classList.toggle('hidden',!!d);
  $('repoDetailBody').classList.toggle('hidden',!d);
  if(!d)return;
  const item=repoPatchById(d.id)||{};
  $('repoDetailTitle').textContent=d.title||item.title||`Patch ${d.id}`;
  $('repoIdBadge').textContent='#'+d.id;
  const storage=$('repoStorageBadge');
  storage.textContent=d.local?'💾 Локально':'☁ Облако';
  storage.className=`repo-storage-badge ${d.local?'local':'cloud'}`;
  const state=d.local?(d.state||'error'):'cloud';
  const badge=$('repoDetailState');badge.textContent=patchStateText(state);badge.className=`patch-state-badge ${patchStateClass(state)}`;
  $('repoDetailModel').textContent=d.model||repoCatalog?.target?.label||'—';
  $('repoDetailVersion').textContent=d.version||'—';
  $('repoDetailType').textContent=d.type||'—';
  // Do not pretend catalog Credits is the author: Kibab encodes author, porter
  // and respect separately on the detail page. Show exact parsed fields.
  $('repoDetailAuthor').textContent=d.author||'—';
  $('repoDetailPorter').textContent=d.porter||'—';
  $('repoDetailRespect').textContent=d.respect||'—';
  $('repoDetailDeps').textContent=d.dependencies||'—';
  $('repoDetailConflicts').textContent=d.conflicts||'—';
  $('repoDetailExtra').textContent=d.extra_file||'—';
  $('repoDetailAdded').textContent=d.added||item.added||'—';
  $('repoDetailUpdated').textContent=d.updated||item.updated||item.added||'—';
  const images=Array.isArray(d.images)?d.images.filter(Boolean):[];
  const imageHost=$('repoImages');
  const imageSpoiler=$('repoImagesSpoiler');
  const imageSummary=$('repoImagesSummary');
  if(images.length){
    imageHost.innerHTML=images.map((url,i)=>`<a href="${escapeHtml(url)}" target="_blank" rel="noopener" title="Открыть изображение"><img src="${escapeHtml(url)}" alt="Скриншот патча ${i+1}" loading="lazy" referrerpolicy="no-referrer"></a>`).join('');
    imageSummary.textContent=`Скриншоты патча (${images.length})`;
    imageSpoiler.classList.remove('hidden');
    imageSpoiler.open=false;
  }else{
    imageHost.innerHTML='';
    imageSummary.textContent='Скриншоты патча';
    imageSpoiler.open=false;
    imageSpoiler.classList.add('hidden');
  }
  $('repoDescription').textContent=d.description||'Описание в базе отсутствует.';
  $('repoOfficialLink').href=d.official_url||item.official_url||'https://patches.kibab.com/patches/';
  $('repoDownloadBtn').disabled=repoBusy||d.local;
  $('repoDownloadBtn').textContent=d.local?'💾 Уже скачан':'☁ Скачать';
  $('repoApplyBtn').disabled=repoBusy || (d.local && state!=='not_applied');
  $('repoApplyBtn').textContent=d.local?'Применить':'Скачать и применить';
  $('repoRevertBtn').disabled=repoBusy || !d.local || state!=='applied';
  if(!repoBusy){
    if(!d.local)showRepo('Патч находится в облаке. Можно скачать его отдельно или сразу «Скачать и применить».',null);
    else if(state==='applied')showRepo('Патч уже применён к текущему FullFlash.',true);
    else if(state==='not_applied')showRepo('Патч скачан и совместим с текущим FullFlash.',true);
    else if(state==='partial'||state==='conflict'||state==='error')showRepo(d.state_error||'Байты FullFlash не соответствуют полностью OLD или NEW — автоматическая установка заблокирована.',false);
  }
}
async function downloadSelectedRepoPatch(showMessage=true){
  const item=repoPatchById(selectedRepoId); if(!item)throw new Error('Патч не выбран.');
  const source=currentPatchTarget();
  setRepoBusy(true);
  if(showMessage)showRepo(`Скачиваю Kibab #${item.id}…`,null);
  try{
    const r=await post('/api/repo/kibab/download',{id:String(item.id),source,title:item.title});
    repoDetail=r.detail;
    if(showMessage)showRepo(`${r.downloaded?'Скачано':'Уже было локально'}: ${r.name} (${r.size} байт)`,true);
    await loadConfig(true);
    setRepoBusy(false);
    await loadRepoCatalog(false,String(item.id));
    return r;
  }finally{setRepoBusy(false);}
}
async function manageSelectedRepoPatch(actionName){
  let d=repoDetail; const item=repoPatchById(selectedRepoId); const source=currentPatchTarget();
  if(!item||!source)return;
  const applying=actionName==='apply';
  try{
    if(applying && !d?.local){
      showRepo(`Скачиваю Kibab #${item.id}, затем применю патч…`,null);
      await downloadSelectedRepoPatch(false);
      d=repoDetail;
    }
    if(!d?.local_path)throw new Error('Локальный VKP-файл не найден.');
    const expected=applying?'not_applied':'applied';
    if(d.state!==expected)throw new Error(`Операция недоступна: состояние — ${patchStateText(d.state)}.`);
    const restart=$('repoRestartCheck').checked;
    setRepoBusy(true);
    const wasRunning=!!statusData?.running;
    showRepo(wasRunning
      ? `${applying?'Применяю':'Снимаю'} патч…\n1. Останавливаю QEMU\n2. Изменяю FullFlash${restart?'\n3. Запускаю QEMU снова':''}`
      : `${applying?'Применяю':'Снимаю'} патч к остановленному FullFlash…`,null);
    const r=await post('/api/patch/manage',{source,patch:d.local_path,action:actionName,restart});
    statusData=r.status||statusData;if(r.status)renderStatus(r.status);
    setRepoBusy(false);
    await loadRepoCatalog(false,String(item.id));
    await refreshPatchStates();
    let msg=applying?'Патч применён.':'Патч снят.';
    if(r.was_running&&r.restarted)msg+=' QEMU автоматически перезапущен.';
    else if(r.was_running&&!restart)msg+=' QEMU оставлен выключенным.';
    if(r.restart_error)msg+=` QEMU не удалось запустить: ${r.restart_error}`;
    msg+=`\nСтраховочная копия: ${r.backup}`;
    showRepo(msg,!r.restart_error);
  }catch(e){
    showRepo(e.message,false);
    await refreshStatus();
    if(selectedRepoId)await loadRepoDetail(selectedRepoId).catch(()=>{});
  }finally{setRepoBusy(false);}
}

$('patchModeRepoBtn').onclick=()=>setPatchMode('repo');
$('patchModeLocalBtn').onclick=()=>setPatchMode('local');
$('patchRefreshBtn').onclick=()=>refreshActivePatchView(true);
$('patchApplySelectedBtn').onclick=()=>manageSelectedPatch('apply');
$('patchRevertSelectedBtn').onclick=()=>manageSelectedPatch('revert');
$('repoDownloadBtn').onclick=()=>downloadSelectedRepoPatch(true).catch(e=>showRepo(e.message,false));
$('repoApplyBtn').onclick=()=>manageSelectedRepoPatch('apply');
$('repoRevertBtn').onclick=()=>manageSelectedRepoPatch('revert');
$('repoSearchInput').oninput=renderRepoList;
$('repoAutoBtn').onclick=async()=>{
  repoManualTarget=false;$('repoModelSelect').value='';$('repoSwSelect').value='';$('repoTypeSelect').value='';selectedRepoId=null;
  await loadRepoCatalog(true,null,{model:'',sw:'',category:''});
};
$('repoSyncBtn').onclick=()=>loadRepoCatalog(true,selectedRepoId);
$('repoModelSelect').onchange=async()=>{
  const model=$('repoModelSelect').value;repoManualTarget=!!model;$('repoSwSelect').value='';selectedRepoId=null;
  await loadRepoCatalog(false,null,{model,sw:'',category:''});
};
$('repoSwSelect').onchange=async()=>{repoManualTarget=!!$('repoModelSelect').value;selectedRepoId=null;await loadRepoCatalog(false,null,{model:$('repoModelSelect').value,sw:$('repoSwSelect').value,category:''});};
$('repoTypeSelect').onchange=async()=>{selectedRepoId=null;await loadRepoCatalog(false,null,{model:repoManualTarget?$('repoModelSelect').value:'',sw:repoManualTarget?$('repoSwSelect').value:'',category:$('repoTypeSelect').value});};

const restartPref=localStorage.getItem('patch-restart')!=='0';
$('patchRestartCheck').checked=restartPref;$('repoRestartCheck').checked=restartPref;
function syncRestartPref(value){$('patchRestartCheck').checked=value;$('repoRestartCheck').checked=value;localStorage.setItem('patch-restart',value?'1':'0');}
$('patchRestartCheck').onchange=()=>syncRestartPref($('patchRestartCheck').checked);
$('repoRestartCheck').onchange=()=>syncRestartPref($('repoRestartCheck').checked);
patchMode=localStorage.getItem('patch-mode')==='local'?'local':'repo';setModeButtons();

async function uploadFile(input,type){const f=input.files?.[0];if(!f)throw new Error('Сначала выбери файл.');const res=await fetch(`/api/upload/${type}?name=${encodeURIComponent(f.name)}`,{method:'POST',headers:{'Content-Type':'application/octet-stream'},body:f});const data=await res.json();if(!res.ok||!data.ok)throw new Error(data.error||'Upload failed');return data;}
$('patchUploadBtn').onclick=async()=>{try{showPatch('Загружаю VKP…',null);const r=await uploadFile($('patchUpload'),'patch');await loadConfig(true);selectedPatchId=r.id;await refreshPatchStates(r.id);showPatch(`Загружено: ${r.name} (${r.size} bytes)`,true);}catch(e){showPatch(e.message,false);}};
$('ffUploadBtn').onclick=async()=>{try{action('Загружаю FullFlash…');const r=await uploadFile($('ffUpload'),'fullflash');await loadConfig(true);$('flashSelect').value=r.id;action(`Загружено: ${r.name}`,'ok');if(document.querySelector('.tab[data-tab="patches"]')?.classList.contains('active')) await refreshActivePatchView();}catch(e){action(e.message,'error');}};


function showFiles(text,ok=null){
  const e=$('filesResult');if(!e)return;e.textContent=text||'';let cls='patch-result';if(ok===true)cls+=' ok';else if(ok===false)cls+=' bad';else if(!text)cls+=' empty';e.className=cls;
}
function normalizePhoneRel(path){return String(path||'').replace(/\\/g,'/').replace(/^\/+|\/+$/g,'');}
function joinPhoneRel(base,name){base=normalizePhoneRel(base);return base?`${base}/${name}`:name;}
function parentPhoneRel(path){path=normalizePhoneRel(path);const i=path.lastIndexOf('/');return i<0?'':path.slice(0,i);}
function normPcPath(path){return String(path||'').replace(/\\/g,'/');}
function joinPc(base,name){base=normPcPath(base).replace(/\/+$/,'');return base?`${base}/${name}`:name;}
function parentPc(path){let p=normPcPath(path).replace(/\/+$/,'');if(/^[A-Za-z]:$/.test(p))return p+'/';if(/^[A-Za-z]:\/$/.test(p))return p;const i=p.lastIndexOf('/');if(i<0)return p;if(i===2&&/^[A-Za-z]:/.test(p))return p.slice(0,3);return i===0?'/':p.slice(0,i);}
function fmtBytes(n){n=Number(n)||0;if(n<1024)return `${n} B`;if(n<1048576)return `${(n/1024).toFixed(1)} KiB`;return `${(n/1048576).toFixed(1)} MiB`;}
function filesBaseRequest(){return {source:$('flashSelect').value,board:$('boardSelect').value,profile_id:fileProfile?.id||''};}
async function ensureFileProfile(){if(fileProfile?.id)return fileProfile;const r=await post('/api/storage/profile/ensure',{source:$('flashSelect').value,board:$('boardSelect').value});fileProfile=r.profile;return fileProfile;}
function renderFileStatus(st){
  fileStatus=st||fileStatus||{};const p=fileStatus?.profile||fileProfile;
  $('filesProfileName').textContent=p?`${p.name||p.id} → phone.bin`:'Профиль не создан';if($('phonePaneTitle'))$('phonePaneTitle').textContent=p?`📱 ${p.model||p.name||'Siemens'}`:'📱 Телефон Siemens';
  const ob=fileStatus?.obex||{};$('obexState').textContent=ob.connected?`Подключён • ${ob.mode||'OBEX'} • ${ob.connection_id||''}`:(fileStatus?.serial?.connected?'USART0 подключён, OBEX выключен':'Нет соединения USART0');
  if($('obexDiag')){const lines=Array.isArray(ob.diagnostics)?ob.diagnostics:[];const serial=ob.serial||fileStatus?.serial||{};$('obexDiag').textContent=[`transport: ${ob.transport||'—'}`,`RX: ${serial.rx_bytes||0} • TX: ${serial.tx_bytes||0}`,...(lines.length?lines:['диагностика появится после попытки подключения']),ob.last_error?`ERROR: ${ob.last_error}`:''].filter(Boolean).join('\n');}
  if(fileStatus?.livefs?.available)$('obexState').textContent=fileStatus.livefs.connected?'Native FS / CGSN: подключено':'Native FS / CGSN: доступно';
  if(fileStatus?.flash_mirror?.available)$('obexState').textContent='FFS-снимок fullflash доступен без OBEX';
  $('mmcState').textContent=p?(fileStatus?.mmc_enabled?'Подключена к QEMU (экспериментально)':'Файлы постоянные; карта не подключена к QEMU'):'Профиль не создан';
}
async function refreshFilesStatus(){try{const st=await api('/api/files/status');if(st.profile)fileProfile=st.profile;renderFileStatus(st);return st;}catch(e){showFiles(e.message,false);}}
function renderFileList(host,items,side){
  host.innerHTML='';if(!items.length){host.innerHTML='<div class="patch-list-empty">Папка пуста.</div>';return;}
  for(const item of items){const row=document.createElement('div');row.className='file-row';row.dataset.name=item.name;row.innerHTML=`<span>${item.type==='dir'?'📁':'📄'}</span><span class="file-name">${escapeHtml(item.name)}</span><span class="file-size">${item.type==='dir'?'':fmtBytes(item.size)}</span><span class="file-date">${escapeHtml(String(item.modified||''))}</span>`;row.onclick=()=>{host.querySelectorAll('.file-row').forEach(x=>x.classList.toggle('selected',x===row));if(side==='phone')selectedPhoneItem=item;else selectedPcItem=item;};row.ondblclick=()=>{if(item.type!=='dir')return;if(side==='phone'){phonePath=joinPhoneRel(phonePath,item.name);$('phonePath').value='/'+phonePath;refreshPhoneList();}else{pcPath=joinPc(pcPath,item.name);$('pcPath').value=pcPath;refreshPcList();}};host.appendChild(row);}
}
function renderPhoneDrives(drives){
  phoneDrives=drives||[];
  document.querySelectorAll('.phone-drive-btn').forEach(btn=>{
    const d=phoneDrives.find(x=>x.id===btn.dataset.drive);const active=btn.dataset.drive===phoneDrive;btn.classList.toggle('active',active);btn.classList.toggle('unavailable',!!d&&!d.available);btn.title=d?(d.available?`${d.label} / ${d.name}`:`${d.label} / ${d.name}: ${d.error||'недоступен'}`):'';
  });
  const d=phoneDrives.find(x=>x.id===phoneDrive);
  const prefix=phoneDrive==='mmc'?'MMC':`${phoneDrive}:`;
  if($('phonePathPrefix'))$('phonePathPrefix').textContent=prefix;
  $('phoneDriveHint').textContent=d?`${prefix} ${d.name}${d.available?'':' • '+(d.error||'недоступен')}`:`${prefix}`;
}
async function refreshPhoneDrives(){
  try{await ensureFileProfile();const r=await post('/api/files/phone/drives',filesBaseRequest());renderPhoneDrives(r.drives||[]);renderFileStatus({...fileStatus,obex:r.obex});return r.drives||[];}catch(e){showFiles(e.message,false);return [];}
}
let phoneListRequest = 0;
async function refreshPhoneList(){
  phonePath=normalizePhoneRel($('phonePath').value);$('phonePath').value='/'+phonePath;
  const request=++phoneListRequest, drive=phoneDrive, path=phonePath;
  selectedPhoneItem=null;
  $('phoneFileList').innerHTML='<div class="patch-list-empty">Чтение каталога...</div>';
  try{
    await ensureFileProfile();
    const r=await post('/api/files/phone/list',{...filesBaseRequest(),drive,path});
    if(request!==phoneListRequest)return;
    phoneItems=r.items||[];
    renderFileList($('phoneFileList'),phoneItems,'phone');
    if(r.drives)renderPhoneDrives(r.drives);
    renderFileStatus({...fileStatus,obex:r.obex});
    showFiles(`${drive}:/${path} — ${phoneItems.length}`,true);
    return r;
  }catch(e){
    if(request!==phoneListRequest)return;
    $('phoneFileList').innerHTML=`<div class="patch-list-empty error-text">${escapeHtml(e.message)}</div>`;
    showFiles(e.message,false);
  }
}
async function refreshPcRoots(){
  try{const r=await api('/api/files/pc/roots');const sel=$('pcRootSelect');sel.innerHTML='';for(const root of r.roots||[]){const o=document.createElement('option');o.value=root.path;o.textContent=root.label;sel.appendChild(o);}if(!pcPath){pcPath=normPcPath(r.home||((r.roots||[])[0]?.path)||'');$('pcPath').value=pcPath;}const match=(r.roots||[]).find(x=>normPcPath(pcPath).toLowerCase().startsWith(normPcPath(x.path).toLowerCase()));if(match)sel.value=match.path;return r;}catch(e){showFiles(e.message,false);}
}
async function refreshPcList(){
  pcPath=normPcPath($('pcPath').value).trim();try{const r=await post('/api/files/pc/list',{path:pcPath});pcPath=normPcPath(r.path);$('pcPath').value=pcPath;pcItems=r.items||[];selectedPcItem=null;renderFileList($('pcFileList'),pcItems,'pc');return r;}catch(e){$('pcFileList').innerHTML=`<div class="patch-list-empty error-text">${escapeHtml(e.message)}</div>`;showFiles(e.message,false);}
}
async function refreshFileManager(){
  try{showFiles('Обновляю файловый менеджер…',null);await ensureFileProfile();await refreshFilesStatus();await refreshPcRoots();await refreshPcList();await refreshPhoneDrives();if(phoneDrive==='mmc'||fileStatus?.obex?.connected||phoneDrives.find(x=>x.id===phoneDrive)?.available)await refreshPhoneList();else $('phoneFileList').innerHTML='<div class="patch-list-empty">Запусти QEMU: Drive 0/1/2 откроются через LiveFS. MMC доступна локально.</div>';showFiles('Файловый менеджер готов.',true);}catch(e){showFiles(e.message,false);}
}
async function rawUpload(url,blob){const r=await fetch(url,{method:'POST',headers:{'Content-Type':'application/octet-stream'},body:blob});const ct=r.headers.get('content-type')||'';const data=ct.includes('json')?await r.json():{ok:r.ok,error:await r.text()};if(!r.ok||data.ok===false)throw new Error(data.error||'Upload failed');return data;}
async function uploadPhoneBlob(blob,name){await ensureFileProfile();const u=`/api/files/phone/upload?drive=${encodeURIComponent(phoneDrive)}&path=${encodeURIComponent(phonePath)}&name=${encodeURIComponent(name)}&profile_id=${encodeURIComponent(fileProfile.id)}&source=${encodeURIComponent($('flashSelect').value)}&board=${encodeURIComponent($('boardSelect').value)}`;return rawUpload(u,blob);}
async function uploadPcBlob(blob,name){const u=`/api/files/pc/upload?path=${encodeURIComponent(pcPath)}&name=${encodeURIComponent(name)}`;return rawUpload(u,blob);}
function phoneDownloadUrl(item){return `/api/files/phone/download?drive=${encodeURIComponent(phoneDrive)}&path=${encodeURIComponent(joinPhoneRel(phonePath,item.name))}&profile_id=${encodeURIComponent(fileProfile?.id||'')}`;}
function pcDownloadUrl(item){return `/api/files/pc/download?path=${encodeURIComponent(joinPc(pcPath,item.name))}`;}

$('profileEnsureBtn').onclick=async()=>{try{fileProfile=null;await ensureFileProfile();await refreshFilesStatus();await refreshPhoneDrives();showFiles(`Рабочий профиль создан: ${fileProfile.id}`,true);}catch(e){showFiles(e.message,false);}};
$('profileBackupBtn').onclick=async()=>{try{await ensureFileProfile();const r=await post('/api/storage/profile/backup',{profile_id:fileProfile.id,label:'webui'});showFiles(`Backup создан: ${r.backup}`,true);}catch(e){showFiles(e.message,false);}};
$('profileResetBtn').onclick=async()=>{try{await ensureFileProfile();if(!confirm('Восстановить phone.bin из неизменяемого base.bin? Все изменения рабочего FF будут потеряны.'))return;await post('/api/storage/profile/reset',{profile_id:fileProfile.id});showFiles('phone.bin восстановлен из base.bin.',true);await refreshFilesStatus();}catch(e){showFiles(e.message,false);}};
$('obexTransport').prepend(new Option('Native FS / CGSN (CX70 FW56)','livefs',true,true));
$('obexConnectBtn').onclick=async()=>{try{showFiles('Подключение к телефону...',null);await post('/api/files/obex/connect',{transport:$('obexTransport').value});await refreshFilesStatus();await refreshPhoneDrives();if(phoneDrive!=='mmc')await refreshPhoneList();}catch(e){showFiles(e.message,false);await refreshFilesStatus();}};
$('obexDisconnectBtn').onclick=async()=>{try{await post('/api/files/obex/disconnect',{});await refreshFilesStatus();await refreshPhoneDrives();showFiles('OBEX отключён. MMC остаётся доступна.',true);}catch(e){showFiles(e.message,false);}};
$('filesRefreshBtn').onclick=refreshFileManager;
$('ffsSnapshotBtn').onclick=async()=>{try{showFiles('Извлекаю FFS из актуального phone.bin…',null);$('ffsSnapshotBtn').disabled=true;const r=await post('/api/files/mirror/refresh',{});renderFileStatus(r.status);await refreshPhoneDrives();await refreshPhoneList();showFiles(`FFS готова: диск 0 — ${r.manifest.counts?.['0']||0}, диск 1 — ${r.manifest.counts?.['1']||0}, диск 2 — ${r.manifest.counts?.['2']||0} файлов. Windows: S:\\`,true);}catch(e){showFiles(e.message,false);}finally{$('ffsSnapshotBtn').disabled=false;}};
document.querySelectorAll('.phone-drive-btn').forEach(btn=>btn.onclick=async()=>{phoneDrive=btn.dataset.drive;phonePath='';$('phonePath').value='/';renderPhoneDrives(phoneDrives);await refreshPhoneList();});
$('phoneGoBtn').onclick=refreshPhoneList;$('phoneUpBtn').onclick=()=>{phonePath=parentPhoneRel($('phonePath').value);$('phonePath').value='/'+phonePath;refreshPhoneList();};
$('pcGoBtn').onclick=refreshPcList;$('pcUpBtn').onclick=()=>{pcPath=parentPc($('pcPath').value);$('pcPath').value=pcPath;refreshPcList();};$('pcRootSelect').onchange=()=>{pcPath=normPcPath($('pcRootSelect').value);$('pcPath').value=pcPath;refreshPcList();};
$('phoneUploadBtn').onclick=async()=>{try{const f=$('phoneFileUpload').files?.[0];if(!f)throw new Error('Выбери файл на ПК.');await uploadPhoneBlob(f,f.name);await refreshPhoneList();showFiles(`Загружено в ${phoneDrive==='mmc'?'MMC':'телефон'}: ${f.name}`,true);}catch(e){showFiles(e.message,false);}};
$('pcUploadBtn').onclick=async()=>{try{const f=$('pcFileUpload').files?.[0];if(!f)throw new Error('Выбери файл в браузере.');await uploadPcBlob(f,f.name);await refreshPcList();showFiles(`Файл сохранён на ПК: ${f.name}`,true);}catch(e){showFiles(e.message,false);}};
$('phoneMkdirBtn').onclick=async()=>{const name=prompt('Имя новой папки:');if(!name)return;try{await post('/api/files/phone/mkdir',{...filesBaseRequest(),drive:phoneDrive,path:joinPhoneRel(phonePath,name)});await refreshPhoneList();}catch(e){showFiles(e.message,false);}};
$('pcMkdirBtn').onclick=async()=>{const name=prompt('Имя новой папки:');if(!name)return;try{await post('/api/files/pc/mkdir',{path:joinPc(pcPath,name)});await refreshPcList();}catch(e){showFiles(e.message,false);}};
$('phoneDeleteBtn').onclick=async()=>{if(!selectedPhoneItem)return;const path=joinPhoneRel(phonePath,selectedPhoneItem.name);if(!confirm(`Удалить ${selectedPhoneItem.name} с ${phoneDrive==='mmc'?'MMC':'телефона'}?`))return;try{await post('/api/files/phone/delete',{...filesBaseRequest(),drive:phoneDrive,path});await refreshPhoneList();}catch(e){showFiles(e.message,false);}};
$('pcDeleteBtn').onclick=async()=>{if(!selectedPcItem)return;const path=joinPc(pcPath,selectedPcItem.name);if(!confirm(`Удалить с ПК: ${path}?`))return;try{await post('/api/files/pc/delete',{path});await refreshPcList();}catch(e){showFiles(e.message,false);}};
$('phoneRenameBtn').onclick=async()=>{if(!selectedPhoneItem)return;const n=prompt('Новое имя:',selectedPhoneItem.name);if(!n||n===selectedPhoneItem.name)return;try{await post('/api/files/phone/rename',{...filesBaseRequest(),drive:phoneDrive,path:joinPhoneRel(phonePath,selectedPhoneItem.name),new_name:n});await refreshPhoneList();}catch(e){showFiles(e.message,false);}};
$('pcRenameBtn').onclick=async()=>{if(!selectedPcItem)return;const n=prompt('Новое имя:',selectedPcItem.name);if(!n||n===selectedPcItem.name)return;try{await post('/api/files/pc/rename',{path:joinPc(pcPath,selectedPcItem.name),new_name:n});await refreshPcList();}catch(e){showFiles(e.message,false);}};
$('phoneDownloadBtn').onclick=()=>{if(!selectedPhoneItem||selectedPhoneItem.type!=='file')return;downloadUrl(phoneDownloadUrl(selectedPhoneItem));};
$('pcDownloadBtn').onclick=()=>{if(!selectedPcItem||selectedPcItem.type!=='file')return;downloadUrl(pcDownloadUrl(selectedPcItem));};
$('pcToPhoneBtn').onclick=async()=>{if(!selectedPcItem||selectedPcItem.type!=='file')return;try{const r=await fetch(pcDownloadUrl(selectedPcItem));if(!r.ok)throw new Error(await r.text());await uploadPhoneBlob(await r.blob(),selectedPcItem.name);await refreshPhoneList();showFiles(`ПК → ${phoneDrive==='mmc'?'MMC':'телефон'}: ${selectedPcItem.name}`,true);}catch(e){showFiles(e.message,false);}};
$('phoneToPcBtn').onclick=async()=>{if(!selectedPhoneItem||selectedPhoneItem.type!=='file')return;try{const r=await fetch(phoneDownloadUrl(selectedPhoneItem));if(!r.ok)throw new Error(await r.text());await uploadPcBlob(await r.blob(),selectedPhoneItem.name);await refreshPcList();showFiles(`${phoneDrive==='mmc'?'MMC':'Телефон'} → ПК: ${selectedPhoneItem.name}`,true);}catch(e){showFiles(e.message,false);}};
$('fileEditBtn').onclick=async()=>{try{let url,name,side;if(selectedPhoneItem?.type==='file'){side='phone';name=selectedPhoneItem.name;url=phoneDownloadUrl(selectedPhoneItem);}else if(selectedPcItem?.type==='file'){side='pc';name=selectedPcItem.name;url=pcDownloadUrl(selectedPcItem);}else throw new Error('Выбери текстовый файл слева или справа.');const r=await fetch(url);if(!r.ok)throw new Error(await r.text());const buf=await r.arrayBuffer();if(buf.byteLength>2*1024*1024)throw new Error('Редактор ограничен файлами до 2 MiB.');$('fileEditor').value=new TextDecoder('utf-8',{fatal:false}).decode(buf);editorTarget={side,name};$('fileEditorTarget').textContent=`${side==='phone'?(phoneDrive==='mmc'?'MMC':'Телефон'):'ПК'}: ${name}`;$('fileEditorBox').open=true;}catch(e){showFiles(e.message,false);}};
$('fileEditorSaveBtn').onclick=async()=>{if(!editorTarget)return;try{const blob=new Blob([$('fileEditor').value],{type:'text/plain;charset=utf-8'});if(editorTarget.side==='phone'){await uploadPhoneBlob(blob,editorTarget.name);await refreshPhoneList();}else{await uploadPcBlob(blob,editorTarget.name);await refreshPcList();}showFiles(`Сохранено: ${editorTarget.name}`,true);}catch(e){showFiles(e.message,false);}};

document.querySelectorAll('.tab').forEach(btn=>btn.onclick=()=>{document.querySelectorAll('.tab').forEach(x=>x.classList.toggle('active',x===btn));document.querySelectorAll('.tab-panel').forEach(x=>x.classList.remove('active'));$('tab-'+btn.dataset.tab).classList.add('active');if(btn.dataset.tab==='logs'){refreshLog('qemu');refreshLog('serial');}if(btn.dataset.tab==='patches'){refreshActivePatchView();setTimeout(fitRepoPatchListToViewport,0);}if(btn.dataset.tab==='files'){refreshFileManager();}setTimeout(fitActiveTabToViewport,0);});

(async function init(){
  try{await loadConfig(false);renderStatus(configData.status);if(!configData.qemu_found)action(`QEMU не найден: ${configData.qemu}`,'error');}
  catch(e){action(`Ошибка инициализации: ${e.message}`,'error');}
  statusTimer=setInterval(refreshStatus,1000);screenTimer=setInterval(refreshScreen,140);
})();

setTimeout(fitActiveTabToViewport,50);


async function gprsCheck(attach){
 const result=$('gprsResult');const buttons=[$('gprsStatusBtn'),$('gprsAttachBtn'),$('gprsPdpBtn')];buttons.forEach(b=>b.disabled=true);
 result.textContent='Проверка модема…';
 try{
  const r=await post(attach==='pdp'?'/api/gprs/pdp-test':attach?'/api/gprs/attach':'/api/gprs/status',{});
  result.textContent=Object.entries(r.results||{}).map(([k,v])=>k+': '+v.join(' / ')).join('\n');
 }catch(e){result.textContent=e.message;}
 finally{buttons.forEach(b=>b.disabled=false);}
}
$('gprsStatusBtn').onclick=()=>gprsCheck(false);
$('gprsAttachBtn').onclick=()=>gprsCheck(true);
$('gprsPdpBtn').onclick=()=>gprsCheck('pdp');
