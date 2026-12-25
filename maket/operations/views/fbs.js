const fbsStages={queue:'К сборке',packed:'Собрано',sent:'Отгружено'};
let fbsFilter='queue';
let reportBack='home';
function orders(){
 const filters=tabs(Object.entries(fbsStages),'fbsFilter',fbsFilter);
 const records=demoData.fbs.filter(e=>currentMarketScope(e)&&e.status===fbsFilter);
 const rows=records.map(record=>row('fbs:'+record.id,'Package',itemName(record.line),safe(record.id)+' · '+shop(record.shop)+' · '+pairCount(record.line.pairs)));
 const unknown=fbsFilter==='sent'&&demoData.historicalPairs.some(currentMarketScope)
  ?'<p class="dialogtext">По ранним передачам сохранён итог '+pairCount(sum(demoData.historicalPairs.filter(currentMarketScope),r=>r.pairs))+'. Количество отправлений по ним неизвестно.</p>':'';
 return back('Заказы ФБС','home')+filters+unknown+panel(rows.join('')||'<p class="box">В этом статусе пока пусто.</p>');
}
function showFbs(id){
 const order=demoData.fbs.find(e=>e.id===id&&currentMarketScope(e));
 if(!order)return;
 const nextAction=manager()&&order.status!=='sent'?cta('advanceFbs:'+id,order.status==='queue'?'Подтвердить сборку':'Подтвердить передачу в доставку','Check'):'';
 sheet('Заказ '+safe(id),stack('<div class="summary">'+pair('Магазин',shop(order.shop))+pair('Позиция',itemName(order.line))+
 pair('Артикул продавца',safe(order.line.originalArticle))+pair('SKU',safe(order.line.marketSku))+pair('Количество',pairCount(order.line.pairs))+pair('Статус',fbsStages[order.status])+'</div>'+
 nextAction+order.events.map(e=>'<small>'+safe(e.text)+' · '+e.time+'</small>').join('')));
}
function advanceFbs(id){
 const order=demoData.fbs.find(e=>e.id===id&&currentMarketScope(e));
 if(!manager()||!order||order.status==='sent')return;
 order.status=order.status==='queue'?'packed':'sent';
 audit(order,fbsStages[order.status]);
 render();showFbs(id);
}
function report(){
 const shipped=demoData.fbs.filter(e=>currentMarketScope(e)&&e.status==='sent');
 const list=shipped.map(e=>row('fbs:'+e.id,'PackageCheck',itemName(e.line),shop(e.shop)+' · '+pairCount(e.line.pairs)));
 const historic=sum(demoData.historicalPairs.filter(currentMarketScope),e=>e.pairs);
 return back('Отчёт по ФБС',reportBack)+
 '<div class="summary">'+pair('Сегодня передано в доставку',hasFbsData()?pairCount(sameDayPairs()):'Нет данных')+pair('Подтверждено в макете',shipmentCount(shipped.length))+'</div>'+
 (historic?'<p class="dialogtext">Из ранее подтверждённых передач доступен только итог — '+pairCount(historic)+'.</p>':'')+
 group('История передач')+panel(list.join('')||'<p class="box">Отдельных записей пока нет.</p>');
}
