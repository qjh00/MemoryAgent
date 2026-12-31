from __future__ import annotations

import uuid

from app.prompts.registry import PromptRegistry
from tests.identity.conftest import TEST_OWNER_ID, login, read_csrf
from tests.knowledge.test_knowledge import make_knowledge


def test_know_removal_01_page_has_no_event_suggestion_or_similarity_ui(
    identity_client, identity_session_factory, initialized_owner
):
    make_knowledge(identity_session_factory, TEST_OWNER_ID, text="保留的手工知识")
    login(identity_client)

    response = identity_client.get("/organize/knowledge")

    assert response.status_code == 200
    for removed_text in (
        "我明确关联的人生事件",
        "确认建立关联",
        "重新确认关联",
        "待确认的 AI 建议",
        "候选标签",
        "相似内容提示",
        "重新扫描相同正文",
    ):
        assert removed_text not in response.text, removed_text
    assert "保留的手工知识" in response.text


def test_know_removal_02_deleted_action_routes_return_404_even_with_csrf(
    identity_client, identity_session_factory, initialized_owner
):
    item_id, _ = make_knowledge(identity_session_factory, TEST_OWNER_ID)
    login(identity_client)
    page = identity_client.get("/organize/knowledge")
    csrf = read_csrf(page.text)
    random_id = str(uuid.uuid4())

    responses = [
        identity_client.post(
            f"/knowledge/{item_id}/links",
            data={"csrf_token": csrf, "archive_id": random_id},
        ),
        identity_client.post(
            f"/knowledge/links/{random_id}/reconfirm",
            data={"csrf_token": csrf},
        ),
        identity_client.post(
            f"/knowledge/links/{random_id}/delete",
            data={"csrf_token": csrf},
        ),
        identity_client.post(
            f"/knowledge/suggestions/{random_id}/decide",
            data={"csrf_token": csrf, "action": "reject"},
        ),
        identity_client.post(
            f"/knowledge/similarities/{random_id}/ignore",
            data={"csrf_token": csrf},
        ),
        identity_client.post(
            "/knowledge/similarities/scan",
            data={"csrf_token": csrf},
        ),
    ]

    assert [response.status_code for response in responses] == [404] * len(responses)


def test_know_removal_03_manual_knowledge_and_tag_flow_remains(
    identity_client, identity_session_factory, initialized_owner
):
    item_id, _ = make_knowledge(
        identity_session_factory,
        TEST_OWNER_ID,
        text="删除 AI 功能后仍可手工维护",
        tags=["保留标签"],
    )
    login(identity_client)
    page = identity_client.get("/organize/knowledge")
    csrf = read_csrf(page.text)

    response = identity_client.post(
        f"/knowledge/{item_id}/tags",
        data={"csrf_token": csrf, "tags_manual": "新增手工标签"},
        follow_redirects=False,
    )

    assert response.status_code == 303
    refreshed = identity_client.get("/organize/knowledge")
    assert refreshed.status_code == 200
    assert "删除 AI 功能后仍可手工维护" in refreshed.text
    assert "保留标签" in refreshed.text
    assert "新增手工标签" in refreshed.text


def test_know_removal_04_prompt_history_remains_readable():
    registry = PromptRegistry()

    for version in ("v3", "v4", "v5"):
        prompt = registry.load_version("memory.knowledge.organize", version)
        assert prompt.version == version
        assert len(prompt.sha256) == 64
        assert (registry.root / prompt.file).exists()
