import csv
import io
import json
import math
from datetime import datetime
from pathlib import Path

from flask import Flask, Response, jsonify, render_template_string, request

app = Flask(__name__)

BASE_DIR = Path(__file__).resolve().parent
TRELAWNEY_DIR = BASE_DIR.parent.parent
SHARED_DIR = TRELAWNEY_DIR / "shared"
FLOUR_CSV = SHARED_DIR / "latest_flour.csv"
STATE_FILE = SHARED_DIR / "ebay_planer_state.json"
QUEUE_FILE = SHARED_DIR / "fotostudio_queue.json"

PORT = 5002
SHARED_DIR.mkdir(parents=True, exist_ok=True)

DEFAULT_SETTINGS = {
    "laden_spanne_pct": 35.0,
    "laden_min_vk": 1.00,
    "ebay_target_db_pct": 15.0,
    "ebay_min_db_eur": 4.00,
    "ebay_ship_gross": 6.00,
    "ebay_fee_pct": 12.0,
    "ebay_fee_fix": 0.35,
    "ebay_undercut_pct": 2.0,
    "vat_pct": 19.0,
}

SUPPLIER_LABELS = {
    "70023": "70023 (Filmer)",
    "70028": "70028 (BGS)",
    "70029": "70029 (Interbosch)",
}


def _to_float(val, default=0.0):
    try:
        s = str(val or "").strip().replace("€", "").replace(" ", "").replace(",", ".")
        return float(s) if s else default
    except ValueError:
        return default


def _fmt_de(val, dec=2):
    return f"{float(val):.{dec}f}".replace(".", ",")


def _load_state():
    data = {"settings": dict(DEFAULT_SETTINGS), "items": {}}
    if STATE_FILE.exists():
        try:
            saved = json.loads(STATE_FILE.read_text(encoding="utf-8"))
            if isinstance(saved, dict):
                data["settings"].update(saved.get("settings") or {})
                data["items"] = saved.get("items") or {}
        except Exception:
            pass
    return data


def _save_state(state):
    tmp = STATE_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(state, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(STATE_FILE)


def _calc_laden_vk(ek_net, spanne_pct=35.0, min_vk=1.00, vat_pct=19.0):
    if ek_net <= 0:
        return 0.0
    denom = max(0.05, 1.0 - (spanne_pct / 100.0))
    vk_gross = (ek_net / denom) * (1.0 + vat_pct / 100.0)
    vk_rounded = math.ceil(vk_gross * 10.0 - 1e-9) / 10.0
    return max(min_vk, vk_rounded)


def _load_flour_rows():
    if not FLOUR_CSV.exists():
        return [], {}
    raw = FLOUR_CSV.read_text(encoding="utf-8-sig", errors="replace")
    rows = list(csv.DictReader(io.StringIO(raw), delimiter=";"))
    by_nr = {}
    for r in rows:
        nr = (r.get("Artikel-Nr") or "").strip()
        if nr:
            by_nr[nr] = r
    return rows, by_nr


HTML = r"""<!DOCTYPE html>
<html lang="de">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Omnichannel-Kalkulator &amp; eBay-Planer</title>
<style>
  * { box-sizing: border-box; }
  body { font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; margin: 0; padding: 18px; background: #121214; color: #f5f5f7; }
  .wrap { max-width: 1460px; margin: 0 auto; }
  header { display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 12px; margin-bottom: 14px; }
  h1 { margin: 0; font-size: 22px; }
  .sub { font-size: 13px; color: #a1a1a6; margin-top: 3px; }
  .card { background: #1e1e22; border: 1px solid #303036; border-radius: 12px; padding: 14px 16px; margin-bottom: 14px; }
  .row { display: flex; gap: 10px; align-items: flex-end; flex-wrap: wrap; }
  .field { display: flex; flex-direction: column; gap: 4px; }
  .field label { font-size: 11px; color: #a1a1a6; }
  input[type="text"], input[type="number"], select {
    padding: 7px 9px; border-radius: 8px; border: 1px solid #44444a;
    background: #121214; color: #fff; font-size: 13px;
  }
  .btn { border: none; border-radius: 9px; padding: 8px 13px; font-size: 13px; font-weight: 600; cursor: pointer; }
  .btn-blue { background: #0a84ff; color: #fff; }
  .btn-green { background: #30d158; color: #08200f; }
  .btn-orange { background: #ff9f0a; color: #1c1100; }
  .btn-dark { background: #2c2c30; color: #f5f5f7; border: 1px solid #44444a; }
  .t-queue { background: rgba(10,132,255,0.20); color: #64d2ff; margin-left: 4px; }
  .btn-sm { padding: 4px 8px; font-size: 11px; border-radius: 6px; }
  .kpi-bar { display: flex; gap: 10px; flex-wrap: wrap; margin-top: 10px; }
  .kpi { background: #25252a; border: 1px solid #383840; border-radius: 8px; padding: 6px 12px; font-size: 12px; color: #d1d1d6; }
  .kpi strong { color: #fff; margin-left: 4px; }
  .table-wrap { overflow-x: auto; max-height: 66vh; overflow-y: auto; border: 1px solid #303036; border-radius: 10px; }
  table { width: 100%; border-collapse: collapse; font-size: 12.5px; }
  th, td { padding: 7px 8px; border-bottom: 1px solid #2c2c32; text-align: left; white-space: nowrap; }
  th { position: sticky; top: 0; background: #222227; color: #a1a1a6; font-weight: 600; z-index: 2; }
  tr:hover { background: rgba(255,255,255,0.03); }
  .cell-in { width: 76px; padding: 5px 6px !important; font-size: 12.5px !important; text-align: right; }
  .cell-qty { width: 56px; padding: 5px 6px !important; font-size: 12.5px !important; text-align: right; }
  .tag { display: inline-block; padding: 2px 7px; border-radius: 999px; font-size: 11px; font-weight: 600; }
  .t-go { background: rgba(48,209,88,0.18); color: #30d158; }
  .t-warn { background: rgba(255,159,10,0.18); color: #ffd08a; }
  .t-nogo { background: rgba(255,69,58,0.18); color: #ff6961; }
  .t-offen { background: #2c2c30; color: #a1a1a6; }
  .name-col { max-width: 260px; overflow: hidden; text-overflow: ellipsis; }
  .status { font-size: 13px; color: #30d158; font-weight: 600; min-height: 18px; }
  .csv-info { font-size: 13px; color: #a1a1a6; margin-top: 3px; }
  label.btn { display: inline-flex; align-items: center; gap: 6px; }
  input[type="file"] { display: none; }
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <h1>📊 Omnichannel-Kalkulator &amp; eBay-Planer</h1>
      <div class="sub">Schritt 2 zwischen Importer (5001) und Fotostudio (5000) · Datenbasis: <code>shared/latest_flour.csv</code></div>
    </div>
    <div class="row">
      <button class="btn btn-dark" onclick="loadData()">🔄 Neu laden</button>
      <button class="btn btn-blue" onclick="exportLadenCsv()">🏪 Laden-VK Update-CSV (flour)</button>
      <button class="btn btn-green" onclick="exportBundlesCsv()">📦 eBay-Bundles Neuanlage-CSV (flour)</button>
      <button class="btn btn-orange" onclick="releaseToFotostudio()">📸 Für Fotostudio freigeben</button>
    </div>
  </header>

  <div class="card" style="padding:12px 16px;">
    <div class="row" style="justify-content:space-between; align-items:center;">
      <div>
        <strong style="font-size:14px;">Datenbasis (<code>shared/latest_flour.csv</code>)</strong>
        <div id="flourCsvStatus" class="csv-info">Prüfe aktuelle flour-CSV…</div>
      </div>
      <div>
        <label for="flourCsvInput" class="btn btn-dark">📄 Neue flour-CSV einlesen</label>
        <input type="file" id="flourCsvInput" accept=".csv,text/csv" onchange="uploadFlourCsv(this)">
      </div>
    </div>
  </div>

  <div class="card">
    <div class="row" style="justify-content:space-between;">
      <div class="row">
        <div class="field"><label>Laden-Spanne (%)</label><input id="cfgLadenSpanne" type="text" style="width:82px" onchange="saveSettings()"></div>
        <div class="field"><label>Laden Min-VK (€)</label><input id="cfgLadenMin" type="text" style="width:82px" onchange="saveSettings()"></div>
        <div class="field"><label>eBay Ziel-DB (%)</label><input id="cfgEbayDbPct" type="text" style="width:82px" onchange="saveSettings()"></div>
        <div class="field"><label>eBay Min-DB (€)</label><input id="cfgEbayDbEur" type="text" style="width:82px" onchange="saveSettings()"></div>
        <div class="field"><label>Versand brutto (€)</label><input id="cfgShip" type="text" style="width:82px" onchange="saveSettings()"></div>
        <div class="field"><label>eBay Gebühr (%)</label><input id="cfgFee" type="text" style="width:82px" onchange="saveSettings()"></div>
        <div class="field"><label>Unterbietung (%)</label><input id="cfgUndercut" type="text" style="width:82px" onchange="saveSettings()"></div>
      </div>
      <div class="row">
        <button class="btn btn-dark" onclick="fillAllLadenVks()">🧮 Fehlende Laden-VKs berechnen</button>
      </div>
    </div>
    <div class="kpi-bar" id="kpiBar"></div>
  </div>

  <div class="card">
    <div class="row" style="justify-content:space-between; margin-bottom:10px;">
      <div class="row">
        <input id="fSearch" type="text" placeholder="Suche Art.-Nr., Name, EAN, Marke…" style="width:240px" oninput="renderTable()">
        <select id="fSupplier" onchange="renderTable()">
          <option value="">Alle Lieferanten</option>
        </select>
        <select id="fType" onchange="renderTable()">
          <option value="base" selected>Nur Basisartikel (ohne Bundles)</option>
          <option value="all">Alle Artikel</option>
          <option value="bundles">Nur bestehende Bundles</option>
        </select>
        <select id="fStatus" onchange="renderTable()">
          <option value="">Alle Status</option>
          <option value="no_vk">Ohne Laden-VK</option>
          <option value="go">eBay: GO</option>
          <option value="warn">eBay: Prüfen</option>
          <option value="nogo">eBay: NO-GO</option>
          <option value="has_comp">Mit Konkurrenzpreis</option>
          <option value="queued">Im Fotostudio freigegeben</option>
        </select>
      </div>
      <div id="statusMsg" class="status"></div>
    </div>

    <div class="table-wrap">
      <table>
        <thead>
          <tr>
            <th><input type="checkbox" id="chkAll" onchange="toggleAll(this.checked)"></th>
            <th>Art.-Nr.</th>
            <th>Bezeichnung</th>
            <th>Lieferant / Marke</th>
            <th>EK netto</th>
            <th>Laden-VK (€)</th>
            <th>Laden-Spanne</th>
            <th>Konk. €/Stk</th>
            <th>Min-Menge</th>
            <th>eBay-Menge</th>
            <th>eBay-VK (€)</th>
            <th>eBay-DB (€ / %)</th>
            <th>Urteil</th>
            <th>Aktion</th>
          </tr>
        </thead>
        <tbody id="tbody"></tbody>
      </table>
    </div>
  </div>
</div>

<script>
let DATA = [];
let CFG = {};
let SELECTED = new Set();
let QUEUE_SET = new Set();

function num(v, fb = NaN) {
  const n = parseFloat(String(v ?? '').replace(',', '.').replace(/[^\d.-]/g, ''));
  return Number.isFinite(n) ? n : fb;
}
function fmt(n, dec = 2) {
  return Number.isFinite(n) ? n.toFixed(dec).replace('.', ',') : '—';
}
function esc(s) {
  return String(s ?? '').replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
}

function calcLadenVk(ek) {
  if (!(ek > 0)) return 0;
  const sp = num(CFG.laden_spanne_pct, 35) / 100;
  const minVk = num(CFG.laden_min_vk, 1.0);
  const vat = 1 + num(CFG.vat_pct, 19) / 100;
  const raw = (ek / Math.max(0.05, 1 - sp)) * vat;
  return Math.max(minVk, Math.ceil(raw * 10 - 1e-9) / 10);
}

function calcEbayMetrics(row) {
  const ek = row.ek_net;
  const comp = num(row.plan.konk_unit, NaN);
  const qty = Math.max(1, Math.round(num(row.plan.ebay_qty, 1)));
  const shipGross = num(CFG.ebay_ship_gross, 6.0);
  const vat = 1 + num(CFG.vat_pct, 19) / 100;
  const shipNet = shipGross / vat;
  const feePct = num(CFG.ebay_fee_pct, 12.0) / 100;
  const feeFix = num(CFG.ebay_fee_fix, 0.35);
  const targetPct = num(CFG.ebay_target_db_pct, 15.0) / 100;
  const minDbEur = num(CFG.ebay_min_db_eur, 4.0);
  const undercut = num(CFG.ebay_undercut_pct, 2.0) / 100;

  let minQty = null;
  let suggestedVk = num(row.plan.ebay_vk, NaN);

  if (ek > 0 && Number.isFinite(comp) && comp > 0) {
    const pTarget = comp * (1 - undercut);
    const denomPct = (pTarget * (1 - targetPct)) / vat - pTarget * feePct - ek;
    const denomAbs = pTarget / vat - pTarget * feePct - ek;
    if (denomPct > 0 && denomAbs > 0) {
      const n1 = Math.ceil((shipNet + feeFix) / denomPct);
      const n2 = Math.ceil((shipNet + feeFix + minDbEur) / denomAbs);
      minQty = Math.max(1, n1, n2);
    } else {
      minQty = Infinity;
    }
    if (!Number.isFinite(suggestedVk)) {
      suggestedVk = Math.round(qty * pTarget * 100) / 100;
    }
  }

  let db = NaN, dbPct = NaN, myUnit = NaN, status = 'offen', label = 'offen';
  if (ek > 0 && Number.isFinite(suggestedVk) && suggestedVk > 0) {
    const revNet = suggestedVk / vat;
    const ebayFee = suggestedVk * feePct + feeFix;
    db = revNet - qty * ek - shipNet - ebayFee;
    dbPct = revNet > 0 ? (db / revNet) * 100 : 0;
    myUnit = suggestedVk / qty;
    const cheaper = !Number.isFinite(comp) || myUnit < comp;
    if (db <= 0 || !cheaper) {
      status = 'nogo'; label = !cheaper ? 'NO-GO (teurer)' : 'NO-GO (Verlust)';
    } else if (db >= minDbEur && dbPct >= targetPct * 100) {
      status = 'go'; label = 'GO';
    } else {
      status = 'warn'; label = 'Prüfen';
    }
  }
  return { minQty, vk: suggestedVk, db, dbPct, myUnit, status, label };
}

async function loadData() {
  loadFlourStatus();
  const d = await (await fetch('/api/articles')).json();
  CFG = d.settings || {};
  DATA = d.articles || [];
  QUEUE_SET = new Set(d.queued_ids || []);
  document.getElementById('cfgLadenSpanne').value = fmt(CFG.laden_spanne_pct, 1);
  document.getElementById('cfgLadenMin').value = fmt(CFG.laden_min_vk, 2);
  document.getElementById('cfgEbayDbPct').value = fmt(CFG.ebay_target_db_pct, 1);
  document.getElementById('cfgEbayDbEur').value = fmt(CFG.ebay_min_db_eur, 2);
  document.getElementById('cfgShip').value = fmt(CFG.ebay_ship_gross, 2);
  document.getElementById('cfgFee').value = fmt(CFG.ebay_fee_pct, 1);
  document.getElementById('cfgUndercut').value = fmt(CFG.ebay_undercut_pct, 1);

  const supSel = document.getElementById('fSupplier');
  const prevSup = supSel.value;
  supSel.innerHTML = '<option value="">Alle Lieferanten</option>' +
    (d.suppliers || []).map(s => `<option value="${esc(s.nr)}">${esc(s.label)}</option>`).join('');
  supSel.value = prevSup;

  renderTable();
}

async function saveSettings() {
  CFG.laden_spanne_pct = num(document.getElementById('cfgLadenSpanne').value, 35);
  CFG.laden_min_vk = num(document.getElementById('cfgLadenMin').value, 1);
  CFG.ebay_target_db_pct = num(document.getElementById('cfgEbayDbPct').value, 15);
  CFG.ebay_min_db_eur = num(document.getElementById('cfgEbayDbEur').value, 4);
  CFG.ebay_ship_gross = num(document.getElementById('cfgShip').value, 6);
  CFG.ebay_fee_pct = num(document.getElementById('cfgFee').value, 12);
  CFG.ebay_undercut_pct = num(document.getElementById('cfgUndercut').value, 2);
  await fetch('/api/settings', {
    method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify(CFG)
  });
  renderTable();
}

async function patchItem(artNr, patch) {
  const row = DATA.find(x => x.artikel_nr === artNr);
  if (row) Object.assign(row.plan, patch);
  await fetch('/api/item/' + encodeURIComponent(artNr), {
    method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify(patch)
  });
  renderTable();
}

function applyAutoBundle(artNr) {
  const row = DATA.find(x => x.artikel_nr === artNr);
  if (!row) return;
  const m = calcEbayMetrics(row);
  if (!m.minQty || !Number.isFinite(m.minQty)) {
    alert('Bei diesem Konkurrenzpreis ist mit dem aktuellen EK & Ziel-DB kein rentables Bundle möglich.');
    return;
  }
  const comp = num(row.plan.konk_unit, NaN);
  const undercut = num(CFG.ebay_undercut_pct, 2.0) / 100;
  const vk = Math.round(m.minQty * comp * (1 - undercut) * 100) / 100;
  patchItem(artNr, { ebay_qty: m.minQty, ebay_vk: vk });
}

async function fillAllLadenVks() {
  const updates = {};
  let cnt = 0;
  DATA.forEach(r => {
    if (!r.is_bundle && r.ek_net > 0 && !(num(r.plan.laden_vk, 0) > 0) && !(r.flour_vk > 0)) {
      const vk = calcLadenVk(r.ek_net);
      r.plan.laden_vk = vk;
      updates[r.artikel_nr] = { laden_vk: vk };
      cnt++;
    }
  });
  if (!cnt) { document.getElementById('statusMsg').textContent = 'Alle Basisartikel mit EK haben bereits einen Laden-VK.'; return; }
  await fetch('/api/items/bulk', {
    method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({ updates })
  });
  document.getElementById('statusMsg').textContent = `✓ ${cnt} fehlende Laden-VKs berechnet und gespeichert.`;
  renderTable();
}

function getFiltered() {
  const q = document.getElementById('fSearch').value.trim().toLowerCase();
  const sup = document.getElementById('fSupplier').value;
  const typ = document.getElementById('fType').value;
  const st = document.getElementById('fStatus').value;
  return DATA.filter(r => {
    if (typ === 'base' && r.is_bundle) return false;
    if (typ === 'bundles' && !r.is_bundle) return false;
    if (sup && r.lieferant_nr !== sup) return false;
    if (q && !(r.artikel_nr + ' ' + r.bezeichnung + ' ' + r.ean + ' ' + r.hersteller).toLowerCase().includes(q)) return false;
    const m = calcEbayMetrics(r);
    const lvk = num(r.plan.laden_vk, r.flour_vk);
    if (st === 'no_vk' && lvk > 0) return false;
    if (st === 'go' && m.status !== 'go') return false;
    if (st === 'warn' && m.status !== 'warn') return false;
    if (st === 'nogo' && m.status !== 'nogo') return false;
    if (st === 'has_comp' && !(num(r.plan.konk_unit, 0) > 0)) return false;
    if (st === 'queued' && !QUEUE_SET.has(r.artikel_nr)) return false;
    return true;
  });
}

function toggleAll(checked) {
  getFiltered().forEach(r => checked ? SELECTED.add(r.artikel_nr) : SELECTED.delete(r.artikel_nr));
  renderTable();
}

function renderTable() {
  const rows = getFiltered();
  let cntGo = 0, cntNoVk = 0;
  DATA.forEach(r => {
    if (!r.is_bundle && !(num(r.plan.laden_vk, r.flour_vk) > 0)) cntNoVk++;
    if (calcEbayMetrics(r).status === 'go') cntGo++;
  });
  document.getElementById('kpiBar').innerHTML =
    `<div class="kpi">Gesamt:<strong>${DATA.length}</strong></div>` +
    `<div class="kpi">Angezeigt:<strong>${rows.length}</strong></div>` +
    `<div class="kpi">Ausgewählt:<strong>${SELECTED.size}</strong></div>` +
    `<div class="kpi">Ohne Laden-VK:<strong>${cntNoVk}</strong></div>` +
    `<div class="kpi">eBay GO:<strong>${cntGo}</strong></div>` +
    `<div class="kpi">Für Fotostudio frei:<strong>${QUEUE_SET.size}</strong></div>`;

  const tb = document.getElementById('tbody');
  const slice = rows.slice(0, 300);
  tb.innerHTML = slice.map(r => {
    const m = calcEbayMetrics(r);
    const lvk = num(r.plan.laden_vk, r.flour_vk > 0 ? r.flour_vk : calcLadenVk(r.ek_net));
    const lNet = lvk / (1 + num(CFG.vat_pct, 19) / 100);
    const lMargin = (lNet > 0 && r.ek_net > 0) ? ((lNet - r.ek_net) / lNet) * 100 : NaN;
    const minTxt = m.minQty === null ? '—' : (m.minQty === Infinity ? 'unmöglich' : (m.minQty === 1 ? '1 Stk (Einzel)' : `ab ${m.minQty} Stk`));
    const tagCls = m.status === 'go' ? 't-go' : (m.status === 'warn' ? 't-warn' : (m.status === 'nogo' ? 't-nogo' : 't-offen'));
    const checked = SELECTED.has(r.artikel_nr) ? 'checked' : '';
    return `<tr>
      <td><input type="checkbox" ${checked} onchange="this.checked ? SELECTED.add('${esc(r.artikel_nr)}') : SELECTED.delete('${esc(r.artikel_nr)}'); renderTable();"></td>
      <td><strong>${esc(r.artikel_nr)}</strong></td>
      <td class="name-col" title="${esc(r.bezeichnung)}">${esc(r.bezeichnung)}</td>
      <td>${esc(r.lieferant_nr || '—')} · ${esc(r.hersteller || '—')}</td>
      <td>${r.ek_net > 0 ? fmt(r.ek_net, 2) + ' €' : '—'}</td>
      <td><input class="cell-in" type="text" value="${lvk > 0 ? fmt(lvk, 2) : ''}" onchange="patchItem('${esc(r.artikel_nr)}', {laden_vk: num(this.value, 0)})"></td>
      <td>${Number.isFinite(lMargin) ? fmt(lMargin, 1) + ' %' : '—'}</td>
      <td><input class="cell-in" type="text" placeholder="z.B. 1,29" value="${num(r.plan.konk_unit, 0) > 0 ? fmt(num(r.plan.konk_unit), 3) : ''}" onchange="patchItem('${esc(r.artikel_nr)}', {konk_unit: num(this.value, 0)})"></td>
      <td>${minTxt}</td>
      <td><input class="cell-qty" type="text" value="${Math.max(1, Math.round(num(r.plan.ebay_qty, 1)))}" onchange="patchItem('${esc(r.artikel_nr)}', {ebay_qty: Math.max(1, Math.round(num(this.value, 1)))})"></td>
      <td><input class="cell-in" type="text" value="${Number.isFinite(m.vk) && m.vk > 0 ? fmt(m.vk, 2) : ''}" onchange="patchItem('${esc(r.artikel_nr)}', {ebay_vk: num(this.value, 0)})"></td>
      <td>${Number.isFinite(m.db) ? (fmt(m.db, 2) + ' € (' + fmt(m.dbPct, 1) + ' %)') : '—'}</td>
      <td><span class="tag ${tagCls}">${esc(m.label)}</span>${QUEUE_SET.has(r.artikel_nr) ? '<span class="tag t-queue">📸 Frei</span>' : ''}</td>
      <td><button class="btn btn-dark btn-sm" onclick="applyAutoBundle('${esc(r.artikel_nr)}')">Auto n<sub>min</sub></button></td>
    </tr>`;
  }).join('');
  if (rows.length > 300) {
    tb.innerHTML += `<tr><td colspan="14" style="color:#a1a1a6; text-align:center;">Zeige die ersten 300 von ${rows.length} Artikeln – bitte Filter/Suche nutzen.</td></tr>`;
  }
}

async function downloadCsv(url, filename) {
  const ids = Array.from(SELECTED);
  if (!ids.length) { alert('Bitte zuerst mindestens einen Artikel anhaken.'); return; }
  const r = await fetch(url, {
    method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({ artikel_nrs: ids })
  });
  if (!r.ok) { alert('Export fehlgeschlagen.'); return; }
  const blob = await r.blob();
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = filename;
  a.click();
  URL.revokeObjectURL(a.href);
  document.getElementById('statusMsg').textContent = `✓ ${filename} für ${ids.length} Artikel exportiert.`;
}

function exportLadenCsv() { downloadCsv('/api/export/laden_vk_csv', 'flour_laden_vk_update.csv'); }
function exportBundlesCsv() { downloadCsv('/api/export/ebay_bundles_csv', 'flour_ebay_bundles_neu.csv'); }

async function releaseToFotostudio() {
  const ids = Array.from(SELECTED);
  if (!ids.length) { alert('Bitte zuerst mindestens einen Artikel anhaken.'); return; }
  const r = await fetch('/api/queue/release', {
    method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({ artikel_nrs: ids })
  });
  const d = await r.json();
  if (d.success) {
    QUEUE_SET = new Set(d.queued_ids || []);
    document.getElementById('statusMsg').textContent = `✓ ${d.released} Artikel für das Fotostudio freigegeben (Warteschlange gesamt: ${d.total}).`;
    renderTable();
  } else {
    alert(d.error || 'Freigabe fehlgeschlagen.');
  }
}

async function loadFlourStatus() {
  const el = document.getElementById('flourCsvStatus');
  if (!el) return;
  try {
    const d = await (await fetch('/api/flour/status')).json();
    if (d.exists) {
      el.style.color = '#30d158';
      el.textContent = `✓ Aktiv: ${d.articles} Artikel (${d.bundles} Bundles) · Stand: ${d.updated_at} (${d.size_kb} KB)`;
    } else {
      el.style.color = '#ffd08a';
      el.textContent = '⚠️ Noch keine flour-CSV hinterlegt – bitte rechts einlesen.';
    }
  } catch (e) {
    el.style.color = '#ff6961';
    el.textContent = 'CSV-Status konnte nicht gelesen werden.';
  }
}

async function uploadFlourCsv(input) {
  const file = input.files && input.files[0];
  if (!file) return;
  const el = document.getElementById('flourCsvStatus');
  const msg = document.getElementById('statusMsg');
  el.style.color = '#64d2ff';
  el.textContent = 'Lese ' + file.name + ' ein…';
  const fd = new FormData();
  fd.append('csv', file);
  try {
    const r = await fetch('/api/flour/upload', { method: 'POST', body: fd });
    const d = await r.json();
    if (d.success) {
      el.style.color = '#30d158';
      el.textContent = `✓ Eingelesen: ${d.articles} Artikel (${d.bundles} Bundles) · Stand: ${d.updated_at} (${d.size_kb} KB)`;
      if (msg) msg.textContent = `✓ Neue flour-CSV aktiv (${d.articles} Artikel).`;
      SELECTED.clear();
      await loadData();
    } else {
      el.style.color = '#ff6961';
      el.textContent = '⚠️ ' + (d.error || 'CSV ungültig.');
    }
  } catch (e) {
    el.style.color = '#ff6961';
    el.textContent = 'Verbindungsfehler beim CSV-Upload.';
  } finally {
    input.value = '';
  }
}

loadData();
</script>
</body>
</html>
"""


@app.route("/")
def index():
    return render_template_string(HTML)


def _flour_csv_stats():
    if not FLOUR_CSV.exists():
        return {"exists": False, "articles": 0, "bundles": 0, "updated_at": "", "size_kb": 0}
    raw = FLOUR_CSV.read_text(encoding="utf-8-sig", errors="replace")
    rows = list(csv.DictReader(io.StringIO(raw), delimiter=";"))
    articles = sum(1 for r in rows if (r.get("Artikel-Nr") or "").strip())
    bundles = sum(1 for r in rows if (r.get("Bundle Artikelnummer: 0") or "").strip())
    st = FLOUR_CSV.stat()
    updated_at = datetime.fromtimestamp(st.st_mtime).strftime("%d.%m.%Y %H:%M")
    return {
        "exists": True,
        "articles": articles,
        "bundles": bundles,
        "updated_at": updated_at,
        "size_kb": round(st.st_size / 1024, 1),
    }


@app.route("/api/flour/status")
def api_flour_status():
    return jsonify(_flour_csv_stats())


@app.route("/api/flour/upload", methods=["POST"])
def api_flour_upload():
    f = request.files.get("csv")
    if not f:
        return jsonify({"success": False, "error": "Keine CSV-Datei empfangen."}), 400
    raw_bytes = f.read()
    try:
        text = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw_bytes.decode("cp1252", errors="replace")

    reader = csv.DictReader(io.StringIO(text), delimiter=";")
    headers = [h.strip() for h in (reader.fieldnames or [])]
    if "Artikel-Nr" not in headers:
        return jsonify({
            "success": False,
            "error": "Ungültige flour-CSV (Spalte 'Artikel-Nr' fehlt oder falsches Trennzeichen – erwartet wird Semikolon ';').",
        }), 400

    rows = list(reader)
    if not rows:
        return jsonify({"success": False, "error": "Die CSV-Datei enthält keine Datenzeilen."}), 400

    if FLOUR_CSV.exists():
        backup_dir = SHARED_DIR / "csv_backups"
        backup_dir.mkdir(exist_ok=True)
        stamp_b = datetime.now().strftime("%Y%m%d_%H%M%S")
        (backup_dir / f"flour_{stamp_b}.csv").write_bytes(FLOUR_CSV.read_bytes())

    tmp_path = FLOUR_CSV.with_suffix(".csv.tmp")
    tmp_path.write_text(text, encoding="utf-8")
    tmp_path.replace(FLOUR_CSV)

    stats = _flour_csv_stats()
    return jsonify({"success": True, **stats})


@app.route("/api/articles")
def api_articles():
    state = _load_state()
    rows, by_nr = _load_flour_rows()
    articles = []
    sup_set = set()
    for r in rows:
        art_nr = (r.get("Artikel-Nr") or "").strip()
        if not art_nr:
            continue
        bundle_ref = (r.get("Bundle Artikelnummer: 0") or "").strip()
        base_row = by_nr.get(bundle_ref) or {} if bundle_ref else {}
        ek_net = _to_float(base_row.get("Einkauf Preis 0") or r.get("Einkauf Preis 0"), 0.0)
        flour_vk = _to_float(r.get("Preis: Endkundenpreis"), 0.0)
        sup_nr = (r.get("Einkauf Lieferant Nummer 0") or base_row.get("Einkauf Lieferant Nummer 0") or "").strip()
        if sup_nr:
            sup_set.add(sup_nr)
        articles.append({
            "artikel_nr": art_nr,
            "bezeichnung": (r.get("Bezeichnung") or "").strip(),
            "hersteller": (r.get("Hersteller") or base_row.get("Hersteller") or "").strip(),
            "ean": (r.get("EAN") or base_row.get("EAN") or "").strip(),
            "lieferant_nr": sup_nr,
            "ek_net": ek_net,
            "flour_vk": flour_vk,
            "is_bundle": bool(bundle_ref),
            "plan": state["items"].get(art_nr, {}),
        })
    suppliers = [{"nr": s, "label": SUPPLIER_LABELS.get(s, s)} for s in sorted(sup_set)]
    queued_ids = [x.get("artikel_nr") for x in _load_queue().get("items", []) if x.get("artikel_nr")]
    return jsonify({"success": True, "settings": state["settings"], "articles": articles, "suppliers": suppliers, "queued_ids": queued_ids})


@app.route("/api/settings", methods=["POST"])
def api_settings():
    b = request.get_json(silent=True) or {}
    state = _load_state()
    for k in DEFAULT_SETTINGS:
        if k in b:
            state["settings"][k] = _to_float(b[k], DEFAULT_SETTINGS[k])
    _save_state(state)
    return jsonify({"success": True, "settings": state["settings"]})


@app.route("/api/item/<art_nr>", methods=["POST"])
def api_item(art_nr):
    b = request.get_json(silent=True) or {}
    state = _load_state()
    cur = state["items"].get(art_nr, {})
    for k in ("laden_vk", "konk_unit", "ebay_qty", "ebay_vk"):
        if k in b:
            cur[k] = _to_float(b[k], 0.0)
    state["items"][art_nr] = cur
    _save_state(state)
    return jsonify({"success": True, "item": cur})


@app.route("/api/items/bulk", methods=["POST"])
def api_items_bulk():
    updates = (request.get_json(silent=True) or {}).get("updates") or {}
    state = _load_state()
    for art_nr, patch in updates.items():
        cur = state["items"].get(art_nr, {})
        cur.update(patch)
        state["items"][art_nr] = cur
    _save_state(state)
    return jsonify({"success": True, "count": len(updates)})


@app.route("/api/export/laden_vk_csv", methods=["POST"])
def api_export_laden_vk():
    ids = (request.get_json(silent=True) or {}).get("artikel_nrs") or []
    state = _load_state()
    cfg = state["settings"]
    _, by_nr = _load_flour_rows()

    out = io.StringIO()
    writer = csv.writer(out, delimiter=";", quoting=csv.QUOTE_ALL)
    writer.writerow(["Artikel-Nr", "Bezeichnung", "Preis: Endkundenpreis"])
    for art_nr in ids:
        row = by_nr.get(str(art_nr))
        if not row:
            continue
        plan = state["items"].get(str(art_nr), {})
        ek = _to_float(row.get("Einkauf Preis 0"), 0.0)
        vk = _to_float(plan.get("laden_vk"), 0.0) or _to_float(row.get("Preis: Endkundenpreis"), 0.0)
        if vk <= 0 and ek > 0:
            vk = _calc_laden_vk(ek, cfg["laden_spanne_pct"], cfg["laden_min_vk"], cfg["vat_pct"])
        if vk > 0:
            writer.writerow([art_nr, (row.get("Bezeichnung") or "").strip(), _fmt_de(vk, 2)])

    fname = f"flour_laden_vk_{datetime.now().strftime('%Y%m%d_%H%M')}.csv"
    return Response(
        "\ufeff" + out.getvalue(),
        mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@app.route("/api/export/ebay_bundles_csv", methods=["POST"])
def api_export_ebay_bundles():
    ids = (request.get_json(silent=True) or {}).get("artikel_nrs") or []
    state = _load_state()
    _, by_nr = _load_flour_rows()

    # GEMINI.md Regel: Bei Neuanlagen Spalte "Artikel-Nr" komplett weglassen!
    out = io.StringIO()
    writer = csv.writer(out, delimiter=";", quoting=csv.QUOTE_ALL)
    writer.writerow([
        "Bezeichnung",
        "Hersteller",
        "Herstellernummer",
        "Einkauf Lieferant Nummer 0",
        "Preis: Endkundenpreis",
        "Bundle Artikelnummer: 0",
        "Bundle Menge: 0",
        "Bild 0",
    ])
    for art_nr in ids:
        row = by_nr.get(str(art_nr))
        if not row:
            continue
        plan = state["items"].get(str(art_nr), {})
        qty = max(1, int(round(_to_float(plan.get("ebay_qty"), 1))))
        vk = _to_float(plan.get("ebay_vk"), 0.0)
        if vk <= 0:
            continue
        bez = (row.get("Bezeichnung") or "").strip()
        title = f"{qty}x {bez}" if qty > 1 else bez
        bild0 = (row.get("Bild 0") or "").strip()
        if " " in bild0 or not bild0.lower().endswith(".jpg"):
            bild0 = ""
        writer.writerow([
            title,
            (row.get("Hersteller") or "").strip(),
            (row.get("Herstellernummer") or "").strip(),
            (row.get("Einkauf Lieferant Nummer 0") or "").strip(),
            _fmt_de(vk, 2),
            art_nr,
            str(qty),
            bild0,
        ])

    fname = f"flour_ebay_bundles_{datetime.now().strftime('%Y%m%d_%H%M')}.csv"
    return Response(
        "\ufeff" + out.getvalue(),
        mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


def _load_queue():
    if QUEUE_FILE.exists():
        try:
            data = json.loads(QUEUE_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("items"), list):
                return data
        except Exception:
            pass
    return {"updated_at": "", "items": []}


def _save_queue(queue_data):
    queue_data["updated_at"] = datetime.now().strftime("%d.%m.%Y %H:%M")
    tmp = QUEUE_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(queue_data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(QUEUE_FILE)


@app.route("/api/queue/release", methods=["POST"])
def api_queue_release():
    ids = [str(x).strip() for x in ((request.get_json(silent=True) or {}).get("artikel_nrs") or []) if str(x).strip()]
    if not ids:
        return jsonify({"success": False, "error": "Keine Artikel ausgewählt."}), 400
    state = _load_state()
    _, by_nr = _load_flour_rows()
    q = _load_queue()
    by_q = {str(item.get("artikel_nr")): item for item in q.get("items", []) if item.get("artikel_nr")}
    order = [str(item.get("artikel_nr")) for item in q.get("items", []) if item.get("artikel_nr")]
    now = datetime.now().strftime("%d.%m.%Y %H:%M")

    released = 0
    for art_nr in ids:
        row = by_nr.get(art_nr) or {}
        bundle_ref = (row.get("Bundle Artikelnummer: 0") or "").strip()
        base_row = by_nr.get(bundle_ref) or {} if bundle_ref else {}
        plan = state["items"].get(art_nr, {})
        ek_net = _to_float(base_row.get("Einkauf Preis 0") or row.get("Einkauf Preis 0"), 0.0)
        qty_default = int(round(_to_float(row.get("Bundle Menge: 0"), 1))) or 1
        ebay_qty = max(1, int(round(_to_float(plan.get("ebay_qty"), qty_default))))
        ebay_vk = _to_float(plan.get("ebay_vk"), 0.0) or _to_float(row.get("Preis: Endkundenpreis"), 0.0)

        entry = {
            "artikel_nr": art_nr,
            "bezeichnung": (row.get("Bezeichnung") or "").strip(),
            "hersteller": (row.get("Hersteller") or base_row.get("Hersteller") or "").strip(),
            "ean": (base_row.get("EAN") or row.get("EAN") or "").strip(),
            "ek_net": round(ek_net, 4),
            "ebay_qty": ebay_qty,
            "ebay_vk": round(ebay_vk, 2),
            "konk_unit": round(_to_float(plan.get("konk_unit"), 0.0), 4),
            "released_at": now,
        }
        if art_nr not in by_q:
            order.append(art_nr)
        by_q[art_nr] = entry
        released += 1

    q["items"] = [by_q[k] for k in order if k in by_q]
    _save_queue(q)
    return jsonify({
        "success": True,
        "released": released,
        "total": len(q["items"]),
        "queued_ids": [x["artikel_nr"] for x in q["items"]],
    })


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=PORT, threaded=True, use_reloader=False)
