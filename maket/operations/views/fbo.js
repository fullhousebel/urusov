let fboStatus='all';
function jobs(){
 const market=markets[mp];
 const items=visibleTasks().filter(t=>fboStatus==='all'||String(t.step)===fboStatus);
 return title('ФБО')+'<figure class="fbo-photo"><figcaption>Отгрузка на склады '+market+'</figcaption></figure>'+
 '<label class="work-filter">Статус поставки<select data-filter="fbo"><option value="all">Все статусы</option>'+
 stages.map((s,i)=>'<option value="'+i+'"'+(String(i)===fboStatus?' selected':'')+'>'+s+'</option>').join('')+'</select></label>'+
 '<div class="work-actions">'+cta('fboNew','Новая заявка','Plus')+(manager()?cta('calc','Калькулятор','Calculator','light'):'')+'</div>'+
 '<div class="jobs">'+(items.map(card).join('')||'<p class="box">Поставок в этом контексте пока нет.</p>')+'</div>';
}
function card(t){
 const sub=shop(t.owner)+' · '+safe(t.date)+' '+safe(t.time)+' · '+pairCount(t.qty)+' · '+fmt(t.boxes)+' кор.';
 return action('task:'+t.id,'<div class="line"><small>ФБО №'+t.id+'</small><span class="tag '+stageTone[t.step]+'">'+stages[t.step]+'</span></div>'+
 '<div class="line"><div><h3>'+safe(t.city)+'</h3><span class="sub">'+sub+'</span></div>'+arrow+'</div>','box task');
}
function order(id){
 const t=visibleTasks().find(t=>t.id===id);
 if(!t)return;
 const advance=manager()&&t.step<4?cta('next:'+t.id,next[t.step],'Check'):'';
 sheet('Поставка ФБО №'+id,stack('<h3>'+safe(t.city)+'</h3><div class="summary">'+
 pair('Магазин',shop(t.owner))+pair('Слот',safe(t.date)+' · '+safe(t.time))+pair('Размер',safe(t.size))+
 pair('Количество',pairCount(t.qty))+pair('Коробов',fmt(t.boxes))+pair('Статус',stages[t.step])+'</div>'+
 advance+t.history.map(e=>'<small>'+safe(e)+'</small>').join('')));
}
function createFbo(){
 const shops=manager()?(shopScope===null?visibleShops():[shopScope]):[user];
 if(factoryRole()||!shops.length)return;
 const options=shops.map(id=>'<option value="'+id+'">'+(shop(id)||identity(id))+'</option>').join('');
 sheet('Новая заявка ФБО','<form id="fbo-new" class="stack"><label>Магазин<select name="shop">'+options+'</select></label>'+
 intakeField('city','Склад назначения','text')+intakeField('size','Размер','text')+
 '<div class="pair">'+intakeField('date','Дата','date')+intakeField('time','Время','time')+'</div>'+
 '<div class="pair">'+intakeNumber('pairs','Пар',12)+intakeNumber('boxes','Коробов',1)+'</div><small role="alert" class="critical"></small><button class="cta">Сохранить заявку</button></form>');
 el('#fbo-new').onsubmit=e=>{
  e.preventDefault();
  const form=e.currentTarget,d=fieldValues(form),owner=+d.shop;
  if(!shops.includes(owner)||!d.city||!d.size||!validInt(+d.pairs)||!validInt(+d.boxes)){
   form.querySelector('[role=alert]').textContent='Проверь склад, размер и количество.';return;
  }
  demoData.fbo.push({id:Math.max(...demoData.fbo.map(x=>x.id),100)+1,owner,mp,city:d.city,size:d.size,qty:+d.pairs,boxes:+d.boxes,
   step:0,date:d.date,time:d.time,warehouse:warehouseId,history:['Заявка создана · '+stamp()]});
  fboStatus='all';go('jobs');notify('Заявка сохранена в макете');
 };
}
