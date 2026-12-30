// The selected warehouse is independent of the platform brand, profile and marketplace.
const warehouse={id:'kchr',name:'УРУСОВ'};
const warehouseTitle=()=>safe('Склад '+warehouse.name);
const people=[
 {name:'Таулан',shop:'УРУСОВ',title:'Руководитель',tone:'navy'},
 {name:'Отабек',shop:'Отик',title:'Амбассадор',tone:'mint'},
 {name:'Влад',shop:'РУСЬ ЭВА',title:'Селлер',tone:'sky'},
 {name:'Алина',shop:'ХимХаус',title:'Селлер',tone:'violet'},
 {name:'Тимур',shop:'Фабрика Кисловодск',title:'Фабрика',tone:'peach'},
 {name:'Анна',shop:'Альпика',title:'Селлер',tone:'rose'},
 {name:'Марат',shop:'Дом и сад',title:'Селлер',tone:'sky'},
 {name:'Денис',shop:'Север',title:'Селлер',tone:'mint'}
];
const avatar=i=>`<span class="circle avatar ${people[i].tone}">${safe(personal(i).first[0])}</span>`;
const steps=[
 ['Factory','Поставщик','Забираем или принимаем товар','Забираем товар у поставщика или принимаем его доставку. Согласуем дату и количество мест.'],
 ['Warehouse','Склад','Принимаем и храним','Пересчитываем товар по размерам, отмечаем расхождения и показываем остатки в кабинете магазина.'],
 ['Package','Сборка','Собираем и маркируем','Упаковываем каждую единицу, наносим этикетки и собираем короба для поставок ФБО.'],
 ['PackageCheck','Отгрузка','Передаём маркетплейсу','Сдаём заказы ФБС в пункт приёма, а партии ФБО везём на склад площадки или на кросс-докинг. Фиксируем фактическую дату передачи.']
];
const markets=['Ozon','Wildberries'];
const market=i=>`<span class="tag ${i?'wb':'ozon'}">${markets[i]}</span>`;
const stages=['На рассмотрении','Подтверждена','В сборке','Готова к отгрузке','Отгружена'];
const next=['Подтвердить заявку','Начать сборку','Завершить сборку','Подтвердить отгрузку'];
const stageTone=['peach','sky','violet','ready','mint'];
function sheet(title,content){
 dialog.setAttribute('aria-labelledby','sheet-title');
 dialog.innerHTML=`<div class="line sheet-head"><h2 id="sheet-title">${title}</h2>${round('close','X','Закрыть','soft')}</div>
  <div class="sheet-body">${content}</div>`;
 if(!dialog.open)dialog.showModal();
 else dialog.querySelector('[data-act="close"]').focus({preventScroll:true});
}
function notify(text){
 clearTimeout(toastTimer);
 el('#toast').textContent=text;
 toastTimer=setTimeout(()=>el('#toast').textContent='',2500);
}
function landing(){
 return `<div class="cover"><header>${brand}${action('info',icon('Info',16)+'О складе','info row')}</header>
 <div class="photo" role="img" aria-label="Иллюстрация склада в горах Кавказа"></div>
 <div class="inner"><div class="copy"><h1>Фулфилмент в КЧР</h1>
 <p>Принимаем, храним и упаковываем товары. Отгружаем на Ozon и Wildberries.</p></div>
 <div class="journey"><div class="path"><i></i></div>${steps.map(([sym,l],i)=>action('stage:'+i,'<span style="--delay:'+([0,.45,1.15,2.4][i])+'s">'+icon(sym,23)+'</span>'+l,'stage')).join('')}</div>
 ${cta('go:device','Войти в кабинет','ArrowRight','bright')+cta('trial','Посмотреть демо','Play','trial-btn')}
 <div class="totals"><div><b>${fmt(allSent())} <span>шт</span></b><small>Отгружено складом ${safe(warehouse.name)}</small></div><div><b>${people.length}</b><small>Пользователей</small></div></div>
 ${action('info',icon('MapPin',15)+'КЧР, с. Дружба, ул. Победы, 31','address row')}
 <div class="extra">${row("services","PackagePlus","Услуги для селлеров","Оформление карточек и упаковка")}${row("goods","Store","Витрина товаров","Предложения для магазинов")}</div></div></div>`;
}
function about(){
 sheet('О складе '+safe(warehouse.name),stack(`<p class="dialogtext">Фулфилмент для продавцов Ozon и Wildberries в Карачаево-Черкесии. Работаем с заказами ФБС и поставками ФБО.</p>
 <div class="summary">${pair('Отгружено за всё время',fmt(allSent())+' шт')}${pair('Пользователей',people.length)}</div>
 <small>Демо. Считаем каждую единицу при фактической передаче площадке. Один человек с несколькими магазинами учитывается один раз.</small>`+panel(steps.map(([sym,name,title],i)=>row('stage:'+i,sym,name,title,['sky','mint','violet','peach'][i])).join(''))+'<div class="row">'+icon('MapPin',17)+'с. Дружба, ул. Победы, 31</div>'));
}
function stage(i){
 const [sym,,title,description]=steps[i];
 sheet(title,stack('<div class="row">'+tile(sym,'mint')+'<p class="dialogtext">'+description+'</p></div>'+cta(i===3?'info':'stage:'+(i+1),i===3?'Все этапы':'Далее · '+steps[i+1][1],'ArrowRight','light')));
}
function login(){
 const choices=[0,1,2,3].map(id=>action('as:'+id,avatar(id)+'<span class="fill"><b>'+identity(id)+'</b><small>'+people[id].title+'</small></span>'+arrow,'item')).join('');
 sheet('Войти в кабинет',stack('<p class="dialogtext">Демо-доступ. Выбери, от чьего имени посмотреть приложение.</p>'+panel(choices)+'<small>Для рабочего входа руководитель выдаёт логин и временный пароль.</small>'));
}
function calc(){
 const labels=['Количество, шт','В коробе, шт','Сборка за единицу, ₽','ФБО за короб, ₽'];
 const fields=[24,12,30,200].map((n,i)=>'<label>'+labels[i]+'<input required type="number" inputmode="numeric" min="'+(i<2?1:0)+'" max="99999" value="'+n+'"></label>').join('');
 sheet('Калькулятор ФБО',stack('<p class="dialogtext">Пример для галош m023</p><form class="pair" id="calc">'+fields+'</form><div class="summary" id="sum"></div><small>Неполный короб в этом примере считается целым.</small>'));
 const form=el('#calc');
 form.oninput=()=>{
  if(!form.checkValidity()){el('#sum').textContent='Проверь значения';return}
  const [n,k,rate,box]=Array.from(form.elements,x=>+x.value);
  const boxes=Math.ceil(n/k);
  el('#sum').innerHTML=pair('Сборка · '+n+' шт',rub(n*rate))+pair('Коробов · '+boxes,rub(boxes*box))+pair('Всего за услуги',rub(n*rate+boxes*box));
 };
 form.oninput();
}
