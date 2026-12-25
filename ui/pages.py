"""Static HTML pages served by EXOR DK."""
HTML_PAGE = r"""<!doctype html>
<html lang="tr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>EXOR|CANORAN</title>

<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Poppins:wght@400;500;600;700&display=swap" rel="stylesheet">

<style>
:root{
 --bg:#090c12;
 --panel:#111622;
 --panel2:#171e2e;
 --line:#253047;
 --txt:#e6edf7;
 --mut:#8fa0bc;
 --up:#34d399;
 --dn:#f87171;
 --sel-txt:#eff6ff;
 --warn:#f59e0b
}
*{box-sizing:border-box}
body{
 margin:0;padding:16px;background:var(--bg);color:var(--txt);
 font:13px/1.45 "Poppins",system-ui,sans-serif
}
.top{
 display:flex;justify-content:space-between;gap:12px;
 flex-wrap:wrap;align-items:center;margin-bottom:12px
}
.title{display:flex;align-items:center;gap:10px}
.dot{
 width:9px;height:9px;border-radius:999px;
 background:#22c55e;box-shadow:0 0 10px #22c55e
}
h2{margin:0;font-size:17px;font-weight:700;letter-spacing:.4px}
.links{display:flex;gap:12px;font-size:12px;flex-wrap:wrap;align-items:center}
.links a{color:#60a5fa;text-decoration:none}
.links a:hover{text-decoration:underline}
.kpis{
 display:grid;grid-template-columns:repeat(5,minmax(120px,1fr));
 gap:8px;margin-bottom:12px
}
.kpi{
 background:var(--panel);border:1px solid var(--line);
 border-radius:10px;padding:9px 12px
}
.kpi .l{
 font-size:11px;color:var(--mut);
 text-transform:uppercase;letter-spacing:.4px
}
.kpi .v{
 font-size:17px;font-weight:700;
 font-variant-numeric:tabular-nums;margin-top:2px
}
.kpi.alert .v{color:var(--warn)}
.bar{
 display:flex;gap:8px;flex-wrap:wrap;margin-bottom:10px;
 align-items:center;background:var(--panel);padding:10px;
 border-radius:10px;border:1px solid var(--line)
}
input,button,select{
 height:34px;border-radius:8px;border:1px solid var(--line);
 background:var(--panel2);color:var(--txt);padding:0 11px;
 font:600 12.5px/1 "Poppins",system-ui,sans-serif
}
input,select{font-weight:500}
input:focus,select:focus{outline:none;border-color:#3b82f6}
button{
 display:inline-flex;align-items:center;gap:6px;
 cursor:pointer;transition:filter .15s,transform .05s,opacity .15s
}
button svg{
 width:14px;height:14px;flex:0 0 auto;
 stroke:currentColor;fill:none;stroke-width:2.2;
 stroke-linecap:round;stroke-linejoin:round
}
button:hover{filter:brightness(1.1)}
button:active{transform:translateY(1px)}
button.is-active{
 opacity:1;filter:none;
 box-shadow:inset 0 0 0 2px rgba(255,255,255,.35);
 transform:none
}
button.is-busy{opacity:.5;pointer-events:none}
.btn-start{background:#16a34a;border-color:#22c55e;color:#fff}
.btn-stop{background:#2563eb;border-color:#3b82f6;color:#fff}
.btn-once{background:#ea580c;border-color:#f97316;color:#fff}
.btn-clear{background:#dc2626;border-color:#ef4444;color:#fff}
.btn-export{background:#475569;border-color:#64748b;color:#fff}
.btn-alarm{background:#b45309;border-color:#f59e0b;color:#fff}
.btn-csv{background:#0f766e;border-color:#14b8a6;color:#fff}
.btn-sm{height:26px;padding:0 8px;font-size:11px}
.similar-market-picker{margin:10px 0;padding:10px;border:1px solid var(--line);border-radius:9px;background:var(--panel)}
.similar-market-title{font-size:12px;font-weight:700;margin-bottom:8px;color:var(--txt)}
.similar-market-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(76px,1fr));gap:6px}
.similar-market-option{display:flex;align-items:center;gap:6px;padding:6px 8px;border:1px solid var(--line);border-radius:7px;background:var(--panel2);font-size:11.5px;cursor:pointer}
.similar-market-option input{width:14px;height:14px;margin:0;accent-color:#3987ff}
.similar-market-option:has(input:checked){border-color:#3987ff;background:rgba(57,135,255,.12)}

.botex-auto-panel{margin:12px 0;padding:12px;border:1px solid #2563eb;border-radius:10px;background:linear-gradient(135deg,rgba(37,99,235,.12),rgba(15,23,42,.35))}
.botex-auto-head{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap}
.botex-auto-title{font-size:13px;font-weight:800;color:#dbeafe}
.botex-auto-status{font-size:11px;color:var(--mut);margin-top:7px}
.botex-auto-results{display:grid;grid-template-columns:repeat(auto-fit,minmax(320px,1fr));gap:10px;margin-top:12px}
.botex-result-card{min-width:0;padding:11px;border:1px solid var(--line);border-radius:9px;background:var(--panel)}
.botex-result-card h5{margin:0 0 8px;font-size:12px;color:#bfdbfe}
.botex-result-card .botex-counts{display:flex;gap:6px;flex-wrap:wrap;margin:7px 0}
.botex-result-card .botex-count{padding:5px 7px;border-radius:6px;background:var(--panel2);font-size:10.5px}
.botex-result-card .botex-count b{display:block;font-size:14px;color:#e2e8f0}
.botex-result-card .botex-markets{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:6px;margin:8px 0}
.botex-result-card .botex-market{padding:6px;border-radius:6px;background:var(--panel2);font-size:10.5px}
.botex-result-card .botex-market b{display:block;font-size:13px}
.botex-result-card .botex-matches{max-height:260px;overflow:auto;margin-top:8px}
.botex-result-card .botex-matches table{width:100%;font-size:10px}
.botex-result-card .botex-error{color:#fca5a5}
.botex-run{background:#1d4ed8;border-color:#3b82f6;color:#fff;font-weight:800;height:38px;padding:0 16px}
.botex-run:disabled{opacity:.55;cursor:wait}

.chk{
 display:flex;gap:6px;align-items:center;padding:0 10px;
 height:34px;border:1px solid var(--line);
 border-radius:8px;background:var(--panel2);
 cursor:pointer;user-select:none;font-size:12px
}
.chk input{height:auto}
pre{
 margin:0 0 10px;background:var(--panel);padding:9px 12px;
 border-radius:8px;border:1px solid var(--line);color:#cbd5e1;
 font:11.5px/1.45 "Poppins",monospace;
 max-height:70px;overflow:auto;font-variant-numeric:tabular-nums
}
.layout{
 display:block;width:100%
}
.tw{
 overflow:auto;max-height:65vh;width:100%;border:1px solid var(--line);
 border-radius:10px;background:var(--panel);min-width:0
}
table{
 border-collapse:separate;border-spacing:0;font-size:11.5px;
 white-space:nowrap;font-variant-numeric:tabular-nums;width:max-content
}
th,td{
 border-right:1px solid #1e283b;border-bottom:1px solid #1e283b;
 padding:5px 7px;text-align:center
}
thead th{
 position:sticky;top:0;z-index:4;
 background:#141b2b;color:#cbd5e1;font-weight:600
}
thead tr:nth-child(2) th{top:27px;background:#0f1420;color:var(--mut)}
thead tr:nth-child(3) th{
 top:54px;background:#0b1019;color:#64748b;
 font-size:10.5px;font-weight:500
}
td.m{text-align:left;background:var(--panel)}
.c0{position:sticky;left:0;min-width:88px;background:var(--panel)!important}
.c1{position:sticky;left:88px;min-width:58px;background:var(--panel)!important}
.c2{position:sticky;left:146px;min-width:175px;background:var(--panel)!important}
.c3{position:sticky;left:321px;min-width:140px;background:var(--panel)!important}
.c4{position:sticky;left:461px;min-width:140px;background:var(--panel)!important}
.c5{
 position:sticky;left:601px;min-width:60px;background:#161c2b!important;
 text-align:center!important
}
.c6{
 position:sticky;left:661px;min-width:48px;background:#182235!important;
 border-right:2px solid #334155!important;text-align:center!important;
 font-weight:700;color:#38bdf8
}
thead .c0,thead .c1,thead .c2,thead .c3,thead .c4,thead .c5,thead .c6{
 z-index:6;background:#131a29!important
}
thead tr:nth-child(2) .c0,thead tr:nth-child(2) .c1,
thead tr:nth-child(2) .c2,thead tr:nth-child(2) .c3,
thead tr:nth-child(2) .c4,thead tr:nth-child(2) .c5,thead tr:nth-child(2) .c6{
 z-index:6;background:#0e131e!important
}
thead tr:nth-child(3) .c0,thead tr:nth-child(3) .c1,
thead tr:nth-child(3) .c2,thead tr:nth-child(3) .c3,
thead tr:nth-child(3) .c4,thead tr:nth-child(3) .c5,thead tr:nth-child(3) .c6{
 z-index:6;background:#0b1019!important
}
tbody .c0,tbody .c1,tbody .c2,
tbody .c3,tbody .c4,tbody .c5,tbody .c6{z-index:2}
tbody tr{cursor:pointer}
tbody tr:hover td{background:#182235!important}
tbody tr.ended{opacity:.56}
tbody tr.ended td{background:#0d1017!important}
tbody tr.selected td{
 background:#172554!important;color:var(--sel-txt);
 border-bottom-color:#3b82f6
}
tbody tr.selected .c0,tbody tr.selected .c1,
tbody tr.selected .c2,tbody tr.selected .c3,
tbody tr.selected .c4,tbody tr.selected .c5{
 background:#1e3a8a!important
}
tbody tr.has-alarm .c0{
 border-left:3px solid var(--warn)
}
.sk{font-weight:700;color:#fbbf24;background:rgba(245,158,11,.09)}
.sk-chg{background:rgba(245,158,11,.26)!important;color:#fde68a!important}
.dk{color:#ef4444;font-weight:700;background:rgba(239,68,68,.09)}
.dk-live-mark{
 display:inline-block;animation:dk-live-blink 1s steps(2,start) infinite
}
@keyframes dk-live-blink{
 to{visibility:hidden}
}
@media(prefers-reduced-motion:reduce){
 .dk-live-mark{animation:none}
}
.up{color:var(--up);background:rgba(52,211,153,.14);font-weight:600}
.dn{color:var(--dn);background:rgba(248,113,113,.15);font-weight:600}
.grp-a{background:#162238!important;color:#93c5fd!important}
.grp-b{background:#152529!important;color:#6ee7b7!important}
.overlay{
 position:fixed;inset:0;background:rgba(0,0,0,.65);z-index:50;
 display:none;align-items:center;justify-content:center
}
.overlay.open{display:flex}
.modal{
 background:var(--panel);border:1px solid var(--line);border-radius:12px;
 padding:18px;min-width:340px;max-width:92vw;max-height:80vh;overflow:auto
}
.modal h3{margin:0 0 12px;font-size:15px}
.modal label{display:block;font-size:11.5px;color:var(--mut);margin:8px 0 4px}
.modal input,.modal select{width:100%}
.modal .row{display:flex;gap:8px;margin-top:12px}
.alarm-list{list-style:none;padding:0;margin:0}
.alarm-list li{
 display:flex;justify-content:space-between;align-items:center;
 padding:6px 8px;border:1px solid var(--line);border-radius:6px;
 margin-bottom:6px;font-size:12px
}
.toast{
 position:fixed;bottom:16px;right:16px;z-index:60;
 display:flex;flex-direction:column;gap:8px;max-width:360px
}
.toast .item{
 background:#1f2937;border:1px solid var(--warn);border-left:4px solid var(--warn);
 border-radius:8px;padding:10px 12px;font-size:12.5px;
 box-shadow:0 4px 14px rgba(0,0,0,.4);animation:slideIn .25s ease
}
@keyframes slideIn{from{transform:translateX(20px);opacity:0}to{transform:none;opacity:1}}
.detail{
 width:100%;background:var(--panel);
 border:1px solid var(--line);border-radius:10px;padding:14px;
 max-height:none;overflow:visible;display:none;margin-top:12px
}
.detail.open{display:block}
.detail h4{margin:0 0 8px;font-size:13px}
.detail .meta{font-size:11.5px;color:var(--mut);margin-bottom:8px;line-height:1.5}
.detail-tabs{display:flex;gap:6px;margin:8px 0}
.detail-tabs button{flex:1;justify-content:center;font-size:11px}
.detail-tabs button.active{background:#1d4ed8;border-color:#3b82f6;color:#fff}
.similar-controls{display:grid;grid-template-columns:1fr 1fr;gap:6px;margin:8px 0}
.similar-controls select{width:100%;min-width:0;height:30px;font-size:11px}
.similar-controls button{grid-column:1/-1;justify-content:center}
.similar-note{font-size:10.5px;color:var(--mut);line-height:1.5;margin:6px 0}
.similar-summary{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:6px;margin:8px 0}
.similar-probability-wrap{margin:10px 0}
.similar-probability-heading{font-size:11px;font-weight:700;margin:0 0 6px;color:#dbe7fa}
.similar-probabilities{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:6px}
.similar-prob-card{background:#0b1019;border:1px solid var(--line);border-radius:8px;padding:8px;min-width:0}
.similar-prob-card-title{font-size:11px;font-weight:700;margin-bottom:7px;color:#dbe7fa}
.similar-prob-options{display:grid;grid-template-columns:1fr;gap:7px}
.similar-prob-option{display:grid;grid-template-columns:34px minmax(0,1fr) auto;grid-template-rows:auto 5px;align-items:center;column-gap:8px;row-gap:5px;background:#121a27;border-radius:6px;padding:7px}
.similar-prob-option-label{font-size:10px;font-weight:700;color:#dbe7fa}
.similar-prob-option b{font-size:12px;font-variant-numeric:tabular-nums;text-align:right}
.similar-prob-option small{font-size:9px;color:var(--mut);white-space:nowrap;text-align:right}
.similar-prob-track{grid-column:1/-1;height:5px;border-radius:99px;background:#273244;overflow:hidden}
.similar-prob-fill{display:block;height:100%;width:0;border-radius:99px;transition:width .25s ease}
.similar-prob-fill.color-green{background:#22c55e}
.similar-prob-fill.color-yellow{background:#eab308}
.similar-prob-fill.color-red{background:#ef4444}
.similar-prob-fill.color-blue{background:#3b82f6}
.similar-prob-fill.color-orange{background:#f97316}
@media(min-width:900px){.similar-probabilities{grid-template-columns:repeat(3,minmax(0,1fr))}}

.similar-stat{background:#0b1019;border:1px solid var(--line);border-radius:7px;padding:7px}
.similar-stat b{display:block;font-size:15px}
.similar-stat span{font-size:10px;color:var(--mut)}
.similar-stat small{display:block;margin-top:4px;font-size:9px;color:var(--mut);line-height:1.35}
.similar-results{overflow:auto;max-width:100%}
.similar-results table{min-width:560px}
.similar-results .exact{color:#34d399}
.similar-results .approx{color:#fbbf24}
.detail .market-select{
 width:100%;margin-bottom:8px;height:30px;font-size:12px
}
.spark{
 background:#0b1019;border:1px solid var(--line);border-radius:8px;
 padding:6px;margin-bottom:8px
}
.spark svg{display:block;width:100%;height:80px}
.spark .lbl{
 font-size:10.5px;color:var(--mut);display:flex;justify-content:space-between;
 margin-top:4px
}
.detail .close{
 float:right;background:transparent;border:none;color:var(--mut);
 font-size:16px;cursor:pointer;padding:0 4px;height:auto
}
.detail table{width:100%;font-size:11px}
.detail table th,.detail table td{padding:3px 5px}
@media(max-width:1100px){
 .layout{display:block}
 .detail{width:100%}
}
@media(max-width:700px){
 body{padding:8px}
 .kpis{grid-template-columns:repeat(2,minmax(100px,1fr))}
}
</style>
</head>

<body>
<div class="top">
 <div class="title"><span class="dot"></span><h2>EXOR|CANORAN</h2></div>
 <div class="links">
  <a href="/download">JSON indir</a>
  <a href="#" id="downloadHourlyXlsx" onclick="downloadHourlyArchive(event)">Saatlik Excel indir</a>
  <a href="#" id="downloadCsvLink" onclick="downloadCsv(event)">CSV indir</a>
  <a href="/stats" target="_blank">İstatistik</a>
  <a href="/debug" target="_blank">Debug</a>
  <span id="wsStatus" style="color:#8fa0bc;font-size:11px">WS: durduruldu</span>
  <span id="minuteStatus" style="color:#8fa0bc;font-size:11px" title="Aktif maçların dakika kaynağı">DK: -</span>
   <span id="sseStatus" style="color:#8fa0bc;font-size:11px">SSE: bağlanıyor…</span>
 </div>
</div>

<div class="kpis">
 <div class="kpi"><div class="l">Canlı Maç</div><div class="v" id="kLive">0</div></div>
 <div class="kpi"><div class="l">Gizlenen (Biten)</div><div class="v" id="kEnded">0</div></div>
 <div class="kpi"><div class="l">Gol Değişimi</div><div class="v" id="kGoal">0</div></div>
 <div class="kpi"><div class="l">Toplam Satır</div><div class="v" id="kTotal">0</div></div>
 <div class="kpi alert"><div class="l">Alarm</div><div class="v" id="kAlarm">0</div></div>
</div>

<div class="bar">
 <button id="toggleStart" class="btn-start" onclick="ctrl(LAST_DATA.running?'stop':'start')">
  <svg viewBox="0 0 24 24"><polygon points="6 4 20 12 6 20 6 4" fill="currentColor" stroke="none"/></svg>
  BAŞLAT
 </button>
 <button class="btn-once" onclick="ctrl('once')">
  <svg viewBox="0 0 24 24"><path d="M12 4v12"/><path d="m7 11 5 5 5-5"/><path d="M5 20h14"/></svg>
  Şimdi Çek
 </button>
 <button class="btn-clear" onclick="ctrl('clear')">
  <svg viewBox="0 0 24 24"><path d="M21 12a9 9 0 1 1-2.64-6.36"/><path d="M21 3v6h-6"/></svg>
  Sıfırla
 </button>
 <button class="btn-export" onclick="ctrl('export')">Excel Oluştur</button>
 <button class="btn-alarm" onclick="openAlarmModal()">Alarm Kur</button>
 <button class="btn-csv" onclick="downloadCsv(event)">CSV İndir</button>

 <input id="sec" type="number" value="50" min="5" max="300" style="width:72px" title="Zamanlayıcı (sn)">
 <input id="q" placeholder="Takım veya lig ara..." oninput="onSearchInput()" style="width:185px">

 <label class="chk">Başlangıç <input id="archiveFrom" type="datetime-local" title="Başlangıç tarih ve saati" onchange="persistFiltersToUrl(true)"></label>
 <label class="chk">Bitiş <input id="archiveTo" type="datetime-local" title="Bitiş tarih ve saati" onchange="persistFiltersToUrl()"></label>
 <label class="chk"><input id="hideEnded" type="checkbox" checked onchange="onFilterChange(true)"> Bitenleri Gizle</label>
 <label class="chk"><input id="onlyGoal" type="checkbox" onchange="onFilterChange(true)"> Sadece Gol Olan</label>
 <label class="chk"><input id="soundOn" type="checkbox" checked> Ses</label>
</div>

<pre id="log">Bağlanıyor...</pre>

<div class="layout">
 <div class="tw">
  <table id="tbl"><thead></thead><tbody></tbody></table>
 </div>
</div>
<div class="detail" id="detailPanel">
  <button class="close" onclick="closeDetail()">×</button>
  <h4 id="detailTitle">Maç Detayı</h4>
  <div class="meta" id="detailMeta"></div>
  <div class="detail-tabs">
   <button id="detailHistoryTab" class="active" onclick="setDetailTab('history')">DAKİKA GEÇMİŞİ</button>
   <button id="detailSimilarTab" onclick="setDetailTab('similar')">BENZER MAÇLAR</button>
  </div>
  <div id="detailHistoryView">
  <select class="market-select" id="detailMarket" onchange="renderDetail()">
   <option value="MS1">MS1</option>
   <option value="MSX">MSX</option>
   <option value="MS2">MS2</option>
   <option value="KGV">KGV</option>
   <option value="KGY">KGY</option>
   <option value="0,5A">0,5A</option>
   <option value="0,5Ü">0,5Ü</option>
   <option value="1,5A">1,5A</option>
   <option value="1,5Ü">1,5Ü</option>
   <option value="2,5A">2,5A</option>
   <option value="2,5Ü">2,5Ü</option>
   <option value="3,5A">3,5A</option>
   <option value="3,5Ü">3,5Ü</option>
  </select>
  <div class="spark" id="sparkBox"></div>
  <div id="detailTable"></div>
  </div>
  <div id="detailSimilarView" hidden>
   <div class="similar-note">Yalnızca CANORAN SQLite arşivindeki aynı dakika ve benzer canlı oran kayıtları karşılaştırılır. Tamamlanma durumu doğrulanmış maçlar kullanılır.</div>
   <section class="botex-auto-panel">
    <div class="botex-auto-head">
     <div>
      <div class="botex-auto-title">BOT-EX · OTOMATİK ÇOKLU ANALİZ</div>
      <div class="similar-note">13 marketin tamamı · 5 tolerans · tam dakika ve otomatik ±5 dakika</div>
     </div>
     <button class="botex-run" id="botExAutoRun" onclick="runBotExAutoAnalysis()">BOT-EX ANALİZ ET</button>
    </div>
    <div class="botex-auto-status" id="botExAutoStatus">Yalnızca seçili maç ve CANORAN SQLite tarihsel arşivi kullanılır. Analiz ayarı gerekmez.</div>
    <div class="botex-auto-results" id="botExAutoOutput"></div>
   </section>
   <div class="similar-controls">
    <select id="similarMinute" aria-label="Karşılaştırma dakikası"></select>
    <input id="similarMinMinute" type="number" min="1" max="130" step="1" placeholder="Min DK" aria-label="Arama minimum dakikası">
    <input id="similarMaxMinute" type="number" min="1" max="130" step="1" placeholder="Max DK" aria-label="Arama maksimum dakikası">
    <select id="similarTolerance" aria-label="Oran toleransı">
     <option value="0.01">±0,01 tolerans</option>
     <option value="0.03">±0,03 tolerans</option>
     <option value="0.05" selected>±0,05 tolerans</option>
     <option value="0.10">±0,10 tolerans</option>
     <option value="0.20">±0,20 tolerans</option>
    </select>
    <button class="btn-csv" id="similarRun" onclick="runSimilarMatches()">BENZER MAÇLARI BUL</button>
   </div>
   <div class="similar-market-picker">
    <div class="similar-market-title">Karşılaştırılacak marketleri seç</div>
    <div class="similar-market-grid">
     <label class="similar-market-option"><input type="checkbox" class="similarMarket" value="MS1"><span>MS1</span></label><label class="similar-market-option"><input type="checkbox" class="similarMarket" value="MSX"><span>MSX</span></label><label class="similar-market-option"><input type="checkbox" class="similarMarket" value="MS2"><span>MS2</span></label><label class="similar-market-option"><input type="checkbox" class="similarMarket" value="KGV"><span>KGV</span></label><label class="similar-market-option"><input type="checkbox" class="similarMarket" value="KGY"><span>KGY</span></label><label class="similar-market-option"><input type="checkbox" class="similarMarket" value="0,5A"><span>0,5A</span></label><label class="similar-market-option"><input type="checkbox" class="similarMarket" value="0,5Ü"><span>0,5Ü</span></label><label class="similar-market-option"><input type="checkbox" class="similarMarket" value="1,5A"><span>1,5A</span></label><label class="similar-market-option"><input type="checkbox" class="similarMarket" value="1,5Ü"><span>1,5Ü</span></label><label class="similar-market-option"><input type="checkbox" class="similarMarket" value="2,5A"><span>2,5A</span></label><label class="similar-market-option"><input type="checkbox" class="similarMarket" value="2,5Ü"><span>2,5Ü</span></label><label class="similar-market-option"><input type="checkbox" class="similarMarket" value="3,5A"><span>3,5A</span></label><label class="similar-market-option"><input type="checkbox" class="similarMarket" value="3,5Ü"><span>3,5Ü</span></label>
    </div>
   </div>
   <div class="similar-note" style="margin-top:10px"><b>Tam dakika analizi</b></div>
   <div id="similarOutput" class="similar-note">Marketleri ve dakikayı seçip arama başlat.</div>
   <div class="similar-note" style="margin-top:14px"><b>Elle girilen dakika aralığı analizi</b></div>
   <div id="similarRangeOutput" class="similar-note">Min DK ve Max DK değerlerini elle girip arama başlat.</div>
  </div>
 </div>

<div class="overlay" id="alarmOverlay">
 <div class="modal">
  <h3>Alarm Kur</h3>
  <label>Alarm Tipi</label>
  <select id="alarmType" onchange="toggleAlarmType()">
   <option value="threshold">Eşik (oran &gt; / &lt; değer)</option>
   <option value="movement">Hareket (% değişim)</option>
   <option value="goal">Gol değişimi</option>
  </select>
  <label>Maç (opsiyonel — boşsa tüm maçlar)</label>
  <input id="alarmMatch" placeholder="Örn: Sassuolo">
  <div id="alarmMarketFields">
   <label>Market</label>
   <select id="alarmMarket">
    <option value="MS1">MS1</option><option value="MSX">MSX</option><option value="MS2">MS2</option>
    <option value="KGV">KGV</option><option value="KGY">KGY</option>
    <option value="0,5A">0,5A</option><option value="0,5Ü">0,5Ü</option>
    <option value="1,5A">1,5A</option><option value="1,5Ü">1,5Ü</option>
    <option value="2,5A">2,5A</option><option value="2,5Ü">2,5Ü</option>
    <option value="3,5A">3,5A</option><option value="3,5Ü">3,5Ü</option>
   </select>
  </div>
  <div id="alarmThresholdFields">
   <label>Koşul</label>
   <select id="alarmOp"><option value=">">Oran &gt; değer</option><option value="<">Oran &lt; değer</option></select>
   <label>Değer</label>
   <input id="alarmValue" type="number" min="0.01" step="0.01" value="2.50">
  </div>
  <div id="alarmMovementFields" hidden>
   <label>Değişim yüzdesi (%)</label>
   <input id="alarmPctChange" type="number" min="0.01" max="1000" step="0.1" value="10">
   <label>Zaman penceresi (dakika)</label>
   <input id="alarmWindow" type="number" min="1" max="1440" step="1" value="5">
   <label>Yön</label>
   <select id="alarmDirection"><option value="down">Düşüş</option><option value="up">Yükseliş</option></select>
  </div>
  <div class="row">
   <button class="btn-start" style="flex:1" onclick="createAlarm()">Kaydet</button>
   <button class="btn-export" style="flex:1" onclick="closeAlarmModal()">Kapat</button>
  </div>
  <h3 style="margin-top:18px">Aktif Alarmlar</h3>
  <ul class="alarm-list" id="alarmList"></ul>
 </div>
</div>

<div class="toast" id="toast"></div>

<script>
const COLS = ["SK","MS1","MSX","MS2","KGV","KGY","0,5A","0,5Ü","1,5A","1,5Ü","2,5A","2,5Ü","3,5A","3,5Ü"];

let LAST_DATA = {rows:[],log:'',running:false,alarms:{}};
let SELECTED_KEY = '';
let ACTIVE_CTRL = '';
let ALARMS = {};
const SEEN_ALARM_EVENT_IDS = new Set();
let ALARM_EVENTS_INITIALIZED = false;
let DETAIL_KEY = '';
let DETAIL_HISTORY_KEY = '';
let DETAIL_HISTORY = null;
let DETAIL_HISTORY_LOADING = false;
let DETAIL_HISTORY_ERROR = '';
let DETAIL_TAB = 'history';
let DETAIL_SIMILAR = null;
let DETAIL_SIMILAR_LOADING = false;
let DETAIL_SIMILAR_ERROR = '';
let DETAIL_SIMILAR_KEY = '';
let SSE_SOURCE = null;
let SSE_RECONNECT_TIMER = null;

const btnMap = {
 start:document.querySelector('#toggleStart'),
 once:document.querySelector('.btn-once'),
 clear:document.querySelector('.btn-clear'),
 export:document.querySelector('.btn-export')
};

const toNum = v => {
 const n = parseFloat(String(v||'').replace(',','.'));
 return Number.isFinite(n) ? n : null;
};

const rowKey = r => `${r.date||''}|${r.time||''}|${r.home||''}|${r.away||''}`;

function syncButtons(running){
 const toggle=btnMap.start;
 if(toggle){
  toggle.classList.toggle('btn-start',!running);
  toggle.classList.toggle('btn-stop',running);
  toggle.innerHTML=running
   ? '<svg viewBox="0 0 24 24"><rect x="6" y="4" width="4" height="16" fill="currentColor" stroke="none"/><rect x="14" y="4" width="4" height="16" fill="currentColor" stroke="none"/></svg> DUR'
   : '<svg viewBox="0 0 24 24"><polygon points="6 4 20 12 6 20 6 4" fill="currentColor" stroke="none"/></svg> BAŞLAT';
  toggle.classList.remove('is-active');
 }
 Object.entries(btnMap).forEach(([k,el])=>{
  if(!el||k==='start')return;
  el.classList.toggle('is-active',k===ACTIVE_CTRL);
 });
}

async function ctrl(act){
 const target=btnMap[act];
 if(target)target.classList.add('is-busy');
 ACTIVE_CTRL=act;
 try{
  const r=await fetch('/api/'+act,{
   method:'POST',
   headers:{'Content-Type':'application/json'},
   body:JSON.stringify({mode:'iddaa',url:'',interval:Number(sec.value)||50})
  });
  const data=await r.json();
  render(data);
  if(act==='export' && data.log && data.log.includes('Excel oluşturuldu')){
   window.location.href='/download-current-xlsx';
  }
 }catch(e){
  log.textContent='İstek hatası: '+e;
 }finally{
  if(target)target.classList.remove('is-busy');
 }
}

async function downloadHourlyArchive(event){
 event.preventDefault();
 const from=document.querySelector('#archiveFrom').value;
 const to=document.querySelector('#archiveTo').value;
 if(!from||!to){
  log.textContent='Hata: Saatlik Excel için başlangıç ve bitiş tarih/saatini birlikte seçmelisin.';
  return;
 }
 if(new Date(from)>new Date(to)){
  log.textContent='Hata: Başlangıç tarih/saat bitişten sonra olamaz.';
  return;
 }
 const params=new URLSearchParams();
 if(from)params.set('from',from);
 if(to)params.set('to',to);
 const link=document.querySelector('#downloadHourlyXlsx');
 link.style.pointerEvents='none';
 try{
  const response=await fetch('/download-xlsx?'+params.toString());
  if(!response.ok){
   log.textContent=await response.text();
   return;
  }
  const filteredRows=response.headers.get('X-EXOR-Export-Rows');
  const filterFrom=response.headers.get('X-EXOR-Filter-From');
  const filterTo=response.headers.get('X-EXOR-Filter-To');
  if(filteredRows===null||filterFrom!==from||filterTo!==to){
   log.textContent='Hata: Sunucu filtre aralığını doğrulayamadı; Excel indirilmedi.';
   return;
  }
  const blob=await response.blob();
  const url=URL.createObjectURL(blob);
  const a=document.createElement('a');
  a.href=url;
  a.download='exor-saatlik-arsiv.xlsx';
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
  log.textContent='Filtre uygulandı: '+from.replace('T',' ')+' – '+to.replace('T',' ')+' | Excel satırı: '+filteredRows;
 }catch(error){
  log.textContent='Excel indirme hatası: '+error;
 }finally{
  link.style.pointerEvents='';
 }
}

async function downloadCsv(event){
 if(event)event.preventDefault();
 const link=document.querySelector('#downloadCsvLink')||document.querySelector('.btn-csv');
 if(link)link.style.pointerEvents='none';
 try{
  const params=new URLSearchParams({
   q:(q.value||'').trim(),
   hide_ended:hideEnded.checked?'1':'0',
   only_goal:onlyGoal.checked?'1':'0'
  });
  const response=await fetch('/download-csv?'+params.toString());
  if(!response.ok){
   log.textContent=await response.text();
   return;
  }
  const rowCount=response.headers.get('X-EXOR-Export-Rows');
  const exportHideEnded=response.headers.get('X-EXOR-Filter-Hide-Ended');
  const exportOnlyGoal=response.headers.get('X-EXOR-Filter-Only-Goal');
  const exportQuery=response.headers.get('X-EXOR-Filter-Query');
  let decodedQuery='';
  try{decodedQuery=decodeURIComponent(exportQuery||'');}catch(e){}
  if(rowCount===null||exportHideEnded!==(hideEnded.checked?'1':'0')||exportOnlyGoal!==(onlyGoal.checked?'1':'0')||decodedQuery!==(q.value||'').trim()){
   log.textContent='Hata: Sunucu CSV filtrelerini doğrulayamadı; dosya indirilmedi.';
   return;
  }
  const blob=await response.blob();
  const url=URL.createObjectURL(blob);
  const a=document.createElement('a');
  a.href=url;
  a.download='exor-dk-matris.csv';
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
  log.textContent='CSV indirildi. Filtrelenmiş maç: '+rowCount;
 }catch(error){
  log.textContent='CSV indirme hatası: '+error;
 }finally{
  if(link)link.style.pointerEvents='';
 }
}

function restoreFiltersFromUrl(){
 const params=new URLSearchParams(window.location.search);
 const search=params.get('q');
 if(search!==null)q.value=search;
 const hide=params.get('hideEnded');
 if(hide!==null)hideEnded.checked=hide!=='0';
 const goals=params.get('onlyGoal');
 if(goals!==null)onlyGoal.checked=goals==='1';
 const from=params.get('from');
 const to=params.get('to');
 if(from!==null)document.querySelector('#archiveFrom').value=from;
 if(to!==null)document.querySelector('#archiveTo').value=to;
}

function persistFiltersToUrl(pushHistory=false){
 const params=new URLSearchParams();
 const search=(q.value||'').trim();
 if(search)params.set('q',search);
 params.set('hideEnded',hideEnded.checked?'1':'0');
 params.set('onlyGoal',onlyGoal.checked?'1':'0');
 const from=document.querySelector('#archiveFrom').value;
 const to=document.querySelector('#archiveTo').value;
 if(from)params.set('from',from);
 if(to)params.set('to',to);
 const query=params.toString();
 const nextUrl=window.location.pathname+(query?'?'+query:'')+window.location.hash;
 const method=pushHistory?'pushState':'replaceState';
 window.history[method]({exorFilters:true},'',nextUrl);
}

function onSearchInput(){
 persistFiltersToUrl(false);
 render(LAST_DATA);
}

function onFilterChange(pushHistory=false){
 persistFiltersToUrl(pushHistory);
 render(LAST_DATA);
}

window.addEventListener('popstate',()=>{
 restoreFiltersFromUrl();
 render(LAST_DATA);
});

function hasGoalChange(r){
 const vals=Object.keys(r.dk||{})
  .sort((a,b)=>{
   const parse=x=>x==='PEN.'?999999:(Number(String(x).split('+')[0])*100+Number(String(x).split('+')[1]||0));
   return parse(a)-parse(b);
  })
  .map(k=>(r.dk[k]||{}).SK)
  .filter(Boolean);
 return new Set(vals).size>1;
}

function esc(v){
 return String(v??'').replace(/[&<>"']/g,c=>({
  '&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'
 }[c]));
}

function matchHasAlarm(r){
 const key=rowKey(r);
 for(const a of Object.values(ALARMS)){
  if(a.match && !key.toLowerCase().includes(a.match.toLowerCase()))continue;
  return true;
 }
 return false;
}

function render(d){
 LAST_DATA=d||{rows:[],log:'',running:false};
 if(d&&d.alarms)ALARMS=d.alarms;
 syncButtons(Boolean(LAST_DATA.running));

 const allRows=LAST_DATA.rows||[];
 const liveCount=allRows.filter(r=>r.active).length;
 const endedCount=allRows.length-liveCount;
 const goalRows=allRows.filter(hasGoalChange);

 kLive.textContent=liveCount;
 kEnded.textContent=endedCount;
 kGoal.textContent=goalRows.length;
 kTotal.textContent=allRows.length;
 kAlarm.textContent=Object.keys(ALARMS).length;
 log.textContent=LAST_DATA.log||'';
 const ws=LAST_DATA.ws_status||{};
 const wsEl=document.querySelector('#wsStatus');
 if(wsEl){
  const labels={stopped:'WS: durduruldu',starting:'WS: başlatılıyor',
   waiting_for_socket:'WS: soket bekleniyor',connected:'WS: bağlı',
   reconnecting:'WS: yeniden bağlanıyor',unavailable:'WS: Playwright yok'};
  wsEl.textContent=labels[ws.state]||'WS: '+(ws.state||'bilinmiyor');
  wsEl.style.color=ws.state==='connected'?'#34d399':
   ws.state==='reconnecting'?'#f59e0b':
   ws.state==='unavailable'?'#f87171':'#8fa0bc';
  wsEl.title=[
   ws.last_frame_at?'Son çerçeve: '+ws.last_frame_at:'',
   ws.last_score_at?'Son dakika verisi: '+ws.last_score_at:'',
   ws.last_error?'Son hata: '+ws.last_error:'',
   'Alınan çerçeve: '+(ws.frames_received||0),
   'currentScore kayıtları: '+(ws.score_frames||0)
  ].filter(Boolean).join(' | ');
 }

 const minuteDiagnostics=LAST_DATA.minute_diagnostics||[];
 const minuteStatusEl=document.querySelector('#minuteStatus');
 if(minuteStatusEl){
  const countStatus=status=>minuteDiagnostics.filter(item=>item.minute_status===status).length;
  const wsFresh=countStatus('ws_fresh');
  const rest=countStatus('rest');
  const stale=minuteDiagnostics.filter(item=>item.ws_reason==='stale').length;
  const missing=minuteDiagnostics.filter(item=>item.minute==null).length;
  minuteStatusEl.textContent='DK: WS '+wsFresh+'/'+minuteDiagnostics.length+' · REST '+rest+' · Eski '+stale+' · Boş '+missing;
  minuteStatusEl.style.color=missing?'#f59e0b':stale?'#f59e0b':'#34d399';
  minuteStatusEl.title=minuteDiagnostics.map(item=>{
   const age=item.ws_age_seconds==null?'yaş bilinmiyor':item.ws_age_seconds+' sn';
   return item.match+' ['+(item.event_id||'ID yok')+']: DK '+(item.minute??'—')+' · kaynak '+item.minute_source+' · WS '+item.ws_reason+' ('+age+')';
  }).join('\n')||'Aktif maç yok';
 }

 const needle=(q.value||'').trim().toLowerCase();

 const rows=allRows.filter(r=>{
  if(hideEnded.checked&&!r.active)return false;
  if(onlyGoal.checked&&!hasGoalChange(r))return false;
  if(needle&&!`${r.league||''} ${r.home||''} ${r.away||''}`.toLowerCase().includes(needle))return false;
  return true;
 });

 const slotTs={};
 rows.forEach(r=>Object.entries(r.dk||{}).forEach(([k,v])=>{
  if(v&&v.ts&&!slotTs[k])slotTs[k]=v.ts;
 }));
 const minuteKeys=Array.isArray(LAST_DATA.minute_keys)
  ? LAST_DATA.minute_keys.map(String)
  : [];

  let h1='<th colspan="7" class="c0">Ma\u00e7</th>';
  let h2='<th class="c0">Tarih</th><th class="c1">Saat</th><th class="c2">Lig</th><th class="c3">Ev</th><th class="c4">Dep</th><th class="c5">Skor</th><th class="c6">DK</th>';
  let h3='<th class="c0"></th><th class="c1"></th><th class="c2"></th><th class="c3"></th><th class="c4"></th><th class="c5"></th><th class="c6"></th>';

 minuteKeys.forEach((minuteKey,index)=>{
  const cls=index%2===0?'grp-a':'grp-b';
  const tsLbl=slotTs[minuteKey]||'';
  const label=minuteKey==='PEN.'?'PEN.':`DK${minuteKey}`;
  h1+=`<th class="${cls}" colspan="${COLS.length}">${label}</th>`;
  h3+=`<th class="${cls}" colspan="${COLS.length}">${esc(tsLbl)}</th>`;
  COLS.forEach(m=>h2+=`<th class="${cls}">${m}</th>`);
 });

 tbl.tHead.innerHTML=`<tr>${h1}</tr><tr>${h2}</tr><tr>${h3}</tr>`;

 tbl.tBodies[0].innerHTML=rows.map(r=>{
  const key=rowKey(r);
  const minuteText=r.minute==null?'':String(r.minute);
  const minuteCell=!minuteText?'':minuteText==='PEN.'
   ? 'PEN.'
   : r.active
    ? `<span>${esc(minuteText)}</span><span class="dk-live-mark">'</span>`
    : `${esc(minuteText)}'`;
  const meta=[r.date,r.time,r.league,r.home,r.away,r.last_score||''];
  let tds=meta.map((v,idx)=>`<td class="m c${idx}${idx===5?' sk':''}">${esc(v||'')}</td>`);
  tds.push(`<td class="m c6 dk">${minuteCell}</td>`);
  let prevSk='',prevOdd={};

  minuteKeys.forEach(minuteKey=>{
   const b=(r.dk||{})[minuteKey]||{};

   COLS.forEach(m=>{
    const val=b[m]||'';
    let cls='';

    if(m==='SK'){
     cls='sk'+(val&&prevSk&&val!==prevSk?' sk-chg':'');
     if(val)prevSk=val;
    }else if(m==='MIN'){
     cls='dk';
    }else{
     const cur=toNum(val),prev=prevOdd[m];
     if(cur!==null&&prev!==null){
      if(cur>prev)cls='up';
      else if(cur<prev)cls='dn';
     }
     if(cur!==null)prevOdd[m]=cur;
    }

    tds.push(`<td class="${cls}">${esc(val)}</td>`);
   });
  });

  const selCls=key===SELECTED_KEY?' selected':'';
  const alarmCls=matchHasAlarm(r)?' has-alarm':'';
  return `<tr data-key="${encodeURIComponent(key)}" class="${r.active?'':'ended'}${selCls}${alarmCls}">${tds.join('')}</tr>`;
 }).join('');

 if(DETAIL_KEY){
  const found=allRows.find(r=>rowKey(r)===DETAIL_KEY);
  if(found)renderDetail();
  else closeDetail();
 }
}

tbl.tBodies[0].addEventListener('click',ev=>{
 const tr=ev.target.closest('tr');
 if(!tr)return;
 SELECTED_KEY=decodeURIComponent(tr.dataset.key||'');
 tbl.tBodies[0].querySelectorAll('tr.selected').forEach(x=>x.classList.remove('selected'));
 tr.classList.add('selected');
 openDetail(SELECTED_KEY);
});

function openDetail(key){
 DETAIL_KEY=key;
 DETAIL_TAB='history';
 DETAIL_SIMILAR=null;
 DETAIL_SIMILAR_LOADING=false;
 DETAIL_SIMILAR_ERROR='';
 DETAIL_SIMILAR_KEY='';
 document.querySelector('#detailPanel').classList.add('open');
 renderDetail();
 setDetailTab('history');
 loadDetailHistory(key);
}
function closeDetail(){
 DETAIL_KEY='';
 DETAIL_HISTORY_KEY='';
 DETAIL_HISTORY=null;
 DETAIL_HISTORY_LOADING=false;
 DETAIL_HISTORY_ERROR='';
 DETAIL_SIMILAR=null;
 DETAIL_SIMILAR_LOADING=false;
 DETAIL_SIMILAR_ERROR='';
 DETAIL_SIMILAR_KEY='';
 document.querySelector('#detailPanel').classList.remove('open');
}
function setDetailTab(tab){
 DETAIL_TAB=tab==='similar'?'similar':'history';
 document.querySelector('#detailHistoryView').hidden=DETAIL_TAB!=='history';
 document.querySelector('#detailSimilarView').hidden=DETAIL_TAB!=='similar';
 document.querySelector('#detailHistoryTab').classList.toggle('active',DETAIL_TAB==='history');
 document.querySelector('#detailSimilarTab').classList.toggle('active',DETAIL_TAB==='similar');
 if(DETAIL_TAB==='similar')renderSimilarPanel();
}

const BOTEX_AUTO_MARKETS=['MS1','MSX','MS2','KGV','KGY','0,5A','0,5Ü','1,5A','1,5Ü','2,5A','2,5Ü','3,5A','3,5Ü'];
const BOTEX_AUTO_TOLERANCES=[0.01,0.03,0.05,0.10,0.20];

function renderBotExAutoResults(results){
 const output=document.querySelector('#botExAutoOutput');
 if(!output)return;
 output.innerHTML=results.map(item=>{
  const heading=(item.mode==='exact'?'TAM DAKİKA':'OTOMATİK ±5 DK')+' · ±'+String(item.tolerance).replace('.',',');
  if(item.error)return '<section class="botex-result-card"><h5>'+esc(heading)+'</h5><div class="botex-error">Analiz hatası: '+esc(item.error)+'</div></section>';
  const result=item.result||{}, summary=result.summary||{}, matches=result.matches||[];
  const probs=summary.historical_probabilities||{}, reliability=probs.sample_reliability||{};
  const counts=[
   ['Eşleşme',summary.count||0],['Tam',summary.exact_count||0],
   ['Yakın',summary.similar_count||0],['Örneklem',probs.sample_count||0]
  ].map(x=>'<div class="botex-count"><b>'+esc(x[1])+'</b>'+esc(x[0])+'</div>').join('');
  const marketCards=(probs.markets||[]).map(group=>
   '<div class="botex-market"><b>'+esc(group.label)+'</b>'+
   (group.options||[]).map(option=>'<div>'+esc(option.label)+': <strong>'+
    (option.pct===null||option.pct===undefined?'—':'%'+esc(option.pct))+
     '</strong> <small>('+esc(option.count)+'/'+esc(probs.sample_count||0)+') · %95 GA '+
     (option.ci95_low===null||option.ci95_low===undefined?'—':'%'+esc(option.ci95_low)+'–%'+esc(option.ci95_high))+
     '</small></div>').join('')+
   '</div>'
  ).join('');
  const goalStats=summary.next_goal_window_stats||{};
  const goalCards=[5,10,15].map(window=>{
   const stat=goalStats[window]||goalStats[String(window)]||{};
   return '<div class="botex-market"><b>Sonraki '+window+' dk gol</b>'+
    (stat.sample_count?esc(stat.goal_count)+'/'+esc(stat.sample_count)+' · %'+esc(stat.pct):'— · Veri yok')+
    '</div>';
  }).join('');
  const matchRows=matches.map(match=>'<tr><td>'+esc(match.date)+' '+esc(match.time)+'</td>'+
   '<td>'+esc(match.home)+' – '+esc(match.away)+'</td>'+
   '<td>'+esc(match.matched_minute||result.minute||'')+'</td>'+
   '<td>'+esc(match.minute_score)+'</td><td>'+esc(match.final_score)+'</td>'+
   '<td>%'+esc(match.odds_similarity_score??'—')+'</td><td>%'+esc(match.movement_similarity_score??'—')+'</td><td>%'+esc(match.similarity_score??'—')+'</td></tr>').join('');
  const sampleText=esc(reliability.label||'Değerlendirilemedi');
  return '<section class="botex-result-card"><h5>'+esc(heading)+'</h5>'+
   '<div class="similar-note">Hedef DK'+esc(result.minute||'—')+
   ' · Arşiv DK'+esc(result.min_minute)+'–DK'+esc(result.max_minute)+
   ' · Kullanılan market: '+esc((result.target_markets||0))+'/13</div>'+
   '<div class="botex-counts">'+counts+'</div>'+
   '<div class="similar-note">Örneklem güvenilirliği: <b>'+sampleText+'</b></div>'+
   '<div class="botex-markets">'+marketCards+goalCards+'</div>'+
   '<div class="similar-note">Tarihsel frekanslar gerçekleşmiş final skorlarından hesaplanır; tahmin veya garanti değildir. %95 Wilson güven aralıkları mevcut manuel analiz kartlarında ayrıntılı olarak gösterilir.</div>'+
   '<div class="botex-matches"><table><thead><tr><th>Tarih</th><th>Tarihsel maç</th><th>Eşleşen DK</th><th>DK skoru</th><th>Final</th><th>Oran puanı</th><th>Hareket puanı</th><th>Toplam puan</th></tr></thead>'+
   '<tbody>'+(matchRows||'<tr><td colspan="8">Bu koşullarda eşleşme bulunamadı.</td></tr>')+
   '</tbody></table></div></section>';
 }).join('');
}

async function runBotExAutoAnalysis(){
 const key=DETAIL_KEY;
 const minuteSelect=document.querySelector('#similarMinute');
 const minute=minuteSelect.options.length?minuteSelect.options[minuteSelect.options.length-1].value:'';
 const status=document.querySelector('#botExAutoStatus');
 const output=document.querySelector('#botExAutoOutput');
 const button=document.querySelector('#botExAutoRun');
 if(!key){status.textContent='Önce analiz edilecek maçı seç.';return;}
 const minuteMatch=String(minute||'').match(/^(\d+)(?:\+(\d+))?$/);
 if(!minuteMatch){status.textContent='Seçilen maç için geçerli dakika/oran kaydı bulunamadı.';return;}
 const targetMinute=Number(minuteMatch[1])+Number(minuteMatch[2]||0);
 if(!Number.isInteger(targetMinute)||targetMinute<1||targetMinute>130){status.textContent='Seçilen dakika aralık dışında.';return;}
 const minMinute=Math.max(1,targetMinute-5);
 const maxMinute=Math.min(130,targetMinute+5);
 const analyses=[];
 button.disabled=true;
 output.innerHTML='';
 try{
  const total=BOTEX_AUTO_TOLERANCES.length*2;
  let completed=0;
  for(const tolerance of BOTEX_AUTO_TOLERANCES){
   for(const mode of ['exact','range']){
    if(DETAIL_KEY!==key)return;
    completed++;
    status.textContent='Bot-Ex analiz ediyor… '+completed+'/'+total+
     ' · '+(mode==='exact'?'Tam dakika':'±5 dakika')+
     ' · ±'+String(tolerance).replace('.',',');
    const params=new URLSearchParams({
     key:key,minute:minute,tolerance:String(tolerance),
     markets:BOTEX_AUTO_MARKETS.join('|'),limit:'0'
    });
    if(mode==='range'){
     params.set('min_dk',String(minMinute));
     params.set('max_dk',String(maxMinute));
    }
    try{
     const response=await fetch('/api/similar-matches?'+params.toString());
     const payload=await response.json().catch(()=>({}));
     if(!response.ok)throw new Error(payload.error||('HTTP '+response.status));
     analyses.push({mode,tolerance,result:payload});
    }catch(error){
     analyses.push({mode,tolerance,error:String(error)});
    }
   }
   renderBotExAutoResults(analyses);
  }
  if(DETAIL_KEY===key){
   status.textContent='Analiz tamamlandı · '+analyses.length+'/'+total+
    ' tarama · 13 market · 5 tolerans · Tam dakika ve ±5 dakika.';
   renderBotExAutoResults(analyses);
  }
 }finally{
  button.disabled=false;
 }
}

async function runSimilarMatches(){
 const key=DETAIL_KEY;
 const minute=document.querySelector('#similarMinute').value;
 const minMinuteRaw=document.querySelector('#similarMinMinute').value.trim();
 const maxMinuteRaw=document.querySelector('#similarMaxMinute').value.trim();
 const tolerance=document.querySelector('#similarTolerance').value;
 const output=document.querySelector('#similarOutput');
 const rangeOutput=document.querySelector('#similarRangeOutput');
 const markets=Array.from(document.querySelectorAll('.similarMarket:checked')).map(el=>el.value);
 if(!key||!minute){output.textContent='Karşılaştırılabilir dakika kaydı bulunamadı.';return;}
 if(!markets.length){output.textContent='Karşılaştırma için en az bir market seç.';return;}
 const hasMin=minMinuteRaw!=='',hasMax=maxMinuteRaw!=='';
 let rangeMessage='';
 let rangeParams=null;
 if(hasMin!==hasMax){
  rangeMessage='Aralık analizi için Min DK ve Max DK alanlarının ikisini de doldur.';
 }else if(hasMin&&hasMax){
  const minMinute=Number(minMinuteRaw),maxMinute=Number(maxMinuteRaw);
  if(!Number.isInteger(minMinute)||!Number.isInteger(maxMinute)||minMinute<1||maxMinute>130||minMinute>maxMinute){
   rangeMessage='Geçersiz aralık. Min DK ve Max DK 1–130 arasında tam sayı olmalı; Min DK, Max DK değerini aşamaz.';
  }else{
   rangeParams={min_dk:String(minMinute),max_dk:String(maxMinute)};
  }
 }else{
  rangeMessage='Dakika aralığı analizi için Min DK ve Max DK alanlarını elle doldur.';
 }
 DETAIL_SIMILAR=null;DETAIL_SIMILAR_ERROR='';DETAIL_SIMILAR_LOADING=true;DETAIL_SIMILAR_KEY=key;
 renderSimilarPanel();
 try{
  const base={key:key,minute:minute,tolerance:tolerance,markets:markets.join('|')};
  const exactParams=new URLSearchParams(base);
  const requests=[fetch('/api/similar-matches?'+exactParams.toString())];
  if(rangeParams){
   const rangeQuery=new URLSearchParams({...base,...rangeParams});
   requests.push(fetch('/api/similar-matches?'+rangeQuery.toString()));
  }
  const responses=await Promise.all(requests);
  const payloads=await Promise.all(responses.map(response=>response.json().catch(()=>({}))));
  if(!responses[0].ok)throw new Error(payloads[0].error||('Tam dakika HTTP '+responses[0].status));
  if(rangeParams&&!responses[1].ok)throw new Error(payloads[1].error||('Aralık analizi HTTP '+responses[1].status));
  if(DETAIL_KEY!==key)return;
  DETAIL_SIMILAR={exact:payloads[0],range:rangeParams?payloads[1]:null,rangeMessage:rangeMessage};
 }catch(error){
  if(DETAIL_KEY!==key)return;
  DETAIL_SIMILAR_ERROR=String(error);
 }finally{
  if(DETAIL_KEY===key){DETAIL_SIMILAR_LOADING=false;renderSimilarPanel();}
 }
}

function renderSimilarPanel(){
 const output=document.querySelector('#similarOutput');
 const rangeOutput=document.querySelector('#similarRangeOutput');
 if(!output||!rangeOutput)return;
 if(DETAIL_SIMILAR_LOADING){
  output.textContent='Tam dakika analizi çalışıyor...';
  rangeOutput.textContent='Girilen dakika aralığı CANORAN arşivinde taranıyor...';
  return;
 }
 if(DETAIL_SIMILAR_ERROR){
  output.textContent='Analiz hatası: '+DETAIL_SIMILAR_ERROR;
  rangeOutput.textContent='Analiz tamamlanamadı.';
  return;
 }
 const data=DETAIL_SIMILAR_KEY===DETAIL_KEY?DETAIL_SIMILAR:null;
 if(!data){output.textContent='Marketleri ve dakikayı seçip arama başlat.';rangeOutput.textContent='Min DK ve Max DK değerlerini elle girip arama başlat.';return;}
 const renderResult=(container,result,isRange)=>{
  const summary=result.summary||{}, outcomes=summary.outcomes||{}, matches=result.matches||[];
  const goalAfterSample=Number(summary.goal_after_sample_count||0);
  const goalAfterCount=Number(summary.goal_after_count||0);
  const goalAfterValue=goalAfterSample>0
   ?goalAfterCount+'/'+goalAfterSample+' · %'+summary.goal_after_pct
   :'— · Veri yok';
  const cards=[
   ['Eşleşme',summary.count||0],['Tam eşleşme',summary.exact_count||0],
   ['Yakın eşleşme',summary.similar_count||0],
   ['Sonraki dakikalarda gol',goalAfterValue],
   ['MS 1',outcomes['1']||0],['MS X',outcomes.X||0],['MS 2',outcomes['2']||0]
  ];
  const stats=cards.map(item=>'<div class="similar-stat"><b>'+esc(item[1])+'</b><span>'+esc(item[0])+'</span></div>').join('');
  const nextGoalWindowStats=summary.next_goal_window_stats||{};
  const nextGoalCards=[5,10,15].map(window=>{
   const item=nextGoalWindowStats[window]||nextGoalWindowStats[String(window)]||{};
   const value=item.sample_count
    ?item.goal_count+'/'+item.sample_count+' · %'+item.pct
    :'— · Veri yok';
   const interval=item.ci95_low===null||item.ci95_low===undefined
    ?'GA: veri yok'
    :'%95 GA: %'+esc(item.ci95_low)+'–%'+esc(item.ci95_high);
   const reliability=item.sample_reliability||{label:'Değerlendirilemedi'};
   return '<div class="similar-stat"><b>'+esc(value)+'</b>'+
    '<span>Sonraki '+window+' dk gol</span>'+
    '<small>'+interval+' · '+esc(reliability.label)+'</small></div>';
  }).join('');
  const nextGoalBlock='<div class="similar-summary">'+nextGoalCards+'</div>'+
   '<div class="similar-note">Her zaman penceresinin paydası yalnızca sonucu gözlemlenebilen tarihsel maçlardan oluşur. Sonraki gol dakikası kaydedilmiş maçlar ve maç boyunca gol olmadığı final skorla doğrulanan maçlar hesaba katılır. Eksik dakika kaydı nedeniyle zamanlaması belirlenemeyen maçlar dışarıda bırakılır.</div>';
  const probabilities=summary.historical_probabilities||{};
  const probabilityColors=['green','yellow','red','blue','orange'];
  let probabilityColorIndex=0;
  const probabilityCards=(probabilities.markets||[]).map(market=>
   '<div class="similar-prob-card"><div class="similar-prob-card-title">'+esc(market.label)+'</div>'+
   '<div class="similar-prob-options">'+(market.options||[]).map(option=>{
    const rawPct=Number(option.pct);
    const barWidth=option.pct===null||option.pct===undefined||!Number.isFinite(rawPct)?0:Math.max(0,Math.min(100,rawPct));
    const barColor=probabilityColors[probabilityColorIndex++%probabilityColors.length];
    const intervalText=option.ci95_low===null||option.ci95_low===undefined
     ?'GA: veri yok'
     :'%95 GA: %'+esc(option.ci95_low)+'–%'+esc(option.ci95_high);
    return '<div class="similar-prob-option"><span class="similar-prob-option-label">'+esc(option.label)+'</span>'+
     '<b>'+(option.pct===null||option.pct===undefined?'—':'%'+esc(option.pct))+'</b>'+
     '<small>'+esc(option.count)+'/'+esc(probabilities.sample_count||0)+' · '+intervalText+'</small>'+
     '<div class="similar-prob-track"><span class="similar-prob-fill color-'+barColor+'" style="width:'+barWidth+'%"></span></div></div>';
   }).join('')+'</div></div>'
  ).join('');
  const sampleReliability=probabilities.sample_reliability||{label:'Değerlendirilemedi',description:'Örneklem bilgisi bulunamadı.'};
  const probabilityBlock='<div class="similar-probability-wrap">'+
   '<div class="similar-probability-heading">Tarihsel sonuç yüzdeleri · '+esc(probabilities.sample_count||0)+' filtrelenmiş maç</div>'+
   '<div class="similar-note"><b>'+esc(sampleReliability.label)+'</b> · '+esc(sampleReliability.description)+'</div>'+
   '<div class="similar-probabilities">'+probabilityCards+'</div>'+
   '<div class="similar-note">Her seçeneğin %95 güven aralığı Wilson yöntemiyle hesaplanır. Aralık, tarihsel frekans tahminindeki belirsizliği gösterir; gelecek maç için garanti veya tahmin aralığı değildir.</div></div>';
  const movementLabel=(movement,selectedMarkets)=>{
   const values=movement&&movement.markets||{};
   const parts=(selectedMarkets||[]).map(market=>{
    const item=values[market];
    if(!item)return '<span>'+esc(market)+': veri yetersiz</span>';
    const sign=item.delta>0?'+':'';
    const arrow=item.direction==='up'?'↑':(item.direction==='down'?'↓':'→');
    return '<span>'+esc(market)+' '+esc(item.from_odds.toFixed(2))+' → '+esc(item.to_odds.toFixed(2))+
     ' ('+sign+esc(item.pct_change)+'%) '+arrow+' · DK'+esc(item.from_minute)+'–DK'+esc(item.to_minute)+'</span>';
   });
   return parts.join(' <span style="color:#718096">|</span> ')||'Seçili market yok';
  };
  const targetMovement=result.target_movement||{};
  const targetMovementBlock='<div class="similar-note"><b>Seçilen maç · Son 5 dakikalık oran hareketi</b><br>'+
   movementLabel(targetMovement,result.selected_markets)+
   '<br><small>Hesaplama yalnızca arşivde bulunan gerçek dakika kayıtları arasından yapılır; eksik dakikalar tamamlanmaz.</small></div>';
  const similarityLabel=item=>{
   const movementScore=item.movement_similarity_score;
   const movementText=movementScore===null||movementScore===undefined
    ?'Hareket puanı yok ('+esc(item.movement_compared_markets||0)+'/'+esc(item.target_markets)+')'
    :'Hareket %'+esc(movementScore)+' ('+esc(item.movement_compared_markets||0)+'/'+esc(item.target_markets)+' market)';
   return '<b>%'+esc(item.similarity_score??'—')+'</b><br><small>Oran %'+esc(item.odds_similarity_score??'—')+' · '+movementText+'</small>';
  };
  const rows=matches.map(item=>'<tr><td>'+esc(item.date)+' '+esc(item.time)+'</td>'+
   '<td>'+esc(item.home)+' - '+esc(item.away)+'</td>'+
   (isRange?'<td>DK'+esc(item.matched_minute)+' ('+(item.minute_diff===0?'aynı dakika':esc(item.minute_diff)+' dk fark')+')</td>':'')+
   '<td>'+esc(item.minute_score)+'</td><td>'+esc(item.final_score)+'</td><td>'+esc(item.outcome)+'</td>'+
   '<td>'+(item.exact?'<span class="exact">Tam</span>':'<span class="approx">Yakın</span>')+'</td>'+
   '<td>'+esc(item.matched_markets)+'/'+esc(item.target_markets)+'</td>'+
   '<td>'+similarityLabel(item)+'</td>'+
   '<td>'+esc(item.next_goal_minute||'Kayıt yok')+'</td>'+
   '<td>'+movementLabel(item.odds_movement,result.selected_markets)+'</td></tr>').join('');
  const minuteInfo=isRange
   ?'Girilen aralık: DK'+esc(result.min_minute)+'–DK'+esc(result.max_minute)
   :'Tam dakika: DK'+esc(result.minute);
  container.innerHTML='<div class="similar-note">'+minuteInfo+' · Oran toleransı ±'+esc(result.tolerance)+' · '+
   esc(result.target_markets)+' seçili market. Yalnızca CANORAN SQLite arşivi kullanılır.</div>'+
   targetMovementBlock+
   probabilityBlock+
   '<div class="similar-summary">'+stats+'</div>'+
   nextGoalBlock+
   '<div class="similar-note">Sıralama: dakika yakınlığı önce; ardından toplam benzerlik puanı. Toplam puan %70 mevcut oran benzerliği + %30 oran hareketi benzerliğidir. Hareket kaydı bulunmayan adaylar elenmez; puanları mevcut oran benzerliği üzerinden hesaplanır.</div>'+
   (result.message?'<div class="similar-note">'+esc(result.message)+'</div>':'')+
   '<div class="similar-results"><table><thead><tr><th>Tarih</th><th>Maç</th>'+
   (isRange?'<th>Eşleşen DK</th>':'')+'<th>DK skoru</th><th>Final</th><th>MS</th><th>Eşleşme</th><th>Market</th><th>Benzerlik puanı</th><th>İlk sonraki gol</th><th>5 dk oran hareketi</th></tr></thead>'+
   '<tbody>'+(rows||'<tr><td colspan="'+(isRange?11:10)+'">Eşleşen tamamlanmış maç yok.</td></tr>')+'</tbody></table></div>';
 };
 renderResult(output,data.exact,false);
 if(data.range)renderResult(rangeOutput,data.range,true);
 else rangeOutput.textContent=data.rangeMessage||'Dakika aralığı girilmedi.';
}

function _minuteOrder(k){
 if(k==='PEN.')return [999,0];
 const m=String(k).match(/^(\d+)(?:\+(\d+))?$/);
 return m?[Number(m[1]),Number(m[2]||0)]:[998,0];
}

async function loadDetailHistory(key){
 if(DETAIL_HISTORY_KEY===key && (DETAIL_HISTORY_LOADING || DETAIL_HISTORY))return;
 DETAIL_HISTORY_KEY=key;
 DETAIL_HISTORY=null;
 DETAIL_HISTORY_ERROR='';
 DETAIL_HISTORY_LOADING=true;
 renderDetail();
 try{
  const response=await fetch('/api/match-history?key='+encodeURIComponent(key));
  const data=await response.json().catch(()=>({}));
  if(!response.ok)throw new Error(data.error||('HTTP '+response.status));
  if(DETAIL_KEY!==key)return;
  DETAIL_HISTORY=data;
 }catch(error){
  if(DETAIL_KEY!==key)return;
  DETAIL_HISTORY_ERROR=String(error);
 }finally{
  if(DETAIL_KEY===key){
   DETAIL_HISTORY_LOADING=false;
   renderDetail();
  }
 }
}

function renderDetail(){
 const rows=LAST_DATA.rows||[];
 const row=rows.find(r=>rowKey(r)===DETAIL_KEY);
 if(!row){closeDetail();return;}
 document.querySelector('#detailTitle').textContent=`${row.home} - ${row.away}`;
 document.querySelector('#detailMeta').innerHTML=`
  ${esc(row.date||'')} ${esc(row.time||'')} · ${esc(row.league||'')}<br>
  Skor: <b>${esc(row.last_score||'')}</b> · DK: <b>${esc(row.minute??'')}</b>
  · Durum: <b>${row.active?'Canlı':'Bitti'}</b>`;

 const market=document.querySelector('#detailMarket').value;
 const history=DETAIL_HISTORY_KEY===DETAIL_KEY?DETAIL_HISTORY:null;
 const archivedDk={};
 (history&&Array.isArray(history.minute_slots)?history.minute_slots:[]).forEach(slot=>{
  archivedDk[String(slot.minute_key)]={SK:slot.sk||'',MIN:slot.minute_display||'',ts:slot.ts||'',...(slot.odds||{})};
 });
 const dk=Object.keys(archivedDk).length?archivedDk:(row.dk||{});
 const keys=Object.keys(dk).sort((a,b)=>{
  const aa=_minuteOrder(a),bb=_minuteOrder(b);
  return aa[0]-bb[0]||aa[1]-bb[1];
 });

 const points=[];
 for(const k of keys){
  const v=toNum(dk[k]&&dk[k][market]);
  if(v!==null)points.push({x:k,y:v});
 }

 const box=document.querySelector('#sparkBox');
 if(points.length<2){
  box.innerHTML=`<div class="lbl"><span>${esc(market)}</span><span>yetersiz veri</span></div>`;
 }else{
  const W=300,H=80,P=8;
  const ys=points.map(p=>p.y);
  const minY=Math.min(...ys),maxY=Math.max(...ys);
  const range=(maxY-minY)||1;
  const stepX=(W-2*P)/(points.length-1);
  const coords=points.map((p,i)=>{
   const x=P+i*stepX;
   const y=H-P-((p.y-minY)/range)*(H-2*P);
   return [x,y];
  });
  const path=coords.map((c,i)=>(i?'L':'M')+c[0].toFixed(1)+' '+c[1].toFixed(1)).join(' ');
  const last=points[points.length-1];
  const first=points[0];
  const trend=last.y>first.y?'up':(last.y<first.y?'dn':'');
  box.innerHTML=`
   <svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none">
    <path d="${path}" fill="none" stroke="#38bdf8" stroke-width="2"/>
    ${coords.map(c=>`<circle cx="${c[0].toFixed(1)}" cy="${c[1].toFixed(1)}" r="2" fill="#38bdf8"/>`).join('')}
   </svg>
   <div class="lbl">
    <span>${esc(market)}</span>
    <span class="${trend}">${first.y.toFixed(2)} → ${last.y.toFixed(2)}</span>
   </div>`;
 }

 const tableRows=keys.map(k=>{
  const slot=dk[k]||{};
  const val=slot[market]||'';
  return `<tr><td>DK${esc(k)}</td><td>${esc(slot.SK||'')}</td><td>${esc(val)}</td><td>${esc(slot.ts||'')}</td></tr>`;
 }).join('');
 const archiveStatus=DETAIL_HISTORY_LOADING
  ?'SQLite geçmişi yükleniyor...'
  :DETAIL_HISTORY_ERROR
   ?'SQLite geçmişi okunamadı: '+DETAIL_HISTORY_ERROR
   :history
    ?'SQLite arşivi: '+(history.minute_slots||[]).length+' dakika kaydı · '+(history.snapshots||[]).length+' oran snapshot'
    :'SQLite arşivinde bu maç anahtarı bulunamadı.';
 const snapshotRows=(history&&Array.isArray(history.snapshots)?history.snapshots:[])
  .slice().reverse().slice(0,50).map(s=>{
   const value=s.odds&&s.odds[market]||'';
   return `<tr><td>${esc(s.captured_at||'')}</td><td>${esc(s.minute_key||'')}</td><td>${esc(s.score||'')}</td><td>${esc(value)}</td></tr>`;
  }).join('');
 document.querySelector('#detailTable').innerHTML=`
  <table>
   <thead><tr><th>DK</th><th>SK</th><th>${esc(market)}</th><th>Saat</th></tr></thead>
   <tbody>${tableRows||'<tr><td colspan="4" style="color:#8fa0bc">Veri yok</td></tr>'}</tbody>
  </table>
  <div style="margin:12px 0 6px;color:#8fa0bc;font-size:11px">${esc(archiveStatus)}</div>
  <div style="font-size:12px;font-weight:600;margin:8px 0">SQLite oran snapshot geçmişi (son 50)</div>
  <table>
   <thead><tr><th>Kaydedilme</th><th>DK</th><th>Skor</th><th>${esc(market)}</th></tr></thead>
   <tbody>${snapshotRows||'<tr><td colspan="4" style="color:#8fa0bc">Snapshot kaydı yok</td></tr>'}</tbody>
  </table>`;

 const minuteSelect=document.querySelector('#similarMinute');
 const currentMinute=minuteSelect.value;
 const comparable=keys.filter(k=>{
  const slot=dk[k]||{};
  return COLS.slice(1).filter(m=>toNum(slot[m])!==null).length>=1;
 });
 minuteSelect.innerHTML=comparable.map(k=>'<option value="'+esc(k)+'">DK'+esc(k)+'</option>').join('')
  ||'<option value="">Yeterli oran verisi yok</option>';
 if(comparable.includes(currentMinute))minuteSelect.value=currentMinute;
 else if(comparable.length)minuteSelect.value=comparable[comparable.length-1];
 renderSimilarPanel();
}

function openAlarmModal(){
 document.querySelector('#alarmOverlay').classList.add('open');
 refreshAlarmList();
}
function closeAlarmModal(){
 document.querySelector('#alarmOverlay').classList.remove('open');
}
function toggleAlarmType(){
 const type=document.querySelector('#alarmType').value;
 const movement=type==='movement';
 const goal=type==='goal';
 document.querySelector('#alarmMarketFields').hidden=goal;
 document.querySelector('#alarmThresholdFields').hidden=movement||goal;
 document.querySelector('#alarmMovementFields').hidden=!movement;
}
function refreshAlarmList(){
 const ul=document.querySelector('#alarmList');
 if(!ul)return;
 const items=Object.entries(ALARMS);
 if(!items.length){ul.innerHTML='<li style="color:#8fa0bc">Henüz alarm yok.</li>';return;}
 ul.innerHTML=items.map(([id,a])=>{
  const type=a.type||'threshold';
  let description='';
  if(type==='goal')description='Gol değişimi';
  else if(type==='movement')description=esc(a.market)+' · '+esc(a.direction==='up'?'yükseliş':'düşüş')+' %'+esc(a.pct_change)+' / '+esc(a.window_minutes)+' dk';
  else description=esc(a.market)+' '+esc(a.op)+' '+esc(a.value);
  return '<li><span>'+esc(a.match||"TÜM") + " · " + description + '</span><button class="btn-sm btn-clear" onclick="deleteAlarm(\''+id+'\')">Sil</button></li>';
 }).join('');
}
async function createAlarm(){
 const type=document.querySelector('#alarmType').value;
 const match=document.querySelector('#alarmMatch').value.trim();
 const payload={type,match};
 if(type==='threshold'){
  const value=Number(document.querySelector('#alarmValue').value);
  if(!Number.isFinite(value)){log.textContent='Alarm: değer geçersiz.';return;}
  Object.assign(payload,{market:document.querySelector('#alarmMarket').value,op:document.querySelector('#alarmOp').value,value});
 }else if(type==='movement'){
  const pct_change=Number(document.querySelector('#alarmPctChange').value);
  const window_minutes=Number(document.querySelector('#alarmWindow').value);
  if(!Number.isFinite(pct_change)||!Number.isFinite(window_minutes)){log.textContent='Alarm: hareket parametreleri geçersiz.';return;}
  Object.assign(payload,{market:document.querySelector('#alarmMarket').value,pct_change,window_minutes,direction:document.querySelector('#alarmDirection').value});
 }
 const r=await fetch('/api/alarms',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
 const data=await r.json().catch(()=>({}));
 if(!r.ok){log.textContent='Alarm kaydedilemedi: '+(data.error||r.status);return;}
 ALARMS=data.alarms||{};
 document.querySelector('#alarmMatch').value='';
 refreshAlarmList();
 log.textContent='Alarm kaydedildi.';
}
async function deleteAlarm(id){
 const r=await fetch('/api/alarms/'+encodeURIComponent(id),{method:'DELETE'});
 if(!r.ok)return;
 const data=await r.json();
 ALARMS=data.alarms||{};
 refreshAlarmList();
 log.textContent='Alarm silindi.';
}

function playBeep(){
 if(!soundOn.checked)return;
 try{
  const ctx=new (window.AudioContext||window.webkitAudioContext)();
  const osc=ctx.createOscillator();
  const gain=ctx.createGain();
  osc.type='sine';osc.frequency.value=880;
  gain.gain.setValueAtTime(0.15,ctx.currentTime);
  gain.gain.exponentialRampToValueAtTime(0.001,ctx.currentTime+0.4);
  osc.connect(gain);gain.connect(ctx.destination);
  osc.start();osc.stop(ctx.currentTime+0.4);
 }catch(e){}
}

function showToast(text){
 const box=document.querySelector('#toast');
 const el=document.createElement('div');
 el.className='item';
 el.textContent=text;
 box.appendChild(el);
 setTimeout(()=>{el.style.opacity='0';setTimeout(()=>el.remove(),400);},6000);
 if('Notification' in window && Notification.permission==='granted'){
  try{new Notification('EXOR Alarm',{body:text});}catch(e){}
 }else if('Notification' in window && Notification.permission!=='denied'){
  Notification.requestPermission();
 }
 playBeep();
}

function handleAlarmEvent(ev){
 if(!ev||!ev.id||SEEN_ALARM_EVENT_IDS.has(ev.id))return;
 SEEN_ALARM_EVENT_IDS.add(ev.id);
 if(SEEN_ALARM_EVENT_IDS.size>500){
  const oldest=SEEN_ALARM_EVENT_IDS.values().next().value;
  SEEN_ALARM_EVENT_IDS.delete(oldest);
 }
 // localStorage sekmeler arasında ortak olduğu için aynı olay yalnızca
 // ilk sekmede bildirim üretir. Okuma/yazma senkrondur; yarış penceresi yoktur.
 try{
  const key='exor_alarm_notified_ids';
  const shared=JSON.parse(localStorage.getItem(key)||'[]');
  if(Array.isArray(shared)&&shared.includes(String(ev.id)))return;
  const ids=Array.isArray(shared)?shared:[];
  ids.push(String(ev.id));
  localStorage.setItem(key,JSON.stringify(ids.slice(-1000)));
 }catch(e){}
 showToast(`ALARM: ${ev.match} · ${ev.market} ${ev.value} (${ev.ts})`);
}

async function primeAlarmEvents(){
 try{
  const r=await fetch('/api/alarm-events');
  if(!r.ok)return;
  const data=await r.json();
  for(const ev of data.events||[]){
   if(ev&&ev.id)SEEN_ALARM_EVENT_IDS.add(ev.id);
  }
  ALARM_EVENTS_INITIALIZED=true;
 }catch(e){}
}

async function pollAlarms(){
 try{
  const r=await fetch('/api/alarm-events');
  if(!r.ok)return;
  const data=await r.json();
  const events=data.events||[];
  if(!ALARM_EVENTS_INITIALIZED){
   for(const ev of events){
    if(ev&&ev.id)SEEN_ALARM_EVENT_IDS.add(ev.id);
   }
   ALARM_EVENTS_INITIALIZED=true;
   return;
  }
  for(const ev of events)handleAlarmEvent(ev);
 }catch(e){}
}

function setSseStatus(text,color){
 const el=document.querySelector('#sseStatus');
 if(el){el.textContent=text;el.style.color=color||'#8fa0bc';}
}

function connectSSE(){
 if(SSE_SOURCE){try{SSE_SOURCE.close();}catch(e){}}
 setSseStatus('SSE: bağlanıyor…','#8fa0bc');
 try{
  SSE_SOURCE=new EventSource('/api/stream');
  SSE_SOURCE.onopen=()=>setSseStatus('SSE: bağlı','#34d399');
  SSE_SOURCE.onerror=()=>{
   setSseStatus('SSE: bağlantı koptu, yeniden deneniyor…','#f87171');
   try{SSE_SOURCE.close();}catch(e){}
   if(SSE_RECONNECT_TIMER)clearTimeout(SSE_RECONNECT_TIMER);
   SSE_RECONNECT_TIMER=setTimeout(connectSSE,5000);
  };
  SSE_SOURCE.onmessage=(ev)=>{
   let msg;
   try{msg=JSON.parse(ev.data);}catch(e){return;}
   if(msg.type==='state' && msg.payload){
    render(msg.payload);
   }else if(msg.type==='alarm' && msg.payload){
    handleAlarmEvent(msg.payload);
   }
  };
 }catch(e){
  setSseStatus('SSE: desteklenmiyor','#f87171');
 }
}

async function poll(){
 try{
  const r=await fetch('/api/state');
  render(await r.json());
 }catch(e){
  log.textContent='Sunucu bağlantısı kesildi: '+e;
 }
}

restoreFiltersFromUrl();
poll();
connectSSE();
primeAlarmEvents();
setInterval(poll,15000);
setInterval(()=>{if(!SSE_SOURCE||SSE_SOURCE.readyState!==EventSource.OPEN)pollAlarms();},10000);
</script>
</body>
</html>"""

STATS_PAGE = r"""<!doctype html>
<html lang="tr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>EXOR|İstatistik</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Poppins:wght@400;500;600;700&display=swap" rel="stylesheet">
<style>
:root{
 --bg:#090c12;--panel:#111622;--panel2:#171e2e;--line:#253047;
 --txt:#e6edf7;--mut:#8fa0bc;--up:#34d399;--dn:#f87171;--warn:#f59e0b
}
*{box-sizing:border-box}
body{
 margin:0;padding:16px;background:var(--bg);color:var(--txt);
 font:13px/1.45 "Poppins",system-ui,sans-serif
}
.top{display:flex;justify-content:space-between;gap:12px;flex-wrap:wrap;align-items:center;margin-bottom:12px}
h2{margin:0;font-size:17px;font-weight:700;letter-spacing:.4px}
.links a{color:#60a5fa;text-decoration:none;font-size:12px;margin-left:12px}
.links a:hover{text-decoration:underline}
.grid{display:grid;grid-template-columns:repeat(4,minmax(120px,1fr));gap:8px;margin-bottom:12px}
.kpi{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:9px 12px}
.kpi .l{font-size:11px;color:var(--mut);text-transform:uppercase;letter-spacing:.4px}
.kpi .v{font-size:17px;font-weight:700;font-variant-numeric:tabular-nums;margin-top:2px}
.panel{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:12px;margin-bottom:12px}
.panel h3{margin:0 0 10px;font-size:13px;color:#cbd5e1}
table{border-collapse:collapse;width:100%;font-size:12px}
th,td{border-bottom:1px solid #1e283b;padding:5px 7px;text-align:left}
th{color:#94a3b8;font-weight:600;font-size:11px;text-transform:uppercase}
tr:hover td{background:#182235}
.up{color:var(--up);font-weight:600}
.dn{color:var(--dn);font-weight:600}
.mut{color:var(--mut)}
.bar{height:8px;background:#1e283b;border-radius:4px;overflow:hidden;margin-top:2px}
.bar > div{height:100%;background:#38bdf8}
@media(max-width:700px){.grid{grid-template-columns:repeat(2,minmax(100px,1fr))}}
</style>
</head>
<body>
<div class="top">
 <h2>EXOR | İstatistik</h2>
 <div class="links">
  <a href="/">← Ana sayfa</a>
  <a href="/api/stats" target="_blank">JSON</a>
 </div>
</div>

<div class="grid">
 <div class="kpi"><div class="l">Canlı Maç</div><div class="v" id="sLive">-</div></div>
 <div class="kpi"><div class="l">Toplam Maç</div><div class="v" id="sTotal">-</div></div>
 <div class="kpi"><div class="l">Gol Ortalaması</div><div class="v" id="sGoals">-</div></div>
 <div class="kpi"><div class="l">Skorlu Maç</div><div class="v" id="sScored">-</div></div>
</div>

<div class="panel">
 <h3>Lig Bazında Canlı Maçlar</h3>
 <table>
  <thead><tr><th>Lig</th><th>Canlı</th><th style="width:40%">Dağılım</th></tr></thead>
  <tbody id="leagueBody"><tr><td colspan="3" class="mut">Yükleniyor...</td></tr></tbody>
 </table>
</div>

<div class="panel">
 <h3>Son 60 Dakikada En Çok Düşen Oranlar</h3>
 <table>
  <thead><tr><th>Maç</th><th>Lig</th><th>Market</th><th>İlk</th><th>Son</th><th>%</th></tr></thead>
  <tbody id="downBody"><tr><td colspan="6" class="mut">Yükleniyor...</td></tr></tbody>
 </table>
</div>

<div class="panel">
 <h3>Son 60 Dakikada En Çok Yükselen Oranlar</h3>
 <table>
  <thead><tr><th>Maç</th><th>Lig</th><th>Market</th><th>İlk</th><th>Son</th><th>%</th></tr></thead>
  <tbody id="upBody"><tr><td colspan="6" class="mut">Yükleniyor...</td></tr></tbody>
 </table>
</div>

<div class="panel">
 <h3>Son Alarmlar</h3>
 <table>
  <thead><tr><th>Zaman</th><th>Maç</th><th>Market</th><th>Değer</th><th>Koşul</th><th>Kaynak</th></tr></thead>
  <tbody id="alarmBody"><tr><td colspan="6" class="mut">Yükleniyor...</td></tr></tbody>
 </table>
</div>

<script>
const esc = v => String(v??'').replace(/[&<>"']/g,c=>({
 '&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'
}[c]));

function pctClass(p){return p<0?'dn':(p>0?'up':'');}
function fmtPct(p){return (p>0?'+':'')+p.toFixed(1)+'%';}

async function loadStats(){
 try{
  const r=await fetch('/api/stats');
  const data=await r.json();
  renderStats(data);
 }catch(e){
  console.error(e);
 }
}

function renderStats(data){
 const s=data.summary||{};
 document.querySelector('#sLive').textContent=s.live_matches??'-';
 document.querySelector('#sTotal').textContent=s.total_matches??'-';
 document.querySelector('#sGoals').textContent=(s.avg_goals??'-')+'';
 document.querySelector('#sScored').textContent=s.scored_matches??'-';

 const leagues=s.leagues||[];
 const maxCnt=Math.max(1,...leagues.map(l=>l.cnt||0));
 document.querySelector('#leagueBody').innerHTML=leagues.length
  ? leagues.map(l=>`
    <tr>
     <td>${esc(l.league||'')}</td>
     <td>${l.cnt}</td>
     <td><div class="bar"><div style="width:${(l.cnt/maxCnt*100).toFixed(0)}%"></div></div></td>
    </tr>`).join('')
  : '<tr><td colspan="3" class="mut">Veri yok</td></tr>';

 const mv=data.odds_movement||{down:[],up:[]};
 function mvRows(items){
  if(!items.length)return '<tr><td colspan="6" class="mut">Veri yok</td></tr>';
  return items.map(x=>`
   <tr>
    <td>${esc(x.home||'')} - ${esc(x.away||'')}</td>
    <td class="mut">${esc(x.league||'')}</td>
    <td>${esc(x.market||'')}</td>
    <td>${x.first.toFixed(2)}</td>
    <td>${x.last.toFixed(2)}</td>
    <td class="${pctClass(x.pct)}">${fmtPct(x.pct)}</td>
   </tr>`).join('');
 }
 document.querySelector('#downBody').innerHTML=mvRows(mv.down||[]);
 document.querySelector('#upBody').innerHTML=mvRows(mv.up||[]);

 const alarms=data.alarms_recent||[];
 document.querySelector('#alarmBody').innerHTML=alarms.length
  ? alarms.map(a=>`
    <tr>
     <td class="mut">${esc(a.fired_at||'')}</td>
     <td>${esc(a.match_text||'')}</td>
     <td>${esc(a.market||'')}</td>
     <td>${esc(a.value||'')}</td>
     <td>${esc(a.op||'')} ${esc(a.target||'')}</td>
     <td class="mut">${esc(a.source||'')}</td>
    </tr>`).join('')
  : '<tr><td colspan="6" class="mut">Veri yok</td></tr>';
}

loadStats();
setInterval(loadStats,10000);
</script>
</body>
</html>"""
