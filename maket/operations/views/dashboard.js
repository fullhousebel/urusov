function home(){
 const photos=action('go:report','<span class="hero-caption"><small>Сегодня передано в доставку по ФБС</small><strong>'+(hasFbsData()?pairCount(sameDayPairs()):'Нет данных')+'</strong>'+icon('ArrowUpRight',18)+'</span>','work-photo main-photo');
 const money=financeRows();
 const outstanding=money.length?(manager()?sum(money,e=>Math.max(0,owed(e))):sum(money,owed)):null;
 const moneyLabel=manager()?'К получению':outstanding<0?'Переплата':'К оплате';
 const moneyCard=action('go:money','<span>'+moneyLabel+'</span><strong>'+(outstanding===null?'Нет данных':rub(Math.abs(outstanding)))+
  '</strong><small>За услуги склада · декабрь</small>'+arrow,'work-card finance-card');
 const ordersCard='<section class="work-card order-card"><h2>ФБС</h2>'+Object.entries(fbsStages).map(([key,label])=>{
  const n=demoData.fbs.filter(e=>currentMarketScope(e)&&e.status===key).length;
  return action('fbsFilter:'+key,'<span>'+label+'</span><b>'+(key==='sent'?shipmentCount(n):orderCount(n))+'</b>'+arrow,'fbs-shortcut');
 }).join('')+'</section>';
 const pending=intakeList().filter(b=>b.state==='ready');
 const relevant=intakeList().find(b=>['approved','ready','transit'].includes(b.state));
 const intake=manager()?(pending.length?panel(row('go:factory','Truck','Приём с фабрики',countNamed(pending.length,['партия готова','партии готовы','партий готовы'])+' к забору')):''):
  relevant?panel(row('intake:'+relevant.id,'Truck','Партия с фабрики',intakeStages[relevant.state])):'';
 return title('Главная')+photos+'<div class="work-grid">'+moneyCard+ordersCard+'</div>'+
 '<div class="work-stack">'+intake+
 panel(row('go:stock','Boxes','Свободный остаток на складе',pairCount(stockPairs())+' · По моделям и размерам'))+
 (manager()?panel(row('go:users','Users','Пользователи','Магазины и разрешения')):'')+'</div>';
}
