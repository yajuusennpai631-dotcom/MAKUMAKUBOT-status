import asyncio
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import app


class FakeResponse:
    status_code = 200


class FakeClient:
    """Records probe GETs instead of touching the network."""

    probed = []
    is_closed = False

    def __init__(self, *args, **kwargs):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def get(self, url, **kwargs):
        FakeClient.probed.append(url)
        return FakeResponse()

    def stream(self, method, url, **kwargs):
        # プローブは本文を落とさず stream で応答だけ確認する
        FakeClient.probed.append(url)
        client = self

        class Ctx:
            async def __aenter__(self):
                return FakeResponse()

            async def __aexit__(self, *exc):
                return False

        return Ctx()


SERVICES = [
    ("1", "searxng", "searxng.example"),
    ("2", "makumabot-redirect", "redirect.example"),
    ("3", "Makumabot", "bot.example"),
]


def fake_gql_factory():
    async def fake_gql(client, query, variables=None):
        variables = variables or {}
        if "workspaceId" in variables:
            return {
                "projects": {
                    "edges": [
                        {
                            "node": {
                                "id": "p1",
                                "name": "proj",
                                "services": {
                                    "edges": [
                                        {"node": {"id": sid, "name": name}}
                                        for sid, name, _ in SERVICES
                                    ]
                                },
                                "environments": {
                                    "edges": [{"node": {"id": "e1", "name": "production"}}]
                                },
                            }
                        }
                    ]
                }
            }
        domain = next(d for sid, _, d in SERVICES if sid == variables["serviceId"])
        return {
            "serviceInstance": {
                "serviceName": "x",
                "latestDeployment": {"status": "SUCCESS", "createdAt": "2026-01-01T00:00:00Z"},
                "domains": {
                    "serviceDomains": [{"domain": domain}],
                    "customDomains": [],
                },
            }
        }

    return fake_gql


def test_sleepable_services_are_not_probed(monkeypatch):
    FakeClient.probed = []
    monkeypatch.setattr(app, "TOKEN", "test-token")
    monkeypatch.setattr(app, "gql", fake_gql_factory())
    monkeypatch.setattr(app.httpx, "AsyncClient", FakeClient)
    if hasattr(app, "_http_client"):
        monkeypatch.setattr(app, "_http_client", None)

    result = asyncio.run(app.fetch_status())

    services = {s["name"]: s for s in result["projects"][0]["services"]}
    # Serverless対象はプローブせず、デプロイ状態(SUCCESS→online)で表示する
    assert FakeClient.probed == ["https://bot.example"]
    assert services["searxng"]["state"] == "online"
    assert services["searxng"]["response_ms"] is None
    assert services["makumabot-redirect"]["state"] == "online"
    assert services["makumabot-redirect"]["response_ms"] is None
    # 通常サービスは従来どおりレイテンシ計測する
    assert services["Makumabot"]["state"] == "online"
    assert services["Makumabot"]["response_ms"] is not None


class FakeConn:
    def __init__(self, state="sleeping"):
        self.state = state
        self.executed = []

    async def fetchrow(self, query, *args):
        if "service_states" in query:
            return {"state": self.state}
        return None

    async def execute(self, query, *args):
        self.executed.append(query)
        return "DELETE 3" if query.startswith("DELETE") else "INSERT 0 1"


class FakePool:
    def __init__(self, conn):
        self.conn = conn

    def acquire(self):
        conn = self.conn

        class Ctx:
            async def __aenter__(self):
                return conn

            async def __aexit__(self, *exc):
                return False

        return Ctx()


def _data(state="online"):
    return {"projects": [{"name": "p", "services": [
        {"id": "1", "name": "searxng", "state": state, "response_ms": None}]}]}


def _init_db(tmp_path, monkeypatch, state):
    monkeypatch.setenv("STATUS_DB_PATH", str(tmp_path / "status.db"))
    app._db_init()
    with app._db_lock:
        app._db_conn.execute(
            "INSERT INTO service_states VALUES(?,?,?,?,?)",
            ("1", "p", "searxng", state, "2026-12-27T00:00:00+00:00"),
        )
        app._db_conn.commit()


def test_sample_thinning_and_no_wake_notice(tmp_path, monkeypatch):
    notices = []

    async def fake_notice(*args):
        notices.append(args)

    monkeypatch.setattr(app, "send_discord_notice", fake_notice)
    _init_db(tmp_path, monkeypatch, "sleeping")
    asyncio.run(app.persist_events(_data(), record_sample=False))
    with app._db_lock:
        samples = app._db_conn.execute("SELECT COUNT(*) FROM service_samples").fetchone()[0]
    assert samples == 0
    assert notices == []  # sleeping→online（起床）では通知しない

    with app._db_lock:
        app._db_conn.execute("UPDATE service_states SET state='error' WHERE service_id='1'")
        app._db_conn.commit()
    asyncio.run(app.persist_events(_data(), record_sample=True))
    with app._db_lock:
        samples = app._db_conn.execute("SELECT COUNT(*) FROM service_samples").fetchone()[0]
    assert samples == 1
    assert len(notices) == 1  # error→online（復旧）は通知する
    app._db_conn.close()
    app._db_conn = None


def test_cleanup_old_samples(tmp_path, monkeypatch):
    _init_db(tmp_path, monkeypatch, "online")
    with app._db_lock:
        app._db_conn.execute(
            "INSERT INTO service_samples(service_id,state,response_ms,sampled_at) VALUES(?,?,?,?)",
            ("1", "online", None, "2026-01-01T00:00:00+00:00"),
        )
        app._db_conn.commit()
    asyncio.run(app.cleanup_old_samples())
    with app._db_lock:
        samples = app._db_conn.execute("SELECT COUNT(*) FROM service_samples").fetchone()[0]
    assert samples == 0
    app._db_conn.close()
    app._db_conn = None
