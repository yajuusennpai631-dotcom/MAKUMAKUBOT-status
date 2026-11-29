import asyncio
import hmac
import os
import time
from datetime import datetime, timezone, timedelta

import httpx
import asyncpg
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse

API_URL = "https://backboard.railway.com/graphql/v2"
TOKEN = os.getenv("RAILWAY_TOKEN", "")
WORKSPACE_ID = os.getenv("RAILWAY_WORKSPACE_ID", "d72e603c-7a51-417e-984a-35edeb307cbf")
CACHE_SECONDS = int(os.getenv("CACHE_SECONDS", "60"))
DISCORD_WEBHOOK_URL = os.getenv("DISCORD_WEBHOOK_URL", "")
MAINTENANCE_MODE = os.getenv("MAINTENANCE_MODE", "false").lower() == "true"
MAINTENANCE_MESSAGE = os.getenv("MAINTENANCE_MESSAGE", "現在メンテナンスを実施しています。")
MAINTENANCE_START = os.getenv("MAINTENANCE_START", "")
MAINTENANCE_END = os.getenv("MAINTENANCE_END", "")
HEARTBEAT_TOKENS = {
    "makumakubotmini": os.getenv("HEARTBEAT_TOKEN_MINI", ""),
    "aisousakubot": os.getenv("HEARTBEAT_TOKEN_AISOUSAKU", ""),
}
HEARTBEAT_NAMES = {
    "makumakubotmini": "MAKUMAKUBOTmini",
    "aisousakubot": "AISOUSAKUBOT",
}
HEARTBEATS = {}
HEARTBEAT_TIMEOUT_SECONDS = 180
SEARXNG_ENGINE_STATUS = {}
UPTIME_KUMA_URL = os.getenv("UPTIME_KUMA_URL", "").rstrip("/")
UPTIME_KUMA_STATUS_SLUG = os.getenv("UPTIME_KUMA_STATUS_SLUG", "makumaku").strip()

app = FastAPI(title="MAKUMAKUBOT Status")
_cache = {"at": 0.0, "data": None}
_lock = asyncio.Lock()
_db_pool = None
_monitor_task = None

PAGE = r"""<!doctype html>
<html lang="ja"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="theme-color" content="#ff817b"><title>MAKUMAKUBOT Status</title>
<style>
:root{color-scheme:light;--coral:#ff817b;--coral-deep:#f36c70;--pink:#ffd9d0;--navy:#142b4e;--ink:#25334b;--muted:#7d8294;--paper:#fffdf9;--line:#f2d8d2;--green:#218c67;--red:#d94e5c;--yellow:#a66b17;--blue:#315fbd}
*{box-sizing:border-box}html{min-height:100%;background:#ff8a83}body{margin:0;min-height:100vh;overflow-x:hidden;color:var(--ink);font:15px/1.6 system-ui,-apple-system,"Segoe UI",sans-serif;background:linear-gradient(145deg,#ffaaa0 0%,#ff817b 46%,#f46d73 100%);position:relative}
.sky{position:fixed;inset:0;overflow:hidden;pointer-events:none;z-index:0}
.cloud{position:absolute;width:240px;height:90px;border-radius:70px;background:#fff0e8;opacity:.56;filter:blur(.2px);animation:drift 26s ease-in-out infinite alternate}
.cloud:before,.cloud:after{content:"";position:absolute;background:inherit;border-radius:50%}.cloud:before{width:112px;height:112px;left:34px;top:-47px}.cloud:after{width:135px;height:135px;right:25px;top:-62px}
.c1{left:-85px;top:13%;transform:scale(1.25);animation-duration:32s}.c2{right:-125px;top:56%;transform:scale(1.5);animation-duration:38s}.c3{left:14%;bottom:-58px;transform:scale(1.1);animation-duration:29s}
.star{position:absolute;color:#fff3df;font-size:27px;text-shadow:0 2px 12px #fff5;animation:twinkle 3.8s ease-in-out infinite}.s1{left:11%;top:19%}.s2{right:13%;top:30%;animation-delay:1s}.s3{left:78%;top:76%;animation-delay:2s}.s4{left:34%;top:87%;font-size:20px;animation-delay:.6s}
.spark{position:absolute;width:7px;height:7px;border-radius:50%;background:#fff2e7;animation:twinkle 4.2s infinite}.p1{left:30%;top:10%}.p2{right:27%;top:17%;animation-delay:1.2s}.p3{left:7%;top:69%;animation-delay:2.1s}.p4{right:8%;bottom:12%;animation-delay:.4s}
.shooting{position:absolute;width:190px;height:10px;border-radius:99px;background:linear-gradient(90deg,#fff0e8,transparent);transform:rotate(-42deg);right:8%;top:12%;opacity:.7;animation:shoot 9s ease-in-out infinite}
@keyframes drift{from{translate:-14px 0}to{translate:30px -16px}}@keyframes twinkle{0%,100%{opacity:.55;scale:.85}50%{opacity:1;scale:1.16}}@keyframes shoot{0%,72%,100%{translate:0 0;opacity:0}76%{opacity:.8}88%{translate:-160px 120px;opacity:0}}
main{position:relative;z-index:1;max-width:1000px;margin:0 auto;padding:34px 22px 58px}
.top{display:flex;justify-content:space-between;align-items:center;gap:14px;flex-wrap:wrap}.brand{font-size:12px;letter-spacing:.16em;color:#fff;font-weight:850;text-shadow:0 1px 8px #d85d5d66}.updated{color:#fff8f2;font-size:12px;text-shadow:0 1px 6px #d85d5d66}
.hero{text-align:center;padding:30px 0 22px}.mascot{width:118px;height:118px;margin:0 auto 10px;display:grid;place-items:center;filter:drop-shadow(0 10px 15px #b94e4e35);animation:bob 4.5s ease-in-out infinite}
.mascot svg{width:100%;height:100%}@keyframes bob{0%,100%{transform:translateY(0) rotate(-2deg)}50%{transform:translateY(-8px) rotate(2deg)}}
h1{font-size:clamp(29px,5vw,43px);letter-spacing:-.045em;color:#fff;margin:0 0 4px;text-shadow:0 2px 12px #d95f6060}.sub{color:#fff5ef;margin:0;font-size:14px;text-shadow:0 1px 6px #d95f6060}
body.dark{color-scheme:dark;--navy:#e5eaf5;--ink:#dbe2ee;--muted:#9ba8bb;--paper:#151d2b;--line:#2c394d;background:linear-gradient(145deg,#182438,#101827 55%,#1d2638)}body.dark .sky{opacity:.12}body.dark .content{border-color:#354258;box-shadow:0 18px 55px #0005}body.dark .overview{background:#202b3c}body.dark .stat,body.dark .project,body.dark .heartbeat-card{background:#1c2738;border-color:#344258}body.dark .legend,body.dark .history,body.dark .trust-panel{background:#202b3b;border-color:#344258;color:#b8c4d6}body.dark .count,body.dark .project-status,body.dark .category-tag{background:#2a3548;color:#c5d0df}body.dark .service-track{background:#2b3545}body.dark .event b,body.dark .heartbeat-head{color:#e5eaf5}body.dark .incident-panel{background:#38252d;border-color:#70404a}body.dark .incident-item{color:#f0bdc4}body.dark .maintenance{background:#3a3222;border-color:#75613a;color:#f1d79e}body.dark .notice{background:#202b3b;border-color:#344258}body.dark .pill.online{background:#173c32;color:#65d8aa}body.dark .pill.error{background:#482a32;color:#ff9ba6}body.dark .pill.deploying{background:#463923;color:#f4d18c}body.dark .pill.sleeping{background:#263957;color:#a9c5ff}body.dark .service-track:after{color:#fff;text-shadow:0 1px 2px #000}.top-actions{display:flex;align-items:center;gap:12px;flex-wrap:wrap}.controls{display:flex;gap:7px}.controls button,.category-filter{border:1px solid #ffffff80;background:#ffffff24;color:white;border-radius:99px;padding:7px 11px;font:inherit;font-size:11px;font-weight:700;cursor:pointer}.category-filters{display:flex;gap:7px;flex-wrap:wrap;margin:0 0 12px}.category-filter{border-color:var(--line);background:var(--paper);color:var(--muted)}.category-filter.active{background:var(--coral);border-color:var(--coral);color:white}.category-tag{font-size:10px;border-radius:99px;padding:2px 7px;margin-left:7px;background:#f1f3f7;color:#667}.timeline{border:1px solid var(--line);border-radius:16px;padding:13px 15px;background:var(--paper)}.timeline-item{display:grid;grid-template-columns:150px 10px minmax(0,1fr);gap:10px;padding:10px 0;border-bottom:1px solid var(--line)}.timeline-item:last-child{border:0}.timeline-time{font-size:11px;color:var(--muted)}.timeline-dot{width:9px;height:9px;border-radius:50%;background:var(--coral);margin-top:5px}.timeline-item.failure .timeline-dot{background:var(--red)}.timeline-item.recovery .timeline-dot{background:var(--green)}.timeline-message{font-size:12px}.timeline-message b{display:block;color:var(--ink)}.timeline-message small{color:var(--muted)}
.content{background:var(--paper);border:1px solid #fff9;border-radius:28px;padding:25px;box-shadow:0 18px 55px #a8444830;animation:rise .7s cubic-bezier(.2,.8,.2,1) both}@keyframes rise{from{opacity:0;transform:translateY(16px)}to{opacity:1;transform:translateY(0)}}
.overview{border:1px solid var(--line);background:linear-gradient(110deg,#fff3ed,#fffaf6);border-radius:19px;padding:18px 20px;display:flex;align-items:center;gap:15px;margin-bottom:16px}
.pulse{width:13px;height:13px;border-radius:50%;background:var(--green);box-shadow:0 0 0 6px #218c6719;flex:none;animation:pulse 2.2s infinite}.overview.bad .pulse{background:var(--red);box-shadow:0 0 0 6px #d94e5c19}.overview.warn .pulse{background:var(--yellow);box-shadow:0 0 0 6px #a66b1719}@keyframes pulse{50%{box-shadow:0 0 0 10px transparent}}
.overview strong{font-size:18px;display:block;color:var(--navy)}.overview small{color:var(--muted)}
.stats{display:grid;grid-template-columns:repeat(4,1fr);gap:11px;margin:0 0 16px}.stat{padding:14px 15px;border:1px solid var(--line);background:#fff;border-radius:16px;box-shadow:0 3px 10px #b9686010}.stat span{display:block;color:var(--muted);font-size:11px}.stat b{font-size:27px;color:var(--navy);font-weight:800}.legend{display:flex;flex-wrap:wrap;gap:8px 15px;padding:11px 13px;margin-bottom:25px;border-radius:13px;background:#fff7f3;border:1px solid #f7e5df}.legend-item{display:flex;align-items:center;gap:6px;font-size:11px;color:#626b7d}.legend-dot{width:9px;height:9px;border-radius:50%;flex:none}.section-note{font-size:12px;color:var(--muted);margin:-5px 0 12px}.project-meta{display:flex;gap:8px;align-items:center;flex-wrap:wrap}.project-status{font-size:10px;color:#647084;background:#f6f7f9;border-radius:99px;padding:3px 8px}.service{padding:13px 1px}.service-name{font-size:14px}.history{margin-top:3px;padding:8px 10px;background:#fbf8f6;border-radius:10px}.history-title{font-size:11px}.event{font-size:11px}.no-events{font-size:11px}
h2{font-size:17px;color:var(--navy);margin:25px 0 10px;display:flex;align-items:center;gap:9px}h2:before{content:"";width:5px;height:18px;background:var(--coral);border-radius:8px}
.project{border:1px solid var(--line);background:#fff;border-radius:17px;padding:16px 18px;margin:10px 0;transition:transform .2s,box-shadow .2s}.project:hover{transform:translateY(-2px);box-shadow:0 8px 20px #bd6c6016}.project-head{display:flex;justify-content:space-between;gap:12px;align-items:center;margin-bottom:8px}.project h3{margin:0;font-size:15px;color:var(--navy)}.count{font-size:11px;color:var(--muted);background:#fff2ed;padding:3px 9px;border-radius:99px}
.service{display:grid;grid-template-columns:minmax(0,1fr) auto;align-items:center;gap:7px 14px;padding:12px 1px;border-top:1px solid #f7e9e4}.service-name{font-weight:600;overflow-wrap:anywhere;font-size:14px}.service-track{grid-column:1/-1;height:16px;border-radius:99px;background:#f4e9e6;overflow:hidden;position:relative;box-shadow:inset 0 1px 3px #26334b12}.service-fill{height:100%;width:100%;border-radius:99px;background:var(--bar);transition:background-color .35s ease;box-shadow:0 0 12px color-mix(in srgb,var(--bar) 32%,transparent)}.history{grid-column:1/-1;padding:2px 0 5px 2px}.history-title{font-size:10px;color:var(--muted);font-weight:700;margin-bottom:4px}.event{display:flex;gap:8px;align-items:baseline;font-size:11px;color:var(--muted);padding:2px 0}.event time{font-variant-numeric:tabular-nums;white-space:nowrap}.event b{font-weight:650;color:var(--ink)}.no-events{font-size:10px;color:#aaa}.service-fill.deploying{background:linear-gradient(90deg,#f2bd58 0%,#ffe2a3 50%,#f2bd58 100%);background-size:200% 100%;animation:barflow 1.8s linear infinite}@keyframes barflow{to{background-position:200% 0}}.pill{white-space:nowrap;font-size:11px;font-weight:700;padding:4px 10px;border-radius:99px;background:#f2f1f2;color:#777}.pill.online{background:#e5f5ed;color:#218c67}.pill.error{background:#fde9eb;color:#c44552}.pill.deploying{background:#fff2d9;color:#9b681e}.pill.sleeping{background:#eaf1ff;color:#315fbd}
.empty,.notice{color:var(--muted);font-size:12px}.notice{border:1px solid var(--line);border-radius:12px;padding:12px;margin-top:16px;background:#fff8f4}.heartbeat-card{border:1px solid var(--line);border-radius:14px;background:#fff;padding:13px 15px;margin:9px 0}.heartbeat-head{display:flex;justify-content:space-between;align-items:center;gap:10px;font-size:13px;font-weight:700;color:var(--navy)}.heartbeat-state{font-size:11px;border-radius:99px;padding:4px 9px;background:#eee;color:#666}.heartbeat-state.online{background:#e4f4ed;color:#16734f}.heartbeat-state.disconnected,.heartbeat-state.stale{background:#fff0e7;color:#a55b27}.heartbeat-meta{font-size:11px;color:var(--muted);margin-top:6px}.engine-card{border:1px solid var(--line);border-radius:14px;background:var(--paper);padding:12px 15px;margin:8px 0}.engine-head{display:flex;justify-content:space-between;align-items:center;gap:10px;font-size:13px;font-weight:700;color:var(--navy)}.engine-meta{font-size:11px;color:var(--muted);margin-top:6px;overflow-wrap:anywhere}.engine-state{font-size:11px;border-radius:99px;padding:4px 9px;background:#eee;color:#666;white-space:nowrap}.engine-state.online{background:#e4f4ed;color:#16734f}.engine-state.error{background:#fde9eb;color:#c44552}.trust-panel{margin:0 0 16px;padding:13px 15px;border:1px solid #e7eaf0;border-radius:14px;background:#f8fafc;color:#566176;font-size:12px}.trust-panel b{display:block;color:var(--navy);font-size:13px;margin-bottom:4px}.trust-panel p{margin:3px 0}.incident-panel{margin:0 0 16px;padding:13px 15px;border:1px solid #f0c9c9;border-radius:14px;background:#fff5f4}.incident-panel[hidden]{display:none}.incident-panel b{display:block;color:#a63d49;font-size:13px;margin-bottom:5px}.incident-item{font-size:12px;color:#70424a;padding:3px 0}.stale-panel{display:none;margin:0 0 14px;padding:10px 13px;border-radius:12px;background:#fff1d8;border:1px solid #ebd09c;color:#805b20;font-size:12px}.stale-panel.show{display:block}.maintenance{display:none;border:1px solid #e7c77d;background:#fff5d9;color:#77551c;border-radius:14px;padding:13px 16px;margin:0 0 15px;font-size:13px}.maintenance.show{display:block}.maintenance b{display:block;font-size:14px;margin-bottom:2px}.uptime{font-size:10px;color:#69758a;display:flex;gap:10px;flex-wrap:wrap}.latency-label{font-size:10px;color:#657087;font-variant-numeric:tabular-nums}.service-track{position:relative}.service-track:after{content:attr(data-latency);position:absolute;inset:0;display:flex;align-items:center;justify-content:center;font-size:9px;font-weight:800;color:#24334a;text-shadow:0 1px 2px #fff9}
footer{text-align:center;margin-top:23px;color:#fff8f2;font-size:11px;text-shadow:0 1px 6px #d95f6060}
@media(max-width:620px){main{padding:22px 13px 40px}.hero{padding:23px 0 18px}.mascot{width:98px;height:98px}.content{padding:16px;border-radius:22px}.stats{grid-template-columns:repeat(2,1fr)}.overview{padding:15px}.project{padding:13px 14px}}
@media(prefers-reduced-motion:reduce){*,*:before,*:after{animation-duration:.01ms!important;animation-iteration-count:1!important;scroll-behavior:auto!important;transition:none!important}}
</style></head><body>
<div class="sky" aria-hidden="true"><div class="cloud c1"></div><div class="cloud c2"></div><div class="cloud c3"></div><span class="star s1">✦</span><span class="star s2">✧</span><span class="star s3">✦</span><span class="star s4">✧</span><i class="spark p1"></i><i class="spark p2"></i><i class="spark p3"></i><i class="spark p4"></i><i class="shooting"></i></div>
<main>
<div class="top"><div class="brand">MAKUMAKUBOT / STATUS</div><div class="top-actions"><div class="updated" id="updated">状態を取得しています…</div><div class="controls"><button id="themeToggle" type="button">ダークモード</button><button id="langToggle" type="button">EN</button></div></div></div>
<header class="hero"><h1>サービス稼働状況</h1></header>
<section class="content">
<div class="overview" id="overall"><i class="pulse"></i><div><strong id="headline">状態を確認中</strong><small id="summary">最新の情報を取得しています。</small></div></div>
<div class="stats"><div class="stat"><span>総サービス数</span><b id="total">—</b></div><div class="stat"><span>稼働中</span><b id="online">—</b></div><div class="stat"><span>停止中</span><b id="offline">—</b></div><div class="stat"><span>要確認</span><b id="issues">—</b></div></div>
<div id="stalePanel" class="stale-panel" role="status">ステータス情報の更新が遅れています。表示内容が最新ではない可能性があります。</div><div id="incidentPanel" class="incident-panel" aria-live="polite" hidden><b>現在確認されている障害・停止</b><div id="incidentList"></div></div><div id="maintenance" class="maintenance" role="status"><b>メンテナンス情報</b><span id="maintenanceText"></span></div><div class="trust-panel"><b>このページの情報について</b><p>サービス状態はRailwayのデプロイ状態をもとに確認し、公開URLがあるサービスは応答速度も計測します。</p><p>監視は約60秒間隔です。短時間の障害や監視間隔内の変化は記録されない場合があります。</p><p>稼働率はこのページで監視を開始してからの記録に基づく参考値であり、将来の稼働を保証するものではありません。</p></div><div class="legend" aria-label="ステータスの色の説明"><div class="legend-item"><i class="legend-dot" style="background:#218c67"></i>稼働中</div><div class="legend-item"><i class="legend-dot" style="background:#b9b4b5"></i>停止・不明</div><div class="legend-item"><i class="legend-dot" style="background:#d94e5c"></i>障害</div><div class="legend-item"><i class="legend-dot" style="background:#e1a83f"></i>デプロイ中</div><div class="legend-item"><i class="legend-dot" style="background:#648bd0"></i>スリープ</div></div><h2 data-i18n="projectsHeading">プロジェクト別ステータス</h2><p class="section-note" data-i18n="projectsNote">バーの長さは応答速度の目安です。稼働率は監視開始後の実測範囲とともに表示します。</p><div id="categoryFilters" class="category-filters"></div><div id="projects"></div><h2 data-i18n="uptimeKumaHeading">外部監視（Uptime Kuma）</h2><p class="section-note" data-i18n="uptimeKumaNote">Uptime Kumaで監視している公開サービスの状態です。</p><div id="uptimeKumaStatus"></div><h2 data-i18n="timelineHeading">障害タイムライン</h2><div id="timeline" class="timeline"></div><h2 data-i18n="botHeading">Discord Bot接続状況</h2><p class="section-note">Discord Gatewayへの接続をBot自身が定期報告しています。最終報告から3分以上経過すると古い情報として扱います。</p><div id="botHeartbeats"></div><h2 data-i18n="knowledgeHeading">知識データベース</h2><p class="section-note" data-i18n="knowledgeNote">MAKUMAKUBOTminiがPostgreSQLに保存している有効な情報件数です。期限切れの情報は含みません。</p><div id="knowledgeStats"></div><h2 data-i18n="enginesHeading">検索エンジン稼働状況</h2><p class="section-note" data-i18n="enginesNote">MAKUMAKUBOTminiの検索処理で観測されたエンジンの状態です。検索結果がないエンジンは正常・障害を判定せず、未確認として扱います。</p><div id="searchEngines"></div><div class="notice" id="notice" hidden></div>
</section><footer>自動更新：60秒ごと · Powered by Railway</footer>
</main><script>
const $=id=>document.getElementById(id);
function el(tag,cls,text){const n=document.createElement(tag);if(cls)n.className=cls;if(text!==undefined)n.textContent=text;return n}
function statusClass(s){return s==="online"?"online":s==="error"?"error":s==="deploying"?"deploying":s==="sleeping"?"sleeping":""}
let currentLang="ja";function t(ja,en){return currentLang==="ja"?ja:en}function catLabel(c){return ({Bot:"Bot",Database:t("データベース","Database"),Web:"Web",Other:t("その他","Other")})[c]||c}function statusLabel(s){return ({online:t("稼働中","Operational"),offline:t("停止中","Offline"),error:t("障害","Incident"),deploying:t("デプロイ中","Deploying"),sleeping:t("スリープ","Sleeping"),unknown:t("不明","Unknown")})[s]||t("不明","Unknown")}
function categoryOf(name){const s=(name||"").toLowerCase();if(/bot|discord|worker/.test(s))return "Bot";if(/postgres|mysql|mariadb|redis|mongo|database|(^|[-_])db([_-]|$)/.test(s))return "Database";if(/web|api|front|back|site|status|http/.test(s))return "Web";return "Other"}
let activeCategory="All";
function render(data,events=[],uptime={},botStatus=[],engineStatus=[]){
 const all=data.projects.flatMap(p=>p.services),total=all.length,online=all.filter(s=>s.state==="online").length,errors=all.filter(s=>s.state==="error").length,deploying=all.filter(s=>s.state==="deploying").length,sleeping=all.filter(s=>s.state==="sleeping").length,offline=all.filter(s=>s.state==="offline").length,unknown=all.filter(s=>s.state==="unknown").length;
 $("total").textContent=total;$("online").textContent=online;$("offline").textContent=offline;$("issues").textContent=errors+unknown;
 const box=$("overall");box.className="overview"+(errors?" bad":deploying?" warn":"");
 $("headline").textContent=errors?t("一部サービスで障害を検知","An incident has been detected"):deploying?t("デプロイが進行中","Deployment in progress"):offline===total&&total?t("すべてのサービスが停止中","All services are offline"):offline?t("一部サービスが停止中","Some services are offline"):t("すべて正常に稼働中","All systems operational");
 $("summary").textContent=t("稼働中 ","Operational ")+online+" ／ "+t("停止中 ","Offline ")+offline+" ／ "+t("障害 ","Incidents ")+errors+" ／ "+t("デプロイ中 ","Deploying ")+deploying+(sleeping?" ／ "+t("スリープ ","Sleeping ")+sleeping:"")+(unknown?" ／ "+t("不明 ","Unknown ")+unknown:"");
 const updatedAt=new Date(data.updatedAt),ageSeconds=(Date.now()-updatedAt.getTime())/1000;$("updated").textContent=t("最終更新：","Last updated: ")+updatedAt.toLocaleString(currentLang==="ja"?"ja-JP":"en-US");$("stalePanel").className="stale-panel"+(ageSeconds>180?" show":"");
 const root=$("projects");root.replaceChildren();const byService={};for(const ev of events){(byService[ev.service_id]??=[]).push(ev)}
 renderTimeline(events);renderCategoryFilters(data);
 for(const p of data.projects){const visible=p.services.filter(s=>activeCategory==="All"||categoryOf(s.name)===activeCategory);if(!visible.length)continue;const card=el("section","project"),head=el("div","project-head"),title=el("h3","",p.name),meta=el("div","project-meta"),count=el("div","count",t("全 ","Total ")+p.services.length+t(" サービス"," services")),active=el("div","project-status",t("稼働 ","Operational ")+p.services.filter(s=>s.state==="online").length);meta.append(count,active);head.append(title,meta);card.append(head);
 if(!p.services.length)card.append(el("div","empty","サービスは登録されていません。"));
 for(const s of visible){const row=el("div","service"),name=el("div","service-name",s.name+" · "+categoryOf(s.name)),pill=el("span","pill "+statusClass(s.state),statusLabel(s.state)),track=el("div","service-track"),fill=el("div","service-fill "+(s.state==="deploying"?"deploying":""));const bars={online:"#218c67",sleeping:"#648bd0",deploying:"#e1a83f",error:"#d94e5c",offline:"#b9b4b5",unknown:"#b9b4b5"};const color=bars[s.state]||bars.unknown;fill.style.setProperty("--bar",color);track.append(fill);row.append(name,pill,track);const history=el("div","history"),historyTitle=el("div","history-title",t("稼働率・応答速度・最近の状態変化","Uptime, latency and recent changes"));history.append(historyTitle);const rates=uptime[s.id]||{};const fmt=k=>rates[k]&&rates[k].percent!==null?rates[k].percent+"% ("+t("計測 ","coverage ")+rates[k].coverage_hours+t("時間","h")+")":t("計測中","Collecting");history.append(el("div","uptime",t("稼働率","Uptime")+" 24h "+fmt("24h")+" ／ 7d "+fmt("7d")+" ／ 30d "+fmt("30d")));history.append(el("div","latency-label",s.response_ms==null?t("応答速度：計測不可","Response time: unavailable"):t("応答速度：","Response time: ")+s.response_ms+" ms"));track.dataset.latency=s.response_ms==null?"":s.response_ms+" ms";if(s.response_ms!=null){const score=Math.max(8,Math.min(100,100-s.response_ms/20));fill.style.width=score+"%";}else{fill.style.width="100%";}const logs=byService[s.id]||[];if(!logs.length)history.append(el("div","no-events",t("状態変化の記録はまだありません","No status changes recorded yet")));for(const ev of logs.slice(0,3)){const line=el("div","event"),when=el("time","",new Date(ev.created_at).toLocaleString(currentLang==="ja"?"ja-JP":"en-US")),what=el("b","",ev.message);line.append(when,what);history.append(line)}row.append(history);card.append(row)}root.append(card)}
 const engineRoot=$("searchEngines");engineRoot.replaceChildren();if(!engineStatus.length){engineRoot.append(el("div","empty",t("まだ検索エンジンの観測データがありません。Botで検索が実行されると表示されます。","No search-engine observations yet. Data appears after the bot performs a search.")))}for(const e of engineStatus){const card=el("div","engine-card"),head=el("div","engine-head"),name=el("span","",e.name),label=e.state==="online"?t("検索結果あり","Results received"):e.state==="error"?t("応答エラー","Error"):t("観測が古い","Stale observation"),pill=el("span","engine-state "+(e.state==="online"?"online":e.state==="error"?"error":""),label);head.append(name,pill);card.append(head);const seen=e.last_seen?new Date(e.last_seen).toLocaleString(currentLang==="ja"?"ja-JP":"en-US"):t("未確認","Unconfirmed");let details=t("最終観測：","Last observed: ")+seen+t(" ／ 成功観測 "," / Successful observations ")+e.success_count+t("回 ／ エラー "," / Errors ")+e.failure_count+t("回","");if(e.reason)details+=" · "+t("理由：","Reason: ")+e.reason;card.append(el("div","engine-meta",details));engineRoot.append(card)}
 const botRoot=$("botHeartbeats");botRoot.replaceChildren();for(const b of botStatus){const card=el("div","heartbeat-card"),head=el("div","heartbeat-head"),name=el("span","",b.name),labels={online:t("接続中","Connected"),disconnected:t("切断","Disconnected"),stale:t("報告が古い","Stale report"),unknown:t("未確認","Unconfirmed")},pill=el("span","heartbeat-state "+b.state,labels[b.state]||"未確認");head.append(name,pill);card.append(head);const seen=b.last_seen?new Date(b.last_seen).toLocaleString(currentLang==="ja"?"ja-JP":"en-US"):t("まだ報告がありません","No report received");const details=t("最終報告：","Last report: ")+seen+(b.latency_ms!=null?" ／ "+t("Gateway遅延","Gateway latency")+" "+b.latency_ms+" ms":"")+(b.guild_count!=null?" ／ "+t("参加サーバー","guilds")+" "+b.guild_count:"")+(b.version?" ／ "+t("バージョン","Version")+" "+b.version:"");card.append(el("div","heartbeat-meta",details));botRoot.append(card)}
 const incidents=all.filter(s=>s.state==="error"||s.state==="offline");const incidentPanel=$("incidentPanel"),incidentList=$("incidentList");incidentList.replaceChildren();incidentPanel.hidden=incidents.length===0;if(incidents.length){for(const s of incidents){const p=data.projects.find(x=>x.services.some(y=>y.id===s.id));const latest=(byService[s.id]||[])[0];const line=el("div","incident-item",(p?p.name+" / ":"")+s.name+"： "+statusLabel(s.state)+(latest?" · 検知 "+new Date(latest.created_at).toLocaleString("ja-JP"):""));incidentList.append(line)}}$("notice").hidden=!data.notice;$("notice").textContent=data.notice||"";const m=$("maintenance");m.className="maintenance"+(data.maintenance?.active?" show":"");$("maintenanceText").textContent=data.maintenance?.message||"";
}
async function refresh(){try{const [r,er,ur,br,sr,kr,kur]=await Promise.all([fetch("/api/status",{cache:"no-store"}),fetch("/api/events",{cache:"no-store"}),fetch("/api/uptime",{cache:"no-store"}),fetch("/api/bot-status",{cache:"no-store"}),fetch("/api/searxng-status",{cache:"no-store"}),fetch("/api/knowledge-stats",{cache:"no-store"}),fetch("/api/uptime-kuma",{cache:"no-store"})]);const data=await r.json(),eventData=await er.json(),ud=await ur.json(),bd=await br.json(),sd=await sr.json(),kd=await kr.json(),kud=await kur.json();if(!r.ok)throw new Error(data.error||"status unavailable");window.__events=eventData.events||[];window.__uptime=ud.uptime||{};window.__bots=bd.bots||[];window.__engines=sd.engines||[];render(data,window.__events,window.__uptime,window.__bots,window.__engines);renderKnowledge(kd);renderUptimeKuma(kud)}catch(e){$("headline").textContent="状態を取得できません";$("summary").textContent="しばらくしてから再読み込みしてください。";$("updated").textContent="更新に失敗"}}
function renderCategoryFilters(data){const root=$("categoryFilters");root.replaceChildren();for(const c of ["All","Bot","Web","Database","Other"]){const b=el("button","category-filter"+(activeCategory===c?" active":""),c==="All"?t("すべて","All"):catLabel(c));b.type="button";b.onclick=()=>{activeCategory=c;render(data,window.__events||[],window.__uptime||{},window.__bots||[],window.__engines||[])};root.append(b)}}
function renderKnowledge(data){const root=$("knowledgeStats");root.replaceChildren();if(!data||data.state!=="online"){root.append(el("div","empty",t("知識データを取得できません。Botからの報告を待っています。","Knowledge statistics are unavailable. Waiting for the bot report.")));return}const summary=el("div","stats");summary.style.marginBottom="10px";const total=el("div","stat");total.append(el("span","",t("有効な知識件数","Active knowledge items")),el("b","",Number(data.total||0).toLocaleString()));const latest=el("div","stat");latest.append(el("span","",t("最終収集日時","Latest collection")),el("b","",data.latest_collected_at?new Date(data.latest_collected_at).toLocaleDateString(currentLang==="ja"?"ja-JP":"en-US"):"—"));summary.append(total,latest);root.append(summary);const labels={breaking:t("速報","Breaking"),news:t("ニュース","News"),technology:t("テクノロジー","Technology"),games:t("ゲーム","Games"),oss:t("オープンソース","Open source"),science:t("科学","Science"),general:t("一般","General"),service_status:t("サービス状況","Service status"),search:t("検索履歴","Search history")};for(const item of data.categories||[]){const card=el("div","engine-card"),head=el("div","engine-head");head.append(el("span","",labels[item.category]||item.category),el("span","count",Number(item.count||0).toLocaleString()+t(" 件"," items")));card.append(head);root.append(card)}const seen=data.last_seen?new Date(data.last_seen).toLocaleString(currentLang==="ja"?"ja-JP":"en-US"):"—";root.append(el("div","engine-meta",t("Bot最終報告：","Last bot report: ")+seen))}
function renderUptimeKuma(data){const root=$("uptimeKumaStatus");root.replaceChildren();if(!data||!data.configured){root.append(el("div","empty",t("Uptime Kumaの接続設定がありません。","Uptime Kuma is not configured.")));return}if(!data.available){const card=el("div","engine-card");card.append(el("div","engine-head","Uptime Kuma"),el("div","engine-meta",t("公開ステータスページの作成・公開を待っています。","Waiting for the public status page to be created and published.")));if(data.dashboard_url){const link=el("a","engine-meta",t("Uptime Kumaを開く","Open Uptime Kuma"));link.href=data.dashboard_url;link.target="_blank";link.rel="noopener noreferrer";card.append(link)}root.append(card);return}const top=el("div","engine-card"),state=data.overall==="online"?t("すべて正常","All operational"):data.overall==="error"?t("障害を検知","Incident detected"):t("状態を確認中","Checking");top.append(el("div","engine-head",data.title||"Uptime Kuma"),el("div","engine-meta",state));if(data.status_page_url){const link=el("a","engine-meta",t("Uptime Kumaの詳細ステータスページ","Open detailed Uptime Kuma status page"));link.href=data.status_page_url;link.target="_blank";link.rel="noopener noreferrer";top.append(link)}root.append(top);for(const group of data.groups||[]){const card=el("div","engine-card");card.append(el("div","engine-head",group.name||t("サービス","Services")));for(const monitor of group.monitors||[]){const row=el("div","engine-meta"),label=monitor.state==="online"?t("稼働中","Operational"):monitor.state==="error"?t("障害","Down"):monitor.state==="maintenance"?t("メンテナンス","Maintenance"):monitor.state==="pending"?t("確認中","Pending"):t("不明","Unknown");const details=[monitor.name,label];if(monitor.response_ms!==null&&monitor.response_ms!==undefined)details.push(monitor.response_ms+" ms");if(monitor.uptime_24h!==null&&monitor.uptime_24h!==undefined)details.push(t("24時間稼働率 ","24h uptime ")+monitor.uptime_24h+"%");row.textContent=details.join(" · ");card.append(row)}root.append(card)}}
function renderTimeline(events){const root=$("timeline");root.replaceChildren();if(!events.length){root.append(el("div","empty",t("障害・復旧の履歴はまだありません","No incident or recovery history yet")));return}for(const ev of events.slice(0,60)){const failure=["offline","error"].includes(ev.new_state),recovery=ev.new_state==="online"&&["offline","error","unknown"].includes(ev.previous_state);const item=el("div","timeline-item"+(failure?" failure":recovery?" recovery":"")),when=el("time","timeline-time",new Date(ev.created_at).toLocaleString(currentLang==="ja"?"ja-JP":"en-US")),dot=el("i","timeline-dot"),body=el("div","timeline-message"),title=el("b","",(ev.project_name||"")+" / "+(ev.service_name||"")),msg=el("small","",ev.message);body.append(title,msg);item.append(when,dot,body);root.append(item)}}
$("themeToggle").onclick=()=>{document.body.classList.toggle("dark");try{localStorage.setItem("mk-theme",document.body.classList.contains("dark")?"dark":"light")}catch(e){}$("themeToggle").textContent=document.body.classList.contains("dark")?t("ライトモード","Light mode"):t("ダークモード","Dark mode")};
$("langToggle").onclick=()=>{currentLang=currentLang==="ja"?"en":"ja";document.documentElement.lang=currentLang;try{localStorage.setItem("mk-lang",currentLang)}catch(e){}applyStaticLanguage();$("themeToggle").textContent=document.body.classList.contains("dark")?t("ライトモード","Light mode"):t("ダークモード","Dark mode");$("langToggle").textContent=currentLang==="ja"?"EN":"日本語";refresh()};
function applyStaticLanguage(){const en=currentLang==="en";document.querySelector("h1").textContent=t("サービス稼働状況","Service Status");$("stalePanel").textContent=t("ステータス情報の更新が遅れています。表示内容が最新ではない可能性があります。","Status updates are delayed. The displayed information may not be current.");$("incidentPanel").querySelector("b").textContent=t("現在確認されている障害・停止","Current incidents and outages");$("maintenance").querySelector("b").textContent=t("メンテナンス情報","Maintenance");$("headline").textContent=t("状態を確認中","Checking status");$("summary").textContent=t("最新の情報を取得しています。","Retrieving the latest information.");const map={projectsHeading:["プロジェクト別ステータス","Project Status"],projectsNote:["バーの長さは応答速度の目安です。稼働率は監視開始後の実測範囲とともに表示します。","Bar length indicates response latency. Uptime includes recorded coverage."],timelineHeading:["障害タイムライン","Incident Timeline"],uptimeKumaHeading:["外部監視（Uptime Kuma）","External Monitoring (Uptime Kuma)"],uptimeKumaNote:["Uptime Kumaで監視している公開サービスの状態です。","Status of services monitored by Uptime Kuma."],enginesHeading:["検索エンジン稼働状況","Search Engine Status"],enginesNote:["MAKUMAKUBOTminiの検索処理で観測されたエンジンの状態です。検索結果がないエンジンは正常・障害を判定せず、未確認として扱います。","Observed engine states from MAKUMAKUBOTmini searches. Engines without results are not classified as healthy or failed."],botHeading:["Discord Bot接続状況","Discord Bot Connectivity"],knowledgeHeading:["知識データベース","Knowledge Database"],knowledgeNote:["MAKUMAKUBOTminiがPostgreSQLに保存している有効な情報件数です。期限切れの情報は含みません。","Active records stored by MAKUMAKUBOTmini in PostgreSQL. Expired records are excluded."],botNote:["Discord Gatewayへの接続をBot自身が定期報告しています。最終報告から3分以上経過すると古い情報として扱います。","Bots report their Discord Gateway connection periodically. Reports older than 3 minutes are stale."],footer:["自動更新：60秒ごと · Powered by Railway","Auto-refresh: every 60 seconds · Powered by Railway"]};document.querySelectorAll("[data-i18n]").forEach(n=>{const v=map[n.dataset.i18n];if(v)n.textContent=v[en?1:0]});const labels=en?["Total services","Operational","Offline","Needs attention"]:["総サービス数","稼働中","停止中","要確認"];document.querySelectorAll(".stats .stat span").forEach((n,i)=>n.textContent=labels[i]);const trust=document.querySelector(".trust-panel");if(trust){const v=en?["About this status page","Service state is based on Railway deployment status. Public URLs are also checked for response latency.","Monitoring runs about every 60 seconds. Brief incidents or changes between checks may not be recorded.","Uptime is based only on data collected since monitoring began; it does not guarantee future availability."]:["このページの情報について","サービス状態はRailwayのデプロイ状態をもとに確認し、公開URLがあるサービスは応答速度も計測します。","監視は約60秒間隔です。短時間の障害や監視間隔内の変化は記録されない場合があります。","稼働率はこのページで監視を開始してからの記録に基づく参考値であり、将来の稼働を保証するものではありません。"];trust.querySelector("b").textContent=v[0];trust.querySelectorAll("p").forEach((p,i)=>p.textContent=v[i+1])}const legend=document.querySelectorAll(".legend-item");const ll=en?["Operational","Offline / Unknown","Incident","Deploying","Sleeping"]:["稼働中","停止・不明","障害","デプロイ中","スリープ"];legend.forEach((n,i)=>{const dot=n.querySelector("i");n.textContent=ll[i];if(dot)n.prepend(dot)})}
try{if(localStorage.getItem("mk-theme")==="dark")document.body.classList.add("dark");if(localStorage.getItem("mk-lang")==="en")currentLang="en"}catch(e){}applyStaticLanguage();$("themeToggle").textContent=document.body.classList.contains("dark")?t("ライトモード","Light mode"):t("ダークモード","Dark mode");$("langToggle").textContent=currentLang==="ja"?"EN":"日本語";
refresh();setInterval(refresh,60000);
</script></body></html>"""

async def gql(client: httpx.AsyncClient, query: str, variables: dict | None = None):
    response = await client.post(
        API_URL,
        headers={"Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json"},
        json={"query": query, "variables": variables or {}},
        timeout=20,
    )
    response.raise_for_status()
    payload = response.json()
    if payload.get("errors"):
        raise RuntimeError("Railway API query failed")
    return payload.get("data") or {}

def maintenance_info():
    active=MAINTENANCE_MODE
    now=datetime.now(timezone.utc)
    try:
        start=datetime.fromisoformat(MAINTENANCE_START.replace("Z","+00:00")) if MAINTENANCE_START else None
        end=datetime.fromisoformat(MAINTENANCE_END.replace("Z","+00:00")) if MAINTENANCE_END else None
        if start and start.tzinfo is None: start=start.replace(tzinfo=timezone.utc)
        if end and end.tzinfo is None: end=end.replace(tzinfo=timezone.utc)
        if start and end and start <= now <= end: active=True
    except ValueError:
        pass
    schedule=(" · 予定："+MAINTENANCE_START+" ～ "+MAINTENANCE_END) if MAINTENANCE_START or MAINTENANCE_END else ""
    return {"active": active, "message": MAINTENANCE_MESSAGE+schedule}



async def fetch_status():
    if not TOKEN:
        return {
            "updatedAt": datetime.now(timezone.utc).isoformat(),
            "projects": [],
            "notice": "管理者による初期設定が必要です。RAILWAY_TOKEN をRailwayの環境変数に設定してください。",
        }

    async with httpx.AsyncClient() as client:
        data = await gql(
            client,
            """query workspaceProjects($workspaceId: String!) {
              projects(workspaceId: $workspaceId) {
                edges { node {
                  id name
                  services { edges { node { id name } } }
                  environments { edges { node { id name } } }
                } }
              }
            }""",
            {"workspaceId": WORKSPACE_ID},
        )
        projects = [edge["node"] for edge in data.get("projects", {}).get("edges", [])]
        sem = asyncio.Semaphore(6)

        async def service_status(project, service, environment):
            async with sem:
                try:
                    result = await gql(
                        client,
                        """query serviceInstance($serviceId: String!, $environmentId: String!) {
                          serviceInstance(serviceId: $serviceId, environmentId: $environmentId) {
                            serviceName latestDeployment { status createdAt } domains { serviceDomains { domain } customDomains { domain } }
                          }
                        }""",
                        {"serviceId": service["id"], "environmentId": environment["id"]},
                    )
                    instance = result.get("serviceInstance") or {}
                    deployment = instance.get("latestDeployment") or {}
                    raw = deployment.get("status", "OFFLINE")
                    state = {
                        "SUCCESS": "online",
                        "SLEEPING": "sleeping",
                        "BUILDING": "deploying",
                        "DEPLOYING": "deploying",
                        "INITIALIZING": "deploying",
                        "QUEUED": "deploying",
                        "WAITING": "deploying",
                        "NEEDS_APPROVAL": "deploying",
                        "FAILED": "error",
                        "CRASHED": "error",
                        "THROTTLED": "error",
                    }.get(raw, "offline")
                    domain_items=(instance.get("domains") or {}).get("serviceDomains", []) + (instance.get("domains") or {}).get("customDomains", [])
                    domain=next((x.get("domain") for x in domain_items if x.get("domain")), None)
                    latency=None
                    if domain and state == "online":
                        try:
                            started=time.perf_counter()
                            await client.get("https://"+domain,timeout=5.0,follow_redirects=True)
                            latency=round((time.perf_counter()-started)*1000)
                        except Exception:
                            latency=None
                    return {"id": service["id"], "name": service["name"], "state": state, "response_ms": latency}
                except Exception:
                    return {"id": service["id"], "name": service["name"], "state": "unknown", "response_ms": None}

        output = []
        for project in projects:
            envs = project.get("environments", {}).get("edges", [])
            environment = next((e["node"] for e in envs if e["node"]["name"].lower() == "production"), None)
            if environment is None and envs:
                environment = envs[0]["node"]
            services = [e["node"] for e in project.get("services", {}).get("edges", [])]
            if environment:
                statuses = await asyncio.gather(*(service_status(project, s, environment) for s in services))
            else:
                statuses = [{"id": s["id"], "name": s["name"], "state": "unknown", "response_ms": None} for s in services]
            output.append({"name": project["name"], "services": sorted(statuses, key=lambda s: s["name"].lower())})

    return {
        "updatedAt": datetime.now(timezone.utc).isoformat(),
        "projects": sorted(output, key=lambda p: p["name"].lower()),
        "notice": None,
        "maintenance": maintenance_info(),
    }

@app.get("/", response_class=HTMLResponse)
async def home():
    return HTMLResponse(PAGE)

@app.get("/api/status")
async def status():
    now = time.monotonic()
    if _cache["data"] is not None and now - _cache["at"] < CACHE_SECONDS:
        return JSONResponse(_cache["data"])
    async with _lock:
        now = time.monotonic()
        if _cache["data"] is not None and now - _cache["at"] < CACHE_SECONDS:
            return JSONResponse(_cache["data"])
        try:
            result = await fetch_status()
            _cache.update(at=time.monotonic(), data=result)
            return JSONResponse(result)
        except Exception:
            if _cache["data"] is not None:
                stale = dict(_cache["data"])
                stale["notice"] = "最新情報の取得に失敗したため、直前の取得結果を表示しています。"
                return JSONResponse(stale)
            return JSONResponse({"error": "status temporarily unavailable"}, status_code=503)


async def persist_events(data):
    if _db_pool is None or data.get("notice"):
        return
    async with _db_pool.acquire() as conn:
        for project in data.get("projects", []):
            for service in project.get("services", []):
                row = await conn.fetchrow(
                    "SELECT state FROM service_states WHERE service_id=$1",
                    service["id"],
                )
                await conn.execute("INSERT INTO service_samples(service_id,state,response_ms) VALUES($1,$2,$3)", service["id"], service["state"], service.get("response_ms"))
                if row is None:
                    await conn.execute(
                        "INSERT INTO service_states(service_id, project_name, service_name, state, updated_at) VALUES($1,$2,$3,$4,NOW())",
                        service["id"], project["name"], service["name"], service["state"],
                    )
                elif row["state"] != service["state"]:
                    old, new = row["state"], service["state"]
                    labels = {"online":"稼働中","offline":"停止中","error":"障害","deploying":"デプロイ中","sleeping":"スリープ","unknown":"状態不明"}
                    if new == "online" and old in ("offline", "error", "unknown"):
                        failure = await conn.fetchrow("SELECT created_at FROM service_events WHERE service_id=$1 AND new_state IN ('offline','error') ORDER BY created_at DESC LIMIT 1", service["id"])
                        duration = ""
                        if failure:
                            seconds=max(0,int((datetime.now(timezone.utc)-failure["created_at"]).total_seconds()))
                            duration=f"（復旧まで {seconds//3600}時間{(seconds%3600)//60}分）"
                        message = "復旧を検知"+duration
                    elif new in ("offline", "error"):
                        message = "停止・障害を検知"
                    else:
                        message = labels.get(old, old) + " → " + labels.get(new, new)
                    await conn.execute(
                        "INSERT INTO service_events(service_id, project_name, service_name, previous_state, new_state, message) VALUES($1,$2,$3,$4,$5,$6)",
                        service["id"], project["name"], service["name"], old, new, message,
                    )
                    await conn.execute(
                        "UPDATE service_states SET project_name=$2, service_name=$3, state=$4, updated_at=NOW() WHERE service_id=$1",
                        service["id"], project["name"], service["name"], new,
                    )
                    if new in ("offline", "error", "online"):
                        await send_discord_notice(project["name"], service["name"], message)

async def send_discord_notice(project_name, service_name, message):
    if not DISCORD_WEBHOOK_URL:
        return
    try:
        async with httpx.AsyncClient(timeout=8) as client:
            await client.post(DISCORD_WEBHOOK_URL, json={"content": f"【MAKUMAKUBOT Status】\\n{project_name} / {service_name}\\n{message}"})
    except Exception:
        pass

async def monitor_loop():
    while True:
        try:
            result = await fetch_status()
            await persist_events(result)
            _cache.update(at=time.monotonic(), data=result)
        except Exception:
            pass
        await asyncio.sleep(CACHE_SECONDS)

@app.on_event("startup")
async def startup():
    global _db_pool, _monitor_task
    database_url = os.getenv("DATABASE_URL")
    if database_url:
        for attempt in range(12):
            try:
                _db_pool = await asyncpg.create_pool(database_url, min_size=1, max_size=4, command_timeout=15)
                async with _db_pool.acquire() as conn:
                    await conn.execute("""
                        CREATE TABLE IF NOT EXISTS service_states (
                            service_id TEXT PRIMARY KEY,
                            project_name TEXT NOT NULL,
                            service_name TEXT NOT NULL,
                            state TEXT NOT NULL,
                            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                        );
                        CREATE TABLE IF NOT EXISTS service_events (
                            id BIGSERIAL PRIMARY KEY,
                            service_id TEXT NOT NULL,
                            project_name TEXT NOT NULL,
                            service_name TEXT NOT NULL,
                            previous_state TEXT NOT NULL,
                            new_state TEXT NOT NULL,
                            message TEXT NOT NULL,
                            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                        );
                        CREATE INDEX IF NOT EXISTS service_events_created_idx ON service_events(created_at DESC);
                        CREATE TABLE IF NOT EXISTS service_samples (id BIGSERIAL PRIMARY KEY, service_id TEXT NOT NULL, state TEXT NOT NULL, response_ms INTEGER, sampled_at TIMESTAMPTZ NOT NULL DEFAULT NOW());
                        CREATE INDEX IF NOT EXISTS service_samples_service_time_idx ON service_samples(service_id, sampled_at DESC);
                    """)
                break
            except Exception:
                if _db_pool:
                    await _db_pool.close()
                    _db_pool = None
                await asyncio.sleep(5)
    _monitor_task = asyncio.create_task(monitor_loop())

@app.on_event("shutdown")
async def shutdown():
    if _monitor_task:
        _monitor_task.cancel()
    if _db_pool:
        await _db_pool.close()

@app.get("/api/uptime")
async def uptime():
    if _db_pool is None:
        return JSONResponse({"uptime": {}})
    now=datetime.now(timezone.utc)
    result={}
    async with _db_pool.acquire() as conn:
        ids=await conn.fetch("SELECT DISTINCT service_id FROM service_samples")
        for item in ids:
            samples=await conn.fetch("SELECT state,sampled_at FROM service_samples WHERE service_id=$1 AND sampled_at >= NOW()-INTERVAL '30 days' ORDER BY sampled_at",item["service_id"])
            if not samples:
                continue
            values={}
            for key,days in (("24h",1),("7d",7),("30d",30)):
                first=max(now-timedelta(days=days),samples[0]["sampled_at"])
                covered=max(0,(now-first).total_seconds())
                up=0.0
                for i,sample in enumerate(samples):
                    a=max(first,sample["sampled_at"])
                    b=min(now,samples[i+1]["sampled_at"] if i+1<len(samples) else now)
                    if b>a and sample["state"]=="online": up+=(b-a).total_seconds()
                values[key]={"percent": round(up/covered*100,2) if covered>0 else None, "coverage_hours": round(covered/3600,1)}
            result[item["service_id"]]=values
    return JSONResponse({"uptime": result})

@app.get("/api/events")
async def events():
    if _db_pool is None:
        return JSONResponse({"events": [], "notice": "履歴データベースに接続できません"})
    async with _db_pool.acquire() as conn:
        rows = await conn.fetch("""
            SELECT service_id, project_name, service_name, previous_state, new_state, message, created_at
            FROM service_events ORDER BY created_at DESC LIMIT 150
        """)
    return JSONResponse({"events": [
        {"service_id": r["service_id"], "project_name": r["project_name"],
         "service_name": r["service_name"], "previous_state": r["previous_state"],
         "new_state": r["new_state"], "message": r["message"],
         "created_at": r["created_at"].isoformat()}
        for r in rows
    ]})

@app.post("/api/heartbeat/{bot_id}")
async def receive_heartbeat(bot_id: str, request: Request):
    expected = HEARTBEAT_TOKENS.get(bot_id)
    supplied = request.headers.get("authorization", "")
    supplied = supplied[7:].strip() if supplied.lower().startswith("bearer ") else ""
    if not expected or not supplied or not hmac.compare_digest(expected, supplied):
        return JSONResponse({"ok": False}, status_code=401)
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"ok": False, "error": "invalid_json"}, status_code=400)
    connected = body.get("connected") is True
    latency = body.get("latency_ms")
    try:
        latency = max(0, min(60000, int(latency))) if latency is not None else None
    except (TypeError, ValueError):
        latency = None
    guild_count = body.get("guild_count")
    version = str(body.get("version") or "")[:80].strip() or None
    try:
        guild_count = max(0, int(guild_count)) if guild_count is not None else None
    except (TypeError, ValueError):
        guild_count = None
    HEARTBEATS[bot_id] = {
        "connected": connected,
        "last_seen": datetime.now(timezone.utc).isoformat(),
        "latency_ms": latency,
        "guild_count": guild_count,
        "version": version,
    }
    return {"ok": True}


@app.post("/api/searxng-status")
async def receive_searxng_status(request: Request):
    expected = HEARTBEAT_TOKENS.get("makumakubotmini", "")
    supplied = request.headers.get("authorization", "")
    supplied = supplied[7:].strip() if supplied.lower().startswith("bearer ") else ""
    if not expected or not supplied or not hmac.compare_digest(expected, supplied):
        return JSONResponse({"ok": False}, status_code=401)
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"ok": False, "error": "invalid_json"}, status_code=400)
    now = datetime.now(timezone.utc).isoformat()
    observed = body.get("observed", [])
    failures = body.get("unresponsive", [])
    if not isinstance(observed, list) or not isinstance(failures, list):
        return JSONResponse({"ok": False, "error": "invalid_payload"}, status_code=400)
    for raw_name in observed[:100]:
        name = str(raw_name or "").strip()[:100]
        if not name:
            continue
        record = SEARXNG_ENGINE_STATUS.setdefault(name, {"success_count": 0, "failure_count": 0})
        record.update(state="online", last_seen=now, reason=None)
        record["success_count"] += 1
    for item in failures[:100]:
        if isinstance(item, dict):
            raw_name, raw_reason = item.get("name"), item.get("reason")
        elif isinstance(item, (list, tuple)) and item:
            raw_name, raw_reason = item[0], item[1] if len(item) > 1 else "応答なし"
        else:
            continue
        name = str(raw_name or "").strip()[:100]
        if not name:
            continue
        reason = str(raw_reason or "応答なし").strip()[:240]
        record = SEARXNG_ENGINE_STATUS.setdefault(name, {"success_count": 0, "failure_count": 0})
        record.update(state="error", last_seen=now, reason=reason)
        record["failure_count"] += 1
    return {"ok": True}


@app.get("/api/searxng-status")
async def searxng_status():
    now = datetime.now(timezone.utc)
    engines = []
    for name, record in sorted(SEARXNG_ENGINE_STATUS.items(), key=lambda item: item[0].lower()):
        item = {"name": name, **record}
        try:
            age = (now - datetime.fromisoformat(record["last_seen"])).total_seconds()
        except (KeyError, ValueError, TypeError):
            age = None
        if age is None or age > 300:
            item["state"] = "stale"
        engines.append(item)
    return JSONResponse({"engines": engines})


KNOWLEDGE_STATS = {"categories": [], "total": 0, "latest_collected_at": None, "last_seen": None}

@app.post("/api/knowledge-stats")
async def receive_knowledge_stats(request: Request):
    expected = HEARTBEAT_TOKENS.get("makumakubotmini", "")
    supplied = request.headers.get("authorization", "")
    supplied = supplied[7:].strip() if supplied.lower().startswith("bearer ") else ""
    if not expected or not supplied or not hmac.compare_digest(expected, supplied):
        return JSONResponse({"ok": False}, status_code=401)
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"ok": False, "error": "invalid_json"}, status_code=400)
    if not isinstance(body, dict):
        return JSONResponse({"ok": False, "error": "invalid_payload"}, status_code=400)
    categories = body.get("categories")
    if not isinstance(categories, list) or len(categories) > 30:
        return JSONResponse({"ok": False, "error": "invalid_payload"}, status_code=400)
    normalized = []
    for item in categories:
        if not isinstance(item, dict):
            return JSONResponse({"ok": False, "error": "invalid_payload"}, status_code=400)
        category = str(item.get("category") or "").strip()[:40]
        count = item.get("count")
        if not category or isinstance(count, bool) or not isinstance(count, int) or count < 0:
            return JSONResponse({"ok": False, "error": "invalid_payload"}, status_code=400)
        normalized.append({"category": category, "count": count})
    total = body.get("total")
    if isinstance(total, bool) or not isinstance(total, int) or total < 0 or total != sum(x["count"] for x in normalized):
        return JSONResponse({"ok": False, "error": "invalid_payload"}, status_code=400)
    KNOWLEDGE_STATS.update(
        categories=normalized,
        total=total,
        latest_collected_at=body.get("latest_collected_at"),
        last_seen=datetime.now(timezone.utc).isoformat(),
    )
    return {"ok": True}


@app.get("/api/knowledge-stats")
async def knowledge_stats():
    data = dict(KNOWLEDGE_STATS)
    try:
        age = (datetime.now(timezone.utc) - datetime.fromisoformat(data["last_seen"])).total_seconds() if data["last_seen"] else None
    except (TypeError, ValueError):
        age = None
    data["state"] = "online" if age is not None and age <= 300 else "stale" if age is not None else "unknown"
    return JSONResponse(data)


@app.get("/api/bot-status")
async def bot_status():
    now = datetime.now(timezone.utc)
    result = []
    for bot_id, name in HEARTBEAT_NAMES.items():
        record = HEARTBEATS.get(bot_id)
        if not record:
            state, age = "unknown", None
        else:
            try:
                seen = datetime.fromisoformat(record["last_seen"])
                age = max(0, (now - seen).total_seconds())
            except (ValueError, TypeError):
                age = None
            state = ("stale" if age is None or age > HEARTBEAT_TIMEOUT_SECONDS
                     else "online" if record["connected"] else "disconnected")
        result.append({
            "id": bot_id, "name": name, "state": state,
            "last_seen": record.get("last_seen") if record else None,
            "latency_ms": record.get("latency_ms") if record else None,
            "guild_count": record.get("guild_count") if record else None,
            "version": record.get("version") if record else None,
        })
    return JSONResponse({"bots": result})


@app.get("/api/uptime-kuma")
async def uptime_kuma_status():
    if not UPTIME_KUMA_URL or not UPTIME_KUMA_STATUS_SLUG:
        return JSONResponse({"configured": False})
    if any(char not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_" for char in UPTIME_KUMA_STATUS_SLUG):
        return JSONResponse({"configured": False})
    dashboard_url = UPTIME_KUMA_URL
    status_page_url = f"{UPTIME_KUMA_URL}/status/{UPTIME_KUMA_STATUS_SLUG}"
    try:
        async with httpx.AsyncClient(timeout=8, follow_redirects=True) as client:
            page_response = await client.get(f"{UPTIME_KUMA_URL}/api/status-page/{UPTIME_KUMA_STATUS_SLUG}")
            page_response.raise_for_status()
            heartbeat_response = await client.get(f"{UPTIME_KUMA_URL}/api/status-page/heartbeat/{UPTIME_KUMA_STATUS_SLUG}")
            heartbeat_response.raise_for_status()
            page = page_response.json()
            heartbeat = heartbeat_response.json()
    except (httpx.HTTPError, ValueError):
        return JSONResponse({"configured": True, "available": False, "dashboard_url": dashboard_url})

    heartbeat_list = heartbeat.get("heartbeatList") or {}
    uptime_list = heartbeat.get("uptimeList") or {}
    groups = []
    states = []
    for group in page.get("publicGroupList") or []:
        monitors = []
        for monitor in group.get("monitorList") or []:
            monitor_id = str(monitor.get("id", ""))
            beats = heartbeat_list.get(monitor_id) or []
            latest = beats[-1] if beats else {}
            raw_state = latest.get("status")
            state = {1: "online", 0: "error", 2: "pending", 3: "maintenance"}.get(raw_state, "unknown")
            states.append(state)
            uptime_ratio = uptime_list.get(f"{monitor_id}_24")
            monitors.append({
                "name": str(monitor.get("name") or "Unnamed monitor")[:120],
                "state": state,
                "response_ms": latest.get("ping"),
                "uptime_24h": round(float(uptime_ratio) * 100, 2) if isinstance(uptime_ratio, (int, float)) else None,
            })
        groups.append({"name": str(group.get("name") or "Services")[:120], "monitors": monitors})

    overall = "error" if "error" in states else "online" if states and all(state == "online" for state in states) else "unknown"
    return JSONResponse({
        "configured": True,
        "available": True,
        "title": str((page.get("config") or {}).get("title") or "Uptime Kuma")[:120],
        "dashboard_url": dashboard_url,
        "status_page_url": status_page_url,
        "overall": overall,
        "groups": groups,
    })


@app.get("/healthz")
async def health():
    return {"ok": True}
