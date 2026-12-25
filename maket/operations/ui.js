let shutdownTour;
function openTrial(){shutdownTour=startTour(()=>{},()=>go('device'))}
icons.Menu='<svg width="SIZE" height="SIZE" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.85" stroke-linecap="round"><path d="M4 6h16M4 12h16M4 18h16"/></svg>';
people[0].title='Руководитель фулфилмента';
people[1].title='Селлер';
people[1].shop='OTIK team';
people[4].title='Координатор отгрузок';
people.push({name:'Армен',shop:'Фабрика Кисловодск',title:'Представитель фабрики',tone:'peach'});
demoItem.sku='м023';
const rooms=[
 {name:'Ozon',mp:0,main:true,posts:[[1,'До скольки сегодня можно сдать заказы ФБС?','10:24'],[0,'До 16:00. Машина выезжает в 16:30.','10:32']]},
 {name:'Wildberries',mp:1,main:true,posts:[[3,'У кого есть окно в Краснодар?','09:45'],[1,'У меня есть место на завтра.','09:53']]},
 {name:'Вывоз из Кисловодска',mp:0,members:[1,2],posts:[[1,'Влад, сколько коробов у тебя готово?','10:46'],[2,'Шесть коробов. Всё промаркировано.','10:49']]},
 {name:'Упаковка и маркировка',mp:0,posts:[[5,'Какие пакеты берёте для 47 размера?','09:12']]},
 {name:'Поставка в Краснодар',mp:1,members:[1,3],posts:[[3,'Подтвердили окно на пятницу.','10:15']]},
 {name:'Приёмка на складе',mp:1,posts:[[6,'Завтра еду на склад, кто со мной?','09:12']]}
];
const accessible=r=>warehouseId==='kchr'&&!factoryRole()&&r?.mp===mp&&(!r.members||manager()||r.members.includes(user));
const writable=r=>accessible(r)&&(!r.members||!manager());
const mpName=m=>'<span class="market m'+m+'">'+(m?markets[m]:"OZON")+'</span>';
const navs=[['home','House','Главная'],['factory','Truck','Приём'],['stock','Boxes','Остатки'],['jobs','Warehouse','ФБО'],['chats','MessagesSquare','Чаты']];
function nav(){
 if(factoryRole())return '';
 const active={requests:'stock',returns:'stock',orders:'home',money:moneyBack,report:reportBack}[page]||page;
 const links=navs.map(([key,symbol,label])=>{
  const selected=key===active?' class="active" aria-current="page"':'';
  return `<button type="button" data-act="go:${key}"${selected}><span aria-hidden="true">${icon(symbol,22)}</span>${label}</button>`;
 });
 return '<nav aria-label="Основные разделы">'+links.join('')+'</nav>';
}
const title=(t,sub='')=>'<div class="heading">'+(sub?'<small>'+sub+'</small>':'')+'<h1>'+t+'</h1></div>';
const back=(t,destination='more')=>'<div class="row heading">'+round('go:'+destination,'ArrowLeft','Назад')+'<h1>'+t+'</h1></div>';
const tabs=(list,a,selected)=>'<div class="tabs">'+list.map(([k,l])=>action(a+':'+k,l,k===selected?'on':'')).join('')+'</div>';
function person(id){
 if(!inMarket(id))return;
 if(user===id){profileBack=page;return go('profile')}
 const p=people[id];
 const invite=!manager()&&id!==0?cta('invite:'+id,'Создать беседу','MessagesSquare'):'';
 sheet(identity(id),stack(`<div class="row">${avatar(id)}<div><b>${shop(id)}</b><small>${p.title}</small></div></div>`+invite+cta('go:chats','Общий чат','MessageCircle','light')));
}
function render(){
 document.documentElement.dataset.mp=page==='login'?'entry':page==='hub'||factoryRole()?'hub':mp?'wb':'ozon';
 document.title='УРУСОВ · '+(factoryRole()?roleLabels[workingRole]:markets[mp]);
 if(page==='login')app.innerHTML=landing();
 else if(['device','first','setup'].includes(page))neutralRender();
 else if(page==='room'){
  if(!accessible(rooms[roomId]))return go('chats');
  app.innerHTML=shellHeader()+conversation()+nav();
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
  const view={home,hub:hubScreen,orders,factory,chats,users:directory,jobs,stock:stockScreen,requests,returns:returnsScreen,profile:operationsProfile,money,report};
  app.innerHTML=shellHeader()+'<main>'+view[page]()+'</main>'+nav();
  if(page==='profile')bindAccount(el('#personal'),false);
 }
 if(parent!==window)parent.postMessage({user,page,mp},'*');
}
function go(nextPage){
 if(factoryRole()&&!['factory','profile','login'].includes(nextPage))nextPage='factory';
 if(nextPage==='users'&&!manager())nextPage='home';
 if(nextPage==='requests'&&(warehouseId!=='kchr'||manager()&&shopScope!==null))nextPage='stock';
 if(nextPage==='room'&&warehouseId!=='kchr')nextPage='chats';
 if(shutdownTour){shutdownTour();shutdownTour=null}
 if(dialog.open)dialog.close();
 page=nextPage;render();scrollTo(0,0);
}
function visit(id,m,target){
 if(!demoData.roleGrants[id])return;
 user=id;workingRole=demoData.roleGrants[id][0];
 warehouseId='kchr';shopScope=null;financeShop=null;profileBack=factoryRole()?'factory':'home';
 reportBack='home';moneyBack='home';roomFilter='all';fboStatus='all';
 mp=marketAccess().includes(m)?m:(marketAccess()[0]??0);
 go(factoryRole()?'factory':target);
}
document.addEventListener('change',event=>{
 if(event.target.matches('[data-filter="fbo"]')){fboStatus=event.target.value;render()}
});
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
 case 'ask': case 'give': case 'record': case 'other': case 'pick': case 'take': case 'cancel': case 'reject': case 'short': case 'none': case 'undo':
  if(warehouseId==='kchr'&&!factoryRole()&&(!manager()||shopScope===null))moveAction(act,id);break;
 case 'go':
  if(arg==='profile')profileBack=page;
  if(arg==='report')reportBack=page;
  if(arg==='money'){if(page!=='money')moneyBack=page;financeShop=null}
  go(arg);break;
 case 'as':visit(id,mp,'hub');break;
 case 'enter':visit(id,mp,page==='first'?'setup':'hub');break;
 case 'demoAccount':chooseDemo();break;
 case 'demoAs':visit(id,mp,['device','first'].includes(page)?page:'hub');break;
 case 'signout':signout();break;
 case 'confirmExit':visit(1,0,'login');break;
 case 'trial':openTrial();break;
 case 'choose':if(inMarketFor(user,id))visit(user,id,'home');break;
 case 'market':if(!factoryRole()&&marketAccess().includes(id)){mp=id;shopScope=null;financeShop=null;fboStatus='all';go(page==='room'?'chats':page)}break;
 case 'switch':switcher();break;
 case 'context':showContext();break;
 case 'workRole':changeWorkRole(arg);break;
 case 'warehouse':changeWarehouse(id);break;
 case 'newWarehouse':newWarehouse();break;
 case 'shops':showShops();break;
 case 'shopScope':chooseShop(arg);break;
 case 'demoRoles':demoRoles();break;
 case 'demoVisit':visit(id,mp,'home');break;
 case 'storeDetail':storeDetail(id);break;
 case 'storeRoute':{
  const [shopId,destination]=arg.split('~');
  if(manager()&&visibleShops().includes(+shopId)&&['stock','report','money'].includes(destination)){
   shopScope=+shopId;financeShop=null;reportBack='users';moneyBack='users';go(destination);
  }break;
 }
 case 'grantWarehouse':
  if(manager()&&visibleShops().includes(id)){
   if(demoData.creationGrants.has(id))demoData.creationGrants.delete(id);else demoData.creationGrants.add(id);
   storeDetail(id);
  }break;
 case 'fbsFilter':if(Object.hasOwn(fbsStages,arg)){fbsFilter=arg;go('orders')}break;
 case 'fbs':showFbs(arg);break;
 case 'advanceFbs':advanceFbs(arg);break;
 case 'finance':if(manager()&&financeRows().some(r=>r.shop===id)){financeShop=id;render()}break;
 case 'fboNew':createFbo();break;
 case 'return':showReturn(id);break;
 case 'services':sheet('Услуги для селлеров',stack('<small>Пример будущего раздела</small>'+panel('<div class="item">'+tile('Package')+'<div><b>Оформление карточек</b><small>Описание, фотографии и инфографика</small></div></div><div class="item">'+tile('Boxes')+'<div><b>Индивидуальная упаковка</b><small>Подбор материалов под товар</small></div></div>')));break;
 case 'goods':sheet('Витрина товаров',stack('<p class="dialogtext">Раздел для будущих предложений селлерам. Здесь появятся только товары, которые владелец решит показать.</p>'));break;
 case 'info':about();break;
 case 'login':login();break;
 case 'stage':stage(id);break;
 case 'close':dialog.close();break;
 case 'intakeNew':createIntake();break;
 case 'factorySchedule':factorySchedule();break;
 case 'intake':showIntake(id);break;
 case 'intakeAction':{const [batchId,key]=arg.split('~');intakeAction(+batchId,key);break;}
 case 'task':order(id);break;
 case 'next':{
  const t=visibleTasks().find(t=>t.id===id);
  if(!manager()||!t||t.step>=4)break;
  t.step++;t.history.push(stages[t.step]+' · '+stamp());dialog.close();render();notify(stages[t.step]);break;
 }
 
 
 case 'payment':if(manager())payment(id);break;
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
 if(!['login','home','stock','jobs','users','chats','money','profile','report','requests','factory','hub'].includes(d?.page))return;
 visit(d.user,d.mp,d.page);
 if(d.open==='tour'&&page==='login')openTrial();
 if(d.open==='ask'&&!manager())openTransfer(2);
 if(['new','calc','info','services','goods'].includes(d.open)){
 if(d.open==='new'&&!manager())newRoom();
 else if(d.open==='calc'&&manager())calc();
 else if(d.open==='info')about();
 else if(['services','goods'].includes(d.open))el('[data-act='+d.open+']')?.click();
 }
});

