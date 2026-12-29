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
    if (!data.library.images.length && !data.library.variants.length && !data.scene_sources.length && !data.images.length && existing.length < 2 && data.bundle_qty < 2) return;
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
    function tile(parent, key, title, url) {
      const source = catalog.get(key);
      const card = label('div', '', parent);
      card.style.cssText = 'flex:0 0 202px;padding:10px;border:1px solid #44444a;border-radius:12px;background:#17171b;overflow-wrap:anywhere';
      const link = label('a', '', card);
      link.target = '_blank';
      link.rel = 'noopener';
      link.href = url || (source ? original(key) : '/article_img/' + article + '/' + key + '?v=' + data.snapshot[key]);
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
    async function scene(key, url=original(key)+'/scene') {
      if (galleryDirty) return alert('Bitte zuerst die Bildfolge speichern oder zurücksetzen.');
      if ((pendingExtraId || pendingAiId) && !confirm('Aktuelle Zusatzfoto-Vorschau ersetzen?')) return;
      try {
        const res = await fetch(url, {method:'POST'});
        if (!res.ok) throw Error('Vorschau konnte nicht geladen werden.');
        const shot = await res.json();
        if (article !== currentArt || revision !== galleryRequest || currentStep !== 3) return;
        showExtraCandidate(shot);
        document.getElementById('extraStatus').textContent = 'Vorlage lokal geladen. Erst „Ja, mit KI bearbeiten“ sendet das Bild an Gemini.';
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
    const shared = key => data.library.images.some(img => img.key === data.snapshot[key]);
    async function updateLibrary(operation, key) {
      if (galleryDirty || revision !== galleryRequest || currentArt !== article || box.inert) return;
      if (operation === 'share' && !confirm('Ist das Motiv für alle Packungsgrößen freigegeben und ohne Mengen- oder Preisangabe?')) return;
      box.inert = true;
      try {
        const res = await fetch(endpoint+'/library', {method:'POST', headers:{'Content-Type':'application/json'},
          body:JSON.stringify({base:data.library.base, operation, key, snapshot:data.snapshot})});
        if (!res.ok) throw Error((await res.json().catch(()=>({}))).error || 'Bitte Galerie neu laden.');
        if (revision !== galleryRequest || currentArt !== article) return;
        if (operation === 'append') document.getElementById('sftpStatus').textContent = 'Zusatzbild lokal ergänzt. Upload auf 1&1 offen.';
        await refreshGallery();
      } catch (e) { alert(e.message); }
      finally { box.inert = false; }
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
      if (data.details?.includes(data.sources[order[0]] || order[0])) {
        label('p','Setbild fehlt als Hauptfoto. Das erste Motiv zeigt nur Einzelansichten. Bitte das vollständige Set in Schritt 2 aufnehmen oder ein passendes Setbild an die erste Stelle setzen.',box).style.color='#ffd08a';
      }
      if (data.bundle_qty > 1) {
        const choices = label('div','',box);
        choices.className = 'row';
        choices.style.marginBottom = '12px';
        const start = () => {
          if (galleryDirty) {
            alert('Bitte zuerst die Bildfolge speichern oder zurücksetzen.');
            return false;
          }
          if (pendingMainId && !confirm('Die bisherige ungespeicherte Hauptfoto-Vorschau verwerfen?')) return false;
          if (pendingMainId) discardMainPhoto();
          document.getElementById('keepMainRow').hidden = !existing.includes('01.webp');
          document.getElementById('keepMain').checked = true;
          document.getElementById('badgeText').value = '';
          document.getElementById('infoText').value = '';
          document.querySelector('input[name="bgMode"][value="none"]').checked = true;
          syncBgPills('bgMode');
          goStep(2);
          window.scrollTo(0,0);
          return true;
        };
        btn(choices,'📷 Eigenes Setfoto aufnehmen oder Datei wählen',()=>{
          if (start()) document.getElementById('mainStatus').textContent =
            'Packung fotografieren oder Datei wählen. Hintergrund bei Bedarf anpassen.';
        },'blue');
        const single = data.images.find(img => /Big-Ink_.*_Hero-3_Closed[.]png$/i.test(img.name));
        if (single && data.bundle_qty === 10) {
          const preview = btn(choices,'10er-Set automatisch anzeigen',async ()=>{
            preview.disabled = true;
            try {
              const file = await tenMarkerFile(original(single.file));
              if (revision !== galleryRequest || article !== currentArt || currentStep !== 3 || !start()) return;
              await uploadMainFile({files:[file]});
            } catch (e) { alert('Setvorschau fehlgeschlagen. ' + e.message); }
            finally { preview.disabled = false; }
          });
        }
      }
      const strip = label('div','',box);
      strip.style.cssText = 'display:flex;gap:10px;overflow-x:auto;margin-bottom:12px';
      order.forEach((key,i)=>{
        const controls = tile(strip,key,(i===0?'★ Hauptbild': 'Bild '+(i+1))+' · '+(catalog.has(key)?'Pica':key));
        const move = pos=>{order.splice(i,1);order.splice(pos,0,key);render();};
        if (i) {
          if (!shared(key)) btn(controls,'Als Hauptbild festlegen',()=>move(0),'blue');
          if (i > 1 || !shared(key)) btn(controls,'←',()=>move(i-1)).title='Nach links';
        }
        if (i<order.length-1 && (i || !shared(order[1]))) btn(controls,'→',()=>move(i+1)).title='Nach rechts';
        if (i && key !== '01.webp' && !catalog.has(key)) {
          if (!shared(key)) btn(controls,'Für alle Größen teilen',()=>updateLibrary('share',key)).disabled = galleryDirty;
          btn(controls,'KI-Vorlage',()=>scene(key,endpoint+'/scene/'+encodeURIComponent(key)+'?version='+data.snapshot[key]));
        }
        if (catalog.has(key)) btn(controls,'Abwählen',()=>{order.splice(i,1);render();});
      });
      const lib = data.library;
      label('strong','Gemeinsame Bildbibliothek · #'+lib.base,box);
      const sizes = label('div','',box);
      sizes.className = 'row';
      lib.variants.forEach(v=>{
        const active = v.article === article;
        const el = label(active?'strong':'a',v.qty+'er-Pack',sizes);
        if (!active) {
          el.href = '/?gallery='+encodeURIComponent(v.article);
          el.target = '_blank';
          el.rel = 'noopener';
          el.style.color = '#8bcaff';
        }
      });
      label('p','Nur freigegebene, mengenunabhängige Zusatzbilder teilen. Änderungen bleiben lokal. Vor dem Upload mit eBay abgleichen.',box).className='info';
      const library = label('div','',box);
      library.style.cssText = strip.style.cssText;
      lib.images.forEach(({key,selected},i)=>{
        const controls = tile(library,key,'Zusatzbild '+(i+1),endpoint+'/library/'+key);
        btn(controls,selected?'Lokal übernommen':'Als Zusatzbild übernehmen',()=>updateLibrary('append',key),'blue')
          .disabled = selected || !data.snapshot['01.webp'] || galleryDirty;
      });
      if (data.scene_sources.length) {
        label('strong','Szenenvorlagen für alle Packungsgrößen',box);
        const refs=label('div','',box);
        refs.className='row';
        data.scene_sources.forEach(key=>{
          const url=endpoint+'/scene/'+encodeURIComponent(key)+'?source=base';
          const option=btn(refs,key+' · KI-Vorlage',()=>scene(key,url));
          const img=document.createElement('img');
          img.src=url;
          img.alt='';
          img.style.cssText='display:block;width:145px;height:110px;object-fit:contain;background:white;margin:0 auto 6px';
          option.prepend(img);
        });
      }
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


// Two columns of five identical closed markers. Never repeat a combined open/closed view.
async function tenMarkerFile(url) {
  const img = new Image();
  img.src = url;
  await img.decode();
  const canvas = document.createElement('canvas');
  canvas.width = canvas.height = 1800;
  const ctx = canvas.getContext('2d');
  ctx.fillStyle = 'white';
  ctx.fillRect(0,0,1800,1800);
  ctx.imageSmoothingQuality = 'high';
  const scale = Math.min(800/img.naturalWidth, 285/img.naturalHeight);
  const w = img.naturalWidth*scale, h = img.naturalHeight*scale;
  for (let i=0; i<10; i++) {
    ctx.drawImage(img, 480 + (i%2)*840 - w/2, 300 + Math.floor(i/2)*300 - h/2, w, h);
  }
  const blob = await new Promise(resolve=>canvas.toBlob(resolve,'image/png'));
  if (!blob) throw Error('Bild konnte nicht erstellt werden.');
  return new File([blob],'10er-Set.png',{type:blob.type});
}

window.addEventListener('load',async()=>{
  const nr = new URLSearchParams(location.search).get('gallery');
  if (!nr || !/^[a-zA-Z0-9_-]+$/.test(nr)) return;
  document.getElementById('artQuery').value = nr;
  try {
    if (await checkArticle(nr)) goStep(3);
  } catch (e) { alert('Galerie konnte nicht geöffnet werden. '+e.message); }
});
