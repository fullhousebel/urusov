const el=s=>document.querySelector(s);
const dialog=el('dialog');
const app=el('#app');
const fmt=n=>n.toLocaleString('ru-RU');
const rub=n=>fmt(n)+' ₽';
const safe=v=>String(v).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;');
const icon=(name,size=21)=>icons[name].replaceAll('SIZE',size);
const brand='<div class="brand"><img src="../media/mark.webp" alt=""><div>УРУСОВ<em>Фулфилмент</em></div></div>';
const arrow=icon('ChevronRight',17);
const action=(a,label,cls='')=>`<button type="button" class="${cls}" data-act="${a}">${label}</button>`;
const round=(a,sym,title,tone='')=>`<button type="button" class="circle ${tone}" aria-label="${title}" data-act="${a}">${icon(sym,20)}</button>`;
const cta=(a,title,symbol,tone='')=>action(a,(symbol?icon(symbol,20):'')+title,'cta '+tone);
const tile=(sym,tone='')=>`<span class="tile ${tone}">${icon(sym)}</span>`;
const row=(a,sym,title,detail,tone='')=>action(a,`${tile(sym,tone)}<span class="fill"><b>${title}</b><small>${detail}</small></span>${arrow}`,'item');
const group=(title,link='')=>`<div class="line group"><h2>${title}</h2>${link}</div>`;
const pair=(name,value)=>`<div class="line"><span>${name}</span><b>${value}</b></div>`;
const link=(a,l)=>action(a,l+arrow,'link');
const stack=content=>'<div class="stack">'+content+'</div>';
const panel=content=>'<section class="panel">'+content+'</section>';

// Shared units for demo and cabinet, independent of the product type.
const qty=n=>fmt(n)+' шт';
const stockTone=n=>n<10?'critical':n<=20?'low':'good';
const amount=n=>'<span class="stock-qty"><strong class="'+stockTone(n)+'">'+fmt(n)+'</strong> <span class="unit">шт</span></span>';
const demoItem={sku:'m023',title:'Галоши'};
const itemLabel=()=>safe(demoItem.sku)+' · '+safe(demoItem.title);
