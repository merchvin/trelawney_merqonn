let galleryDirty = false;
let galleryRequest = 0;
let galleryDraft = null;

async function loadSupplierGallery(article) {
  const box = document.getElementById('supplierGallery');
  const revision = ++galleryRequest;
  box.hidden = true;
  galleryDirty = false;
  const endpoint = '/api/gallery/' + encodeURIComponent(article);
  try {
    const response = await fetch(endpoint);
    if (!response.ok) throw Error('Bildübersicht konnte nicht geladen werden.');
    const data = await response.json();
    if (revision !== galleryRequest || currentArt !== article) return;
    const existing = Object.keys(data.snapshot).sort();
    if (!data.images.length && existing.length < 2) return;
    const catalog = new Map(data.images.map(i => [i.file, i]));
    const original = key => '/api/manufacturer/' + encodeURIComponent(article) + '/' + encodeURIComponent(key);
    const used = Object.values(data.sources);
    const available = data.images.filter(i => !used.includes(i.file));
    const order = existing.slice();
    if (galleryDraft?.article === article) {
      const remaining = new Set(existing);
      const restored = [];
      for (const key of galleryDraft.order) {
        if (catalog.has(key) && !used.includes(key)) restored.push(key);
        else if (remaining.has(key) && data.snapshot[key] === galleryDraft.snapshot[key]) {
          restored.push(key);
          remaining.delete(key);
        }
      }
      order.splice(0, order.length, ...restored, ...remaining);
    }
    const label = (tag, text, parent) => {
      const el = document.createElement(tag);
      el.textContent = text;
      parent.append(el);
      return el;
    };
    const btn = (parent, text, action, color='dark') => {
      const el = label('button', text, parent);
      el.className = 'btn btn-' + color;
      el.type = 'button';
      el.style.cssText = 'font-size:13px;padding:7px 10px';
      el.onclick = action;
      return el;
    };
    function tile(parent, key, title) {
      const source = catalog.get(key);
      const card = label('div', '', parent);
      card.style.cssText = 'flex:0 0 202px;padding:10px;border:1px solid #44444a;border-radius:12px;background:#17171b;overflow-wrap:anywhere';
      const link = label('a', '', card);
      link.target = '_blank';
      link.rel = 'noopener';
      link.href = source ? original(key) : '/article_img/' + article + '/' + key + '?v=' + data.snapshot[key];
      const img = document.createElement('img');
      img.alt = title;
      img.loading = 'lazy';
      img.src = link.href + (source ? '?preview=1' : '');
      img.style.cssText = 'background:white;object-fit:contain;width:100%;height:130px;border-radius:6px;cursor:zoom-in';
      link.append(img);
      label('div', title, card).style.cssText = 'font-size:13px;font-weight:bold;margin:7px 0';
      const controls = label('div','',card);
      controls.style.cssText = 'display:flex;flex-wrap:wrap;gap:5px';
      return controls;
    }
    async function scene(key) {
      if ((pendingExtraId || pendingAiId) && !confirm('Aktuelle Zusatzfoto-Vorschau ersetzen?')) return;
      try {
        const res = await fetch(original(key)+'/scene', {method:'POST'});
        if (!res.ok) throw Error('Vorschau konnte nicht geladen werden.');
        const shot = await res.json();
        if (article !== currentArt || revision !== galleryRequest) return;
        showExtraCandidate(shot);
        document.getElementById('extraStatus').textContent = 'Pica-Vorlage lokal geladen. Erst „Ja, mit KI bearbeiten“ sendet das Bild an Gemini.';
        document.getElementById('extraDecision').scrollIntoView({block:'center'});
      } catch (e) { alert(e.message); }
    }
    async function save(button) {
      if (currentArt !== article || revision !== galleryRequest) return;
      box.inert = true;
      button.textContent = 'Speichere …';
      try {
        const res = await fetch(endpoint, {method:'POST', headers:{'Content-Type':'application/json'},
          body:JSON.stringify({order,snapshot:data.snapshot})});
        const result = await res.json();
        if (!res.ok) throw Error(result.error || 'Speichern fehlgeschlagen.');
        if (article !== currentArt || revision !== galleryRequest) return;
        galleryDraft = null;
        galleryDirty = false;
        document.getElementById('sftpStatus').textContent = 'Bildfolge lokal gespeichert. Upload auf 1&1 offen.';
        await refreshGallery();
      } catch (e) { alert(e.message); }
      finally { box.inert = false; button.textContent = 'Bildfolge speichern'; }
    }
    function render() {
      galleryDirty = order.join('|') !== existing.join('|');
      galleryDraft = galleryDirty ? {article, order, snapshot:data.snapshot} : null;
      box.replaceChildren();
      box.hidden = false;
      const heading = label('div','',box);
      heading.className = 'row';
      heading.style.justifyContent = 'space-between';
      label('strong', 'Bildfolge für #' + article + ' · ' + order.length + ' ausgewählt', heading);
      const actions = label('div','',heading);
      actions.className = 'row';
      if (galleryDirty) btn(actions,'Zurücksetzen',()=>{order.splice(0,order.length,...existing);render();});
      const commit = btn(actions,'Bildfolge speichern',()=>save(commit),'green');
      commit.disabled = !galleryDirty;
      label('p', galleryDirty ? 'Ungespeicherte Änderungen · Das erste Bild wird zum Hauptbild.' :
        order.length ? 'Gespeichert · Das erste Bild ist das Hauptbild.' : 'Wähle zuerst das Hauptbild und anschließend die weiteren Motive.', box).className='info';
      const strip = label('div','',box);
      strip.style.cssText = 'display:flex;gap:10px;overflow-x:auto;margin-bottom:12px';
      order.forEach((key,i)=>{
        const controls = tile(strip,key,(i===0?'★ Hauptbild': 'Bild '+(i+1))+' · '+(catalog.has(key)?'Pica':key));
        const move = pos=>{order.splice(i,1);order.splice(pos,0,key);render();};
        if (i) {
          btn(controls,'Hauptbild',()=>move(0),'blue');
          btn(controls,'←',()=>move(i-1)).title='Nach links';
        }
        if (i<order.length-1) btn(controls,'→',()=>move(i+1)).title='Nach rechts';
        if (catalog.has(key)) btn(controls,'Abwählen',()=>{order.splice(i,1);render();});
      });
      if (!data.images.length) return;
      label('strong','Pica · Herstellerbilder',box);
      label('p','Klick aufs Foto öffnet das Original. Variante, Menge und Nutzungsrechte prüfen. KI-Szenen sind optional.',box).className='info';
      const grid = label('div','',box);
      grid.style.cssText='display:flex;flex-wrap:wrap;gap:10px;max-height:390px;overflow:auto';
      data.images.forEach(img=>{
        const key = img.file;
        const caption = key.startsWith('0372d0156ec7bd6f') ? '50 Stück · Aufdruck 559-50' :
          /use[-_]/i.test(img.name) ? 'Anwendungsfoto' : /box|packshot|pack_/i.test(img.name) ? 'Verpackung prüfen' : 'Produkt / Detail';
        const controls = tile(grid,key,caption);
        const info = label('div',img.name+' · '+img.width+' × '+img.height,controls.parentElement);
        info.style.cssText='font-size:11px;color:#b9bac2;margin-top:8px';
        const chosen = order.includes(key) || used.includes(key);
        btn(controls,chosen?'✓ Gewählt':'Auswählen',()=>{order.push(key);render();},chosen?'dark':'blue').disabled=chosen;
        btn(controls,'KI-Vorlage',()=>scene(key));
      });
    }
    render();
  } catch (e) {
    if (revision === galleryRequest) {box.hidden=false;box.textContent=e.message;}
  }
}
