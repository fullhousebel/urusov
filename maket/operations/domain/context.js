const access=demoData.sellerMarkets;
const start=document.body.dataset;
let user=Number(start.user),mp=Number(start.market),page=start.page,roomId=0,roomFilter='all',toastTimer;
let workingRole='lead',warehouseId='kchr',shopScope=null;
const roleLabels={lead:'Руководитель фулфилмента',seller:'Селлер',approve:'Представитель фабрики',dispatch:'Координатор отгрузок'};
const manager=()=>workingRole==='lead';
const factoryRole=()=>workingRole==='approve'||workingRole==='dispatch';
const currentWarehouse=()=>demoData.warehouses.find(w=>w.id===warehouseId);
const visibleWarehouses=()=>demoData.warehouses.filter(w=>w.members.includes(user));
const marketAccess=()=>manager()?[0,1]:access[user];
const inMarketFor=(id,m)=>access[id].includes(m);
const inMarket=id=>inMarketFor(id,mp);
const visibleShops=()=>currentWarehouse().owner!==null?[currentWarehouse().owner]:demoData.shopIds[mp];
function ownsWarehouseStock(entry){
 if(entry.warehouse!==warehouseId||factoryRole())return false;
 if(!currentWarehouse().members.includes(entry.shop))return false;
 return manager()?(shopScope===null||shopScope===entry.shop):entry.shop===user;
}
const ownsScope=entry=>ownsWarehouseStock(entry)&&visibleShops().includes(entry.shop);
const currentMarketScope=entry=>entry.market===mp&&ownsScope(entry);
const visibleTasks=(m=mp)=>demoData.fbo.filter(t=>t.mp===m&&ownsScope({warehouse:t.warehouse,shop:t.owner}));
const sum=(list,fn)=>list.reduce((n,t)=>n+fn(t),0);
const shipped=()=>sum(visibleTasks().filter(t=>t.step===4),t=>t.qty);
const hasFbsData=()=>demoData.historicalPairs.some(currentMarketScope)||demoData.fbs.some(currentMarketScope);
const sameDayPairs=()=>sum(demoData.historicalPairs.filter(currentMarketScope),e=>e.pairs)+sum(demoData.fbs.filter(e=>currentMarketScope(e)&&e.status==='sent'),e=>e.line.pairs);
const allSent=()=>18420+sum(demoData.fbo.filter(t=>t.warehouse==='kchr'&&t.step===4),t=>t.qty);
const held=()=>sum(visibleTasks().filter(t=>t.step<4),t=>t.qty);
function stats(){
 const listed=warehouseId==='kchr'? (manager()&&shopScope===null?(mp===0?605:315):([[0,100,110,0],[0,80,0,75]][mp][shopScope??user]||0)):0;
 const orders=sum(demoData.fbs.filter(e=>currentMarketScope(e)&&e.status!=='sent'),e=>e.line.pairs);
 const fbs=sameDayPairs(),fbo=shipped();
 return {fbs,fbo,today:fbs+fbo,total:fbs+fbo,listed,orders};
}
function pairCount(n){
 const tail=n%10,teens=n%100>=11&&n%100<=14;
 return fmt(n)+' '+(!teens&&tail===1?'пара':!teens&&tail>=2&&tail<=4?'пары':'пар');
}
function countNamed(n, forms){
 const tail=n%10,teens=n%100>=11&&n%100<=14;
 return fmt(n)+' '+(!teens&&tail===1?forms[0]:!teens&&tail>=2&&tail<=4?forms[1]:forms[2]);
}
const orderCount=n=>countNamed(n,['заказ','заказа','заказов']);
const shipmentCount=n=>countNamed(n,['отправление','отправления','отправлений']);
const itemName=line=>safe(line.sku+' '+line.size+' '+line.name);
const stamp=()=>new Date().toLocaleString('ru-RU',{dateStyle:'short',timeStyle:'short'});
function audit(entry,text){
 entry.events.push({actor:user,role:workingRole,text,time:stamp()});
}
