// Display names belong to a shop connection. Renaming a shop never changes its owner or stock.
const accounts=people.map((p,id)=>({
 first:p.name,last:'Примеров',phone:'+7 (000) 000-00-00',
 stores:access[id].map(m=>({market:m,label:id===1&&m===1?'Отик Спорт':p.shop}))
}));
const personal=id=>accounts[id];
const storeLabel=(id,m=mp)=>accounts[id].stores.find(s=>s.market===m)?.label||'';
const identity=id=>safe(accounts[id].first);
const shop=(id,m=mp)=>safe(storeLabel(id,m));
const personBadge=id=>identity(id)+' · '+people[id].title;
const personFields=id=>{
 const a=personal(id);
 const field=(label,key,value,len,type='text')=>'<label>'+label+'<input autocomplete="off" type="'+type+'" maxlength="'+len+'" name="'+key+'" value="'+safe(value)+'" required></label>';
 return '<div class="pair">'+field('Имя','first',a.first,24)+field('Фамилия','last',a.last,36)+'</div>'+field('Телефон','phone',a.phone,20,'tel');
};
function storeFields(id){
 if(!id)return '';
 return '<div class="stores"><h2>Мои магазины</h2>'+personal(id).stores.map(({market:m,label})=>
  '<label class="store-edit">'+mpName(m)+'<input autocomplete="off" aria-label="Название магазина на '+markets[m]+'" name="store'+m+'" required maxlength="44" placeholder="Название магазина" value="'+safe(label)+'"></label>').join('')+
  '<small>Названия на разных площадках могут отличаться.</small></div>';
}
let profileBack='hub';
function profile(){
 const label=isNeutralPage(profileBack)?'К выбору площадки':'В '+markets[mp];
 return frontHeader('',action('go:hub','К площадкам'+icon('ChevronRight',15),'hub-pill'))+
 '<main class="front-main personal"><div class="heading line"><h1>Мой профиль</h1><span class="demo">Макет</span></div>'+
 '<form class="stack" id="personal"><div class="stack person-block">'+personFields(user)+'</div>'+storeFields(user)+
 '<small>Вводи только вымышленные данные. Они сохраняются до перезагрузки макета.</small>'+
 '<button class="cta">'+icon('Check',18)+'Сохранить</button></form>'+
 (profileBack==='hub'?'':action('go:'+profileBack,icon('ArrowLeft',16)+label,'text-btn'))+
 action('signout',icon('LogOut',17)+'Выйти из аккаунта','text-btn leave')+'</main>';
}
function bindAccount(form,initial){
 const inputs=[...form.querySelectorAll('input[name]')];
 const validate=()=>{
  for(const field of inputs){
   const value=field.value.trim();
   const badPhone=field.name==='phone'&&(!/^[+\d ()-]+$/.test(value)||!/^\d{10,15}$/.test(value.replace(/\D/g,'')));
   field.setCustomValidity(!value?'Заполни поле':badPhone?'Проверь номер телефона':'');
  }
  if(initial)form.querySelector('button').disabled=!form.checkValidity();
 };
 form.oninput=validate;
 form.onchange=validate;
 validate();
 form.onsubmit=e=>{
  e.preventDefault();validate();
  if(!form.reportValidity())return;
  const a=personal(user),read=k=>form.elements.namedItem(k).value.trim();
  a.first=read('first');a.last=read('last');a.phone=read('phone');
  if(user)for(const item of a.stores)item.label=read('store'+item.market);
  go(initial?'hub':profileBack);
  notify('Профиль сохранён в макете');
 };
}
function signout(){
 sheet('Выйти из аккаунта?',stack('<p class="dialogtext">При следующем входе понадобятся логин и пароль.</p>'+
 cta('go:hub','К выбору площадки','House','light')+
 action('confirmExit','Выйти из аккаунта','text-btn leave')));
}

render();
