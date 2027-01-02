'use strict'
const el = id => document.getElementById(id)
const euro = n => (n/100).toLocaleString('de-DE',{style:'currency',currency:'EUR'})
const cart = new Map()
const ready = /^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(store.email) && store.address &&
  [store.imprint,store.privacy].every(link=>/^https:\/\//.test(link))
if (ready) {
  el('preview').hidden = true
  el('contact').textContent = store.address+' · '+store.email
  for (const [label, href] of [['Impressum',store.imprint],['Datenschutz',store.privacy]]) {
    const link=document.createElement('a')
    link.href=href
    link.textContent=label
    el('legal').append(link)
  }
}
function message() {
  const lines=offers.filter(o=>cart.get(o.id)).map(o=>
    cart.get(o.id)+' × '+o.name+' ('+o.productId+') · '+euro(o.cents*cart.get(o.id)))
  return ['Guten Tag,','sind folgende Artikel zur Abholung verfügbar?', ...lines,
    'Gesamtbetrag laut Website: '+el('sum').textContent,'Dies ist eine unverbindliche Anfrage.'].join('\n')
}
function refresh(){
  let count=0,total=0
  for(const o of offers){
    const qty=cart.get(o.id)||0
    count+=qty
    total+=qty*o.cents
    const row=el('row-'+o.id)
    row.style.display=qty?'flex':'none'
    row.querySelector('output').textContent=qty
    row.querySelector('strong').textContent=euro(qty*o.cents)
    row.querySelector('.plus').disabled=qty>=99
    el(o.id).querySelector('button').disabled=qty>=99
  }
  el('count').textContent=count
  el('sum').textContent=euro(total)
  el('empty').hidden=count>0
  el('ask').disabled=!ready || !count
  el('copy').disabled=!count
  el('info').textContent=''
}
function change(id,delta){
  if(!offers.some(o=>o.id===id)) throw new Error('Unbekannter Artikel')
  cart.set(id,Math.min(99,Math.max(0,(cart.get(id)||0)+delta)))
  refresh()
}
window.MerQonn=Object.freeze({
  list:()=>offers.map(o=>({...o})),
  select:id=>el(id)?.focus(),
  add:id=>change(id,1)
})
for(const o of offers){
  const card=document.createElement('article')
  card.id=o.id
  card.tabIndex=-1
  card.innerHTML='<img><h3></h3><p></p><div class="buy"><strong></strong><button>+ Hinzufügen</button></div><details><summary>Produktdetails</summary><p></p>Hersteller: Ciret GmbH, Platz der Republik 6, 42107 Wuppertal, Deutschland · info@ciret.eu</details>'
  card.querySelector('img').src=o.image
  card.querySelector('img').alt=o.name
  card.querySelector('h3').textContent=o.name
  card.querySelector('p').textContent='Color Expert · '+o.detail
  card.querySelector('strong').textContent=euro(o.cents)
  card.querySelector('details p').textContent='EAN '+o.productId+(o.id==='merqonn-15800'?' · 20 m² · 0,37 €/m²':'')
  card.querySelector('button').onclick=()=>change(o.id,1)
  el('catalog').append(card)
  const row=document.createElement('div')
  row.id='row-'+o.id
  row.className='line'
  row.innerHTML='<span></span><div class="step"><button>−</button><output></output><button class="plus">+</button></div><strong></strong>'
  row.querySelector('span').textContent=o.name
  row.querySelectorAll('button').forEach((btn,i)=>{
    btn.setAttribute('aria-label',o.name+(i?' hinzufügen':' entfernen'))
    btn.onclick=()=>change(o.id,i?1:-1)
  })
  el('rows').append(row)
}
el('ask').onclick=()=>{
  if(ready && !el('ask').disabled) location.href='mailto:'+store.email+'?subject=Verfügbarkeit%20zur%20Abholung&body='+encodeURIComponent(message())
}
el('copy').onclick=async()=>{
  try{await navigator.clipboard.writeText(message());el('info').textContent='Liste kopiert.'}
  catch{el('info').textContent=message()}
}
refresh()
