import asyncio
import ctypes
import gc
import hmac
import os
import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response


def _tune_malloc():
    """glibc malloc のアリーナ肥大で RSS が戻らなくなるのを抑える。

    集計はスレッドプールで走るため、スレッドごとにアリーナが増えると
    一時確保したメモリが解放後もプロセスに残り続ける（2026-12-28 実測で
    92MB→254MB）。環境変数を増やさず mallopt で同じ制限を掛ける。
    M_ARENA_MAX=-8 / M_TRIM_THRESHOLD=-1 / M_MMAP_THRESHOLD=-3。
    """
    try:
        libc = ctypes.CDLL("libc.so.6")
        libc.mallopt(-8, 2)        # アリーナは最大2つ
        libc.mallopt(-1, 65536)    # 64KB 空いたら OS へ返す
        libc.mallopt(-3, 65536)    # 64KB 以上は mmap（解放で即返却）
        return libc
    except Exception:
        return None


_LIBC = _tune_malloc()

# 障害表示のバナー: OFFLINE GIF（約1MB）の静止画版（約10KB）。
# GIFそのままでは重いため、障害検知時だけ /assets/offline.jpg を読み込む。
_OFFLINE_JPG_B64 = (
"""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"""
)


def _trim_memory():
    gc.collect()
    if _LIBC is not None:
        try:
            _LIBC.malloc_trim(0)
        except Exception:
            pass
    if _db_conn is not None:
        try:
            with _db_lock:
                _db_conn.execute("PRAGMA shrink_memory")
        except Exception:
            pass
    # SQLite ファイルのページキャッシュはコンテナのメモリ計測に乗るため、
    # 集計で読んだ分を定期的に手放す（汚れたページは落とされないので安全）。
    try:
        path = _db_path()
        for candidate in (path, path + "-wal"):
            fd = os.open(candidate, os.O_RDONLY)
            try:
                os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
            finally:
                os.close(fd)
    except Exception:
        pass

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
}
HEARTBEAT_NAMES = {
    "makumakubotmini": "Makumabot",
}
HEARTBEATS = {}
HEARTBEAT_TIMEOUT_SECONDS = 180
SEARXNG_ENGINE_STATUS = {}
# サポート招待の中央定義（本体 brand.SUPPORT_INVITE_URL と同じ値にそろえる）
SUPPORT_INVITE_URL = "https://discord.gg/B2vHwmTkAK"

app = FastAPI(title="Makumabot Status")
_cache = {"at": 0.0, "data": None}
_lock = asyncio.Lock()
_db_conn = None
_db_lock = threading.Lock()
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
# 一時確保とSQLiteページキャッシュをOSへ返す間隔。集計直後の山
# （2026-12-28実測で最大約159MB）が長く残らないよう60秒にする。
TRIM_INTERVAL_SECONDS = 60

def _get_http_client():
    # 毎回 AsyncClient（SSLコンテキスト・接続プール）を作り直すと
    # メモリ断片化とTLSハンドシェイクが増えるため、1つを共有する。
    global _http_client
    if _http_client is None or _http_client.is_closed:
        _http_client = httpx.AsyncClient(
            headers={"User-Agent": "MakumabotStatus/1.0"},
            limits=httpx.Limits(max_connections=10, max_keepalive_connections=2),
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
.stats{display:grid;grid-template-columns:repeat(3,1fr);gap:11px;margin:0 0 8px}.stat{padding:15px 16px;border:1.5px solid var(--line);border-radius:22px;background:var(--card)}.stat span{display:block;color:var(--muted);font-size:11px;font-weight:700}.stat b{font-size:24px;font-weight:850;overflow-wrap:anywhere}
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
.offline-banner{display:block;width:100%;max-width:560px;height:auto;border-radius:12px;margin:10px 0}.bar{height:8px;border-radius:99px;background:#26262f;overflow:hidden}.bar i{display:block;height:100%;border-radius:99px;background:var(--green);transition:width .4s ease}.bar i.slow{background:var(--yellow)}.bar i.down{background:var(--red);width:100%!important}
.panel{border:1.5px solid var(--line);border-radius:24px;background:var(--card);padding:17px 19px;margin:12px 0}.panel b{display:block;margin-bottom:5px}.panel p{margin:3px 0;color:var(--muted);font-size:13px}
.panel.alert{border-color:rgba(255,107,122,.55);background:rgba(255,107,122,.07)}.panel.alert b{color:#ff9ba6}
.links{display:flex;gap:9px;flex-wrap:wrap;margin-top:12px}.links a{text-decoration:none;font-weight:800;font-size:13px;padding:10px 16px;border-radius:99px;border:1.5px solid var(--line)}.links a.primary{background:var(--coral);border-color:var(--coral);color:#fff}
.timeline{border:1.5px solid var(--line);border-radius:24px;background:var(--card);padding:6px 18px}
.tl{display:grid;grid-template-columns:158px 10px minmax(0,1fr);gap:11px;padding:11px 0;border-bottom:1px solid rgba(247,107,105,.16)}.tl:last-child{border:0}
.tl time{font-size:11.5px;color:var(--muted);font-variant-numeric:tabular-nums}.tl i{width:9px;height:9px;border-radius:50%;background:var(--coral);margin-top:6px}.tl.failure i{background:var(--red)}.tl.recovery i{background:var(--green)}
.tl div{font-size:12.5px;overflow-wrap:anywhere}.tl small{display:block;color:var(--muted)}
.empty{color:var(--muted);font-size:12.5px;padding:12px 2px}
.tabs{display:flex;gap:6px;flex-wrap:wrap;margin:0 0 12px}.tabs button{border:1.5px solid var(--line);background:transparent;color:var(--muted);border-radius:99px;padding:7px 14px;font:inherit;font-size:12px;font-weight:800;cursor:pointer;min-height:36px}.tabs button[aria-pressed="true"]{background:var(--coral);border-color:var(--coral);color:#fff}
.svc details{border-top:1px solid rgba(247,107,105,.16);padding-top:8px}.svc summary{cursor:pointer;font-size:12px;font-weight:800;color:var(--coral2);padding:4px 0;list-style:none}.svc summary::-webkit-details-marker{display:none}.svc summary:after{content:" ▾"}.svc details[open ] summary:after{content:" ▴"}
.detail{display:flex;flex-direction:column;gap:9px;padding-top:8px;font-size:12px;color:var(--muted)}
.kv{display:grid;grid-template-columns:1fr auto;gap:2px 12px;font-variant-numeric:tabular-nums}.kv b{color:var(--ink);font-weight:800;text-align:right}
.uptime-row{display:grid;grid-template-columns:52px 1fr 64px;align-items:center;gap:9px;font-variant-numeric:tabular-nums}.uptime-row b{color:var(--ink);text-align:right}
.spark{width:100%;height:44px;display:block}.spark rect{fill:var(--green)}.spark rect.warn{fill:var(--yellow)}.spark rect.bad{fill:var(--red)}.spark rect.none{fill:#3a3a44}
.spark-label{display:flex;justify-content:space-between;font-size:10.5px}
.incident{border-left:3px solid var(--red);padding:2px 0 2px 9px}.incident.ok{border-color:var(--green)}
.tl-day{font-size:11px;font-weight:800;color:var(--coral2);padding:12px 0 2px;letter-spacing:.06em}
.tl-filter{display:flex;gap:6px;flex-wrap:wrap;margin:0 0 12px}.tl-filter button{border:1.5px solid var(--line);background:transparent;color:var(--muted);border-radius:99px;padding:6px 12px;font:inherit;font-size:11.5px;font-weight:700;cursor:pointer;min-height:34px}.tl-filter button[aria-pressed="true"]{background:var(--card2);color:var(--ink);border-color:var(--coral)}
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
<div class="stat"><span data-ja="平均応答時間" data-en="Avg. response">平均応答時間</span><b id="stAvg">—</b></div>
<div class="stat"><span id="stUptimeLabel">稼働率（24時間）</span><b id="stUptime">—</b></div>
</div>

<div id="incidentPanel" class="panel alert" hidden><b data-ja="現在確認されている問題" data-en="Current issues">現在確認されている問題</b><img id="offlineBanner" class="offline-banner" alt="MKSERVER OFFLINE" loading="lazy"><div id="incidentList"></div>
<p data-ja="復旧まで少しお待ちください。急ぎの連絡は公式サポートサーバーで受け付けています。" data-en="Please wait for recovery. For urgent matters, contact us on the official support server.">復旧まで少しお待ちください。急ぎの連絡は公式サポートサーバーで受け付けています。</p></div>
<div id="maintenance" class="panel" hidden><b data-ja="メンテナンス情報" data-en="Maintenance">メンテナンス情報</b><p id="maintenanceText"></p></div>

<h2><img src="https://cdn.discordapp.com/emojis/1584375838693130240.png?size=64" alt=""><span data-ja="公開サービス" data-en="Public services">公開サービス</span></h2>
<p class="note" data-ja="応答時間はこのページからの確認にかかった時間の目安です。各カードを開くと、稼働率・応答時間の推移・直近の障害を細かく見られます。稼働率は状態を確認できた時間をもとに計算しています。" data-en="Response time is an approximate measurement from this page. Open each card for uptime, response trends and recent incidents. Uptime is calculated over the time the state could be confirmed.">応答時間はこのページからの確認にかかった時間の目安です。各カードを開くと、稼働率・応答時間の推移・直近の障害を細かく見られます。稼働率は状態を確認できた時間をもとに計算しています。</p>
<div class="tabs" role="group" aria-label="period">
<button type="button" data-period="24h" aria-pressed="true">24時間</button>
<button type="button" data-period="7d" aria-pressed="false">7日間</button>
<button type="button" data-period="30d" aria-pressed="false">30日間</button>
</div>
<div class="grid" id="services"><div class="empty">状態を取得しています…</div></div>

<h2><img src="https://cdn.discordapp.com/emojis/1584163614892228718.png?size=64" alt=""><span data-ja="最近の状態変化" data-en="Recent changes">最近の状態変化</span></h2>
<p class="note" data-ja="障害の検知と復旧だけを表示しています。日付ごとにまとめ、サービスで絞り込めます。" data-en="Only incident detections and recoveries are shown, grouped by day and filterable by service.">障害の検知と復旧だけを表示しています。日付ごとにまとめ、サービスで絞り込めます。</p>
<div class="tl-filter" id="tlFilter"></div>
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
let lastData=null,period="24h",tlService="all";
// カードと履歴（Railwayサービス名）の対応。サイト系は同じ本体サービスの記録を使う。
const HISTORY_OF={bot:"Makumabot",site:"Makumabot",invite:"Makumabot",dashboard:"Makumabot",docs:"Makumabot","api-docs":"Makumabot",api:"Makumabot",mcp:"Makumabot",status:"MAKUMAKUBOT-status"};
const PUBLIC_NAMES={"Makumabot":"Makumabot","MAKUMAKUBOTmini":"Makumabot","makuma-board":"Makuma board","MAKUMAKUBOT-status":"Makumabot Status","makumabot-redirect":"Legacy URL redirect"};
function publicName(name){const ja={"makuma-board":"マクマ掲示板","makumabot-redirect":"旧URL転送"};return lang==="ja"?(ja[name]||PUBLIC_NAMES[name]||name):(PUBLIC_NAMES[name]||name)}
function fmtPct(v){return v==null?"—":v.toFixed(v>=99.95?1:2)+"%"}
function fmtDur(sec){if(sec==null||sec<0)return"—";const d=Math.floor(sec/86400),h=Math.floor(sec%86400/3600),m=Math.floor(sec%3600/60);if(d)return t(`${d}日${h}時間`,`${d}d ${h}h`);if(h)return t(`${h}時間${m}分`,`${h}h ${m}m`);return t(`${m}分`,`${m}m`)}
function ago(iso){if(!iso)return"";const sec=(Date.now()-new Date(iso))/1000;if(sec<90)return t("たった今","just now");return fmtDur(sec)+t("前"," ago")}
function sparkline(buckets){
 const wrap=el("div");if(!buckets||!buckets.length)return wrap;
 const w=300,h=44,bw=w/buckets.length;
 const svg=document.createElementNS("http://www.w3.org/2000/svg","svg");
 svg.setAttribute("viewBox",`0 0 ${w} ${h}`);svg.setAttribute("class","spark");svg.setAttribute("role","img");
 buckets.forEach((b,i)=>{
  const r=document.createElementNS("http://www.w3.org/2000/svg","rect");
  const ratio=b.online_ratio;const bh=ratio==null?6:Math.max(4,ratio*h);
  r.setAttribute("x",(i*bw+0.5).toFixed(1));r.setAttribute("y",(h-bh).toFixed(1));
  r.setAttribute("width",Math.max(1,bw-1).toFixed(1));r.setAttribute("height",bh.toFixed(1));r.setAttribute("rx","1.5");
  r.setAttribute("class",ratio==null?"none":ratio>=0.99?"":ratio>=0.9?"warn":"bad");
  const title=document.createElementNS("http://www.w3.org/2000/svg","title");
  title.textContent=new Date(b.t).toLocaleString(lang==="ja"?"ja-JP":"en-US")+" / "+(ratio==null?t("記録なし","no data"):fmtPct(ratio*100))+(b.avg_ms!=null?t(` / 平均 ${b.avg_ms} ms`,` / avg ${b.avg_ms} ms`):"");
  r.append(title);svg.append(r);
 });
 const labels=el("div","spark-label");
 labels.append(el("span","",new Date(buckets[0].t).toLocaleDateString(lang==="ja"?"ja-JP":"en-US",{month:"numeric",day:"numeric"})),el("span","",period==="24h"?t("1時間ごとの稼働割合","Hourly uptime ratio"):t("1日ごとの稼働割合","Daily uptime ratio")),el("span","",t("現在","now")));
 wrap.append(svg,labels);return wrap;
}
function detailBlock(s,hist,events){
 const box=el("div","detail");
 const h=hist&&hist[HISTORY_OF[s.id]];
 if(s.id==="bot"&&lastData&&lastData.bot){
  const b=lastData.bot,kv=el("div","kv");
  if(b.guild_count!=null)kv.append(el("span","",t("導入サーバー数","Servers")),el("b","",String(b.guild_count)));
  if(b.latency_ms!=null)kv.append(el("span","",t("Discordへの応答","Discord latency")),el("b","",b.latency_ms+" ms"));
  if(b.last_seen)kv.append(el("span","",t("最終報告","Last report")),el("b","",ago(b.last_seen)));
  if(kv.children.length)box.append(kv);
 }
 if(!h){box.append(el("span","",t("このサービスの履歴記録はありません。","No history recorded for this service.")));return box}
 for(const key of ["24h","7d","30d"]){
  const u=h.uptime[key],row=el("div","uptime-row");
  const bar=el("div","bar"),fill=el("i",u.percent==null?"":u.percent>=99?"":u.percent>=95?"slow":"down");
  fill.style.width=(u.percent==null?0:u.percent)+"%";bar.append(fill);
  row.append(el("span","",key==="24h"?t("24時間","24h"):key==="7d"?t("7日間","7d"):t("30日間","30d")),bar,el("b","",fmtPct(u.percent)));
  box.append(row);
 }
 box.append(sparkline(period==="24h"?h.hourly:h.daily.slice(period==="7d"?-7:undefined)));
 const kv=el("div","kv");
 if(h.response.avg_24h!=null)kv.append(el("span","",t("平均応答時間（24時間）","Avg response (24h)")),el("b","",h.response.avg_24h+" ms"));
 if(h.response.p95_24h!=null)kv.append(el("span","",t("応答時間 p95（24時間）","Response p95 (24h)")),el("b","",h.response.p95_24h+" ms"));
 if(h.state_since)kv.append(el("span","",t("現在の状態が続いている時間","Time in current state")),el("b","",fmtDur((Date.now()-new Date(h.state_since))/1000)));
 kv.append(el("span","",t("障害の検知（30日間）","Incidents detected (30d)")),el("b","",t(`${h.incidents_30d}回`,`${h.incidents_30d}`)));
 if(h.downtime_30d_minutes)kv.append(el("span","",t("停止していた時間の合計（30日間）","Total downtime (30d)")),el("b","",fmtDur(h.downtime_30d_minutes*60)));
 box.append(kv);
 const mine=(events||[]).filter(e=>e.service_name===HISTORY_OF[s.id]&&(["offline","error"].includes(e.new_state)||e.new_state==="online")).slice(0,3);
 for(const ev of mine){
  const failure=["offline","error"].includes(ev.new_state);
  box.append(el("div","incident"+(failure?"":" ok"),`${new Date(ev.created_at).toLocaleString(lang==="ja"?"ja-JP":"en-US")} ${failure?t("障害を検知","Incident detected"):t("復旧","Recovered")}`));
 }
 return box;
}
function render(services,checkedAt){
 const total=services.length,online=services.filter(s=>s.state==="online").length,issues=services.filter(s=>["error","offline","disconnected"].includes(s.state));
 $("stTotal").textContent=total;$("stOnline").textContent=online;$("stIssues").textContent=issues.length;
 const measured=services.map(s=>s.response_ms).filter(v=>v!=null);
 $("stAvg").textContent=measured.length?Math.round(measured.reduce((a,b)=>a+b,0)/measured.length)+" ms":"—";
 const hist=lastData?lastData.history:null;
 const main=hist&&hist["Makumabot"];
 $("stUptimeLabel").textContent=t("稼働率（","Uptime (")+(period==="24h"?t("24時間","24h"):period==="7d"?t("7日間","7d"):t("30日間","30d"))+")";
 $("stUptime").textContent=main?fmtPct(main.uptime[period].percent):"—";
 const when=checkedAt?new Date(checkedAt):new Date();
 $("stChecked").textContent=when.toLocaleTimeString(lang==="ja"?"ja-JP":"en-US",{hour:"2-digit",minute:"2-digit",second:"2-digit"});
 $("updated").textContent=t("最終確認：","Last checked: ")+when.toLocaleString(lang==="ja"?"ja-JP":"en-US")+"（"+ago(when.toISOString())+"）";
 const box=$("overall");box.className="overall "+(issues.length?"bad":online===total?"ok":"");
 $("headline").textContent=issues.length?t("一部サービスで問題を検知しています","Some services have issues"):online===total?t("すべて正常に稼働中","All systems operational"):t("状態を確認中","Checking status");
 $("summary").textContent=t(`稼働中 ${online} ／ 全 ${total} サービス`,`${online} of ${total} services operational`)+(main&&main.uptime[period].percent!=null?t(` · 稼働率 ${fmtPct(main.uptime[period].percent)}`,` · uptime ${fmtPct(main.uptime[period].percent)}`):"");
 const panel=$("incidentPanel");panel.hidden=!issues.length;const banner=$("offlineBanner");if(issues.length&&banner&&!banner.src)banner.src="/assets/offline.jpg";
 const list=$("incidentList");list.replaceChildren();
 for(const s of issues)list.append(el("p","",`${lang==="ja"?s.name:(s.name_en||s.name)}：${stateLabel(s.state)}`));
 const openIds=new Set([...document.querySelectorAll(".svc details[open]")].map(d=>d.dataset.svc));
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
  const h=hist&&hist[HISTORY_OF[s.id]];
  if(h&&h.uptime[period].percent!=null)meta.append(el("span","",t("稼働率 ","Uptime ")+fmtPct(h.uptime[period].percent)));
  if(s.detail)meta.append(el("span","",s.detail));
  const details=el("details");details.dataset.svc=s.id;if(openIds.has(s.id))details.open=true;
  details.append(el("summary","",t("詳しく見る","Details")),detailBlock(s,hist,lastData?lastData.events:[]));
  card.append(head,el("p","",lang==="ja"?desc[0]:desc[1]),bar,meta,details);
  if(s.url){const a=el("a","open",t("開く →","Open →"));a.href=s.url;card.append(a)}
  root.append(card);
 });
}
function renderTimeline(events){
 const all=(events||[]).filter(e=>PUBLIC_NAMES[e.service_name]&&(["offline","error"].includes(e.new_state)||e.new_state==="online"));
 const names=[...new Set(all.map(e=>e.service_name))];
 const filter=$("tlFilter");filter.replaceChildren();
 for(const name of ["all",...names]){
  const btn=el("button","",name==="all"?t("すべて","All"):publicName(name));btn.type="button";
  btn.setAttribute("aria-pressed",String(tlService===name));
  btn.onclick=()=>{tlService=name;if(lastData)renderTimeline(lastData.events)};
  filter.append(btn);
 }
 const root=$("timeline");root.replaceChildren();
 const rows=all.filter(e=>tlService==="all"||e.service_name===tlService).slice(0,50);
 if(!rows.length){root.append(el("div","empty",t("最近の障害・復旧は記録されていません。","No recent incidents or recoveries recorded.")));return}
 let lastDay="";
 for(const ev of rows){
  const when=new Date(ev.created_at);
  const day=when.toLocaleDateString(lang==="ja"?"ja-JP":"en-US",{year:"numeric",month:"long",day:"numeric",weekday:"short"});
  if(day!==lastDay){root.append(el("div","tl-day",day));lastDay=day}
  const failure=["offline","error"].includes(ev.new_state),recovery=ev.new_state==="online";
  const item=el("div","tl"+(failure?" failure":recovery?" recovery":""));
  const note=recovery?(ev.message&&ev.message.includes("復旧まで")?ev.message.replace("復旧を検知","").trim():t("稼働を再開しました","Recovered")):t("停止または障害を検知しました","Outage or incident detected");
  const body=el("div");body.append(el("b","",publicName(ev.service_name)),el("small","",note));
  item.append(el("time","",when.toLocaleTimeString(lang==="ja"?"ja-JP":"en-US",{hour:"2-digit",minute:"2-digit"})),el("i"),body);root.append(item);
 }
}
async function refresh(){
 try{
  const [pr,br,er,hr]=await Promise.all([fetch("/api/public-status",{cache:"no-store"}),fetch("/api/bot-status",{cache:"no-store"}),fetch("/api/events",{cache:"no-store"}),fetch("/api/history",{cache:"no-store"}).catch(()=>null)]);
  const pub=await pr.json(),bots=await br.json(),ev=await er.json();
  const hist=hr&&hr.ok?(await hr.json()).services:null;
  if(!pr.ok)throw new Error("unavailable");
  const bot=(bots.bots||[]).find(b=>b.id==="makumakubotmini")||{};
  const botSvc={id:"bot",icon:"bot",name:"Makumabot Bot",name_en:"Makumabot Bot",url:"https://makumabot.up.railway.app/invite",
   state:bot.state==="online"?"online":bot.state==="disconnected"?"disconnected":"checking",
   response_ms:bot.latency_ms??null,
   detail:bot.guild_count!=null?t(`導入 ${bot.guild_count} サーバー`,`${bot.guild_count} servers`):""};
  lastData={services:[botSvc,...(pub.services||[])],checkedAt:pub.checked_at,events:ev.events||[],history:hist,bot,maintenance:pub.maintenance};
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
 document.querySelectorAll("[data-period]").forEach(b=>{b.textContent=lang==="ja"?{"24h":"24時間","7d":"7日間","30d":"30日間"}[b.dataset.period]:{"24h":"24 hours","7d":"7 days","30d":"30 days"}[b.dataset.period]});
 if(lastData){render(lastData.services,lastData.checkedAt);renderTimeline(lastData.events)}
}
document.querySelectorAll("[data-period]").forEach(b=>b.onclick=()=>{period=b.dataset.period;document.querySelectorAll("[data-period]").forEach(x=>x.setAttribute("aria-pressed",String(x===b)));if(lastData)render(lastData.services,lastData.checkedAt)});
$("themeToggle").onclick=()=>{document.body.classList.toggle("light");try{localStorage.setItem("mk-theme",document.body.classList.contains("light")?"light":"dark")}catch(e){}applyLang()};
$("langToggle").onclick=()=>{lang=lang==="ja"?"en":"ja";try{localStorage.setItem("mk-lang",lang)}catch(e){}applyLang()};
$("refreshBtn").onclick=refresh;
applyLang();refresh();setInterval(refresh,60000);
</script></body></html>
""".replace("__SUPPORT_INVITE_URL__", SUPPORT_INVITE_URL)

async def _probe_head(client, url, timeout=5.0):
    """応答の有無と速さだけ測る。本文はダウンロードしない。

    以前は client.get で各サービスのトップページ全文を毎分落としており、
    一時確保がアリーナに残って RSS 肥大の一因になっていた。
    戻り値は (ステータスコード, 応答ms)。
    """
    started = time.perf_counter()
    async with client.stream("GET", url, timeout=timeout, follow_redirects=True) as response:
        return response.status_code, round((time.perf_counter() - started) * 1000)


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
                        _code, latency = await _probe_head(client, "https://" + domain, timeout=5.0)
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
    base = {k: service[k] for k in ("id", "icon", "name", "name_en", "url")}
    try:
        status_code, latency = await _probe_head(client, service["probe"], timeout=6.0)
        # 4xx は入口が応答している状態として扱う（MCPの405、認証必須の401など）。
        state = "online" if status_code < 500 else "error"
        return {**base, "state": state, "response_ms": latency}
    except Exception:
        return {**base, "state": "error", "response_ms": None}

@app.get("/assets/offline.jpg")
async def offline_banner():
    import base64 as _b64
    return Response(content=_b64.b64decode(_OFFLINE_JPG_B64),
                    media_type="image/jpeg",
                    headers={"Cache-Control": "public, max-age=86400"})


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


def _db_path():
    path = os.getenv("STATUS_DB_PATH", "")
    if path:
        return path
    if os.path.isdir("/data"):
        return "/data/status.db"
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "status.db")


def _now_iso():
    return datetime.now(timezone.utc).isoformat()


def _parse_iso(value):
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _db_init():
    global _db_conn
    path = _db_path()
    directory = os.path.dirname(path)
    if directory:
        os.makedirs(directory, exist_ok=True)
    _db_conn = sqlite3.connect(path, check_same_thread=False)
    _db_conn.row_factory = sqlite3.Row
    with _db_lock:
        _db_conn.executescript("""
            PRAGMA journal_mode=WAL;
            PRAGMA cache_size=-512;
            PRAGMA mmap_size=0;
            PRAGMA temp_store=FILE;
            PRAGMA synchronous=NORMAL;
            PRAGMA journal_size_limit=1048576;
            PRAGMA wal_autocheckpoint=100;
            CREATE TABLE IF NOT EXISTS service_states (
                service_id TEXT PRIMARY KEY,
                project_name TEXT NOT NULL,
                service_name TEXT NOT NULL,
                state TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS service_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                service_id TEXT NOT NULL,
                project_name TEXT NOT NULL,
                service_name TEXT NOT NULL,
                previous_state TEXT NOT NULL,
                new_state TEXT NOT NULL,
                message TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS service_events_created_idx ON service_events(created_at DESC);
            CREATE TABLE IF NOT EXISTS service_samples (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                service_id TEXT NOT NULL,
                state TEXT NOT NULL,
                response_ms INTEGER,
                sampled_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS service_samples_cover_idx ON service_samples(service_id, sampled_at, state, response_ms);
            DROP INDEX IF EXISTS service_samples_service_time_idx;
        """)
        _db_conn.commit()
    return path



def _persist_events_sync(data, record_sample=True):
    notices = []
    if _db_conn is None or data.get("notice"):
        return notices
    now = _now_iso()
    with _db_lock:
        for project in data.get("projects", []):
            for service in project.get("services", []):
                row = _db_conn.execute(
                    "SELECT state FROM service_states WHERE service_id=?", (service["id"],)
                ).fetchone()
                if record_sample:
                    _db_conn.execute(
                        "INSERT INTO service_samples(service_id,state,response_ms,sampled_at) VALUES(?,?,?,?)",
                        (service["id"], service["state"], service.get("response_ms"), now),
                    )
                if row is None:
                    _db_conn.execute(
                        "INSERT INTO service_states(service_id, project_name, service_name, state, updated_at) VALUES(?,?,?,?,?)",
                        (service["id"], project["name"], service["name"], service["state"], now),
                    )
                elif row["state"] != service["state"]:
                    old, new = row["state"], service["state"]
                    labels = {"online":"稼働中","offline":"停止中","error":"障害","deploying":"デプロイ中","sleeping":"スリープ","unknown":"状態不明"}
                    if new == "online" and old in ("offline", "error", "unknown"):
                        failure = _db_conn.execute(
                            "SELECT created_at FROM service_events WHERE service_id=? AND new_state IN ('offline','error') ORDER BY created_at DESC LIMIT 1",
                            (service["id"],),
                        ).fetchone()
                        duration = ""
                        if failure:
                            failure_at = _parse_iso(failure["created_at"])
                            if failure_at:
                                seconds = max(0, int((datetime.now(timezone.utc) - failure_at).total_seconds()))
                                duration = f"（復旧まで {seconds//3600}時間{(seconds%3600)//60}分）"
                        message = "復旧を検知" + duration
                    elif new in ("offline", "error"):
                        message = "停止・障害を検知"
                    else:
                        message = labels.get(old, old) + " → " + labels.get(new, new)
                    _db_conn.execute(
                        "INSERT INTO service_events(service_id, project_name, service_name, previous_state, new_state, message, created_at) VALUES(?,?,?,?,?,?,?)",
                        (service["id"], project["name"], service["name"], old, new, message, now),
                    )
                    _db_conn.execute(
                        "UPDATE service_states SET project_name=?, service_name=?, state=?, updated_at=? WHERE service_id=?",
                        (project["name"], service["name"], new, now, service["id"]),
                    )
                    # Serverless対象の起床（sleeping→online）では通知しない。
                    if new in ("offline", "error") or (new == "online" and old in ("offline", "error", "unknown")):
                        notices.append((project["name"], service["name"], message))
        _db_conn.commit()
    return notices


async def persist_events(data, record_sample=True):
    notices = await asyncio.to_thread(_persist_events_sync, data, record_sample)
    for project_name, service_name, message in notices:
        await send_discord_notice(project_name, service_name, message)


async def send_discord_notice(project_name, service_name, message):
    if not DISCORD_WEBHOOK_URL:
        return
    try:
        await _get_http_client().post(DISCORD_WEBHOOK_URL, json={"content": f"【Makumabot Status】\n{project_name} / {service_name}\n{message}"}, timeout=8)
    except Exception:
        pass


def _cleanup_old_samples_sync():
    if _db_conn is None:
        return
    cutoff = (datetime.now(timezone.utc) - timedelta(days=SAMPLE_RETENTION_DAYS)).isoformat()
    with _db_lock:
        _db_conn.execute("DELETE FROM service_samples WHERE sampled_at < ?", (cutoff,))
        _db_conn.commit()


async def cleanup_old_samples():
    await asyncio.to_thread(_cleanup_old_samples_sync)


async def monitor_loop():
    last_sample_at = 0.0
    last_cleanup_at = 0.0
    last_trim_at = 0.0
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
            if now - last_trim_at >= TRIM_INTERVAL_SECONDS:
                # 一時確保で膨らんだヒープを定期的に OS へ返す。
                await asyncio.to_thread(_trim_memory)
                last_trim_at = now
            _cache.update(at=time.monotonic(), data=result)
        except Exception:
            pass
        await asyncio.sleep(CACHE_SECONDS)

@app.on_event("startup")
async def startup():
    global _monitor_task
    # DB アクセスは _db_lock で直列化されているため、スレッドを増やしても
    # 速くならず malloc アリーナだけ増える。2本に絞る。
    asyncio.get_running_loop().set_default_executor(
        ThreadPoolExecutor(max_workers=2, thread_name_prefix="status-db")
    )
    try:
        _db_init()
    except Exception:
        pass
    _monitor_task = asyncio.create_task(monitor_loop())


@app.on_event("shutdown")
async def shutdown():
    if _monitor_task:
        _monitor_task.cancel()
    if _db_conn is not None:
        _db_conn.close()
    if _http_client is not None and not _http_client.is_closed:
        await _http_client.aclose()


_uptime_cache = {"at": 0.0, "data": None}


def _uptime_sync():
    """全サービスの稼働率を、サンプルを全件保持せず1行ずつ集計する。

    以前はサービスごとに30日分を fetchall してリスト化しており、
    一時確保がアリーナに残って RSS 肥大の一因になっていた。
    計算方法（分母は記録が始まってからの経過時間）は従来どおり。
    """
    if _db_conn is None:
        return {}
    now = datetime.now(timezone.utc)
    since = (now - timedelta(days=30)).isoformat()
    windows = (("24h", now - timedelta(days=1)),
               ("7d", now - timedelta(days=7)),
               ("30d", now - timedelta(days=30)))
    result = {}
    with _db_lock:
        ids = [r[0] for r in _db_conn.execute(
            "SELECT DISTINCT service_id FROM service_samples")]
        for service_id in ids:
            first_at = None
            prev_state = None
            prev_at = None
            up = {key: 0.0 for key, _ in windows}
            cursor = _db_conn.execute(
                "SELECT state, sampled_at FROM service_samples "
                "WHERE service_id=? AND sampled_at >= ? ORDER BY sampled_at",
                (service_id, since),
            )
            for state, sampled_at in cursor:
                at = _parse_iso(sampled_at)
                if at is None:
                    continue
                if first_at is None:
                    first_at = at
                if prev_at is not None and prev_state == "online":
                    for key, window_start in windows:
                        a = max(window_start, first_at, prev_at)
                        b = min(now, at)
                        if b > a:
                            up[key] += (b - a).total_seconds()
                prev_state, prev_at = state, at
            if first_at is None:
                continue
            if prev_state == "online":
                for key, window_start in windows:
                    a = max(window_start, first_at, prev_at)
                    if now > a:
                        up[key] += (now - a).total_seconds()
            values = {}
            for key, window_start in windows:
                covered = max(0.0, (now - max(window_start, first_at)).total_seconds())
                values[key] = {
                    "percent": round(up[key] / covered * 100, 2) if covered > 0 else None,
                    "coverage_hours": round(covered / 3600, 1),
                }
            result[service_id] = values
    # 集計で読んだSQLiteページキャッシュと一時確保をすぐOSへ返す。
    _trim_memory()
    return result


@app.get("/api/uptime")
async def uptime():
    # サンプル自体が5分間隔のため、集計結果も5分キャッシュで十分。
    now = time.monotonic()
    if _uptime_cache["data"] is not None and now - _uptime_cache["at"] < 300:
        return JSONResponse(_uptime_cache["data"])
    data = {"uptime": await asyncio.to_thread(_uptime_sync)}
    _uptime_cache.update(at=time.monotonic(), data=data)
    return JSONResponse(data)

def _events_sync():
    if _db_conn is None:
        return None
    with _db_lock:
        rows = _db_conn.execute("""
            SELECT service_id, project_name, service_name, previous_state, new_state, message, created_at
            FROM service_events ORDER BY created_at DESC LIMIT 150
        """).fetchall()
    return [
        {"service_id": r["service_id"], "project_name": r["project_name"],
         "service_name": r["service_name"], "previous_state": r["previous_state"],
         "new_state": r["new_state"], "message": r["message"],
         "created_at": r["created_at"]}
        for r in rows
    ]


@app.get("/api/events")
async def events():
    rows = await asyncio.to_thread(_events_sync)
    if rows is None:
        return JSONResponse({"events": [], "notice": "履歴データベースに接続できません"})
    return JSONResponse({"events": rows})


# 公開ページで履歴を見せるサービス（Railwayサービス名）。
# 内部サービス名や判定条件は公開しないため、ここで絞る。
HISTORY_SERVICES = ("Makumabot", "MAKUMAKUBOT-status", "makumabot-redirect")
_history_cache = {"at": 0.0, "data": None}


def _history_sync():
    """公開サービス分の稼働率・応答時間推移を既存サンプルから集計する。

    稼働率の分母は「状態を確認できた時間」（online/offline/error）だけ。
    unknown/deploying/sleeping の時間は分母に入れない（確認できなかった
    時間を停止扱いにすると、実態より悪い数字になるため）。
    新しいプローブは増やさず、記録済みサンプルの集計のみ。
    サンプルは全件保持せず1行ずつ集計する（一時確保で RSS が
    膨らんだまま戻らなくなるのを防ぐため。計算方法は従来どおり）。
    """
    if _db_conn is None:
        return {}
    now = datetime.now(timezone.utc)
    since = now - timedelta(days=30)
    known_states = ("online", "offline", "error")
    result = {}
    with _db_lock:
        states = {
            r["service_name"]: r
            for r in _db_conn.execute(
                "SELECT service_id, service_name, state, updated_at FROM service_states"
            )
            if r["service_name"] in HISTORY_SERVICES
        }
        for name in HISTORY_SERVICES:
            row = states.get(name)
            if row is None:
                continue
            service_id = row["service_id"]
            windows = (("24h", now - timedelta(days=1)),
                       ("7d", now - timedelta(days=7)),
                       ("30d", since))
            known = {key: 0.0 for key, _ in windows}
            up = {key: 0.0 for key, _ in windows}
            # バケット集計: [サンプル数, 確認できた数, online数, 応答ms合計, 応答ms件数]
            hourly_start = now - timedelta(hours=24)
            daily_start = now - timedelta(hours=24 * 30)
            hourly = [[0, 0, 0, 0, 0] for _ in range(24)]
            daily = [[0, 0, 0, 0, 0] for _ in range(30)]
            recent_ms = []
            first_at = None
            prev_state = None
            prev_at = None

            def add_interval(state, a_from, b_to):
                if state not in known_states:
                    return
                for key, window_start in windows:
                    a = max(window_start, first_at, a_from)
                    b = min(now, b_to)
                    if b > a:
                        known[key] += (b - a).total_seconds()
                        if state == "online":
                            up[key] += (b - a).total_seconds()

            cursor = _db_conn.execute(
                "SELECT state, response_ms, sampled_at FROM service_samples "
                "WHERE service_id=? AND sampled_at >= ? ORDER BY sampled_at",
                (service_id, since.isoformat()),
            )
            for state, ms, sampled_at in cursor:
                at = _parse_iso(sampled_at)
                if at is None:
                    continue
                if first_at is None:
                    first_at = at
                if prev_at is not None:
                    add_interval(prev_state, prev_at, at)
                for buckets, bucket_start, bucket_seconds in (
                        (hourly, hourly_start, 3600), (daily, daily_start, 86400)):
                    index = int((at - bucket_start).total_seconds() // bucket_seconds)
                    if 0 <= index < len(buckets):
                        bucket = buckets[index]
                        bucket[0] += 1
                        if state in known_states:
                            bucket[1] += 1
                            if state == "online":
                                bucket[2] += 1
                        if ms is not None:
                            bucket[3] += ms
                            bucket[4] += 1
                if ms is not None and at >= now - timedelta(days=1):
                    recent_ms.append(ms)
                prev_state, prev_at = state, at
            if prev_at is not None:
                add_interval(prev_state, prev_at, now)
            recent_ms.sort()

            incidents = 0
            downtime_minutes = 0.0
            failure_at = None
            for new_state, created_at in _db_conn.execute(
                    "SELECT new_state, created_at FROM service_events "
                    "WHERE service_id=? AND created_at >= ? ORDER BY created_at",
                    (service_id, since.isoformat())):
                if new_state in ("offline", "error"):
                    incidents += 1
                at = _parse_iso(created_at)
                if at is None:
                    continue
                if new_state in ("offline", "error") and failure_at is None:
                    failure_at = at
                elif new_state == "online" and failure_at is not None:
                    downtime_minutes += max(0.0, (at - failure_at).total_seconds() / 60)
                    failure_at = None

            def bucket_rows(buckets, bucket_start, bucket_hours):
                return [{
                    "t": (bucket_start + timedelta(hours=bucket_hours * i)).isoformat(),
                    "online_ratio": round(b[2] / b[1], 3) if b[1] else None,
                    "avg_ms": round(b[3] / b[4]) if b[4] else None,
                    "samples": b[0],
                } for i, b in enumerate(buckets)]

            result[name] = {
                "state": row["state"],
                "state_since": row["updated_at"],
                "uptime": {
                    key: {
                        "percent": round(up[key] / known[key] * 100, 2) if known[key] >= 3600 else None,
                        "known_hours": round(known[key] / 3600, 1),
                    } for key, _ in windows
                },
                "hourly": bucket_rows(hourly, hourly_start, 1),
                "daily": bucket_rows(daily, daily_start, 24),
                "response": {
                    "avg_24h": round(sum(recent_ms) / len(recent_ms)) if recent_ms else None,
                    "p95_24h": recent_ms[min(len(recent_ms) - 1, int(len(recent_ms) * 0.95))] if recent_ms else None,
                },
                "incidents_30d": incidents,
                "downtime_30d_minutes": round(downtime_minutes),
            }
    # 集計で読んだSQLiteページキャッシュと一時確保をすぐOSへ返す。
    _trim_memory()
    return result

@app.get("/api/history")
async def history():
    now = time.monotonic()
    if _history_cache["data"] is not None and now - _history_cache["at"] < 300:
        return JSONResponse(_history_cache["data"])
    data = {"services": await asyncio.to_thread(_history_sync)}
    _history_cache.update(at=time.monotonic(), data=data)
    return JSONResponse(data)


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


@app.get("/healthz")
async def health():
    return {"ok": True}
