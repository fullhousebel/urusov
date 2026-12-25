function roomItem(r){
 const id=rooms.indexOf(r);
 const [author,msg,time]=r.posts.at(-1)||[null,'Начните беседу',''];
 const privateRoom=!!r.members;
 const common=r.main;
 const pic=common?'<span class="circle avatar '+(r.mp?'wb':'ozon')+'">'+icon('MessagesSquare',21)+'</span>':tile(privateRoom?'LockKeyhole':'Globe2',privateRoom?'violet':'mint');
 const status=privateRoom?manager()?'Закрытая · Только просмотр':'Закрытая · '+r.members.length+' участн.':'Открытая';
 return action('room:'+id,`${pic}<div class="fill"><div class="line"><b class="ellipsis">${safe(r.name)}</b><time>${time}</time></div>
 <small>${author===null?'':author===user?'Вы · ':identity(author)+' · '}${safe(msg)}</small>${common?'':'<span class="mini row">'+status+'</span>'}</div>`,'item');
}
function chats(){
 if(warehouseId!=='kchr')return title('Чаты')+'<p class="box">Бесед для этого склада пока нет.</p>';
 const list=rooms.filter(r=>!r.main&&accessible(r)&&(roomFilter==='all'||(roomFilter==='closed'?r.members:!r.members)));
 return `<div class="line heading"><h1>Чаты</h1>${manager()?'':action('new',icon('Plus',17)+'Создать беседу','link')}</div>
 <div class="room">${group('Общий чат')}${panel(roomItem(rooms[mp]))}
 ${group('Беседы')}
 <div class="tabs">${[['all','Все'],['open','Открытые'],['closed','Закрытые']].map(([key,l])=>action('filter:'+key,l,key===roomFilter?'on':'')).join('')}</div>
 ${panel(list.map(roomItem).join('')||'<p class="box">Здесь пока нет бесед</p>')}</div>
 ${manager()?'<small style="margin:14px 5px">В закрытых беседах тебе доступно только чтение.</small>':''}`;
}
function newRoom(preselect){
 if(manager()||warehouseId!=='kchr'||factoryRole())return;
 const choices=people.map((p,i)=>!inMarket(i)||user===i||i===0?'':`<label class="item"><input type="checkbox" name="person" value="${i}" ${preselect===i?'checked':''}>${avatar(i)}<span class="fill">${identity(i)}<small>${shop(i)}</small></span></label>`).join('');
 sheet('Беседа · '+markets[mp],`<form id="new" class="stack">
 <label>Название<input name="title" maxlength="60" required placeholder="Например, поставка в пятницу"></label>
 <label class="choice row"><input type="radio" name="mode" value="open" ${preselect===undefined?'checked':''}><span>Открытая<small>Все участники площадки могут читать и писать.</small></span></label>
 <label class="choice row"><input type="radio" name="mode" value="private" ${preselect!==undefined?'checked':''}><span>Закрытая<small>Пишут только участники. Руководитель склада может читать переписку.</small></span></label>
 <div id="invite"><b>Добавить участников</b><div class="members">${choices}</div></div>
 <div class="critical" id="error" role="alert"></div>
 <button class="cta">Создать беседу</button></form>`);
 const form=el('#new');
 form.onchange=()=>{
  el('#invite').hidden=form.elements.mode.value==='open';
  el('#error').textContent='';
 };
 form.onchange();
 form.onsubmit=e=>{
  e.preventDefault();
  const data=new FormData(form);
  const title=data.get('title').trim();
  if(!title){el('#error').textContent='Укажи название';return}
  const r={name:title,mp,posts:[]};
  if(data.get('mode')==='private'){
   r.members=[user,...data.getAll('person').map(Number)];
   if(r.members.length<2){el('#error').textContent='Выбери хотя бы одного участника';return}
  }
  rooms.splice(2,0,r);
  roomId=2;roomFilter='all';go('room');
 };
}
function conversation(){
 const r=rooms[roomId];
 const access=r.members?'Закрытая · '+r.members.length+' участн.':r.main?'Общий чат':'Открытая беседа';
 const info=r.members?manager()?'Только просмотр. Руководитель может читать переписку, писать могут участники.':'Руководитель склада может читать эту беседу. Пишут только участники.':'Читают и пишут все участники площадки.';
 const messages=r.posts.map(([id,text,time])=>`<div class="msg ${user===id?'mine':''}">${id===user?'':avatar(id)}<div class="bubble">${id===user?'':'<b>'+identity(id)+' · '+shop(id)+'</b>'}${safe(text)}<time>${time}</time></div></div>`).join('');
 return `<div class="chat"><header>${round('go:chats','ArrowLeft','К чатам')}
 ${action('members','<b class="ellipsis">'+safe(r.name)+'</b><small>'+markets[mp]+' · '+access+'</small>','fill')}${round('members','Users','Участники','soft')}</header>
 <div class="infoarea row">${icon(r.members?'Eye':'Globe2',17)}${info}</div>
 <div class="messages">${messages||'<small>Сообщений пока нет</small>'}</div>
 ${writable(r)?'<form class="composer row"><input name="msg" aria-label="Сообщение" maxlength="1200" autocomplete="off" placeholder="Сообщение" required><button class="circle" aria-label="Отправить">'+icon('Send',19)+'</button></form>':''}</div>`;
}
function roomPeople(){
 const r=rooms[roomId];
 const ids=r.members||people.map((p,i)=>i).filter(inMarket);
 sheet('Участники · '+ids.length,stack(panel(ids.map(i=>'<div class="item">'+avatar(i)+'<span>'+identity(i)+'<small>'+shop(i)+'</small></span></div>').join(''))+(r.members?'<small>Руководитель склада · Только просмотр</small>':'')));
}
