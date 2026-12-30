// Initial quantities in this demonstration are shared across channels.
const variations=['41/42','45','47'].map((size,i)=>({sku:demoItem.sku,size,id:i}));
const opening={1:[244,50,64],2:[220,18,8],3:[304,18,8],7:[95,35,18]};
const distributors=[1,7];
const transfers=[];
const totalFree=[1050,158,170];
const channelMembers=()=>[1,2,3,7].filter(i=>i!==user&&inMarket(i));

const product=k=>safe(variations[k].sku)+' · Размер '+variations[k].size;
const units=(r)=>r.offered||0;
const debited=r=>r.state==='pending'||r.state==='taken';
const own=(id,k)=>distributors.includes(id)?opening[id][k]-sum(transfers.filter(r=>r.from===id&&r.k===k&&debited(r)),units):0;
function balanceOf(id,k){
 const rows=transfers.filter(r=>r.k===k);
 if(id===0)return totalFree[k]-sum(rows.filter(r=>r.state==='pending'),units);
 return opening[id][k]-sum(rows.filter(r=>r.from===id&&debited(r)),units)+sum(rows.filter(r=>r.to===id&&r.state==='taken'),units);
}
const free=()=>sum(variations,v=>balanceOf(user,v.id));
const canSee=r=>r&&r.mp===mp&&(manager()||r.to===user||r.from===user);
const records=()=>transfers.filter(canSee).reverse();
const unanswered=r=>r.notice===user;
const needsReply=r=>r.state==='asked'&&r.from===user||r.state==='pending'&&r.to===user;
const liveRequest=(from,to,k)=>transfers.find(r=>r.from===from&&r.to===to&&r.k===k&&r.mp===mp&&(r.state==='asked'||r.state==='pending'));
const states={asked:'Запрос отправлен',pending:'На подтверждении',taken:'Принято',short:'Размер в дефиците',none:'Нет в наличии',declined:'Отклонено',cancelled:'Отменено'};
const status=r=>r.state==='asked'&&r.from===user?'Новый запрос':states[r.state];
const tag=r=>'<span class="tag '+({asked:'sky',pending:'peach',taken:'mint',short:'peach',none:'peach'}[r.state]||'quiet')+'">'+status(r)+'</span>';
const miniProduct=k=>'<div class="line product">'+tile('Package')+'<div class="fill"><b>'+product(k)+'</b><small>'+safe(demoItem.title)+'</small></div>'+mpName(mp)+'</div>';
function listing(id,k){
 // Simulated catalogue state for this recipient, variant and channel. No marketplace writes.
 const code=(mp===0?{1:[0,1,3],2:[0,1,2],7:[3,0,1]}:{1:[1,3,0],3:[1,3,2],7:[0,1,2]})[id][k];
 const [title,detail]=[
 ['В продаже','Размер уже выставлен. После получения проверь остаток.'],
 ['Карточка есть, размер не в продаже','Проверь доступность размера и остаток в кабинете продавца.'],
 ['Карточка не найдена','Проверь артикул и размер. Если карточки или варианта нет, добавь их в кабинете продавца.'],
 ['Статус неизвестен','Нет свежих данных. Проверь карточку и размер в кабинете продавца.']
 ][code];
 return '<div class="listing '+(code===0?'ok':'')+'">'+icon(code===0?'Check':'Info',18)+'<div><b>'+title+'</b><small>'+detail+'</small><small>'+markets[mp]+' · демо</small></div></div>';
}
function feedRow(r){
 const who=manager()?shop(r.from)+' → '+shop(r.to):shop(user===r.to?r.from:r.to);
 const n=r.requested&&r.offered&&r.requested!==r.offered?fmt(r.offered)+' из '+qty(r.requested):qty(r.offered||r.requested);
 return action('record:'+r.id,'<div class="line"><small>№'+r.id+' · '+who+'</small>'+tag(r)+'</div><div class="line"><b>'+product(r.k)+'</b><span>'+n+'</span>'+arrow+'</div>','box transfer');
}
function inbox(){
 const waiting=records().filter(r=>needsReply(r)||unanswered(r));
 return waiting.length?group('Запросы и передачи',link('go:requests','Все · '+records().length))+feedRow(waiting[0]):'';
}
function requests(){
 const rows=records().sort((a,b)=>Number(needsReply(b))-Number(needsReply(a)));
 return '<div class="row heading">'+round('go:stock','ArrowLeft','На склад')+'<h1>Запросы и передачи</h1></div><small>'+identity(user)+' · '+shop(user)+'</small>'+
 (manager()?'': '<div class="row flow-actions">'+cta('ask:2','Запросить товар','PackagePlus')+(distributors.includes(user)?cta('give:2','Передать','ArrowUpRight','light'):'')+'</div>')+
 group('История · '+rows.length)+(rows.map(feedRow).join('')||'<p class="box">Здесь будут запросы и передачи на '+markets[mp]+'.</p>');
}
function sizeList(){
 const sizes=variations.map(v=>({...v,count:balanceOf(user,v.id)})).reverse();
 const selected=sizes.reduce((a,b)=>a.count<=b.count?a:b);
 const rows=sizes.map(v=>{
  const label='<span class="size-label">Размер '+v.size+'</span>'+amount(v.count);
  if(manager())return '<div class="size-row">'+label+'</div>';
  const pressed=v.id===selected.id;
  return '<button type="button" data-act="size:'+v.id+'" class="size-row" aria-pressed="'+pressed+'">'+
   '<span class="check-size">'+icon('Check',14)+'</span>'+label+'</button>';
 }).join('');
 const tools=manager()?'':'<div class="size-actions">'+cta('ask:'+selected.id,'Запросить товар','PackagePlus')+
  (distributors.includes(user)?cta('give:'+selected.id,'Передать','ArrowUpRight','light'):'')+'</div>';
 return '<section class="panel sizes"><div class="line size-head"><h2>'+itemLabel()+'</h2><small>Свободно</small></div>'+rows+tools+'</section>';
}
function stock(){
 const s=stats(), n=records().filter(needsReply).length, notice=records().find(unanswered);
 const pending=sum(transfers.filter(r=>r.state==='pending'),units);
 const allocation=manager()?pair('В продаже ФБС',qty(s.listed))+pair('Заказано ФБС',qty(s.orders)):pair('Выделено на ФБС',qty(s.listed+s.orders));
 return title(manager()?'Остатки склада':'Мои остатки')+
 '<div class="box available"><div><b>Свободно на складе</b><small>'+(manager()?'Ждут подтверждения · '+qty(pending):'Для всех площадок')+'</small></div><strong>'+fmt(free())+' <span class="unit">шт</span></strong></div>'+
 sizeList()+
 '<div class="flow-link">'+panel(row('go:requests','ArrowDownToLine','Запросы и передачи',n?'Нужен ответ · '+n:notice?status(notice)+' · '+product(notice.k):'История · '+records().length))+'</div>'+
 group('Занято на '+markets[mp])+'<div class="summary">'+allocation+pair('Отложено на ФБО',qty(held()))+'</div>'+
 (manager()?'':'<p class="allocation-note">В ФБС входят товары в продаже и в заказах до передачи маркетплейсу.</p>');
}
const choose=(name,title,options)=>'<label>'+title+'<select name="'+name+'">'+options+'</select></label>';
const numField=(label,value)=>'<label>'+label+'<input type="number" inputmode="numeric" name="count" min="1" step="1" max="999999" required value="'+value+'"></label>';
const fail=msg=>{el('#issue').textContent=msg};
const issue='<small class="critical" id="issue" role="alert"></small>';
function openTransfer(k,give=false){
 if(manager()||give&&!distributors.includes(user)||!variations[k])return;
 const choices=channelMembers().filter(id=>give||distributors.includes(id));
 const sizes=variations.map(v=>'<option value="'+v.id+'" '+(v.id===k?'selected':'')+'>'+v.size+'</option>').join('');
 const members=choices.map(id=>'<option value="'+id+'">'+shop(id)+' · '+identity(id)+'</option>').join('');
 sheet(give?'Передать товар':'Запросить товар','<form id="move" class="stack">'+
 '<div class="line product">'+tile('Package')+'<div class="fill"><b>'+itemLabel()+'</b><small>'+shop(user)+'</small></div>'+mpName(mp)+'</div>'+
 choose('peer',give?'Кому передать':'У кого запросить',members)+
 '<div class="pair">'+choose('size','Размер',sizes)+numField(give?'Передать, шт':'Запросить, шт',12)+'</div>'+
 '<div class="picks">'+[6,12,24,48].map(n=>action('pick:'+n,String(n))).join('')+'</div><div id="projection" class="stack"></div>'+
 issue+'<button class="cta">'+(give?'Передать на подтверждение':'Отправить запрос')+'</button></form>');
 const form=el('#move'), f=form.elements;
 form.oninput=()=>{
  const v=+f.size.value,n=+f.count.value,available=give?own(user,v):balanceOf(user,v);
  const good=form.checkValidity()&&(!give||available>=n);
  fail(give&&n>available?'Недостаточно собственного свободного товара.':'');
  el('#projection').innerHTML='<div class="summary">'+pair(give?'Своего свободно':'Сейчас свободно',qty(available))+
  (good?pair(give?'Останется':'Если получишь всё',qty(available+(give?-n:n))):'')+'</div>'+
  (give?'<small>Количество спишется у тебя сразу. Получатель увидит статус карточки и подтвердит приёмку.</small>':listing(user,v));
 };
 form.oninput();
 form.onsubmit=e=>{
  e.preventDefault();
  const k=+f.size.value,n=+f.count.value,peer=+f.peer.value;
  if(!choices.includes(peer)||!variations[k]||!Number.isSafeInteger(n)||n<=0||n>999999)return fail('Укажи целое количество единиц.');
  const from=give?user:peer,to=give?peer:user;
  if(liveRequest(from,to,k))return fail('По этому размеру уже есть открытый запрос или передача. Посмотри историю.');
  if(give&&n>own(user,k))return fail('Недостаточно собственного свободного товара.');
  const r={id:transfers.length+1,k,mp,from,to,requested:give?0:n,offered:give?n:0,state:give?'pending':'asked'};
  transfers.push(r);go('requests');detail(r);
 };
}
function info(r){
 const self=user===r.to;
 const who=manager()?pair('От кого',shop(r.from))+pair('Кому',shop(r.to)):pair(self?'Поставщик':'Получатель',shop(self?r.from:r.to));
 let counts=(r.requested?pair('Запрошено',qty(r.requested)):'')+(r.offered?pair(r.state==='taken'?'Принято':'К передаче',qty(r.offered)):'');
 if(self){
  const n=balanceOf(user,r.k);
  if(r.state==='taken')counts+=pair('Было свободно',qty(r.before))+pair('Стало свободно',qty(r.before+r.offered));
  else counts+=pair('Сейчас свободно',qty(n))+(r.state==='pending'?pair('После принятия',qty(n+r.offered)):'');
 }else if(!manager())counts+=pair('Своего свободно',qty(own(user,r.k)));
 return miniProduct(r.k)+'<div class="summary">'+who+counts+'</div>';
}
const demoSwitch=r=>manager()?'':action('other:'+r.id,'Демо · Перейти в '+shop(user===r.from?r.to:r.from)+arrow,'link demo-switch');
function detail(r){
 if(!canSee(r))return;
 if(unanswered(r)){r.notice=null;render()}
 const sender=user===r.from,recipient=user===r.to,cap=own(r.from,r.k);
 let html=info(r),reply=false;
 if(sender&&r.state==='asked'){
  reply=true;
  html+='<form class="stack" id="answer">'+numField('Сколько передать, шт',r.requested)+
  '<small id="hint"></small>'+issue+'<button class="cta">Передать на подтверждение</button></form>'+
  '<div class="refuse">'+action('short:'+r.id,'Размер в дефиците')+action('none:'+r.id,'Нет в наличии')+'</div>';
 }
 if(recipient){
  if(r.state==='asked')html+='<small>Запрос у поставщика. Товар ещё не выделен.</small>'+cta('cancel:'+r.id,'Отменить запрос',null,'light');
  if(['pending','taken'].includes(r.state)){
   if(r.requested>r.offered)html+='<small>Передача частичная. При необходимости можно запросить ещё '+qty(r.requested-r.offered)+'.</small>';
   html+=listing(user,r.k);
   if(r.state==='pending')html+=cta('take:'+r.id,'Принять '+qty(r.offered),'Check')+action('reject:'+r.id,'Отклонить передачу','plain');
   else html+=cta('go:stock','Посмотреть остатки','Boxes','light');
  }
  if(r.state==='declined'&&Date.now()<r.until)html+=cta('undo:'+r.id,'Передумал, принять','RotateCcw','light');
  if(r.state==='none'||r.state==='short')html+='<p class="dialogtext">'+(r.state==='none'?'У поставщика сейчас нет этого размера.':'Поставщик сообщил, что этот размер сейчас в дефиците.')+' Остатки не изменились.</p>';
 }
 if(sender&&r.state==='pending')html+='<small>Товар выделен получателю. Он станет доступен после подтверждения.</small>'+cta('cancel:'+r.id,'Отменить передачу',null,'light');
 if(r.state==='declined'||r.state==='cancelled')html+='<small>'+(r.offered?'Товар снова доступен отправителю.':'Остатки не изменились.')+'</small>';
 sheet(status(r),stack(html+demoSwitch(r)));
 if(!reply)return;
 const form=el('#answer'),limit=Math.min(cap,r.requested);
 form.oninput=()=>{
  const n=+form.elements.count.value;
  const valid=Number.isSafeInteger(n)&&n>=1&&n<=limit;
  el('#hint').textContent=valid?(n<r.requested?'Частичная передача. ':'')+'Останется '+qty(cap-n)+'.':'';
  fail(!limit?'Своего свободного товара нет.':valid?'':'Можно передать от 1 до '+limit+' шт');
  el('#answer button').disabled=!valid;
 };
 form.oninput();
 form.onsubmit=e=>{
  e.preventDefault();
  const n=+form.elements.count.value;
  if(!canSee(r)||user!==r.from||r.state!=='asked'||!Number.isSafeInteger(n)||n<1||n>r.requested||n>own(user,r.k))return fail('Проверь доступное количество.');
  r.offered=n;r.state='pending';render();detail(r);
 };
}
function moveAction(act,id){
 if(act==='ask'||act==='give')return openTransfer(id,act==='give');
 if(act==='pick'&&el('#move')){el('#move').elements.count.value=id;el('#move').oninput();return}
 const r=transfers[id-1];
 if(!canSee(r))return;
 if(act==='record')return detail(r);
 if(manager())return;
 const sender=user===r.from,asking=r.state==='asked',waiting=r.state==='pending';
 if(act==='other'){visit(sender?r.to:r.from,r.mp,'requests');return detail(r)}
 if(sender&&asking&&['none','short'].includes(act))r.state=act;
 else if(act==='cancel'&&((!sender&&asking)||(sender&&waiting)))r.state='cancelled';
 else if(!sender&&waiting&&act==='reject'){r.state='declined';r.until=Date.now()+30000}
 else if(!sender&&((waiting&&act==='take')||(act==='undo'&&r.state==='declined'))){
  if(!waiting&&(Date.now()>=r.until||own(r.from,r.k)<r.offered||liveRequest(r.from,r.to,r.k)))return sheet('Передача закрыта','<p>Запроси товар заново. Остатки не изменились.</p>');
  r.before=balanceOf(user,r.k);r.state='taken';
 }else return;
 r.notice=sender?r.to:r.from;
 render();detail(r);
}
