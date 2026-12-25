function shellHeader(){
 const mark='<span class="elbrus-strip"><img src="media/header-reference.webp" alt="УРУСОВ"></span>';
 const top='<div class="brand-bar">'+action('go:hub',mark,'elbrus-link')+round('go:profile','UserRound','Профиль','account-shortcut')+'</div>';
 if(factoryRole())return '<header class="work-head">'+top+'<div class="work-context">'+
  action('context',safe(demoData.factory.name)+icon('ChevronDown',15),'context-button')+'</div></header>';
 const market=action('switch',mpName(mp)+icon('ChevronDown',14),'context-button market-context');
 const store=manager()?(shopScope===null?'Все магазины':shop(shopScope)):shop(user);
 const storeControl=manager()?action('shops',store+icon('ChevronDown',13),'context-store'):'<span class="context-store">'+store+'</span>';
 return '<header class="work-head">'+top+'<div class="work-context">'+
 action('context',warehouseCaption()+icon('ChevronDown',14),'context-button')+market+storeControl+'</div></header>';
}
function switcher(){
 if(factoryRole())return;
 sheet('Площадка',panel(marketAccess().map(m=>action('market:'+m,mpName(m)+(m===mp?icon('Check'):arrow),'item')).join('')));
}
function showContext(){
 const workspaces=factoryRole()?'':panel(visibleWarehouses().map((w,i)=>row('warehouse:'+i,'Warehouse',safe('Склад '+w.name),w.id===warehouseId?'Открыт сейчас':'Открыть склад')).join(''));
 const roles=demoData.roleGrants[user];
 const contexts=roles.length>1?group('Рабочее место')+panel(roles.map(role=>row('workRole:'+role,'UserRound',roleLabels[role],role===workingRole?'Открыто сейчас':'Переключиться')).join('')):'';
 const create=workingRole==='seller'&&demoData.creationGrants.has(user)?cta('newWarehouse','Создать свой склад','Plus'):'';
 sheet(factoryRole()?'Рабочее место':'Рабочий склад',stack(workspaces+contexts+create));
}
function changeWarehouse(index){
 const target=visibleWarehouses()[index];
 if(!target||factoryRole())return;
 warehouseId=target.id;shopScope=null;financeShop=null;fboStatus='all';go(page==='room'?'chats':page);
}
function changeWorkRole(role){
 if(!demoData.roleGrants[user]?.includes(role))return;
 workingRole=role;shopScope=null;financeShop=null;fboStatus='all';
 go(factoryRole()?'factory':'home');
}
function newWarehouse(){
 if(workingRole!=='seller'||!demoData.creationGrants.has(user))return;
 sheet('Свой склад','<form id="warehouse-new" class="stack"><label>Название склада<input name="name" required maxlength="45"></label><button class="cta">Создать в макете</button></form>');
 el('#warehouse-new').onsubmit=e=>{
  e.preventDefault();
  const {name}=fieldValues(e.currentTarget);
  if(!name||!demoData.creationGrants.has(user)||workingRole!=='seller')return;
  const w={id:'partner-'+demoData.warehouses.length,name,lead:null,owner:user,members:[user]};
  demoData.warehouses.push(w);warehouseId=w.id;shopScope=null;go('home');
 };
}
function showShops(){
 if(!manager())return;
 const rows=visibleShops().map(id=>row('shopScope:'+id,'Store',shop(id)||identity(id),shopScope===id?'Открыт сейчас':'Смотреть данные магазина'));
 sheet('Магазины на '+markets[mp],panel(row('shopScope:all','Boxes','Все магазины','Сводные данные')+rows.join('')));
}
function chooseShop(value){
 if(!manager())return;
 const id=Number(value);
 if(value!=='all'&&!visibleShops().includes(id))return;
 shopScope=value==='all'?null:id;financeShop=null;go(page);
}
function hubScreen(){
 return title('О складе')+'<div class="work-photo warehouse-photo" role="img" aria-label="Общий вид склада УРУСОВ"></div>'+
 '<div class="summary">'+pair('Открыт склад',warehouseCaption())+pair('Свободный остаток',pairCount(stockPairs()))+'</div>';
}
function operationsProfile(){
 const titleBlock=back('Профиль',profileBack==='profile'?'home':profileBack);
 const badge=user===1?' · Амбассадор':'';
 const roles=demoData.roleGrants[user];
 return titleBlock+'<div class="box profile-id">'+avatar(user)+'<div><b>'+identity(user)+'</b><small>'+roleLabels[workingRole]+badge+'</small></div></div>'+
 '<form class="stack" id="personal">'+personFields(user)+storeFields(user)+
 '<button class="cta">'+icon('Check',18)+'Сохранить</button></form>'+
 (roles.length>1?panel(row('context','Users','Рабочее место',roleLabels[workingRole])):'')+
 (demoData.creationGrants.has(user)?panel(row('context','Warehouse','Доступ к своим складам','Создание и переключение')):'')+
 panel(row('demoRoles','UserRound','Сменить роль','Демонстрационные кабинеты')+
 row('signout','LogOut','Выйти из аккаунта','Вернуться к входу'));
}
function demoRoles(){
 sheet('Демонстрационные кабинеты',panel([0,1,2,3,8,4].map(id=>row('demoVisit:'+id,'UserRound',identity(id),
  demoData.roleGrants[id].map(role=>roleLabels[role]).join(' · '))).join('')));
}
function directory(){
 const rows=visibleShops().map(id=>row('storeDetail:'+id,'Store',shop(id)||identity(id),identity(id)+(id===1?' · Амбассадор':' · Селлер')));
 return title('Пользователи')+group('Магазины')+panel(rows.join('')||'<p class="box">Доступных магазинов нет.</p>');
}
function storeDetail(id){
 if(!manager()||!visibleShops().includes(id))return;
 const rights=cta('grantWarehouse:'+id,demoData.creationGrants.has(id)?'Отозвать создание своих складов':'Разрешить создавать свой склад','Warehouse','light');
 sheet(shop(id)||identity(id),stack('<p class="dialogtext">'+identity(id)+(id===1?' · Амбассадор':' · Селлер')+'</p>'+
 panel(row('storeRoute:'+id+'~stock','Boxes','Остатки','Данные этого магазина')+
 row('storeRoute:'+id+'~report','ClipboardList','Отгрузки ФБС','Фактические передачи')+
 row('storeRoute:'+id+'~money','Wallet','Расчёты','Услуги склада'))+rights));
}
