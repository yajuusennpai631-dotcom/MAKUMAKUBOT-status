import pathlib
from datetime import datetime, timedelta, timezone

import app


def _seed(tmp_path, monkeypatch):
    monkeypatch.setenv("STATUS_DB_PATH", str(tmp_path / "status.db"))
    app._db_init()
    now = datetime.now(timezone.utc)
    rows = []
    with app._db_lock:
        app._db_conn.execute(
            "INSERT INTO service_states VALUES(?,?,?,?,?)",
            ("svc1", "P", "Makumabot", "online", now.isoformat()),
        )
        # 10日分を30分ごとに。状態と応答時間を混ぜる。
        for i in range(10 * 48, 0, -1):
            at = now - timedelta(minutes=30 * i + 7)
            state = "error" if i % 97 == 0 else "unknown" if i % 53 == 0 else "online"
            ms = None if state != "online" else 80 + (i % 7) * 10
            rows.append((state, ms, at))
            app._db_conn.execute(
                "INSERT INTO service_samples(service_id,state,response_ms,sampled_at)"
                " VALUES(?,?,?,?)",
                ("svc1", state, ms, at.isoformat()),
            )
        app._db_conn.commit()
    return now, rows


def test_history_streaming_matches_brute_force(tmp_path, monkeypatch):
    now, rows = _seed(tmp_path, monkeypatch)
    hist = app._history_sync()["Makumabot"]
    for key, days in (("24h", 1), ("7d", 7), ("30d", 30)):
        first = max(now - timedelta(days=days), rows[0][2])
        known = up = 0.0
        for i, (state, _ms, at) in enumerate(rows):
            a = max(first, at)
            b = min(now, rows[i + 1][2] if i + 1 < len(rows) else now)
            if b <= a or state not in ("online", "offline", "error"):
                continue
            known += (b - a).total_seconds()
            if state == "online":
                up += (b - a).total_seconds()
        assert hist["uptime"][key]["known_hours"] == round(known / 3600, 1)
        assert hist["uptime"][key]["percent"] == round(up / known * 100, 2)
    # 日ごとのバケットのサンプル数合計は、範囲内の記録数と一致する
    daily_start = now - timedelta(hours=24 * 30)
    expected = sum(1 for _s, _m, at in rows if daily_start <= at < now)
    assert sum(b["samples"] for b in hist["daily"]) == expected
    hourly_start = now - timedelta(hours=24)
    expected_h = sum(1 for _s, _m, at in rows if hourly_start <= at < now)
    assert sum(b["samples"] for b in hist["hourly"]) == expected_h
    app._db_conn.close()
    app._db_conn = None


def test_uptime_streaming_and_sqlite_pragmas(tmp_path, monkeypatch):
    _seed(tmp_path, monkeypatch)
    uptime = app._uptime_sync()
    assert uptime["svc1"]["30d"]["coverage_hours"] > 239
    assert 95 < uptime["svc1"]["30d"]["percent"] <= 100
    with app._db_lock:
        cache = app._db_conn.execute("PRAGMA cache_size").fetchone()[0]
        mmap = app._db_conn.execute("PRAGMA mmap_size").fetchone()[0]
    assert cache == -512
    assert mmap == 0
    app._db_conn.close()
    app._db_conn = None


def test_trim_interval_and_trim_after_aggregation(tmp_path, monkeypatch):
    assert app.TRIM_INTERVAL_SECONDS == 60
    _seed(tmp_path, monkeypatch)
    calls = []
    monkeypatch.setattr(app, "_trim_memory", lambda: calls.append(1))
    app._uptime_sync()
    app._history_sync()
    assert len(calls) == 2
    app._db_conn.close()
    app._db_conn = None


def test_no_asyncpg_dependency():
    root = pathlib.Path(__file__).resolve().parents[1]
    assert "asyncpg" not in (root / "app.py").read_text()
    assert "asyncpg" not in (root / "requirements.txt").read_text()
