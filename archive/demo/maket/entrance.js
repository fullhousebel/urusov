const neutralPages=['profile','hub','feedback','first','device','setup'];
const messagesToLead=[];
const isNeutralPage=p=>neutralPages.includes(p);
const isNeutral=()=>isNeutralPage(page);
const accountLabel=()=>personBadge(user);
const frontHeader=(backPage,extra='')=>'<header class="front">'+(backPage?round('go:'+backPage,'ArrowLeft','Назад'):'')+brand+extra+'</header>';
const heroPhoto=(contents,cls='')=>'<div class="landscape '+cls+'">'+contents+'</div>';
function frontLogin(first){
 const who=[0,1,2,3].includes(user)?user:1;
 return frontHeader('login','<span class="demo">Макет</span>')+'<main class="front-main">'+
 heroPhoto('','plain-photo')+
 '<h1>Вход в кабинет</h1>'+
 tabs([['device','Новое устройство'],['first','Первый вход']],'go',page)+
 '<div class="stack signin"><small>'+(first?'Используй временный пароль, который выдал руководитель.':'Введи логин и свой пароль. Повторно заполнять профиль не нужно.')+'</small>'+
 '<label>Логин<input readonly value="'+['руководитель','отик','русь','химхаус'][who]+'"></label><label>'+(first?'Временный пароль':'Пароль')+'<input readonly value="••••••••••"></label>'+
 cta('enter:'+who,first?'Продолжить':'Войти','ArrowRight')+
 '<small>Вход в макет · '+accountLabel()+'. Данные подставлены для примера.</small>'+action('demoAccount','Выбрать другой кабинет','text-btn')+'</div></main>';
}
function chooseDemo(){
 sheet('Демо-кабинеты',panel([0,1,2,3].map(id=>action('demoAs:'+id,avatar(id)+'<div class="fill"><b>'+identity(id)+'</b><small>'+people[id].title+'</small></div>'+arrow,'item')).join('')));
}
function setupProfile(){
 return frontHeader('first','<span class="demo">Макет</span>')+'<main class="front-main personal">'+
 '<h1>Настройка профиля</h1><p class="hint">Для примера используй вымышленные данные.</p>'+
 '<form class="stack" id="setup">'+personFields(user)+storeFields(user)+
 '<label>Новый пароль<input readonly value="••••••••••"></label>'+
 '<label class="row choice"><input type="checkbox" required>Согласие на обработку данных (пример)</label><button class="cta" disabled>Открыть фулфилмент</button></form></main>';
}
function hub(){
 const links=access[user].map(m=>action('choose:'+m,mpName(m)+'<span class="fill">'+(manager()?'Открыть кабинет':shop(user,m))+'</span>'+arrow,'item hub-link')).join('');
 const pending=messagesToLead.filter(x=>!x.seen).length;
 return frontHeader('',action('go:profile',icon('UserRound',17)+'Профиль','hub-pill').replace('<button','<button aria-label="Мой профиль"'))+
 '<main class="front-main hub">'+title(warehouseTitle(),personBadge(user))+
 heroPhoto('<div class="glass global"><span><small>Отгружено складом</small><b>'+fmt(allSent())+' <em>шт</em></b></span><span><small>Пользователей</small><b>'+people.length+'</b></span></div>')+
 group(access[user].length>1?'Выбери площадку':'Моя площадка')+panel(links)+
 group('Связь и информация')+panel(row('go:feedback','MessageCircle',manager()?'Обращения селлеров':'Написать руководителю',manager()?(pending?'Новых · '+pending:'Предложения и вопросы'):'Предложить улучшение или задать вопрос')+
 row('info','Warehouse','О фулфилменте','Услуги, этапы работы и адрес'))+
 action('signout',icon('LogOut',17)+'Выйти из аккаунта','text-btn leave')+'</main>';
}
function feedbackPage(){
 const mine=messagesToLead.filter(x=>manager()||x.id===user).slice().reverse();
 const rows=mine.map(q=>'<div class="box letter"><div class="line"><small>'+personBadge(q.id)+'</small><small>'+q.kind+'</small></div><p>'+safe(q.body)+'</p><small>'+ (q.seen?'Просмотрено':'Отправлено')+'</small></div>').join('');
 const form=manager()?'':'<form id="idea" class="stack"><label>Тема<select name="kind"><option>Интерфейс</option><option>Новая функция</option><option>Работа склада</option><option>Вопрос</option></select></label><label>Сообщение<textarea rows="4" name="body" maxlength="800" required placeholder="Что можно сделать удобнее?"></textarea></label><small>Сообщение увидит руководитель склада. В демо оно останется только в этой вкладке.</small><button class="cta">'+icon('Send',18)+'Отправить</button></form>';
 return frontHeader('hub','<span class="demo">Макет</span>')+'<main class="front-main">'+title(manager()?'Обращения селлеров':'Написать руководителю')+form+group(manager()?'Входящие':'Мои обращения')+'<div class="stack">'+(rows||'<small>Пока нет сообщений</small>')+'</div></main>';
}
function neutralRender(){
 app.innerHTML=({hub,profile,feedback:feedbackPage,setup:setupProfile,device:()=>frontLogin(false),first:()=>frontLogin(true)})[page]();
 if(page==='setup')bindAccount(el('#setup'),true);
 if(page==='profile')bindAccount(el('#personal'),false);
 if(page==='feedback'&&manager())messagesToLead.forEach(x=>x.seen=true);
 if(el('#idea'))el('#idea').onsubmit=e=>{
   e.preventDefault();const f=e.target.elements,body=f.body.value.trim();
   if(!body)return notify('Напиши сообщение');
   messagesToLead.push({id:user,kind:f.kind.value,body,seen:false});render();notify('Добавлено в демо');
 };
}
