import pathlib, sys
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import app

def test_page_uses_new_domain_and_links():
    assert "https://makumabot.up.railway.app/links" in app.PAGE
    assert "https://makumabot.up.railway.app/developers" in app.PAGE
    assert "https://discord.gg/B2vHwmTkAK" in app.PAGE
    assert "makumakubotmini.up.railway.app" not in app.PAGE
    assert "© Makumabot" in app.PAGE

def test_public_services_are_curated():
    ids = [s["id"] for s in app.PUBLIC_SERVICES]
    assert ids == ["site","invite","dashboard","docs","api-docs","api","mcp","board","status"]
    for s in app.PUBLIC_SERVICES:
        assert s["url"].startswith("https://")
        assert "production" not in s["url"]

def test_no_internal_sections_in_page():
    for word in ("知識データベース", "検索エンジン稼働状況", "PostgreSQL", "プロジェクト別"):
        assert word not in app.PAGE

def test_offline_banner_still_image():
    import asyncio, base64
    # 障害パネルにバナー枠があり、通常時は画像を読み込まない（srcなし）
    assert 'id="offlineBanner"' in app.PAGE
    assert '<img id="offlineBanner" class="offline-banner" alt="MKSERVER OFFLINE" loading="lazy">' in app.PAGE
    assert 'banner.src="/assets/offline.jpg"' in app.PAGE
    # 静止画は軽い（GIF約1MBに対して約10KB）
    raw = base64.b64decode(app._OFFLINE_JPG_B64)
    assert raw[:2] == b"\xff\xd8"  # JPEG
    assert len(raw) < 30_000
    resp = asyncio.run(app.offline_banner())
    assert resp.media_type == "image/jpeg"
    assert resp.body == raw
