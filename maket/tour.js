function startTour(onExit,onLogin){
 const host=document.createElement('div');
 host.className='tour opening';
 host.setAttribute('role','dialog');
 host.setAttribute('aria-modal','true');
 host.setAttribute('aria-label','Демо для селлера');
 document.body.append(host);
 const previous=document.documentElement.dataset.mp;
 const root=document.querySelector('#app');
 root.inert=true;
 const focus=document.activeElement;
 const state={step:0,stock:false,count:12,asked:false,phase:0,expanded:false};
 const slides=[
 ['Твой товар на складе','Нажми на остаток, чтобы увидеть, сколько товара осталось по размерам.'],
 ['Пополняй запас вовремя','Размер 47 заканчивается. Выбери количество и попробуй отправить запрос поставщику.'],
 ['Следи за поставкой','Посмотри, как меняется статус поставки от заявки до передачи маркетплейсу.'],
 ['Проверяй начисления','Услуги считаются после передачи товара площадке. Нажми на сумму, чтобы увидеть расчёт.']
 ];
 const control=(op,text,cls='')=>'<button type="button" class="'+cls+'" data-trial="'+op+'">'+text+'</button>';
 const dot=(i)=>'<button data-trial="slide'+i+'" aria-label="Слайд '+(i+1)+'" aria-current="'+(i===state.step)+'"><i></i></button>';
 const tag='<span class="channel">'+icon('Store',16)+'Маркетплейс</span>';
 function scene(){
  const goods='<div class="line"><div><b>'+itemLabel()+'</b><small>Размер 47</small></div>'+tag+'</div>';
  if(state.step===0){
   const details=state.stock
     ? '<div class="by-size">'+[['41/42',76],['45',42],['47',8]].map(([size,n])=>'<div><small>Размер '+size+'</small>'+amount(n)+'</div>').join('')+'</div>'
     : '<small>'+itemLabel()+'</small><b>126 <em>шт свободно</em></b>';
   return '<div class="landscape tour-photo">'+tag+'</div>'+
    control('stock','<div>'+details+'</div>'+icon(state.stock?'RotateCcw':'ChevronRight',18),'stock-toggle line');
  }
  const requested=qty(state.count);
  if(state.step===1)return '<div class="box trial-box">'+goods+'<div class="trial-split"><span>Свободно</span>'+amount(8)+'</div>'+
   (state.asked?'<div class="trial-success">'+icon('PackageCheck',29)+'<b>Запрос отправлен · '+requested+'</b><small>Пока товар не принят, остаток не меняется.</small></div>'+control('retry','Изменить пример','text-btn'):
   '<div class="line trial-pick"><strong>Запросить</strong>'+[6,12,24].map(n=>control('count'+n,n,state.count===n?'selected':'')).join('')+'</div>'+control('request','Запросить '+requested,'cta'))+'</div>';
  if(state.step===2){
   const names=['На рассмотрении','Подтверждена','В сборке','Готова к отгрузке','Отгружена'];
   const i=state.phase;
   const tone=['peach','sky','violet','ready','mint'][i];
   return '<div class="box trial-box"><div class="line"><div><b>Поставка ФБО № 124</b><small>24 шт · 2 короба</small></div>'+tag+'</div>'+
    '<div class="route-track" style="--at:'+i*25+'%;--from:'+(state.from??i)*25+'%"><i></i>'+icon('Truck',34)+'</div><div class="trial-split"><small>Этап '+(i+1)+' из 5</small><span class="tag '+tone+'">'+names[i]+'</span></div>'+
    control('phase',i===4?'Повторить показ':'Следующий этап','cta')+'</div>';
  }
  return '<div class="box trial-box"><div class="line"><div><b>Отчёт за месяц</b><small>Пример расчёта ФБО</small></div>'+tag+'</div>'+
    control('expand','<span><small>Начислено за услуги</small><b>1 120 ₽</b></span>'+icon('ChevronDown',21),'line total-exp '+(state.expanded?'expanded':''))+
    (state.expanded?'<div class="breakdown">'+pair('24 шт × 30 ₽','720 ₽')+pair('2 короба × 200 ₽','400 ₽')+'</div>':'<small>Сборка 24 единиц и доставка двух коробов</small>')+'</div>';
 }
 function close(fn){
  if(!host.isConnected)return;
  host.remove();root.inert=false;document.documentElement.dataset.mp=previous;
  document.removeEventListener('keydown',keys);
  focus?.focus({preventScroll:true});fn();
 }
 function draw(delta=0){
  const n=state.step;
  document.documentElement.dataset.mp='hub';
  host.innerHTML='<div class="tour-content"><header>'+brand+control('close',icon('X',19)+'Закрыть','exit-tour row')+'</header>'+
  '<div class="trail">'+slides.map((_,i)=>dot(i)).join('')+'</div>'+
  '<section class="slide '+(delta<0?'backward':delta?'forward':'')+'"><div class="tour-count">ДЕМО ДЛЯ СЕЛЛЕРА · '+(n+1)+' / 4</div>'+
  '<h1 tabindex="-1" aria-live="polite">'+slides[n][0]+'</h1><p>'+slides[n][1]+'</p><div class="scene">'+scene()+'</div></section>'+
  '<div class="tour-foot"><small>Пример на вымышленных данных</small><div class="row">'+(n?control('back',icon('ArrowLeft',20)+'<span>Назад</span>','trial-back row'):'')+
  control('next',(n===3?'Войти в кабинет':'Далее')+icon('ArrowRight',20),'cta')+'</div>'+
  (n===3?control('slide0','Посмотреть ещё раз','text-btn'):control('login','Сразу войти в кабинет','text-btn'))+'</div></div>';
 }
 function goto(i){
  if(i<0||i>3||i===state.step)return;
  host.classList.remove("opening");
  state.from=null;
  const diff=i-state.step;state.step=i;draw(diff);host.scrollTop=0;host.querySelector('h1').focus({preventScroll:true});
 }
 function keys(e){
  if(e.key==='ArrowRight')goto(state.step+1);
  if(e.key==='ArrowLeft')goto(state.step-1);
  if(e.key==='Escape')close(onExit);
 }
 host.onclick=e=>{
  host.classList.remove("opening");
  const a=e.target.closest('button')?.dataset.trial;
  if(!a)return;
  if(a==='close')return close(onExit);
  if(a==='login'||a==='next'&&state.step===3)return close(onLogin);
  if(a==='back'||a==='next')return goto(state.step+(a==='back'?-1:1));
  if(a.startsWith('slide'))return goto(+a.slice(5));
  if(a==='stock')state.stock=!state.stock;
  if(a.startsWith('count'))state.count=+a.slice(5);
  if(a==='phase'){state.from=state.phase===4?0:state.phase;state.phase=(state.phase+1)%5;}
  if(a==='expand')state.expanded=!state.expanded;
  if(a==='request'||a==='retry')state.asked=a==='request';
  draw();
  if(e.detail===0)host.querySelector('[data-trial="'+a+'"]')?.focus({preventScroll:true});
 };
 let point;
 host.onpointerdown=e=>{if(e.isPrimary){point=[e.clientX,e.clientY];}};
 host.onpointercancel=()=>{point=null};
 host.onpointerup=e=>{
   if(!point||!e.isPrimary)return;
   const dx=e.clientX-point[0],dy=e.clientY-point[1];point=null;
   if(Math.abs(dx)>55&&Math.abs(dx)>1.7*Math.abs(dy))goto(state.step+(dx<0?1:-1));
 };
 document.addEventListener('keydown',keys);
 draw();host.querySelector('button').focus({preventScroll:true});
 return ()=>close(()=>{});
}
