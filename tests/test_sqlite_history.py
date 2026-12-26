import importlib.util
import os
import sys
import types


def _load_app(tmp_path):
    # httpx / asyncpg / fastapi が無い環境でも読み込めるよう最小スタブを入れる
    for name in ("httpx", "asyncpg"):
        if name not in sys.modules:
            try:
                importlib.import_module(name)
            except ImportError:
                stub = types.ModuleType(name)
                stub.AsyncClient = object
                stub.Limits = object
                stub.HTTPError = Exception
                sys.modules[name] = stub
    if "fastapi" not in sys.modules:
        try:
            importlib.import_module("fastapi")
        except ImportError:
            fastapi = types.ModuleType("fastapi")

            class _App:
                def __init__(self, *a, **k):
                    pass

                def get(self, *a, **k):
                    return lambda fn: fn

                post = get
                on_event = get

            fastapi.FastAPI = _App
            fastapi.Request = object
            responses = types.ModuleType("fastapi.responses")
            responses.HTMLResponse = object
            responses.JSONResponse = lambda content, status_code=200: content
            sys.modules["fastapi"] = fastapi
            sys.modules["fastapi.responses"] = responses
    os.environ["STATUS_DB_PATH"] = str(tmp_path / "status.db")
    spec = importlib.util.spec_from_file_location(
        "status_app_sqlite", os.path.join(os.path.dirname(__file__), "..", "app.py")
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_sqlite_persist_events_uptime_and_cleanup(tmp_path):
    app = _load_app(tmp_path)
    app._db_init()
    data = {"projects": [{"name": "P", "services": [
        {"id": "svc1", "name": "S1", "state": "online", "response_ms": 12},
    ]}]}
    assert app._persist_events_sync(data) == []
    data["projects"][0]["services"][0]["state"] = "offline"
    notices = app._persist_events_sync(data)
    assert notices and notices[0][1] == "S1"
    events = app._events_sync()
    assert len(events) == 1 and events[0]["new_state"] == "offline"
    uptime = app._uptime_sync()
    assert "svc1" in uptime and uptime["svc1"]["24h"]["percent"] is not None
    app._cleanup_old_samples_sync()
    # 古いサンプルは消える
    with app._db_lock:
        app._db_conn.execute(
            "INSERT INTO service_samples(service_id,state,response_ms,sampled_at) VALUES('svc1','online',1,'2020-01-01T00:00:00+00:00')"
        )
        app._db_conn.commit()
    app._cleanup_old_samples_sync()
    with app._db_lock:
        count = app._db_conn.execute(
            "SELECT COUNT(*) FROM service_samples WHERE sampled_at < '2021-01-01'"
        ).fetchone()[0]
    assert count == 0
