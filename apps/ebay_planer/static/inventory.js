let stockRows = null;
const costFields = ['warensendung','ware2kg','kleinpaket','pack_minutes','hourly_cost'];
function previewWork() {
  const cost = Number(inv('pack_minutes').value)*Number(inv('hourly_cost').value)/60;
  inv('workPreview').textContent = money(cost)+' je Sendung (Schätzung)';
}
function workCost() {
  return CFG.include_work ? CFG.pack_minutes * CFG.hourly_cost / 60 : 0;
}
const inv = id => document.getElementById(id);
const money = v => v == null ? 'offen' : fmt(Number(v),2)+' €';
const ebayLink = r => '<a target="_blank" rel="noopener" style="color:#6acaff" href="https://www.ebay.de/itm/'+encodeURIComponent(r.item_id)+'">'+esc(r.title)+'</a>';

function serviceName(r) {
  return r.service_label || 'Dienst ungeprüft';
}

async function loadInventory() {
  if (inv('invLoad').disabled) return;
  inv('invLoad').disabled = true;
  inv('invStatus').textContent = 'Lese aktive eBay-Angebote…';
  try {
    const d = await (await fetch('/api/inventory',{cache:'no-store'})).json();
    if (!d.rows) throw Error();
    stockRows = d.rows;
    const bp=d.blockpreis;
    inv('blockPrice').textContent=bp?.ts ?
      'Knobelblock 10er · '+(bp.paused?'pausiert':bp.result)+' · '+new Date(bp.ts*1000).toLocaleString('de-DE')+
      ' · Konkurrenz inkl. Porto '+money(bp.market)+' · Ziel '+money(bp.target)+
      ' · 0,10 € unter Vergleich · Preisband 14,10–16,49 € unabhängig von der allgemeinen DB-Warnung.' : '';
    inv('invStatus').textContent = 'Stand '+new Date().toLocaleString('de-DE')+' · Dienstprüfung für freigegebene Angebote und Warensendungsprofile. Profilname per Mauszeiger.';
    showInventory();
  } catch {
    inv('invStatus').textContent = 'Abruf fehlgeschlagen. Bitte erneut versuchen. Vorhandene Tabelle ist veraltet.';
  } finally { inv('invLoad').disabled=false; }
}

async function saveRates() {
  const body = {include_work:Number(inv('include_work').checked)};
  for (const id of costFields) {
    if (!inv(id).checkValidity()) return inv(id).reportValidity();
    body[id]=Number(inv(id).value);
  }
  const r=await fetch('/api/settings',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
  if (!r.ok) return alert('Speichern fehlgeschlagen');
  Object.assign(CFG,body);
  await loadBootstrap();
  invalidatePrices();
  await loadInventory();
}

const rateNames = {warensendung:'Post 1 kg',ware2kg:'Post 2 kg',kleinpaket:'DHL-Kleinpaket',ebay_ship_gross:'Hermes'};
const reviewLabels = {all:'Alle',mismatch:'Versandkonflikt',unchecked:'Dienst offen',ok:'Wirtschaftlich',raise:'Preis erhöhen',shipping:'Versand prüfen',
  bundle:'Größeres Bundle',loss:'Verlust',mapping:'Zuordnung prüfen',missing:'Daten fehlen'};
let reviewFilter='all', shippingItem;
function editShipping(i) {
  shippingItem=stockRows[i];
  inv('shipTitle').textContent=shippingItem.title;
  inv('shipOptions').innerHTML=Object.entries(rateNames).map(([k,name])=>
    `<label><input type="checkbox" value="${k}" ${shippingItem.approved?.includes(k)?'checked':''}> ${name} · Mindestpreis ${money(shippingItem.margins[k]?.floor_vk)}</label>`).join('');
  inv('shipDialog').showModal();
}
async function saveShipping(reset) {
  const keys=Array.from(inv('shipOptions').querySelectorAll('input:checked'),el=>el.value);
  const options=reset?{method:'DELETE'}:{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify(keys)};
  try {
    const r=await fetch('/api/inventory/shipping/'+encodeURIComponent(shippingItem.item_id),options);
    if (!r.ok) throw Error();
    inv('shipDialog').close();
    await loadInventory();
  } catch {alert('Versandprüfung konnte nicht gespeichert werden.');}
}

function showInventory() {
  calculatePacks();
  if (!stockRows) return;
  const mode=inv('invMode').value, filter=inv('invFilter').value, sup=inv('globalSupplier').value;
  const label=inv('invMode').selectedOptions[0].textContent;
  const headings=inv('invTable').tHead.rows[0].cells;
  headings[7].textContent='Min. · '+label;
  const q=inv('invSearch').value.toLowerCase().trim();
  const counts=Object.fromEntries(Object.keys(reviewLabels).map(k=>[k,0]));
  const lines=[];
  stockRows.forEach((r,i)=>{
    const m=r.margins[mode];
    if (sup && !r.suppliers.includes(sup)) return;
    if (![r.title,r.sku,r.nr,r.base,r.item_id,r.name,r.profile,serviceName(r)].join(' ').toLowerCase().includes(q)) return;
    if (filter && ![r.match,r.duplicate?'Doppelverdacht':'',m?.margin_state==='bad'?'Verlust':'',
        m?.margin_state==='warn'?'Unter Ziel':'',/brief/i.test(r.profile)?'Briefprofil':''].includes(filter)) return;
    counts.all++;
    r.flags.forEach(key=>counts[key]++);
    if (reviewFilter!=='all' && !r.flags.includes(reviewFilter)) return;
    const hint=r.best ? (r.approved===null?'Simulation':r.flags.includes('shipping')?'Sollversand':'Dienst bestätigt')+' · '+rateNames[r.best]+' ab '+money(r.margins[r.best].floor_vk) :
      (r.approved?.length===0?'Kein Tarif passt':'Kalkulation offen');
    const margins=['warensendung','ware2kg','kleinpaket','ebay_ship_gross'].map(key=>{
      const db=r.margins[key];
      const cell=db ? `<span class="tag ${db.margin_state}" title="Mindestpreis ${money(db.floor_vk)}">${money(db.db)}<br>${fmt(db.db_pct,1)} %</span>` : 'offen';
      return `<td class="${key===r.best && r.approved?'bestRate':key===mode?'selectedRate':''}">${cell}</td>`;
    }).join('');
    const setInfo=r.components.length ? ' · EK '+money(r.ek||null)+(r.material?' · Material geschätzt '+money(r.material):'')+(r.pack_minutes?' · '+r.pack_minutes+' Min. · Preisband 14,10–16,49 €':'') : '';
    lines.push(`<tr><td>${ebayLink(r)}<br>${esc(r.item_id)} · ${esc(r.available??'–')} verfügbar<br><span style="color:#80cff7">${hint}</span>
      ${r.larger?'<br>Prüfen · '+r.larger+(r.components.length?' Sets':' Stück'):''}</td>
      <td>${esc(r.match)} ${esc(r.nr)}${setInfo} ${r.duplicate?'⚠ Doppelverdacht':''}<br>${esc(r.match==='Set prüfen'&&!r.components.length?'Bestandteile prüfen · EK offen':r.name||r.sku)}</td>
      <td title="${esc(r.profile)}">${money(r.price)}<br>+ ${money(r.shipping)}<br>${esc(serviceName(r))}${r.flags.includes('mismatch')?'<br><strong style="color:#ff9966">⚠ Versandkonflikt</strong>':''}</td>
      ${margins}<td>${money(m?.floor_vk)}</td><td>
      ${r.gallery ? `<button class="btn btn-dark" onclick="openStudioGallery(${i})" title="Gemeinsame Zusatzbilder im Fotostudio">Bilder · ${r.gallery.count}</button>` : ''}
      <button class="btn btn-dark" onclick="editShipping(${i})">Versand</button>
      <button class="btn btn-dark" onclick="compareRow(${i})">eBay</button>
      ${r.ek>0?'<button class="btn btn-dark" onclick="packRow('+i+')">Bundle</button>':''}
      <button class="btn btn-dark" onclick="editParts(${i})">${r.components.length?'Set ändern':'Set'}</button></td></tr>`);
  });
  inv('invSummary').innerHTML=Object.entries(reviewLabels).map(([key,title])=>
    `<button aria-pressed="${reviewFilter===key}" onclick="reviewFilter='${key}';showInventory()">${title}<b>${counts[key]}</b></button>`).join('');
  inv('invRows').innerHTML=lines.join('')||'<tr><td colspan="9">Keine Treffer für diese Filter.</td></tr>';
  inv('invCount').textContent=lines.length+' von '+stockRows.length+' · '+money(CFG[mode]||null)+(mode==='ebay_ship_gross'?' Versand brutto':' Versand netto')+' · '+money(workCost())+' Arbeit';
}

let plannedComparison=new Map(), plannedTarget=null, searchVersion=0;
function resetComparison() {
  searchVersion++;
  inv('invHits').textContent='Marke und Modell suchen. Ohne Mengenangabe im Titel wird ein Stück angenommen.';
}
inv('invCompare').querySelector('.row').addEventListener('input',resetComparison);
inv('marketDialog').addEventListener('close',()=>{
  inv('compareHome').append(inv('invCompare'));
  inv('invTarget').disabled=false;
  plannedTarget=null;
  resetComparison();
});
function startCompare(title,qty,ean) {
  inv('invCompare').open=true;
  const model=title.match(/pica.*?\b(170\/\d{2}|532\/52|3030|540\/24|559)\b/i);
  inv('invQuery').value=model?'Pica '+model[1]:title.replace(/^\s*\d+\s*[x×]\s*/i,'');
  inv('invTarget').value=qty||1;
  inv('invEan').value=ean||'';
  resetComparison();
  inv('invQuery').focus();
  inv('invQuery').select();
}
function comparePlanned(id) {
  plannedTarget=plannedComparison.get(id);
  inv('marketTitle').textContent=plannedTarget.bezeichnung;
  inv('marketDialog').append(inv('invCompare'));
  inv('marketDialog').showModal();
  inv('invTarget').disabled=true;
  startCompare(plannedTarget.base_bezeichnung||plannedTarget.bezeichnung,plannedTarget.offer_qty,plannedTarget.base_ean);
}
function compareRow(i) {
  const r=stockRows[i];
  startCompare(r.title,r.pack,r.base_ean);
}
function useMarketPrice(value) {
  const field=inv('market'+plannedTarget.id);
  if (!field || field.disabled || plannedComparison.get(plannedTarget.id)!==plannedTarget) {
    alert('Bitte Angebot anhaken und Vergleich erneut öffnen.');
    return;
  }
  field.value=fmt(value);
  field.dispatchEvent(new Event('input'));
  inv('marketDialog').close();
}

async function searchInventory() {
  const out=inv('invHits'), version=++searchVersion;
  out.textContent='Prüfe Preise, Bestand und Versand für die Zielmenge…';
  try {
    const params=new URLSearchParams({q:inv('invQuery').value,zip:inv('invZip').value,
      target:inv('invTarget').value,ean:inv('invEan').value});
    const d=await (await fetch('/api/inventory/search?'+params)).json();
    if (version!==searchVersion) return;
    if (!d.rows) {out.textContent=d.error;return;}
    const valid=d.rows.filter(r=>r.total!=null);
    out.textContent='Fertig · '+valid.length+' von '+d.rows.length+' Treffern berechnet. Einzelstück bei fehlender Mengenangabe angenommen. Modell, Packung und Warenkorbrabatte prüfen.';
    const manual=document.createElement('div');
    manual.innerHTML='<label>Geprüfter Warenkorb inkl. Versand und Rabatt € <input type="number" min="0.01" step="0.01" style="width:110px"></label>';
    const input=manual.querySelector('input');
    const each=document.createElement('span');
    manual.append(each);
    input.oninput=()=>{each.textContent=input.valueAsNumber>0?' · '+money(input.valueAsNumber/Number(params.get('target')))+' je Stück ':'';};
    if (plannedTarget) {
      const use=document.createElement('button');
      use.className='btn btn-dark';
      use.textContent='Warenkorb übernehmen';
      input.required=true;
      use.onclick=()=>{if(input.reportValidity()) useMarketPrice(input.valueAsNumber);};
      manual.append(use);
    }
    out.append(manual);
    for (const r of d.rows) {
      const card=document.createElement('article');
      card.innerHTML=ebayLink(r)+' · '+esc(r.seller)+'<br>'+esc(r.reason)+(r.stock!=null?' · Bestand '+esc(r.stock):'');
      if (r.total!=null) {
        card.innerHTML+=`<br>${r.units} × ${r.pack} Stück · ${r.units} × ${money(r.price)} + ${money(r.shipping)} Versand = <b>${money(r.total)}</b> · ${money(r.total/params.get('target'))}/Stk. ${r.coupon?'Gutschein prüfen':''} `;
        if(plannedTarget) {
          const btn=document.createElement('button');
          btn.className='btn btn-dark';
          btn.textContent='Geprüften Gesamtpreis übernehmen';
          btn.onclick=()=>useMarketPrice(r.total);
          card.append(btn);
        }
      }
      out.append(card);
    }
  } catch {if(version===searchVersion) out.textContent='eBay-Suche fehlgeschlagen.';}
}

function packRow(index) {
  const row=stockRows[index];
  inv('invCalc').open=true;
  inv('invProduct').textContent=row.match+' · '+row.name;
  inv('invEk').value=row.ek;
  inv('invSizes').value=[...new Set([row.pack,row.larger,1,2,4,10,50,100].filter(Boolean))].join(', ');
  calculatePacks();
  inv('invCalc').scrollIntoView({block:'center'});
}

function calculatePacks() {
  const ek=Number(inv('invEk').value);
  const sizes=inv('invSizes').value.split(/[,;\s]+/).map(Number).filter(x=>Number.isSafeInteger(x)&&x>0);
  const rates=[CFG.warensendung,CFG.ware2kg,CFG.kleinpaket,CFG.ebay_ship_gross/(1+CFG.vat_pct/100)];
  inv('invPrices').innerHTML=ek>0?sizes.map(n=>'<tr><td>'+n+'</td>'+rates.map(rate=>
    '<td>'+(rate>0?money(calcFloorJs(ek,n,rate)||null):'Tarif offen')+'</td>').join('')+'</tr>').join(''):'';
}

let editingItem, parts, partRequest=0;
function editParts(index) {
  editingItem=stockRows[index];
  parts=editingItem.components.map(c=>({...c}));
  inv('partTitle').textContent=editingItem.item_id+' · '+editingItem.title;
  inv('partSearch').value='';
  inv('partHits').replaceChildren();
  partRequest++;
  inv('partStatus').textContent='';
  inv('removeParts').style.display=parts.length?'':'none';
  drawParts();
  inv('partsDialog').showModal();
}
async function findParts() {
  const requestId=++partRequest;
  const q=inv('partSearch').value.trim(), hits=inv('partHits');
  hits.replaceChildren();
  if (!q) return;
  try {
    const data=await (await fetch('/api/inventory/components?q='+encodeURIComponent(q))).json();
    if (requestId!==partRequest) return;
    if (!data.items.length) hits.textContent='Kein Basisartikel mit EK gefunden.';
    for (const a of data.items) {
      const btn=document.createElement('button');
      btn.className='btn btn-dark';
      btn.textContent='+ '+a.artikel_nr+' · '+a.bezeichnung+' · '+money(a.ek_net);
      btn.onclick=()=>{
        if (!parts.some(c=>c.nr===a.artikel_nr)) {
          parts.push({nr:a.artikel_nr,name:a.bezeichnung,qty:1,ek:a.ek_net});
          drawParts();
        }
        inv('partSearch').value='';
        hits.replaceChildren();
        inv('partSearch').focus();
      };
      hits.append(btn);
    }
  } catch { if(requestId===partRequest) hits.textContent='Suche fehlgeschlagen.'; }
}
function drawParts() {
  inv('partsList').innerHTML=parts.map((c,i)=>`<tr>
    <td>${esc(c.nr)} · ${esc(c.name)}</td>
    <td><input aria-label="Stück je Set ${esc(c.nr)}" type="number" min="1" max="9999" style="width:80px"
      value="${c.qty}" oninput="parts[${i}].qty=this.valueAsNumber;sumParts()"></td>
    <td>${money(c.ek)}</td><td><button class="btn btn-dark" onclick="parts.splice(${i},1);drawParts()">Entfernen</button></td></tr>`).join('');
  sumParts();
}
function sumParts() {
  const ok=parts.length>=2 && parts.every(c=>c.ek>0 && Number.isInteger(c.qty) && c.qty>=1 && c.qty<=9999);
  inv('partTotal').textContent=ok?'EK netto je Set · '+money(parts.reduce((v,c)=>v+c.qty*c.ek,0)):'Mindestens zwei verschiedene Artikel mit EK und gültiger Stückzahl wählen.';
  return ok;
}
async function saveParts(remove) {
  if (remove ? !confirm('Lokale Stückliste für dieses Angebot entfernen?') : !sumParts()) return;
  const options=remove?{method:'DELETE'}:{method:'PUT',headers:{'Content-Type':'application/json'},
    body:JSON.stringify(Object.fromEntries(parts.map(c=>[c.nr,c.qty])))};
  try {
    const r=await fetch('/api/inventory/sets/'+encodeURIComponent(editingItem.item_id),options);
    const d=await r.json();
    if (!d.success) { inv('partStatus').textContent=d.error;return; }
    inv('partsDialog').close();
    inv('invFilter').value='';
    await loadInventory();
  } catch { inv('partStatus').textContent='Speichern fehlgeschlagen.'; }
}

async function openStudioGallery(i) {
  const gallery = stockRows[i].gallery;
  const child = window.open('about:blank', '_blank');
  if (!child) return alert('Bitte Pop-ups für das Fotostudio erlauben.');
  try {
    const result = await (await fetch('/api/inventory/studio', {method:'POST'})).json();
    if (!result.success) throw Error(result.message);
    const url = new URL('/', location.href);
    url.port = '5000';
    url.searchParams.set('gallery', gallery.article);
    child.location.replace(url.href);
  } catch (e) {
    child.close();
    alert('Fotostudio konnte nicht geöffnet werden. ' + e.message);
  }
}
