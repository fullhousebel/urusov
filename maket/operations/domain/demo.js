const demoData = (() => {
 const mainWarehouse = {id:'kchr',name:'УРУСОВ',lead:0,owner:null,members:[0,1,2,3,5,6,7]};
 const sellerMarkets = [[0,1],[0,1],[0],[1],[],[0],[1],[0,1],[]];
 const shopIds = [[1,2,5,7],[1,3,6,7]];
 const finance = [
  {market:0,shop:1,accrued:13700,paid:0}, {market:0,shop:2,accrued:5450,paid:2000},
  {market:1,shop:1,accrued:4550,paid:0}, {market:1,shop:3,accrued:3540,paid:1000},
 ].map(x=>({...x,warehouse:'kchr',period:'Декабрь 2026'}));
 const item = (sku, size, name, pairs) => ({sku,size,name,pairs});
 const fbs = [
  ['ОЗ-1041',1,0,item('м025','43/44','ребристые',2)],
  ['ОЗ-1042',1,0,item('м023','48','клетка',1)],
  ['ОЗ-1043',2,0,item('м041','42','гладкие',1)],
  ['ОЗ-1044',2,0,item('м023','45','клетка',1)],
  ['ОЗ-1045',1,0,item('м025','43/44','ребристые',1)],
  ['ОЗ-1046',2,0,item('м023','48','клетка',1)],
  ['ОЗ-1047',1,0,item('м041','42','гладкие',1)],
  ['ВБ-1048',1,1,item('м025','43/44','ребристые',1)],
  ['ВБ-1049',3,1,item('м023','45','клетка',2)],
 ].map(([id,shop,market,line])=>({id,shop,market,warehouse:'kchr',line:{...line,originalArticle:line.sku+' '+line.size+' '+line.name,marketSku:line.sku==='м041'?'6231518983':market+'-'+shop+'-'+line.sku+'-'+line.size},status:'queue',events:[]}));
 // Aggregate historical receipts reflect delivered pairs. They lack per-shipment details.
 const historicalPairs = [
  {warehouse:'kchr',market:0,shop:1,pairs:25},{warehouse:'kchr',market:0,shop:2,pairs:51},
  {warehouse:'kchr',market:1,shop:1,pairs:10},{warehouse:'kchr',market:1,shop:3,pairs:13},
 ];
 const fbo = [
  [107,1,0,'Невинномысск РФЦ',240,20,'41/42',0,'2026-12-26','11:30'],
  [108,3,1,'Краснодар',72,6,'45',0,'2026-12-27','09:00'],
  [106,2,0,'Армавир РФЦ',120,10,'47',1,'2026-12-26','15:00'],
  [105,1,1,'Краснодар',48,4,'43',3,'2026-12-25','16:00'],
 ].map(([id,owner,mp,city,qty,boxes,size,step,date,time])=>({id,owner,mp,city,qty,boxes,size,step,date,time,warehouse:'kchr',history:[]}));
 const factory = {id:'kislovodsk',name:'Фабрика Кисловодск',days:[1,2,3,4,5],begin:'09:00',end:'18:00',exceptions:[]};
 const batches = [
  {id:21,shop:1,warehouse:'kchr',factory:factory.id,line:item('м025','43/44','ребристые',24),boxes:2,state:'pending',events:[]},
  {id:22,shop:2,warehouse:'kchr',factory:factory.id,line:item('м023','48','клетка',12),boxes:1,state:'ready',approved:12,prepared:12,
   window:{date:'2026-12-25',from:'10:00',to:'14:00'},events:[]},
 ];
 const returns=[
  {id:1,warehouse:'kchr',market:0,shop:1,shipment:'ОЗ-1002',line:item('м025','43/44','ребристые',1),state:'expected'},
  {id:2,warehouse:'kchr',market:1,shop:1,shipment:'ВБ-1004',line:item('м023','48','клетка',1),state:'expected'},
 ];
 return {sellerMarkets,shopIds,warehouses:[mainWarehouse],finance,fbs,historicalPairs,fbo,factory,batches,returns,creationGrants:new Set(),roleGrants:{0:['lead'],1:['seller'],2:['seller'],3:['seller'],4:['dispatch'],5:['seller'],6:['seller'],7:['seller'],8:['approve','dispatch']},factoryGrants:{4:[factory.id],8:[factory.id]}};
})();
