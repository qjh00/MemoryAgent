from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select

from app.knowledge.models import KnowledgeItem, KnowledgeTag, KnowledgeTagPreset
from app.knowledge.service import KnowledgeService
from app.web.knowledge import _collect_tags
from tests.identity.conftest import TEST_OWNER_ID, login, read_csrf
from tests.knowledge.test_knowledge import make_knowledge


def _preset_names(session_factory, owner_id: str) -> list[str]:
    with session_factory() as session:
        rows = session.query(KnowledgeTagPreset).filter_by(owner_id=owner_id).all()
        return sorted(row.name for row in rows)


def test_tag_preset_01_saving_manual_tags_creates_owner_scoped_presets(
    session_factory, owner_id
):
    item_id, _record_id = make_knowledge(
        session_factory,
        owner_id,
        text="读书标签沉淀正文",
        tags=["读书", "成长"],
    )

    assert _preset_names(session_factory, owner_id) == ["成长", "读书"]

    with session_factory() as session:
        item = session.get(KnowledgeItem, item_id)
        assert item is not None
        tag_names = set(session.scalars(select(KnowledgeTag.name).where(
            KnowledgeTag.knowledge_item_id == item_id,
            KnowledgeTag.status == "CONFIRMED",
        )).all())
        assert tag_names == {"读书", "成长"}
        assert KnowledgeService(session).list_preset_tags("owner_t28_other") == []


def test_tag_preset_02_repeated_and_duplicate_tags_keep_one_preset(
    session_factory, owner_id
):
    item_id, _record_id = make_knowledge(
        session_factory, owner_id, text="重复标签沉淀正文"
    )

    with session_factory() as session:
        service = KnowledgeService(session)
        normalized = _collect_tags([], "读书，成长,读书")
        service.add_confirmed_tags(owner_id, item_id, normalized)
        session.commit()

    with session_factory() as session:
        service = KnowledgeService(session)
        service.add_confirmed_tags(owner_id, item_id, ["读书"])
        session.commit()

    assert _preset_names(session_factory, owner_id) == ["成长", "读书"]
    with session_factory() as session:
        tag_names = sorted(session.scalars(select(KnowledgeTag.name).where(
            KnowledgeTag.knowledge_item_id == item_id,
            KnowledgeTag.status == "CONFIRMED",
        )).all())
        assert tag_names == ["成长", "读书"]
        assert session.query(KnowledgeTagPreset).filter_by(owner_id=owner_id).count() == 2


def test_tag_preset_03_history_tags_render_as_selectable_choices(
    identity_client, identity_session_factory, initialized_owner
):
    item_id, _record_id = make_knowledge(
        identity_session_factory, TEST_OWNER_ID, text="历史标签回显正文"
    )
    with identity_session_factory() as session:
        session.add(KnowledgeTag(
            id=f"tag-{uuid.uuid4().hex}",
            knowledge_item_id=item_id,
            owner_id=TEST_OWNER_ID,
            name="历史标签",
            status="CONFIRMED",
            origin="USER",
        ))
        session.commit()

    login(identity_client)
    response = identity_client.get("/organize/knowledge")

    assert response.status_code == 200
    assert 'name="tags" value="历史标签"' in response.text
    assert "历史标签" in response.text


def test_tag_preset_04_preset_failure_rolls_back_knowledge_and_tags(
    session_factory, owner_id, monkeypatch
):
    from tests.grants.factories import create_record, create_test_policy

    def fail_preset_upsert(*_args, **_kwargs):
        raise RuntimeError("preset upsert failed")

    with session_factory() as session:
        create_test_policy(session, owner_id)
        record = create_record(session, owner_id, text="回滚正文", kind="KNOWLEDGE")
        service = KnowledgeService(session)
        monkeypatch.setattr(service, "_upsert_presets", fail_preset_upsert)

        with pytest.raises(RuntimeError, match="preset upsert failed"):
            service.create_from_record(
                owner_id,
                record.id,
                knowledge_type="LIFE_INSIGHT",
                tags=["读书"],
            )
        session.rollback()

    with session_factory() as session:
        assert session.query(KnowledgeItem).count() == 0
        assert session.query(KnowledgeTag).count() == 0
        assert session.query(KnowledgeTagPreset).count() == 0


def test_tag_preset_05_web_rejects_overlong_tag_and_escapes_html(
    identity_client, identity_session_factory, initialized_owner
):
    item_id, _record_id = make_knowledge(
        identity_session_factory, TEST_OWNER_ID, text="标签安全正文"
    )
    login(identity_client)
    page = identity_client.get("/organize/knowledge")
    csrf = read_csrf(page.text)

    response = identity_client.post(
        f"/knowledge/{item_id}/tags",
        data={
            "csrf_token": csrf,
            "tags_manual": "x" * 51,
        },
        follow_redirects=False,
    )

    assert response.status_code == 400
    assert _preset_names(identity_session_factory, TEST_OWNER_ID) == []

    safe_name = "<script>alert(1)</script>"
    with identity_session_factory() as session:
        KnowledgeService(session).add_confirmed_tags(
            TEST_OWNER_ID, item_id, [safe_name]
        )
        session.commit()

    rendered = identity_client.get("/organize/knowledge")
    assert rendered.status_code == 200
    assert safe_name not in rendered.text
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in rendered.text
