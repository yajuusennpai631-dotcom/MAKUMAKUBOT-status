import pathlib
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import app


def _seed(tmp_path, monkeypatch):
    monkeypatch.setenv("STATUS_DB_PATH", str(tmp_path / "status.db"))
    app._db_init()
    now = datetime.now(timezone.utc)
    with app._db_lock:
        app._db_conn.execute(
            "INSERT INTO service_states VALUES(?,?,?,?,?)",
            ("svc1", "マクマクボット", "Makumabot", "online", (now - timedelta(hours=2)).isoformat()),
        )
        # 24時間分を1時間ごとに記録。うち2時間は error、6時間は unknown。
        for hours_ago in range(24, 0, -1):
            at = now - timedelta(hours=hours_ago)
            state = "error" if hours_ago in (5, 4) else "unknown" if hours_ago > 18 else "online"
            app._db_conn.execute(
                "INSERT INTO service_samples(service_id,state,response_ms,sampled_at) VALUES(?,?,?,?)",
                ("svc1", state, 100 if state == "online" else None, at.isoformat()),
            )
        app._db_conn.execute(
            "INSERT INTO service_events(service_id,project_name,service_name,previous_state,new_state,message,created_at) VALUES(?,?,?,?,?,?,?)",
            ("svc1", "マクマクボット", "Makumabot", "online", "error", "停止・障害を検知", (now - timedelta(hours=5)).isoformat()),
        )
        app._db_conn.execute(
            "INSERT INTO service_events(service_id,project_name,service_name,previous_state,new_state,message,created_at) VALUES(?,?,?,?,?,?,?)",
            ("svc1", "マクマクボット", "Makumabot", "error", "online", "復旧を検知", (now - timedelta(hours=3)).isoformat()),
        )
        # 公開対象外のサービスは履歴に出さない
        app._db_conn.execute(
            "INSERT INTO service_states VALUES(?,?,?,?,?)",
            ("svc2", "内部", "searxng", "online", now.isoformat()),
        )
        app._db_conn.commit()
    return now


def test_history_excludes_unknown_from_uptime(tmp_path, monkeypatch):
    _seed(tmp_path, monkeypatch)
    result = app._history_sync()
    assert set(result) == {"Makumabot"}
    hist = result["Makumabot"]
    # unknown の6時間は分母に入らない。known は約18時間、online 約16時間。
    assert hist["uptime"]["24h"]["known_hours"] < 19
    assert 85 < hist["uptime"]["24h"]["percent"] < 95
    assert len(hist["hourly"]) == 24
    assert len(hist["daily"]) == 30
    assert hist["response"]["avg_24h"] == 100
    assert hist["incidents_30d"] == 1
    assert hist["downtime_30d_minutes"] == 120
    app._db_conn.close()
    app._db_conn = None


def test_page_has_detail_ui():
    for marker in ("data-period", "詳しく見る", "/api/history", "tlFilter", "stUptime"):
        assert marker in app.PAGE
    # Railwayサービス名の変更（MAKUMAKUBOTmini→Makumabot）に追随している
    assert '"Makumabot":"Makumabot"' in app.PAGE
