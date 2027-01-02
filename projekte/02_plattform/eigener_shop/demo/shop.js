const cart = new Map()
const euro = cents => (cents/100).toLocaleString('de-DE',{style:'currency',currency:'EUR'})
const byId = id => document.getElementById(id)
function update(id, delta) {
  if (!offers.some(o => o.id === id)) throw new Error('Unbekanntes Angebot')
  cart.set(id, Math.max(0, (cart.get(id) || 0) + delta))
  let total = 0, count = 0
  byId('lines').replaceChildren()
  for (const o of offers) {
    const qty = cart.get(o.id)
    if (!qty) continue
    total += qty * o.cents
    count += qty
    const line = document.createElement('li')
    line.textContent = qty+' × '+o.name+' · '+euro(qty*o.cents)
    const remove = document.createElement('button')
    remove.textContent = '− 1'
    remove.setAttribute('aria-label',o.name+' einmal entfernen')
    remove.onclick = () => update(o.id,-1)
    line.append(remove)
    byId('lines').append(line)
  }
  byId('sum').textContent = euro(total)
  byId('count').textContent = count
}
window.MerQonn = Object.freeze({
  list: () => offers.map(o => ({...o})),
  select: id => byId(id)?.focus(),
  add: id => update(id,1)
})
for (const o of offers) {
  const card = document.createElement('article')
  card.id = o.id
  card.tabIndex = -1
  card.innerHTML = '<img><h2></h2><p></p><div class="price"><b></b><button>In den Warenkorb</button></div>'
  card.querySelector('img').src = o.image
  card.querySelector('img').alt = o.name
  card.querySelector('h2').textContent = o.name
  card.querySelector('p').textContent = o.detail
  card.querySelector('b').textContent = euro(o.cents)
  card.querySelector('button').onclick = () => MerQonn.add(o.id)
  byId('catalog').append(card)
}
byId('sum').textContent = euro(0)
