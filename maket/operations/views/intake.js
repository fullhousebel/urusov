const intakeNumber=(name,label,value,min=1)=>'<label>'+label+'<input name="'+name+'" type="number" min="'+min+'" max="999999" required value="'+value+'"></label>';
const intakeField=(name,label,type,value='')=>'<label>'+label+'<input name="'+name+'" type="'+type+'" value="'+safe(value)+'" required></label>';
const fieldValues=form=>Object.fromEntries([...new FormData(form)].map(([key,value])=>[key,value.trim()]));
const intakeHeading=()=>workingRole==='approve'?'На согласование':workingRole==='dispatch'?'К выдаче':'Приём товара на склад';
function intakeOwner(batch){
 return safe(currentWarehouse().id===batch.warehouse?currentWarehouse().name:demoData.warehouses.find(w=>w.id===batch.warehouse)?.name||'Склад');
}
const stageOwner={pending:'Представитель фабрики',clarify:'Селлер',approval:'Селлер',approved:'Координатор отгрузок',processing:'Координатор отгрузок',ready:'Принимающий склад',pickup:'Координатор отгрузок',transit:'Принимающий склад'};
function factory(){
 const batchList=intakeList();
 const create=factoryRole()?'':cta('intakeNew','Товар с фабрики','Plus');
 const schedule=workingRole==='dispatch'&&demoData.factoryGrants[user]?.includes(demoData.factory.id)?
  cta('factorySchedule','График выдачи','Truck','light'):'';
 const requiresAction=b=>Object.keys(intakeActions).some(k=>canIntake(b,k));
 const rows=list=>list.map(b=>row('intake:'+b.id,'PackageCheck','Партия №'+b.id+' · '+intakeStages[b.state],
  itemName(b.line)+(stageOwner[b.state]?' · '+stageOwner[b.state]:''))).join('');
 const urgent=batchList.filter(requiresAction);
 const tracking=batchList.filter(b=>!requiresAction(b));
 return title(intakeHeading(),factoryRole()?demoData.factory.name:warehouseCaption())+
 create+schedule+(urgent.length?group('Требует действия')+panel(rows(urgent)):'')+
 (tracking.length?group('Партии')+panel(rows(tracking)):'')+
 (!batchList.length?'<p class="box">Доступных партий пока нет.</p>':'');
}
function factorySchedule(){
 const factory=demoData.factory;
 if(workingRole!=='dispatch'||!demoData.factoryGrants[user]?.includes(factory.id))return;
 const days=[[1,'Пн'],[2,'Вт'],[3,'Ср'],[4,'Чт'],[5,'Пт'],[6,'Сб'],[0,'Вс']];
 sheet('График выдачи','<form id="factory-schedule" class="stack"><div class="days">'+days.map(([day,label])=>
  '<label class="choice row"><input type="checkbox" name="day" value="'+day+'" '+(factory.days.includes(day)?'checked':'')+'>'+label+'</label>').join('')+
  '</div><div class="pair">'+intakeField('begin','Начало','time',factory.begin)+intakeField('end','Конец','time',factory.end)+
  '</div><label>Исключения через запятую (ГГГГ-ММ-ДД)<input name="exceptions" value="'+safe(factory.exceptions.join(', '))+'"></label>'+
  '<small role="alert" class="critical"></small><button class="cta">Сохранить график</button></form>');
 el('#factory-schedule').onsubmit=e=>{
  e.preventDefault();
  const form=e.currentTarget,d=fieldValues(form),chosen=new FormData(form).getAll('day').map(Number);
  const exceptions=d.exceptions.split(',').map(s=>s.trim()).filter(Boolean);
  if(!chosen.length||!d.begin||d.begin>=d.end||exceptions.some(date=>!/^\d{4}-\d{2}-\d{2}$/.test(date))){
   form.querySelector('[role=alert]').textContent='Проверь рабочие дни, часы и формат дат.';return;
  }
  Object.assign(factory,{days:chosen,begin:d.begin,end:d.end,exceptions});dialog.close();notify('График сохранён');
 };
}
function createIntake(){
 if(factoryRole())return;
 const owners=(manager()?visibleShops():[user]);
 if(!owners.length)return;
 const shopOptions=owners.map(id=>'<option value="'+id+'">'+(shop(id)||identity(id))+'</option>').join('');
 sheet('Товар с фабрики','<form id="intake-new" class="stack">'+
 '<label>Фабрика<input readonly value="'+demoData.factory.name+'"></label><label>Получатель<select name="shop">'+shopOptions+'</select></label>'+
 '<div id="intake-lines" class="stack"></div><button class="cta light" id="add-intake-line" type="button">Добавить позицию</button>'+
 intakeNumber('boxes','Коробов',2)+
 '<label>Желаемая дата<input name="date" type="date"></label><label>Примечание<textarea name="note" rows="2"></textarea></label>'+
 '<small class="critical" role="alert"></small><button class="cta">Отправить на согласование</button></form>');
 const linesControl=el('#intake-lines');
 function addLine(){
  const index=linesControl.children.length;
  const block=document.createElement('fieldset');
  block.className='stack box';
  block.innerHTML='<legend>Позиция '+(index+1)+'</legend>'+
   intakeField(intakeInput('sku',index),'Артикул модели','text',index?'':'м025')+
   intakeField(intakeInput('size',index),'Размер','text',index?'':'43/44')+
   intakeField(intakeInput('name',index),'Описание','text',index?'':'ребристые')+
   intakeNumber(intakeInput('pairs',index),'Пар',index?1:24);
  linesControl.append(block);
 }
 addLine();
 el('#add-intake-line').onclick=addLine;
 el('#intake-new').onsubmit=e=>{
  e.preventDefault();
  const f=e.currentTarget,d=fieldValues(f),owner=Number(d.shop);
  const items=Array.from(linesControl.children,(_,i)=>({
   sku:d[intakeInput('sku',i)],size:d[intakeInput('size',i)],name:d[intakeInput('name',i)],pairs:+d[intakeInput('pairs',i)]
  }));
  const valid=items.every(item=>/^м\d{3}$/.test(item.sku)&&/^\d{2}(\/\d{2})?$/.test(item.size)&&item.name&&validInt(item.pairs));
  if(!owners.includes(owner)||!valid||!validInt(+d.boxes)){
   f.querySelector('[role=alert]').textContent='Проверь артикул (например м025), размер, описание и количество.';return;
  }
  const b={id:Math.max(...demoData.batches.map(b=>b.id),20)+1,shop:owner,warehouse:warehouseId,factory:demoData.factory.id,
   line:items[0],additional:items.slice(1),boxes:+d.boxes,requestedDate:d.date,state:'pending',events:[]};
  audit(b,['Создана заявка',items.map(i=>i.sku+' '+i.size+' · '+pairCount(i.pairs)).join(', '),d.note].filter(Boolean).join(' · '));
  demoData.batches.push(b);go('factory');showIntake(b.id);
 };
}
function showIntake(id){
 const b=intakeList().find(b=>b.id===id);
 if(!b)return;
 const windowText=b.window?pair('Окно фабрики',b.window.date+' · '+b.window.from+'–'+b.window.to):'';
 const itemRows=intakeLines(b).map(line=>{
  const details=[['Запрошено','pairs'],['Согласовано','approved'],['Готово','prepared'],['Выдано','loaded'],['Принято фактически','received']]
   .map(([label,key])=>[label,lineQuantity(b,line,key)]).filter(([,n])=>n!==undefined).map(([label,n])=>pair(label,pairCount(n))).join('');
  const received=lineQuantity(b,line,'received'),loaded=lineQuantity(b,line,'loaded');
  const discrepancy=received===undefined?'':pair('Расхождение',fmt(received-loaded)+' пар');
  return '<div class="summary"><h3>'+itemName(line)+'</h3>'+details+discrepancy+'</div>';
 }).join('');
 const log=b.events.map(e=>'<div class="item"><div><b>'+safe(e.text)+'</b><small>'+identity(e.actor)+' · '+roleLabels[e.role]+' · '+e.time+'</small></div></div>').join('');
 const actions=Object.entries(intakeActions).filter(([key])=>canIntake(b,key)).map(([key,r])=>cta('intakeAction:'+b.id+'~'+key,r.label,'ArrowRight')).join('');
 sheet('Партия №'+id,stack('<span class="tag sky">'+intakeStages[b.state]+'</span>'+
 '<div class="summary">'+pair('Маршрут',demoData.factory.name+' → '+intakeOwner(b))+pair('Получатель',identity(b.shop))+
 pair('Коробов по заявке',fmt(b.boxes))+(b.requestedDate?pair('Желаемая дата',safe(b.requestedDate)):'')+windowText+
 (b.pickup?pair('Забор назначен',b.pickup):'')+'</div>'+itemRows+actions+
 group('История и уточнения')+panel(log||'<div class="item"><small>Исходная демопартия.</small></div>')+
 '<form id="intake-note" class="stack"><label>Сообщение по заявке<textarea name="note" rows="2" required maxlength="600"></textarea></label><button class="cta light">Отправить в заявку</button></form>'));
 el('#intake-note').onsubmit=e=>{
  e.preventDefault();
  const {note}=fieldValues(e.currentTarget);
  if(note&&canReadIntake(b)){audit(b,note);showIntake(id)}
 };
}
function intakeAction(id,key){
 const b=intakeList().find(b=>b.id===id);
 if(!b||!canIntake(b,key))return;
 const perLine=(label,key,min=1)=>intakeLines(b).map((line,i)=>
  intakeNumber(intakeInput('pairs',i),label+' · '+line.sku+' '+line.size,lineQuantity(b,line,key),min)).join('');
 const fields={
  approve:perLine('Согласовано пар','pairs'),
  revise:perLine('Новое количество пар','pairs'),
  prepare:perLine('Готово пар','approved')+intakeNumber('boxes','Грузоместа',b.boxes)+
   intakeField('date','Дата забора','date','2026-12-25')+'<div class="pair">'+intakeField('from','С','time',demoData.factory.begin)+intakeField('to','До','time',demoData.factory.end)+'</div>',
  pickup:intakeField('time','Время внутри окна '+(b.window?.from||'')+'–'+(b.window?.to||''),'time',b.window?.from||''),
  load:perLine('Фактически выдано пар','prepared')+intakeNumber('boxes','Грузоместа',b.preparedBoxes??b.boxes),
  receive:perLine('Фактически принято пар','loaded',0),
 };
 sheet(intakeActions[key].label,'<form id="intake-action" class="stack">'+(fields[key]||'')+
 '<label>Комментарий или причина расхождения<textarea name="note" rows="2"></textarea></label>'+
 '<small class="critical" role="alert"></small><button class="cta">Подтвердить</button></form>');
 el('#intake-action').onsubmit=e=>{
  e.preventDefault();
  const form=e.currentTarget,error=advanceIntake(b,key,fieldValues(form));
  if(error){form.querySelector('[role=alert]').textContent=error;return}
  render();showIntake(id);
 };
}
