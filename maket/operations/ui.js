let shutdownTour;
function openTrial(){shutdownTour=startTour(()=>{},()=>go('device'))}
icons.Menu='<svg width="SIZE" height="SIZE" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.85" stroke-linecap="round"><path d="M4 6h16M4 12h16M4 18h16"/></svg>';
const access=[[0,1],[0,1],[0],[1],[],[0],[1],[0,1]];
const tasks=[
 [107,1,0,'Невинномысск РФЦ',240,20,'41/42',0],
 [108,3,1,'Краснодар',72,6,'45',0],
 [106,2,0,'Армавир РФЦ',120,10,'47',1],
 [105,1,1,'Краснодар',48,4,'43',3]
].map(([id,owner,mp,city,qty,boxes,size,step])=>({id,owner,mp,city,qty,boxes,size,step}));
const start=document.body.dataset;
let user=Number(start.user),mp=Number(start.market),page=start.page,roomId=0,roomFilter='all',toastTimer;
const manager=()=>user===0;
const inMarket=id=>access[id].includes(mp);
const visibleTasks=(m=mp)=>tasks.filter(t=>t.mp===m&&(manager()||t.owner===user));
const sum=(list,fn)=>list.reduce((n,t)=>n+fn(t),0);
const shipped=(m=mp)=>sum(visibleTasks(m).filter(t=>t.step===4),t=>t.qty);
const allSent=()=>18420+sum(tasks.filter(t=>t.step===4),t=>t.qty);
const held=(m=mp)=>sum(visibleTasks(m).filter(t=>t.step<4),t=>t.qty);
const stats=()=> {
 const [fbs,fbo,total,listed,orders]=user===7?[6,0,320,18,3]:[
 [[76,48,14360,605,21],[25,24,6300,100,6],[20,12,2010,110,4],[]],
 [[23,12,4060,315,7],[10,0,1200,80,2],[],[8,12,860,75,3]]
 ][mp][user];
 return {fbs,fbo:fbo+shipped(),today:fbs+fbo+shipped(),total:total+shipped(),listed,orders};
};


const rooms=[
 {name:'Ozon',mp:0,main:true,posts:[[1,'До скольки сегодня можно сдать заказы ФБС?','10:24'],[0,'До 16:00. Машина выезжает в 16:30.','10:32']]},
 {name:'Wildberries',mp:1,main:true,posts:[[3,'У кого есть окно в Краснодар?','09:45'],[1,'У меня есть место на завтра.','09:53']]},
 {name:'Вывоз из Кисловодска',mp:0,members:[1,2],posts:[[1,'Влад, сколько коробов у тебя готово?','10:46'],[2,'Шесть коробов. Всё промаркировано.','10:49']]},
 {name:'Упаковка и маркировка',mp:0,posts:[[5,'Какие пакеты берёте для 47 размера?','09:12']]},
 {name:'Поставка в Краснодар',mp:1,members:[1,3],posts:[[3,'Подтвердили окно на пятницу.','10:15']]},
 {name:'Приёмка на складе',mp:1,posts:[[6,'Завтра еду на склад, кто со мной?','09:12']]}
];
const accessible=r=>r?.mp===mp&&(!r.members||manager()||r.members.includes(user));
const writable=r=>accessible(r)&&(!r.members||!manager());
const mpName=m=>'<span class="market m'+m+'">'+(m?markets[m]:"OZON")+'</span>';
const countPeople=()=>people.filter((_,i)=>inMarket(i)).length;
function header(){
 const label=manager()?'':shop(user);
 const caption='<span class="market-label">'+mpName(mp)+(label?'<span class="shop-name">'+label+'</span>':'')+'</span>';
 const select='<button type="button" class="switch" aria-haspopup="dialog" aria-label="Сменить площадку. '+markets[mp]+(label?' · '+label:'')+'" data-act="switch">'+caption+icon('ChevronDown',17)+'</button>';
 const account=round('go:more','UserRound','Профиль и настройки','account-shortcut');
 return '<header class="warehouse-head">'+action('go:hub',brand,'brand-link').replace('<button','<button aria-label="На главную УРУСОВ"')+'<div class="row">'+select+account+'</div></header>';
}
const navs=[['home','House','Главная'],['factory','Truck','Приём'],['stock','Boxes','Остатки'],['jobs','Warehouse','ФБО'],['chats','MessagesSquare','Чаты']];
function nav(){
 const active={requests:'stock',orders:'home',money:moneyBack,report:reportBack}[page]||page;
 const links=navs.map(([key,symbol,label])=>{
  const selected=key===active?' class="active" aria-current="page"':'';
  return `<button type="button" data-act="go:${key}"${selected}><span aria-hidden="true">${icon(symbol,22)}</span>${label}</button>`;
 });
 return '<nav aria-label="Основные разделы">'+links.join('')+'</nav>';
}
function switcher(){
 sheet('Площадка',stack(panel(row('go:hub','House','К выбору площадки','Без выхода из аккаунта')+access[user].map(m=>action('market:'+m,mpName(m)+'<span class="fill">'+(manager()?markets[m]:shop(user,m))+'</span>'+(m===mp?icon('Check'):arrow),'item')).join(''))+'<small>Выбор действует во всех вкладках. Твой свободный остаток один для обеих площадок.</small>'));
}
const title=(t,sub='')=>'<div class="heading">'+(sub?'<small>'+sub+'</small>':'')+'<h1>'+t+'</h1></div>';
const back=(t,destination='more')=>'<div class="row heading">'+round('go:'+destination,'ArrowLeft','Назад')+'<h1>'+t+'</h1></div>';
const tabs=(list,a,selected)=>'<div class="tabs">'+list.map(([k,l])=>action(a+':'+k,l,k===selected?'on':'')).join('')+'</div>';
function hero(){
 const s=stats();
 const details=manager()?[['ФБС',s.fbs],['ФБО',s.fbo],['За всё время',s.total]]:[['Выделено на ФБС',s.listed+s.orders],['Отложено на ФБО',held()]];
 const headline='<span class="glass headline"><small>'+(manager()?'Отгружено сегодня':'Свободно на складе')+'</small><b>'+fmt(manager()?s.today:free())+' <em>шт</em></b></span>';
 const counts='<span class="glass stats">'+details.map(([l,n])=>'<span><small>'+l+'</small><b>'+qty(n)+'</b></span>').join('')+'</span>';
 return action(manager()?'go:report':'go:stock',headline+'<span class="shine">'+icon('ArrowUpRight',18)+'</span>'+counts,'landscape inside');
}
function card(t){
 const sub=shop(t.owner)+' · '+t.qty+' шт · '+t.boxes+' кор.';
 return action('task:'+t.id,'<div class="line"><small class="fbo-number">ФБО №'+t.id+'</small><span class="tag '+stageTone[t.step]+'">'+stages[t.step]+'</span></div><div class="line"><div><h3>'+t.city+'</h3><span class="sub">'+sub+'</span></div>'+arrow+'</div>','box task');
}
function order(id){
 const t=visibleTasks().find(t=>t.id===id);
 if(!t)return;
 const advance=manager()&&t.step<4?cta('next:'+t.id,next[t.step],'Check'):'';
 sheet('Поставка ФБО №'+id,stack('<div class="line">'+mpName(mp)+'<span class="tag '+stageTone[t.step]+'">'+stages[t.step]+'</span></div><h3>'+t.city+'</h3><div class="summary">'+pair('Магазин',shop(t.owner))+pair('Модель и размер',safe(demoItem.sku)+' · '+t.size)+pair('Количество',qty(t.qty))+pair('Коробов',t.boxes)+'</div>'+advance));
}
function home(){
 const market=markets[mp];
 const balance=paymentBalance();
 const account=manager()?shop(1):shop(user);
 const orderDetail=manager()?qty(stats().orders)+' к сборке':'Отправки за сегодня';
 const balanceTitle=balance<0?'Переплата':manager()?'К получению':'К оплате';
 const moneyCard=action('go:money',tile('Wallet','mint')+
  '<span><small>'+balanceTitle+'</small><b>'+rub(Math.abs(balance))+'</b><small>'+account+' · '+market+'</small></span>'+arrow,'panel dashboard-card');
 const orderCard=action('go:orders',tile('Package','peach')+
  '<span><b>Заказы ФБС</b><small>'+orderDetail+'</small></span>'+arrow,'panel dashboard-card');
 const stockLink=manager()?panel(row('go:stock','Boxes','Свободно на складе',qty(free())+' · Остатки по размерам','sky')):'';
 return title('Главная',warehouseTitle()+' · '+market)+hero()+
 group('К работе')+'<div class="dashboard-links">'+moneyCard+orderCard+'</div>'+
 stockLink;
}
function factory(){
 const text=manager()
  ? 'Здесь будут приезды с фабрики, приёмка и расхождения по партиям.'
  : 'Здесь будут видны ожидаемые и принятые партии, доступные твоему кабинету.';
 const example=manager()?panel(row('factoryExample','PackageCheck','Пример партии с фабрики','Ожидается приёмка','sky')):'';
 return title('Приём товара на склад','Фабрика → '+warehouseTitle())+
 '<p class="dialogtext">'+text+'</p>'+
 example+
 '<p class="dialogtext">Принятый товар появится в остатках после подтверждения приёмки.</p>';
}
function factoryExample(){
 if(!manager())return;
 sheet('Приход с фабрики',stack('<p class="dialogtext">Демонстрационный пример приёмки.</p>'+
 '<div class="summary">'+pair('Направление','Фабрика → УРУСОВ')+pair('Статус','Ожидается')+'</div>'+
 '<p class="dialogtext">При приёмке руководитель сверяет фактические количества по размерам и фиксирует расхождения.</p>'));
}
function orders(){
 const market=markets[mp];
 if(!manager()){
  const summary=action('go:report',tile('PackageCheck')+'<span class="fill"><b>Отправки ФБС</b><small>Сегодня · '+market+'</small></span><strong>'+qty(stats().fbs)+'</strong>'+arrow,'item handed');
  return back('Заказы ФБС','home')+panel(summary);
 }
 const count=stats().orders;
 const packing=[['41/42',count-1],['45',1]].filter(([,n])=>n>0);
 const rows=packing.map(([size,n])=>
  '<div class="item">'+tile('Package')+'<div class="fill"><b>'+safe(demoItem.sku)+' · '+size+'</b><small>К сборке</small></div><b>'+qty(n)+'</b></div>').join('');
 return back('Заказы ФБС','home')+group('К сборке · '+qty(count))+panel(rows);
}
function jobs(){
 const market=markets[mp];
 const tasks=visibleTasks();
 const caption='Отгрузка на склады '+market;
 return title('ФБО',warehouseTitle()+' → '+market)+
 '<figure class="fbo-photo"><figcaption>'+caption+'</figcaption></figure>'+
 '<div class="jobs">'+(tasks.map(card).join('')||'<p class="box">Активных поставок нет</p>')+'</div>';
}
let reportBack='more';
function report(){
 const s=stats();
 return back('Отчёт склада',reportBack)+group('Отгружено сегодня')+'<div class="summary">'+pair('Отправки ФБС',s.fbs+' шт')+pair('Отгрузки ФБО',s.fbo+' шт')+pair('Всего',s.today+' шт')+'</div>'+group('За всё время')+panel('<div class="item">'+mpName(mp)+'<b style="margin-left:auto">'+fmt(s.total)+' шт</b></div>')+'<p class="dialogtext">Считаем штуки по дате приёма маркетплейсом. Отмена до приёма исключает отправку из расчёта. Последующий возврат не уменьшает стоимость работы склада.</p>'+cta('copy','Скопировать отчёт','Copy');
}
async function copyReport(){
 const s=stats(), msg='Склад '+warehouse.name+' · '+markets[mp]+(manager()?'':' · '+storeLabel(user))+'\nОтгружено сегодня — '+s.today+' шт\nОтправки ФБС — '+s.fbs+' шт\nОтгрузки ФБО — '+s.fbo+' шт';
 try {await navigator.clipboard.writeText(msg);notify('Отчёт скопирован')}catch{sheet('Скопируй отчёт','<textarea rows="6" readonly>'+safe(msg)+'</textarea>');el('textarea').select()}
}
const received=[null,null];
const expectedPayment=[13700,4550];
let moneyBack='more';
function paymentBalance(){
 if(manager()||user===1)return expectedPayment[mp]-(received[mp]||0);
 return user===2?3450:2540;
}
function money(){
 const sumDue=expectedPayment[mp];
 const owner=manager()||user===1;
 const balance=paymentBalance();
 const reception=manager()&&received[mp]===null;
 return back(manager()?'Финансы':'К оплате',moneyBack)+group(owner?shop(1):shop(user))+
 '<div class="summary">'+pair('Начислено',rub(owner?sumDue:balance))+pair('Получено',rub(owner?received[mp]||0:0))+pair(balance<0?'Переплата':manager()?'К получению':'К оплате',rub(Math.abs(balance)))+'</div>'+
 (balance<0?'<p class="dialogtext">Минус означает, что услуги оплачены вперёд. Новые начисления уменьшат переплату.</p>':'')+
 (reception?group('Средства доступны к получению')+panel(row('payment','HandCoins',shop(1)+' · '+rub(sumDue),'Подтвердить полученную сумму')):owner&&received[mp]!==null?group('История')+panel('<div class="item">Получено · '+rub(received[mp])+'</div>'):'')+
 (manager()?group('Инструменты')+panel(row('calc','Calculator','Расчёт ФБО','Сборка и доставка коробов')):'');
}
function payment(){
 const n=expectedPayment[mp];
 sheet(shop(1)+' · '+markets[mp],stack('<p class="dialogtext">Магазин сообщил, что доступны '+rub(n)+'.</p><form id="receipt" class="stack"><label>Фактически получено, ₽<input name="cash" type="number" inputmode="decimal" min="0.01" max="9999999" step="0.01" required value="'+n+'"></label><button class="cta">Подтвердить получение</button></form>'));
 el('#receipt').onsubmit=e=>{e.preventDefault();received[mp]=+e.target.elements.cash.value;go('money');notify('Получение подтверждено')};
}
function more(){
 return title('Профиль и настройки')+panel(row('go:profile','UserRound',personBadge(user),'Мой профиль'))+group('Работа')+
 panel(row('go:users','Users','Люди',markets[mp]+' · '+countPeople()+' участников')+row('go:money','Wallet',manager()?'Финансы':'К оплате','Начисления и платежи')+row('go:report','ClipboardList','Отчёты','Фактические отгрузки')+(manager()?row('calc','Calculator','Расчёт ФБО','Сборка и доставка'):''))+
 group(warehouseTitle())+panel(row('go:hub','Warehouse','К выбору площадки','Все подключённые магазины')+row('info','Info','О складе','Путь товара и контакты')+row('login','UserRound','Сменить роль','Демонстрационные кабинеты')+row('signout','LogOut','Выйти из аккаунта','Потребуется повторный вход'));
}
function directory(){
 return `<div class="line heading"><h1>Пользователи <span class="usercount">${countPeople()}</span></h1></div>
 <label class="field">${icon('Search',19)}<input type="search" placeholder="Имя или магазин" aria-label="Поиск пользователей" id="search"></label>
 <section class="panel" id="members">${userList('')}</section>`;
}
function userList(query){
 return people.map((p,id)=>[p,id]).filter(([p,id])=>inMarket(id)&&(personal(id).first+' '+storeLabel(id)+' '+p.title).toLowerCase().includes(query.trim().toLowerCase())).map(([p,id])=>action('person:'+id,`${avatar(id)}<div class="fill"><b>${identity(id)}${user===id?' · Вы':''}</b><small>${shop(id)} · ${p.title}</small></div>${arrow}`,'item')).join('')||'<p class="box">Никого не нашли</p>';
}
function person(id){
 if(!inMarket(id))return;
 if(user===id){profileBack=page;return go('profile')}
 const p=people[id];
 const invite=!manager()&&id!==0?cta('invite:'+id,'Создать беседу','MessagesSquare'):'';
 sheet(identity(id),stack(`<div class="row">${avatar(id)}<div><b>${shop(id)}</b><small>${p.title}</small></div></div>`+invite+cta('go:chats','Общий чат','MessageCircle','light')));
}
function roomItem(r){
 const id=rooms.indexOf(r);
 const [author,msg,time]=r.posts.at(-1)||[null,'Начните беседу',''];
 const privateRoom=!!r.members;
 const common=r.main;
 const pic=common?'<span class="circle avatar '+(r.mp?'wb':'ozon')+'">'+icon('MessagesSquare',21)+'</span>':tile(privateRoom?'LockKeyhole':'Globe2',privateRoom?'violet':'mint');
 const status=privateRoom?manager()?'Закрытая · Только просмотр':'Закрытая · '+r.members.length+' участн.':'Открытая';
 return action('room:'+id,`${pic}<div class="fill"><div class="line"><b class="ellipsis">${safe(r.name)}</b><time>${time}</time></div>
 <small>${author===null?'':author===user?'Вы · ':identity(author)+' · '}${safe(msg)}</small>${common?'':'<span class="mini row">'+status+'</span>'}</div>`,'item');
}
function chats(){
 const list=rooms.filter(r=>!r.main&&accessible(r)&&(roomFilter==='all'||(roomFilter==='closed'?r.members:!r.members)));
 return `<div class="line heading"><h1>Чаты</h1>${manager()?link('go:users','Люди · '+countPeople()):action('new',icon('Plus',17)+'Создать беседу','link')}</div>
 <div class="room">${group('Общий чат')}${panel(roomItem(rooms[mp]))}
 ${group('Беседы')}
 <div class="tabs">${[['all','Все'],['open','Открытые'],['closed','Закрытые']].map(([key,l])=>action('filter:'+key,l,key===roomFilter?'on':'')).join('')}</div>
 ${panel(list.map(roomItem).join('')||'<p class="box">Здесь пока нет бесед</p>')}</div>
 ${manager()?'<small style="margin:14px 5px">В закрытых беседах тебе доступно только чтение.</small>':''}`;
}
function newRoom(preselect){
 if(manager())return;
 const choices=people.map((p,i)=>!inMarket(i)||user===i||i===0?'':`<label class="item"><input type="checkbox" name="person" value="${i}" ${preselect===i?'checked':''}>${avatar(i)}<span class="fill">${identity(i)}<small>${shop(i)}</small></span></label>`).join('');
 sheet('Беседа · '+markets[mp],`<form id="new" class="stack">
 <label>Название<input name="title" maxlength="60" required placeholder="Например, поставка в пятницу"></label>
 <label class="choice row"><input type="radio" name="mode" value="open" ${preselect===undefined?'checked':''}><span>Открытая<small>Все участники площадки могут читать и писать.</small></span></label>
 <label class="choice row"><input type="radio" name="mode" value="private" ${preselect!==undefined?'checked':''}><span>Закрытая<small>Пишут только участники. Руководитель склада может читать переписку.</small></span></label>
 <div id="invite"><b>Добавить участников</b><div class="members">${choices}</div></div>
 <div class="critical" id="error" role="alert"></div>
 <button class="cta">Создать беседу</button></form>`);
 const form=el('#new');
 form.onchange=()=>{
  el('#invite').hidden=form.elements.mode.value==='open';
  el('#error').textContent='';
 };
 form.onchange();
 form.onsubmit=e=>{
  e.preventDefault();
  const data=new FormData(form);
  const title=data.get('title').trim();
  if(!title){el('#error').textContent='Укажи название';return}
  const r={name:title,mp,posts:[]};
  if(data.get('mode')==='private'){
   r.members=[user,...data.getAll('person').map(Number)];
   if(r.members.length<2){el('#error').textContent='Выбери хотя бы одного участника';return}
  }
  rooms.splice(2,0,r);
  roomId=2;roomFilter='all';go('room');
 };
}
function conversation(){
 const r=rooms[roomId];
 const access=r.members?'Закрытая · '+r.members.length+' участн.':r.main?'Общий чат':'Открытая беседа';
 const info=r.members?manager()?'Только просмотр. Руководитель может читать переписку, писать могут участники.':'Руководитель склада может читать эту беседу. Пишут только участники.':'Читают и пишут все участники площадки.';
 const messages=r.posts.map(([id,text,time])=>`<div class="msg ${user===id?'mine':''}">${id===user?'':avatar(id)}<div class="bubble">${id===user?'':'<b>'+identity(id)+' · '+shop(id)+'</b>'}${safe(text)}<time>${time}</time></div></div>`).join('');
 return `<div class="chat"><header>${round('go:chats','ArrowLeft','К чатам')}
 ${action('members','<b class="ellipsis">'+safe(r.name)+'</b><small>'+markets[mp]+' · '+access+'</small>','fill')}${round('members','Users','Участники','soft')}</header>
 <div class="infoarea row">${icon(r.members?'Eye':'Globe2',17)}${info}</div>
 <div class="messages">${messages||'<small>Сообщений пока нет</small>'}</div>
 ${writable(r)?'<form class="composer row"><input name="msg" aria-label="Сообщение" maxlength="1200" autocomplete="off" placeholder="Сообщение" required><button class="circle" aria-label="Отправить">'+icon('Send',19)+'</button></form>':''}</div>`;
}
function roomPeople(){
 const r=rooms[roomId];
 const ids=r.members||people.map((p,i)=>i).filter(inMarket);
 sheet('Участники · '+ids.length,stack(panel(ids.map(i=>'<div class="item">'+avatar(i)+'<span>'+identity(i)+'<small>'+shop(i)+'</small></span></div>').join(''))+(r.members?'<small>Руководитель склада · Только просмотр</small>':'')));
}
function render(){
 document.documentElement.dataset.mp=page==='login'?'entry':isNeutral()?'hub':mp?'wb':'ozon';
 document.title='УРУСОВ · '+(page==='login'||isNeutral()?'Фулфилмент':markets[mp]);

 if(page==='login')app.innerHTML=landing();
 else if(isNeutral())neutralRender();
 else if(page==='room'){
  if(!accessible(rooms[roomId]))return go('chats');
  app.innerHTML=conversation();
  el('.messages').scrollTop=el('.messages').scrollHeight;
  const form=el('.composer');
  if(form)form.onsubmit=e=>{
   e.preventDefault();
   const r=rooms[roomId],msg=form.elements.msg.value.trim();
   if(!writable(r)||!msg)return;
   r.posts.push([user,msg,new Date().toLocaleTimeString('ru-RU',{hour:'2-digit',minute:'2-digit'})]);
   render();el('.composer input').focus();
  };
 } else {
  const view={home,orders,factory,chats,users:directory,jobs,stock,requests,more,money,report};
  app.innerHTML=header()+'<main>'+view[page]()+'</main>'+nav();
  if(page==='users')el('#search').oninput=e=>el('#members').innerHTML=userList(e.target.value);
 }
 if(parent!==window)parent.postMessage({user,page,mp},'*');
}
function go(nextPage){
 if(shutdownTour){shutdownTour();shutdownTour=null}
 if(dialog.open)dialog.close();
 page=nextPage;render();scrollTo(0,0);
}
function visit(id,m,target){
 if(![0,1,2,3,7].includes(id))return;
 profileBack='hub';reportBack='more';user=id;mp=inMarketFor(id,m)?m:access[id][0];
 roomFilter='all';moneyBack='more';
 go(target);
}
const inMarketFor=(id,m)=>access[id].includes(m);
document.addEventListener('click',event=>{
 const target=event.target.closest('[data-act]');
 if(!target)return;
 const [act,arg]=target.dataset.act.split(':');
 const id=Number(arg);
 switch(act){
 case 'size':
  if(page==='stock'&&!manager()&&variations[id]){
   const scope=target.closest('.sizes');
   scope.querySelectorAll('.size-row').forEach(button=>button.setAttribute('aria-pressed',String(button===target)));
   for(const op of ['ask','give']){
    const button=scope.querySelector('[data-act^="'+op+':"]');
    if(button)button.dataset.act=op+':'+id;
   }
  }
  break;
 case 'ask': case 'give': case 'record': case 'other': case 'pick': case 'take': case 'cancel': case 'reject': case 'short': case 'none': case 'undo': moveAction(act,id);break;
 case 'go':
  if(arg==='profile')profileBack=page;
  if(arg==='report')reportBack=page;
  if(arg==='money')moneyBack=page;
  go(arg);break;
 case 'as':visit(id,mp,'hub');break;
 case 'enter':visit(id,mp,page==='first'?'setup':'hub');break;
 case 'demoAccount':chooseDemo();break;
 case 'demoAs':visit(id,mp,['device','first'].includes(page)?page:'hub');break;
 case 'signout':signout();break;
 case 'confirmExit':visit(1,0,'login');break;
 case 'trial':openTrial();break;
 case 'choose':if(inMarketFor(user,id))visit(user,id,'home');break;
 case 'market':if(inMarketFor(user,id)){mp=id;go(page)}break;
 case 'switch':switcher();break;
 case 'copy':copyReport();break;
 case 'services':sheet('Услуги для селлеров',stack('<small>Пример будущего раздела</small>'+panel('<div class="item">'+tile('Package')+'<div><b>Оформление карточек</b><small>Описание, фотографии и инфографика</small></div></div><div class="item">'+tile('Boxes')+'<div><b>Индивидуальная упаковка</b><small>Подбор материалов под товар</small></div></div>')));break;
 case 'goods':sheet('Витрина товаров',stack('<p class="dialogtext">Раздел для будущих предложений селлерам. Здесь появятся только товары, которые владелец решит показать.</p>'));break;
 case 'info':about();break;
 case 'login':login();break;
 case 'stage':stage(id);break;
 case 'close':dialog.close();break;
 case 'factoryExample':factoryExample();break;
 case 'task':order(id);break;
 case 'next':{
  const t=visibleTasks().find(t=>t.id===id);
  if(!manager()||!t||t.step>=4)break;
  t.step++;dialog.close();render();notify(stages[t.step]);break;
 }
 
 
 case 'payment':if(manager())payment();break;
 case 'calc':if(manager())calc();break;
 
 case 'person':person(id);break;
 case 'filter':roomFilter=arg;render();break;
 case 'new':newRoom();break;
 case 'invite':newRoom(id);break;
 case 'room':if(rooms[id]&&accessible(rooms[id])){roomId=id;go('room')}break;
 case 'members':roomPeople();break;
 }
});

window.addEventListener('message',e=>{
 const d=e.data;
 if(parent===window||e.source!==parent||e.origin!==location.origin)return;
 if(!['login','home','stock','jobs','users','chats','more','money','profile','report','requests',...neutralPages].includes(d?.page))return;
 visit(d.user,d.mp,d.page);
 if(d.open==='tour'&&page==='login')openTrial();
 if(d.open==='ask'&&!manager())openTransfer(2);
 if(['new','calc','info','payment','services','goods'].includes(d.open)){
 if(d.open==='new'&&!manager())newRoom();
 else if(d.open==='calc'&&manager())calc();
 else if(d.open==='payment'&&manager()&&received[mp]===null)payment();
 else if(d.open==='info')about();
 else if(['services','goods'].includes(d.open))el('[data-act='+d.open+']')?.click();
 }
});

