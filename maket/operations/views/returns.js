function returnsScreen(){
 const rows=demoData.returns.filter(currentMarketScope);
 const list=state=>rows.filter(r=>r.state===state).map(r=>row('return:'+r.id,'PackageCheck',itemName(r.line),safe(r.shipment)+(r.condition?' · '+safe(r.condition):''))).join('');
 return back('Возвраты','stock')+group('Ожидаются')+panel(list('expected')||'<p class="box">Ожидаемых возвратов нет.</p>')+
 group('Фактически получены')+panel(list('received')||'<p class="box">Полученных возвратов нет.</p>');
}
function showReturn(id){
 const entry=demoData.returns.find(r=>r.id===id&&currentMarketScope(r));
 if(!entry)return;
 const form=manager()&&entry.state==='expected'?'<form id="return-condition" class="stack"><label>Состояние товара<select name="condition"><option>Товар целый</option><option>Нужна проверка</option><option>Повреждён</option></select></label><button class="cta">Подтвердить получение</button></form>':'';
 sheet('Возврат · '+safe(entry.shipment),stack('<div class="summary">'+pair('Позиция',itemName(entry.line))+pair('Количество',pairCount(entry.line.pairs))+pair('Состояние',entry.condition||'Ожидается')+'</div>'+form+
 '<small>Получение возврата не отменяет начисление за выполненную работу.</small>'));
 const input=el('#return-condition');
 if(input)input.onsubmit=e=>{
  e.preventDefault();
  if(!currentMarketScope(entry)||entry.state!=='expected')return;
  entry.condition=String(new FormData(e.currentTarget).get('condition'));
  entry.state='received';dialog.close();render();
 };
}
