const warehouseCaption=()=>safe('Склад '+currentWarehouse().name);
const baseInventoryShop=()=>manager()?shopScope:user;
function originalStockPairs(){
 const account=baseInventoryShop();
 return warehouseId==='kchr'?sum(variations,v=>balanceOf(account??0,v.id)):0;
}
function stockPairs(){
 return originalStockPairs()+sum(acceptedPairs(),b=>b.received);
}
function stockScreen(){
 const account=baseInventoryShop();
 const showTransfers=warehouseId==='kchr'&&(!manager()||shopScope===null);
 const existing=warehouseId!=='kchr'?'':!manager()?sizeList():group(itemLabel())+panel(variations.map(v=>'<div class="size-row">'+pair('Размер '+v.size,pairCount(balanceOf(account??0,v.id)))+'</div>').join(''));
 const intake=acceptedPairs();
 const incoming=intake.length?group('Принято с фабрики')+panel(intake.flatMap(b=>intakeLines(b).map(line=>row('intake:'+b.id,'PackageCheck',itemName(line),pairCount(lineQuantity(b,line,'received'))+' · Партия №'+b.id))).join('')):'';
 const transferLink=showTransfers?panel(row('go:requests','ArrowDownToLine','Запросы и передачи','История и действия между магазинами')):'';
 const s=stats();
 return title('Остатки')+'<div class="summary">'+pair(manager()&&shopScope===null?'Общий свободный остаток '+safe(currentWarehouse().name):'Свободный остаток на складе',pairCount(stockPairs()))+'</div>'+
 existing+incoming+'<div class="work-stack">'+transferLink+panel(row('go:returns','RotateCcw','Возвраты','Ожидаются и получены на складе'))+'</div>'+
 group('По выбранной площадке')+'<div class="summary">'+pair('В продаже ФБС',pairCount(s.listed))+pair('В заказах до передачи',pairCount(s.orders))+
 pair('Отложено на ФБО',pairCount(held()))+pair('Фактически отгружено ФБО',pairCount(shipped()))+'</div>';
}
