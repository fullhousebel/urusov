let moneyBack='home',financeShop=null;
const financeRows=()=>demoData.finance.filter(currentMarketScope);
const owed=record=>record.accrued-record.paid;
function money(){
 const records=financeRows();
 const picked=records.find(r=>r.shop===financeShop)||(manager()?null:records[0]);
 const rows=records.map(r=>row('finance:'+r.shop,'Wallet',shop(r.shop),'К получению · '+rub(Math.max(0,owed(r)))));
 const body=picked?group(shop(picked.shop))+'<div class="summary">'+pair('Начислено',rub(picked.accrued))+pair('Оплачено',rub(picked.paid))+
  pair(owed(picked)<0?'Переплата':manager()?'К получению':'К оплате',rub(Math.abs(owed(picked))))+'</div>'+
  (manager()&&owed(picked)>0?cta('payment:'+picked.shop,'Подтвердить полученную сумму','Check'):''):
  records.length?'<div class="summary">'+pair('К получению за услуги',rub(sum(records,r=>Math.max(0,owed(r)))))+'</div>'+group('Магазины')+panel(rows.join('')):
  '<p class="box">Нет расчётов в этом контексте.</p>';
 return back(manager()?'Финансы':'К оплате',picked&&manager()&&financeShop!==null?'money':moneyBack)+
 '<p class="dialogtext">Услуги склада · декабрь 2026</p>'+body;
}
function payment(id){
 const record=financeRows().find(r=>r.shop===id);
 if(!manager()||!record||owed(record)<=0)return;
 sheet('Платёж · '+shop(id),'<form id="receipt" class="stack"><label>Фактически получено, ₽<input name="cash" type="number" min="0.01" max="9999999" step="0.01" required value="'+owed(record)+'"></label><button class="cta">Подтвердить</button></form>');
 el('#receipt').onsubmit=e=>{
  e.preventDefault();
  const amount=Number(new FormData(e.currentTarget).get('cash'));
  if(!financeRows().includes(record)||!(amount>0))return;
  record.paid=Math.round((record.paid+amount)*100)/100;
  dialog.close();render();notify('Получение подтверждено');
 };
}
