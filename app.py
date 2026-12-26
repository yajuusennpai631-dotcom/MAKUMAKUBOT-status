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
    "makumakubotmini": "Makumabot",
    "aisousakubot": "AISOUSAKUBOT",
}
HEARTBEATS = {}
HEARTBEAT_TIMEOUT_SECONDS = 180
SEARXNG_ENGINE_STATUS = {}
UPTIME_KUMA_URL = os.getenv("UPTIME_KUMA_URL", "").rstrip("/")
UPTIME_KUMA_STATUS_SLUG = os.getenv("UPTIME_KUMA_STATUS_SLUG", "makumaku").strip()
# サポート招待の中央定義（本体 brand.SUPPORT_INVITE_URL と同じ値にそろえる）
SUPPORT_INVITE_URL = "https://discord.gg/B2vHwmTkAK"

app = FastAPI(title="Makumabot Status")
_cache = {"at": 0.0, "data": None}
_lock = asyncio.Lock()
_db_pool = None
_monitor_task = None
_http_client = None

# Serverless（sleepApplication）対象。レイテンシ計測プローブ自体が
# 起床させてしまうため計測せず、Railway APIのデプロイ状態で表示する。
SLEEPABLE_SERVICES = frozenset({"searxng", "makumabot-redirect"})
# 稼働率サンプルは5分間隔で十分（状態変化の検知・通知は毎回行う）。
SAMPLE_INTERVAL_SECONDS = 300
# /api/uptime が参照するのは最大30日分。それより古いサンプルは消す。
SAMPLE_RETENTION_DAYS = 35
CLEANUP_INTERVAL_SECONDS = 86400

def _get_http_client():
    # 毎回 AsyncClient（SSLコンテキスト・接続プール）を作り直すと
    # メモリ断片化とTLSハンドシェイクが増えるため、1つを共有する。
    global _http_client
    if _http_client is None or _http_client.is_closed:
        _http_client = httpx.AsyncClient(
            headers={"User-Agent": "MakumabotStatus/1.0"},
            limits=httpx.Limits(max_connections=10, max_keepalive_connections=5),
        )
    return _http_client

PAGE = r"""<!doctype html>
<html lang="ja"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="theme-color" content="#0e0e12"><meta name="description" content="Makumabot のサービス稼働状況。Bot、公式サイト、ダッシュボード、ドキュメント、APIなどの状態を確認できます。">
<meta name="robots" content="index,follow,noai,noimageai"><title>Makumabot Status｜サービス稼働状況</title>
<link rel="icon" type="image/png" href="https://makumabot.up.railway.app/icons/favicon-32.png?v=4">
<link rel="canonical" href="https://makumabot-status.up.railway.app/">
<style>
:root{color-scheme:dark;--coral:#f76b69;--coral2:#ff8a80;--bg:#0e0e12;--card:#17171e;--card2:#1e1e27;--ink:#f7f5f2;--muted:#b9b3ad;--line:rgba(247,107,105,.32);--green:#34c98e;--red:#ff6b7a;--yellow:#fbbf24}
*{box-sizing:border-box}html{scroll-behavior:smooth}body{margin:0;min-height:100vh;overflow-x:hidden;background:radial-gradient(circle at 88% -8%,rgba(247,107,105,.22),transparent 44%),radial-gradient(circle at -10% 30%,rgba(247,107,105,.1),transparent 40%),var(--bg);color:var(--ink);font:15px/1.65 system-ui,-apple-system,"Segoe UI",sans-serif}
body:before{content:"";position:fixed;inset:0;pointer-events:none;opacity:.45;background-image:radial-gradient(rgba(247,107,105,.15) 1.2px,transparent 1.3px);background-size:26px 26px}
a{color:inherit}main{position:relative;z-index:1;max-width:1040px;margin:0 auto;padding:0 20px 56px}
header.top{position:sticky;top:0;z-index:20;backdrop-filter:blur(14px);background:rgba(14,14,18,.78);border-bottom:1px solid var(--line)}
.top-in{max-width:1040px;margin:0 auto;padding:10px 20px;display:flex;align-items:center;gap:14px;flex-wrap:wrap}
.brand{display:flex;align-items:center;gap:10px;text-decoration:none;font-weight:850;letter-spacing:.04em}.brand img{width:38px;height:38px;border-radius:11px}.brand small{display:block;font-size:10px;letter-spacing:.24em;color:var(--coral);font-weight:800;line-height:1.2}
nav{display:flex;gap:4px;flex-wrap:wrap;margin-left:auto}nav a{text-decoration:none;color:var(--muted);font-size:12.5px;font-weight:700;padding:7px 9px;border-radius:99px}nav a:hover{color:var(--ink);background:var(--card2)}
.controls{display:flex;gap:6px}.controls button{border:1.5px solid var(--line);background:transparent;color:var(--ink);border-radius:99px;padding:6px 12px;font:inherit;font-size:11px;font-weight:700;cursor:pointer;min-height:34px}
.hero{position:relative;overflow:hidden;margin:26px 0 18px;padding:34px 30px;border:2px solid var(--coral);border-radius:32px;background:linear-gradient(135deg,rgba(247,107,105,.16),transparent 55%),var(--card);animation:rise .55s cubic-bezier(.2,.8,.2,1) both}
.hero:after{content:"© Makumabot";position:absolute;right:16px;bottom:10px;font-size:10px;color:rgba(247,245,242,.45);letter-spacing:.08em}
.hero .cube{position:absolute;right:18px;top:-52px;width:150px;height:150px;border-radius:42px;background:linear-gradient(135deg,var(--coral2),#d94e4a);transform:rotate(18deg);opacity:.28}
.hero-in{position:relative;display:flex;gap:20px;align-items:center;flex-wrap:wrap}.hero img.logo{width:92px;height:92px;border-radius:24px;box-shadow:0 14px 34px rgba(0,0,0,.4)}
h1{font-size:clamp(28px,5vw,42px);margin:0;letter-spacing:-.02em;line-height:1.25}.sub{color:var(--muted);margin:6px 0 0;max-width:620px}
.overall{display:flex;align-items:center;gap:14px;margin:0 0 14px;padding:18px 20px;border:1.5px solid var(--line);border-radius:24px;background:var(--card);animation:rise .55s .05s cubic-bezier(.2,.8,.2,1) both}
.pulse{width:14px;height:14px;border-radius:50%;background:var(--yellow);box-shadow:0 0 0 6px rgba(251,191,36,.16);flex:none;animation:pulse 2.2s infinite}
.overall.ok .pulse{background:var(--green);box-shadow:0 0 0 6px rgba(52,201,142,.16)}.overall.bad .pulse{background:var(--red);box-shadow:0 0 0 6px rgba(255,107,122,.16)}
@keyframes pulse{50%{box-shadow:0 0 0 11px transparent}}@keyframes rise{from{opacity:0;transform:translateY(14px)}to{opacity:1;transform:none}}
.overall strong{font-size:19px;display:block}.overall small{color:var(--muted);display:block}
.refresh{margin-left:auto;border:0;background:var(--coral);color:#fff;border-radius:99px;padding:9px 16px;font:inherit;font-size:12px;font-weight:800;cursor:pointer;min-height:38px;flex:none}.refresh:active{transform:scale(.97)}
.stats{display:grid;grid-template-columns:repeat(4,1fr);gap:11px;margin:0 0 8px}.stat{padding:15px 16px;border:1.5px solid var(--line);border-radius:22px;background:var(--card)}.stat span{display:block;color:var(--muted);font-size:11px;font-weight:700}.stat b{font-size:24px;font-weight:850;overflow-wrap:anywhere}
h2{font-size:19px;margin:32px 0 6px;display:flex;align-items:center;gap:9px}h2 img{width:26px;height:26px}.note{color:var(--muted);font-size:12.5px;margin:0 0 14px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:12px}
.svc{border:1.5px solid var(--line);border-radius:24px;background:var(--card);padding:17px 18px;display:flex;flex-direction:column;gap:8px;transition:transform .18s ease,border-color .18s ease;animation:rise .5s cubic-bezier(.2,.8,.2,1) both}
.svc:hover{transform:translateY(-2px);border-color:var(--coral)}
.svc-head{display:flex;align-items:center;gap:11px}.svc-head img{width:34px;height:34px;flex:none}.svc-head h3{margin:0;font-size:15.5px;flex:1;overflow-wrap:anywhere}
.pill{white-space:nowrap;font-size:11px;font-weight:800;padding:4px 11px;border-radius:99px;background:#2a2a34;color:var(--muted)}
.pill.online{background:rgba(52,201,142,.16);color:#5ee0ae}.pill.error{background:rgba(255,107,122,.16);color:#ff9ba6}.pill.checking{background:rgba(251,191,36,.16);color:#fcd34d}
.svc p{margin:0;color:var(--muted);font-size:12.5px;flex:1}
.svc-meta{display:flex;gap:14px;flex-wrap:wrap;font-size:11.5px;color:var(--muted);font-variant-numeric:tabular-nums}
.svc a.open{align-self:flex-start;text-decoration:none;font-size:12px;font-weight:800;color:var(--coral2);padding:6px 0}
.bar{height:8px;border-radius:99px;background:#26262f;overflow:hidden}.bar i{display:block;height:100%;border-radius:99px;background:var(--green);transition:width .4s ease}.bar i.slow{background:var(--yellow)}.bar i.down{background:var(--red);width:100%!important}
.panel{border:1.5px solid var(--line);border-radius:24px;background:var(--card);padding:17px 19px;margin:12px 0}.panel b{display:block;margin-bottom:5px}.panel p{margin:3px 0;color:var(--muted);font-size:13px}
.panel.alert{border-color:rgba(255,107,122,.55);background:rgba(255,107,122,.07)}.panel.alert b{color:#ff9ba6}
.links{display:flex;gap:9px;flex-wrap:wrap;margin-top:12px}.links a{text-decoration:none;font-weight:800;font-size:13px;padding:10px 16px;border-radius:99px;border:1.5px solid var(--line)}.links a.primary{background:var(--coral);border-color:var(--coral);color:#fff}
.timeline{border:1.5px solid var(--line);border-radius:24px;background:var(--card);padding:6px 18px}
.tl{display:grid;grid-template-columns:158px 10px minmax(0,1fr);gap:11px;padding:11px 0;border-bottom:1px solid rgba(247,107,105,.16)}.tl:last-child{border:0}
.tl time{font-size:11.5px;color:var(--muted);font-variant-numeric:tabular-nums}.tl i{width:9px;height:9px;border-radius:50%;background:var(--coral);margin-top:6px}.tl.failure i{background:var(--red)}.tl.recovery i{background:var(--green)}
.tl div{font-size:12.5px;overflow-wrap:anywhere}.tl small{display:block;color:var(--muted)}
.empty{color:var(--muted);font-size:12.5px;padding:12px 2px}
footer{margin-top:36px;padding-top:18px;border-top:1.5px solid var(--line);color:var(--muted);font-size:11.5px;display:flex;gap:14px;flex-wrap:wrap;justify-content:space-between}
footer a{color:var(--muted);display:inline-block;padding:6px 2px}
body.light{color-scheme:light;--bg:#fff8f5;--card:#fff;--card2:#fff1ec;--ink:#241d1d;--muted:#6f625f;--line:rgba(229,84,80,.4)}
body.light header.top{background:rgba(255,248,245,.85)}body.light .bar{background:#f3e2dd}body.light .pill{background:#f6ece8}body.light .pill.online{color:#0f7a52}
@media(max-width:640px){main{padding:0 13px 44px}.top-in{padding:9px 13px}nav{order:3;width:100%;margin-left:0;overflow-x:auto;flex-wrap:nowrap;padding-bottom:2px}nav a{white-space:nowrap}.hero{padding:24px 19px;border-radius:26px}.hero img.logo{width:70px;height:70px}.stats{grid-template-columns:repeat(2,1fr)}.grid{grid-template-columns:1fr}.overall{flex-wrap:wrap}.refresh{margin-left:0}.tl{grid-template-columns:10px minmax(0,1fr)}.tl time{grid-column:2}.tl i{grid-row:1/3}}
@media(prefers-reduced-motion:reduce){*,*:before,*:after{animation-duration:.01ms!important;animation-iteration-count:1!important;transition:none!important;scroll-behavior:auto!important}}

/* Calm surface: keep layout and identity, reduce gloss and glow. */
*{box-shadow:none!important}
body::before{opacity:.15!important}
header{backdrop-filter:blur(6px)!important}
a:hover,button:hover{transform:none!important}
@media(max-width:760px){body::before{opacity:.1!important}header{backdrop-filter:blur(4px)!important}}
</style></head><body>
<header class="top"><div class="top-in">
<a class="brand" href="https://makumabot.up.railway.app/"><img src="https://makumabot.up.railway.app/icons/mk.png?v=4" alt=""><span>Makumabot<small>STATUS</small></span></a>
<nav aria-label="Makumabot">
<a href="https://makumabot.up.railway.app/" data-ja="公式サイト" data-en="Official site">公式サイト</a>
<a href="https://makumabot.up.railway.app/links" data-ja="リンク一覧" data-en="Links">リンク一覧</a>
<a href="https://makumabot.up.railway.app/developers" data-ja="ドキュメント" data-en="Docs">ドキュメント</a>
<a href="__SUPPORT_INVITE_URL__" data-ja="サポート" data-en="Support">サポート</a>
</nav>
<div class="controls"><button id="themeToggle" type="button">ライト</button><button id="langToggle" type="button">EN</button></div>
</div></header>
<main>
<section class="hero"><div class="cube" aria-hidden="true"></div><div class="hero-in">
<img class="logo" src="https://makumabot.up.railway.app/icons/mk.png?v=4" alt="Makumabot">
<div><h1 data-ja="サービス稼働状況" data-en="Service Status">サービス稼働状況</h1>
<p class="sub" data-ja="Makumabot と公開サービスの状態を、約60秒ごとに確認しています。障害が起きたときは、このページで状況と案内をお知らせします。" data-en="We check Makumabot and its public services about every 60 seconds. Incidents and guidance are posted here.">Makumabot と公開サービスの状態を、約60秒ごとに確認しています。障害が起きたときは、このページで状況と案内をお知らせします。</p></div>
</div></section>

<section class="overall" id="overall" aria-live="polite"><i class="pulse"></i>
<div><strong id="headline">状態を確認中</strong><small id="summary">最新の情報を取得しています。</small><small id="updated"></small></div>
<button class="refresh" id="refreshBtn" type="button" data-ja="今すぐ更新" data-en="Refresh now">今すぐ更新</button></section>

<div class="stats">
<div class="stat"><span data-ja="公開サービス" data-en="Public services">公開サービス</span><b id="stTotal">—</b></div>
<div class="stat"><span data-ja="稼働中" data-en="Operational">稼働中</span><b id="stOnline">—</b></div>
<div class="stat"><span data-ja="要確認" data-en="Needs attention">要確認</span><b id="stIssues">—</b></div>
<div class="stat"><span data-ja="最終確認" data-en="Last checked">最終確認</span><b id="stChecked" style="font-size:16px">—</b></div>
</div>

<div id="incidentPanel" class="panel alert" hidden><b data-ja="現在確認されている問題" data-en="Current issues">現在確認されている問題</b><div id="incidentList"></div>
<p data-ja="復旧まで少しお待ちください。急ぎの連絡は公式サポートサーバーで受け付けています。" data-en="Please wait for recovery. For urgent matters, contact us on the official support server.">復旧まで少しお待ちください。急ぎの連絡は公式サポートサーバーで受け付けています。</p></div>
<div id="maintenance" class="panel" hidden><b data-ja="メンテナンス情報" data-en="Maintenance">メンテナンス情報</b><p id="maintenanceText"></p></div>

<h2><img src="https://cdn.discordapp.com/emojis/1584375838693130240.png?size=64" alt=""><span data-ja="公開サービス" data-en="Public services">公開サービス</span></h2>
<p class="note" data-ja="応答時間はこのページからの確認にかかった時間の目安です。短時間の変化は記録されない場合があります。" data-en="Response time is an approximate measurement from this page. Brief changes may not be recorded.">応答時間はこのページからの確認にかかった時間の目安です。短時間の変化は記録されない場合があります。</p>
<div class="grid" id="services"><div class="empty">状態を取得しています…</div></div>

<h2><img src="https://cdn.discordapp.com/emojis/1584163614892228718.png?size=64" alt=""><span data-ja="最近の状態変化" data-en="Recent changes">最近の状態変化</span></h2>
<div class="timeline" id="timeline"><div class="empty">履歴を取得しています…</div></div>

<div class="panel"><b data-ja="困ったときは" data-en="Need help?">困ったときは</b>
<p data-ja="Botが反応しない、ダッシュボードに入れないなどの場合は、まずこのページの状態を確認してください。すべて稼働中なのに使えない場合は、公式サポートサーバーで教えてください。" data-en="If the bot does not respond or the dashboard will not load, check this page first. If everything looks operational, let us know on the support server.">Botが反応しない、ダッシュボードに入れないなどの場合は、まずこのページの状態を確認してください。すべて稼働中なのに使えない場合は、公式サポートサーバーで教えてください。</p>
<div class="links">
<a class="primary" href="__SUPPORT_INVITE_URL__" data-ja="公式サポートサーバー" data-en="Support server">公式サポートサーバー</a>
<a href="https://makumabot.up.railway.app/" data-ja="公式サイト" data-en="Official site">公式サイト</a>
<a href="https://makumabot.up.railway.app/links" data-ja="リンク一覧" data-en="All links">リンク一覧</a>
<a href="https://makumabot.up.railway.app/developers" data-ja="ドキュメント" data-en="Docs">ドキュメント</a>
</div></div>

<footer><span>Makumabot Status · <span data-ja="自動更新：約60秒ごと" data-en="Auto-refresh: about every 60 seconds">自動更新：約60秒ごと</span> · © Makumabot</span>
<span><a href="https://makumabot.up.railway.app/terms" data-ja="利用規約" data-en="Terms">利用規約</a> · <a href="https://makumabot.up.railway.app/privacy" data-ja="プライバシー" data-en="Privacy">プライバシー</a></span></footer>
</main>
<script>
const $=id=>document.getElementById(id);
let lang="ja";try{lang=localStorage.getItem("mk-lang")==="en"?"en":"ja";if(localStorage.getItem("mk-theme")==="light")document.body.classList.add("light")}catch(e){}
const t=(ja,en)=>lang==="ja"?ja:en;
function el(tag,cls,text){const n=document.createElement(tag);if(cls)n.className=cls;if(text!==undefined)n.textContent=text;return n}
const EMOJI=id=>`https://cdn.discordapp.com/emojis/${id}.png?size=64`;
const ICONS={bot:EMOJI("1584165368983855114"),site:EMOJI("1584165327527477369"),invite:EMOJI("1584375841066848408"),dashboard:EMOJI("1584375838693130240"),docs:EMOJI("1584163614892228718"),api:EMOJI("1583854362478780506")};
const DESC={
 bot:["Discord Bot 本体の接続状況です。","Discord bot connectivity."],
 site:["公式サイトとリンク一覧です。","Official website and link list."],
 invite:["Botの招待ページとプレビューです。","Bot invite page and preview."],
 dashboard:["サーバー設定用のWebダッシュボードです。","Web dashboard for server settings."],
 docs:["技術提供ドキュメントとサンプル集です。","Developer docs and examples."],
 "api-docs":["APIキー発行とAPIドキュメントです。","API key issuing and API docs."],
 api:["検索・荒らし判定などの技術提供APIです。","Search, raid-check and other public APIs."],
 mcp:["外部AIから使えるMakumabot MCPです。","Makumabot MCP for external AI clients."],
 board:["マクマ掲示板です。","Makuma board."],
 status:["このステータスページ自体です。","This status page itself."]};
function stateLabel(s){return{online:t("稼働中","Operational"),error:t("障害","Incident"),checking:t("確認中","Checking"),unknown:t("確認中","Checking"),offline:t("停止中","Offline"),deploying:t("更新中","Updating"),sleeping:t("スリープ","Sleeping"),stale:t("確認中","Checking"),disconnected:t("切断","Disconnected")}[s]||t("確認中","Checking")}
function stateClass(s){return s==="online"?"online":(s==="error"||s==="offline"||s==="disconnected")?"error":"checking"}
let lastData=null;
function render(services,checkedAt){
 const total=services.length,online=services.filter(s=>s.state==="online").length,issues=services.filter(s=>["error","offline","disconnected"].includes(s.state));
 $("stTotal").textContent=total;$("stOnline").textContent=online;$("stIssues").textContent=issues.length;
 const when=checkedAt?new Date(checkedAt):new Date();
 $("stChecked").textContent=when.toLocaleTimeString(lang==="ja"?"ja-JP":"en-US",{hour:"2-digit",minute:"2-digit",second:"2-digit"});
 $("updated").textContent=t("最終確認：","Last checked: ")+when.toLocaleString(lang==="ja"?"ja-JP":"en-US");
 const box=$("overall");box.className="overall "+(issues.length?"bad":online===total?"ok":"");
 $("headline").textContent=issues.length?t("一部サービスで問題を検知しています","Some services have issues"):online===total?t("すべて正常に稼働中","All systems operational"):t("状態を確認中","Checking status");
 $("summary").textContent=t(`稼働中 ${online} ／ 全 ${total} サービス`,`${online} of ${total} services operational`);
 const panel=$("incidentPanel");panel.hidden=!issues.length;
 const list=$("incidentList");list.replaceChildren();
 for(const s of issues)list.append(el("p","",`${lang==="ja"?s.name:(s.name_en||s.name)}：${stateLabel(s.state)}`));
 const root=$("services");root.replaceChildren();
 services.forEach((s,i)=>{
  const card=el("article","svc");card.style.animationDelay=(i*0.04)+"s";
  const head=el("div","svc-head"),img=el("img");img.src=ICONS[s.icon]||ICONS.site;img.alt="";img.loading="lazy";
  head.append(img,el("h3","",lang==="ja"?s.name:(s.name_en||s.name)),el("span","pill "+stateClass(s.state),stateLabel(s.state)));
  const desc=DESC[s.id]||["",""];
  const bar=el("div","bar"),fill=el("i",s.state!=="online"?"down":(s.response_ms>1200?"slow":""));
  fill.style.width=s.response_ms==null?"100%":Math.max(10,Math.min(100,100-s.response_ms/25))+"%";bar.append(fill);
  const meta=el("div","svc-meta");
  meta.append(el("span","",s.response_ms==null?t("応答時間：計測不可","Response: unavailable"):t("応答時間：約","Response: ~")+s.response_ms+" ms"));
  if(s.detail)meta.append(el("span","",s.detail));
  card.append(head,el("p","",lang==="ja"?desc[0]:desc[1]),bar,meta);
  if(s.url){const a=el("a","open",t("開く →","Open →"));a.href=s.url;card.append(a)}
  root.append(card);
 });
}
const PUBLIC_NAMES={"MAKUMAKUBOTmini":"Makumabot","makuma-board":t("マクマ掲示板","Makuma board"),"MAKUMAKUBOT-status":"Makumabot Status","makumabot-redirect":t("旧URL転送","Legacy URL redirect")};
function renderTimeline(events){
 const root=$("timeline");root.replaceChildren();
 const rows=(events||[]).filter(e=>PUBLIC_NAMES[e.service_name]).slice(0,20);
 if(!rows.length){root.append(el("div","empty",t("最近の状態変化は記録されていません。","No recent status changes recorded.")));return}
 for(const ev of rows){
  const failure=["offline","error"].includes(ev.new_state),recovery=ev.new_state==="online";
  const item=el("div","tl"+(failure?" failure":recovery?" recovery":""));
  const body=el("div");body.append(el("b","",PUBLIC_NAMES[ev.service_name]),el("small","",recovery?t("稼働を再開しました","Recovered"):failure?t("停止または障害を検知しました","Outage or incident detected"):t("状態が変わりました","Status changed")));
  item.append(el("time","",new Date(ev.created_at).toLocaleString(lang==="ja"?"ja-JP":"en-US")),el("i"),body);root.append(item);
 }
}
async function refresh(){
 try{
  const [pr,br,er]=await Promise.all([fetch("/api/public-status",{cache:"no-store"}),fetch("/api/bot-status",{cache:"no-store"}),fetch("/api/events",{cache:"no-store"})]);
  const pub=await pr.json(),bots=await br.json(),ev=await er.json();
  if(!pr.ok)throw new Error("unavailable");
  const bot=(bots.bots||[]).find(b=>b.id==="makumakubotmini")||{};
  const botSvc={id:"bot",icon:"bot",name:"Makumabot Bot",name_en:"Makumabot Bot",url:"https://makumabot.up.railway.app/invite",
   state:bot.state==="online"?"online":bot.state==="disconnected"?"disconnected":"checking",
   response_ms:bot.latency_ms??null,
   detail:bot.last_seen?t("最終報告：","Last report: ")+new Date(bot.last_seen).toLocaleTimeString(lang==="ja"?"ja-JP":"en-US"):""};
  lastData={services:[botSvc,...(pub.services||[])],checkedAt:pub.checked_at,events:ev.events||[],maintenance:pub.maintenance};
  render(lastData.services,lastData.checkedAt);renderTimeline(lastData.events);
  const m=$("maintenance");m.hidden=!pub.maintenance?.active;$("maintenanceText").textContent=pub.maintenance?.message||"";
 }catch(e){
  $("headline").textContent=t("状態を取得できません","Status unavailable");
  $("summary").textContent=t("少し待ってから再読み込みしてください。","Please wait a moment and reload.");
 }
}
function applyLang(){
 document.documentElement.lang=lang;
 document.querySelectorAll("[data-ja]").forEach(n=>n.textContent=lang==="ja"?n.dataset.ja:n.dataset.en);
 $("langToggle").textContent=lang==="ja"?"EN":"日本語";
 $("themeToggle").textContent=document.body.classList.contains("light")?t("ダーク","Dark"):t("ライト","Light");
 if(lastData){render(lastData.services,lastData.checkedAt);renderTimeline(lastData.events)}
}
$("themeToggle").onclick=()=>{document.body.classList.toggle("light");try{localStorage.setItem("mk-theme",document.body.classList.contains("light")?"light":"dark")}catch(e){}applyLang()};
$("langToggle").onclick=()=>{lang=lang==="ja"?"en":"ja";try{localStorage.setItem("mk-lang",lang)}catch(e){}applyLang()};
$("refreshBtn").onclick=refresh;
applyLang();refresh();setInterval(refresh,60000);
</script></body></html>
""".replace("__SUPPORT_INVITE_URL__", SUPPORT_INVITE_URL)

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

    client = _get_http_client()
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
    sem = asyncio.Semaphore(4)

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
                # Serverless（sleepApplication）対象は、レイテンシ計測の
                # プローブ自体が起床させてしまうため計測しない。
                # 状態はRailway APIのデプロイ状態で表示する。
                sleepable = service["name"] in SLEEPABLE_SERVICES
                if domain and state == "online" and not sleepable:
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

PUBLIC_SERVICES = [
    {"id": "site", "icon": "site", "name": "公式サイト", "name_en": "Official site",
     "url": "https://makumabot.up.railway.app/", "probe": "https://makumabot.up.railway.app/"},
    {"id": "invite", "icon": "invite", "name": "招待ページ", "name_en": "Invite page",
     "url": "https://makumabot.up.railway.app/invite", "probe": "https://makumabot.up.railway.app/invite"},
    {"id": "dashboard", "icon": "dashboard", "name": "ダッシュボード", "name_en": "Dashboard",
     "url": "https://makumabot.up.railway.app/dashboard", "probe": "https://makumabot.up.railway.app/dashboard"},
    {"id": "docs", "icon": "docs", "name": "技術提供ドキュメント", "name_en": "Developer docs",
     "url": "https://makumabot.up.railway.app/developers", "probe": "https://makumabot.up.railway.app/developers"},
    {"id": "api-docs", "icon": "docs", "name": "APIドキュメント", "name_en": "API docs",
     "url": "https://makumabot.up.railway.app/api-docs", "probe": "https://makumabot.up.railway.app/api-docs"},
    {"id": "api", "icon": "api", "name": "技術提供API", "name_en": "Public APIs",
     "url": "https://makumabot.up.railway.app/developers", "probe": "https://makumabot.up.railway.app/api/search/tool-definition"},
    {"id": "mcp", "icon": "mcp", "name": "Makumabot MCP", "name_en": "Makumabot MCP",
     "url": "https://makumabot.up.railway.app/developers/mcp", "probe": "https://makumabot.up.railway.app/mcp"},
    {"id": "board", "icon": "site", "name": "マクマ掲示板", "name_en": "Makuma board",
     "url": "https://makumabot-board.up.railway.app/", "probe": "https://makumabot-board.up.railway.app/"},
    {"id": "status", "icon": "dashboard", "name": "ステータスページ", "name_en": "Status page",
     "url": "https://makumabot-status.up.railway.app/", "probe": "https://makumabot-status.up.railway.app/healthz"},
]
_public_cache = {"at": 0.0, "data": None}
_public_lock = asyncio.Lock()

async def _probe_public(client, service):
    started = time.perf_counter()
    base = {k: service[k] for k in ("id", "icon", "name", "name_en", "url")}
    try:
        response = await client.get(service["probe"], timeout=6.0, follow_redirects=True)
        latency = round((time.perf_counter() - started) * 1000)
        # 4xx は入口が応答している状態として扱う（MCPの405、認証必須の401など）。
        state = "online" if response.status_code < 500 else "error"
        return {**base, "state": state, "response_ms": latency}
    except Exception:
        return {**base, "state": "error", "response_ms": None}

@app.get("/api/public-status")
async def public_status():
    now = time.monotonic()
    if _public_cache["data"] is not None and now - _public_cache["at"] < 45:
        return JSONResponse(_public_cache["data"])
    async with _public_lock:
        now = time.monotonic()
        if _public_cache["data"] is not None and now - _public_cache["at"] < 45:
            return JSONResponse(_public_cache["data"])
        client = _get_http_client()
        services = await asyncio.gather(*(_probe_public(client, s) for s in PUBLIC_SERVICES))
        result = {
            "checked_at": datetime.now(timezone.utc).isoformat(),
            "services": list(services),
            "maintenance": maintenance_info(),
        }
        _public_cache.update(at=time.monotonic(), data=result)
        return JSONResponse(result)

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


async def persist_events(data, record_sample=True):
    if _db_pool is None or data.get("notice"):
        return
    async with _db_pool.acquire() as conn:
        for project in data.get("projects", []):
            for service in project.get("services", []):
                row = await conn.fetchrow(
                    "SELECT state FROM service_states WHERE service_id=$1",
                    service["id"],
                )
                if record_sample:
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
                    # Serverless対象の起床（sleeping→online）では通知しない。
                    if new in ("offline", "error") or (new == "online" and old in ("offline", "error", "unknown")):
                        await send_discord_notice(project["name"], service["name"], message)

async def send_discord_notice(project_name, service_name, message):
    if not DISCORD_WEBHOOK_URL:
        return
    try:
        await _get_http_client().post(DISCORD_WEBHOOK_URL, json={"content": f"【Makumabot Status】\n{project_name} / {service_name}\n{message}"}, timeout=8)
    except Exception:
        pass

async def cleanup_old_samples():
    if _db_pool is None:
        return
    async with _db_pool.acquire() as conn:
        # 初回は溜まった分が多いため、1万行ずつ区切って消す。
        for _ in range(100):
            deleted = await conn.execute(
                "DELETE FROM service_samples WHERE id IN ("
                "SELECT id FROM service_samples "
                "WHERE sampled_at < NOW() - ($1 || ' days')::interval LIMIT 10000)",
                str(SAMPLE_RETENTION_DAYS),
            )
            if not deleted.endswith(" 10000"):
                break

async def monitor_loop():
    last_sample_at = 0.0
    last_cleanup_at = 0.0
    while True:
        try:
            result = await fetch_status()
            now = time.monotonic()
            record_sample = now - last_sample_at >= SAMPLE_INTERVAL_SECONDS
            await persist_events(result, record_sample=record_sample)
            if record_sample:
                last_sample_at = now
            if now - last_cleanup_at >= CLEANUP_INTERVAL_SECONDS:
                await cleanup_old_samples()
                last_cleanup_at = now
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
                _db_pool = await asyncpg.create_pool(database_url, min_size=1, max_size=2, command_timeout=15)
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
@app.on_event("startup")
async def startup():
    global _db_pool, _monitor_task
    database_url = os.getenv("DATABASE_URL")
    if database_url:
        for attempt in range(12):
            try:
                _db_pool = await asyncpg.create_pool(database_url, min_size=1, max_size=2, command_timeout=15)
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
    if _http_client is not None and not _http_client.is_closed:
        await _http_client.aclose()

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
    # エンジン名が増え続けてもメモリを食わないよう古いものから間引く。
    if len(SEARXNG_ENGINE_STATUS) > 200:
        for old_name in sorted(SEARXNG_ENGINE_STATUS, key=lambda n: SEARXNG_ENGINE_STATUS[n].get("last_seen", ""))[: len(SEARXNG_ENGINE_STATUS) - 200]:
            del SEARXNG_ENGINE_STATUS[old_name]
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
        client = _get_http_client()
        page_response = await client.get(f"{UPTIME_KUMA_URL}/api/status-page/{UPTIME_KUMA_STATUS_SLUG}", timeout=8, follow_redirects=True)
        page_response.raise_for_status()
        heartbeat_response = await client.get(f"{UPTIME_KUMA_URL}/api/status-page/heartbeat/{UPTIME_KUMA_STATUS_SLUG}", timeout=8, follow_redirects=True)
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
