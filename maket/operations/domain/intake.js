const intakeStages={
 pending:'Ожидает согласования', clarify:'На уточнении', rejected:'Отклонено', approval:'Согласовать изменение',
 approved:'Согласовано', processing:'В обработке', ready:'Готово к забору', pickup:'Забор назначен',
 transit:'В пути', received:'Принято на склад',
};
const intakeActions={
 approve:{states:['pending'],next:'approved',label:'Согласовать',role:'approve'},
 clarify:{states:['pending'],next:'clarify',label:'Запросить уточнение',role:'approve'},
 reject:{states:['pending'],next:'rejected',label:'Отклонить',role:'approve'},
 revise:{states:['clarify'],next:'pending',label:'Отправить уточнение',role:'requester'},
 acceptChange:{states:['approval'],next:'approved',label:'Согласовать количество',role:'requester'},
 start:{states:['approved'],next:'processing',label:'Взять в обработку',role:'dispatch'},
 prepare:{states:['processing'],next:'ready',label:'Готово к забору',role:'dispatch'},
 pickup:{states:['ready'],next:'pickup',label:'Назначить забор',role:'lead'},
 load:{states:['pickup'],next:'transit',label:'Транспорт загружен',role:'dispatch'},
 receive:{states:['transit'],next:'received',label:'Принято на склад',role:'lead'},
};
function canReadIntake(batch){
 if(factoryRole())return demoData.factoryGrants[user]?.includes(batch.factory)??false;
 return ownsWarehouseStock(batch);
}
function canIntake(batch, key){
 const rule=intakeActions[key];
 return Boolean(rule&&canReadIntake(batch)&&rule.states.includes(batch.state)&&
  (workingRole===rule.role||rule.role==='requester'&&(manager()||workingRole==='seller')));
}
const intakeList=()=>demoData.batches.filter(canReadIntake);
function acceptedPairs(shopId){
 return demoData.batches.filter(b=>b.state==='received'&&ownsWarehouseStock(b)&&(shopId===undefined||b.shop===shopId));
}
const validInt=(value,min=1)=>Number.isInteger(value)&&value>=min&&value<=999999;
function isPickupWindow(date,from,to){
 const factory=demoData.factory;
 const day=new Date(date+'T12:00:00').getDay();
 return factory.days.includes(day)&&!factory.exceptions.includes(date)&&
  /^\d{2}:\d{2}$/.test(from)&&/^\d{2}:\d{2}$/.test(to)&&from>=factory.begin&&to<=factory.end&&from<to;
}
const intakeLines=batch=>[batch.line,...(batch.additional||[])];
const intakeInput=(key,index)=>index?key+'-'+index:key;
function lineQuantity(batch,line,field){
 return (field==='pairs'?line.pairs:line[field])??(line===batch.line?batch[field]:undefined);
}
function advanceIntake(batch,key,fields){
 if(!canIntake(batch,key))return 'Действие больше недоступно.';
 let newState=intakeActions[key].next;
 const lines=intakeLines(batch);
 const stages={revise:'pairs',approve:'approved',prepare:'prepared',load:'loaded',receive:'received'};
 const target=stages[key];
 const quantities=target?lines.map((_,i)=>Number(fields[intakeInput('pairs',i)])):null;
 if(quantities?.some(n=>!validInt(n,key==='receive'?0:1)))return 'Проверь количество по каждой позиции.';
 const changed=field=>quantities.some((n,i)=>n!==lineQuantity(batch,lines[i],field));
 const boxes=Number(fields.boxes);
 switch(key){
  case 'clarify': case 'reject':
   if(!fields.note)return 'Укажи причину.';
   break;
  case 'approve':
   if(changed('pairs')){
    if(!fields.note)return 'Укажи причину изменения количества.';
    newState='approval';
   }
   break;
  case 'prepare':
   if(!validInt(boxes)||!isPickupWindow(fields.date,fields.from,fields.to))return 'Проверь грузоместа и окно фабрики.';
   if(changed('approved')&&!fields.note)return 'Укажи причину расхождения.';
   batch.preparedBoxes=boxes;
   batch.window={date:fields.date,from:fields.from,to:fields.to};break;
  case 'pickup':
   if(!fields.time||fields.time<batch.window.from||fields.time>batch.window.to)return 'Выбери время внутри окна фабрики.';
   batch.pickup=fields.time;break;
  case 'load':
   if(!validInt(boxes))return 'Проверь количество выданных грузомест.';
   if(changed('prepared')&&!fields.note)return 'Укажи причину расхождения.';
   batch.loadedBoxes=boxes;break;
  case 'receive':
   if(changed('loaded')&&!fields.note)return 'Укажи причину расхождения.';
   break;
 }
 if(target){
  lines.forEach((line,i)=>{line[target]=quantities[i]});
  batch[target]=sum(quantities,n=>n);
 }
 batch.state=newState;
 const details=target?lines.map((line,i)=>[line.sku,line.size,pairCount(quantities[i])].join(' ')).join(', '):key==='pickup'?fields.time:'';
 audit(batch,[intakeStages[newState],details,fields.note].filter(Boolean).join(' · '));
 return '';
}
