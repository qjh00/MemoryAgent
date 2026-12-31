from __future__ import annotations

from fastapi.testclient import TestClient

from tests.identity.conftest import login, login_authenticated


def test_shell_pages_render_with_honest_capability_state(
    identity_client: TestClient, initialized_owner: str
) -> None:
    login(identity_client)
    expectations = {
        "/": ("每日小记", "记录板块"),
        "/organize/classify": ("消息分类", "未分类"),
        "/display/daily": ("展示 · 每日小记", "只读回看每日小记"),
        "/organize/knowledge": ("知识目录整理", "知识只保留三类"),
        "/manage/security": ("账号安全", "闲置锁"),
    }
    for path, (title, expected_text) in expectations.items():
        response = identity_client.get(path)
        assert response.status_code == 200
        assert title in response.text
        assert expected_text in response.text


def test_mobile_navigation_and_accessibility_basics(
    identity_client: TestClient, initialized_owner: str
) -> None:
    csrf = login_authenticated(identity_client)
    page = identity_client.get("/").text
    assert 'name="viewport"' in page
    assert 'class="bottom-nav"' in page
    assert "记录" in page and "整理" in page and "人生" in page and "展示" in page and "管理" in page
    assert 'href="/record/recall"' in page and 'href="/life/biography"' in page
    assert 'href="/manage/privacy"' in page and 'href="/manage/security"' in page
    assert "跳至主要内容" in page
    assert "app.css" in page
    assert "http://" not in page.replace("http://www.w3.org/1999/xhtml", "")
    assert "https://" not in page
    assert csrf  # settings fixture establishes a usable authenticated session


def test_settings_exposes_privacy_capabilities_as_not_enabled(
    identity_client: TestClient, initialized_owner: str
) -> None:
    login(identity_client)
    page = identity_client.get("/manage/privacy").text
    assert "闲置应用锁" in page
    assert "重新验证密码" in page
    assert "静态加密" in page
    assert "通知隐藏" in page
    assert 'action="/logout"' in page
    security = identity_client.get("/manage/security").text
    assert "修改登录密码" in security and "3 小时" in security


def test_unknown_browser_route_is_safe_html_404(
    identity_client: TestClient, initialized_owner: str
) -> None:
    login(identity_client)
    response = identity_client.get("/private/SENSITIVE_PATH")
    assert response.status_code == 404
    assert "SENSITIVE_PATH" not in response.text
    assert "Traceback" not in response.text


def test_unknown_api_route_keeps_json_error_contract(
    identity_client: TestClient,
) -> None:
    response = identity_client.get("/api/does-not-exist")
    assert response.status_code == 404
    assert response.headers["content-type"].startswith("application/json")
    assert response.json()["error"]["code"] == "NOT_FOUND"
