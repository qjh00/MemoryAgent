"""TDD: BiographyWorkflow — 传记生成 AI 工作流

覆盖：输入校验 → 档案归属校验 → Prompt 加载 → 模型调用 → 错误映射
使用 FakeModelGateway + FakePromptRegistry 隔离外部依赖。
"""
from __future__ import annotations

import json

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.biography.workflow import (
    PROMPT_ID,
    BiographyWorkflow,
    BiographyWorkflowResult,
)
from app.db.base import Base, new_uuid, utc_now
from app.model_gateway.base import ErrorClass, ModelGatewayError, ModelResponse
from app.model_gateway.calls import ModelCallService
from app.model_gateway.fake import FakeModelGateway
from app.prompts.registry import LoadedPrompt
from app.review.models import CurrentArchive


# ============================================================
# Test Fixtures
# ============================================================


class _FakePromptRegistry:
    """PromptRegistry 的最小假实现，返回预构造的 LoadedPrompt。"""

    def __init__(self, prompt: LoadedPrompt):
        self._prompt = prompt
        self.load_count = 0
        self.last_prompt_id = None
        self.last_version = None

    def load_version(self, prompt_id: str, version: str) -> LoadedPrompt:
        self.load_count += 1
        self.last_prompt_id = prompt_id
        self.last_version = version
        return self._prompt


def _make_fake_prompt() -> LoadedPrompt:
    """绕过 LoadedPrompt(PromptEntry) 构造器，手动填充 __slots__ 属性。"""
    prompt = object.__new__(LoadedPrompt)
    object.__setattr__(prompt, "prompt_id", PROMPT_ID)
    object.__setattr__(prompt, "version", "v1")
    object.__setattr__(prompt, "file", "memory.biography.stage.v1.md")
    object.__setattr__(prompt, "schema_version", "biography-candidate-v1")
    object.__setattr__(prompt, "model_family", "test-model")
    object.__setattr__(prompt, "status", "active")
    object.__setattr__(
        prompt,
        "sha256",
        "d788074494938eca4e67c37f8e47354fe1aa87deff3cc53c408734d861ccdc4d",
    )
    object.__setattr__(prompt, "changelog", "fake")
    object.__setattr__(prompt, "updated_at", "2026-12-20")
    object.__setattr__(prompt, "allowed_variables", ())
    object.__setattr__(prompt, "text", "SYSTEM INSTRUCTION PLACEHOLDER")
    object.__setattr__(prompt, "template_variables", frozenset())
    return prompt


@pytest.fixture
def db_session() -> Session:
    engine = create_engine("sqlite://", future=True)
    Base.metadata.create_all(engine)
    sess = sessionmaker(bind=engine, autoflush=False, future=True)()
    yield sess
    sess.close()


@pytest.fixture
def registry():
    return _FakePromptRegistry(_make_fake_prompt())


def _make_archive(
    session: Session,
    owner_id: str = "owner-1",
    current_text: str = "张三在大学四年里加入了文学社...",
    record_day: str = "2020-09-01",
) -> CurrentArchive:
    archive = CurrentArchive(
        id=new_uuid(),
        owner_id=owner_id,
        source_record_id=f"src-{owner_id}-{record_day}",
        current_text=current_text,
        event_time_json={"record_day": record_day},
        uncertainty_json=[],
        source_content_hash="h" * 64,
        draft_version=1,
        version=1,
        confirmed_at=utc_now(),
        confirm_key="k",
    )
    session.add(archive)
    session.flush()
    return archive


def _fake_success_response(
    markdown: str = (
        "# 大学四年\n\n"
        "这是一段美好的时光，从 2020 年九月踏入大学校园的那一刻起，一切都在悄然改变。"
        "我加入了文学社，认识了一群喜欢阅读和写作的朋友。每个周末下午，我们会在图书馆的角落讨论最近读过的书。"
        "大二那年，我担任了文学社的副社长，负责组织校内的诗歌朗诵会和写作工作坊。"
        "这些经历让我对文字产生了更深的理解，也让我学会了如何带领一个小团队完成一件有意义的事情。"
        "大三开始准备考研的那段日子虽然辛苦，但也是最充实的时光。每天早上六点起床去图书馆占座，"
        "晚上十点回宿舍还在整理笔记。室友们互相鼓励，偶尔一起去食堂吃顿好的犒劳自己。"
        "最终的结果虽然不是最理想的，但这段奋斗的过程本身就已经是一笔宝贵的财富。"
        "大学四年教会我的，不仅仅是书本上的知识，更是如何面对选择、如何与人相处、如何在迷茫中找到方向。"
    )
) -> str:
    """构造符合 biography-candidate-v1 schema 的 JSON 字符串。

    默认 markdown ≥ 300 字，满足 schema min_length 约束。
    """
    return json.dumps(
        {
            "schema_version": "biography-candidate-v1",
            "markdown": markdown,
            "uncertainty_note": None,
        }
    )


# ============================================================
# AC-1: Happy path — SUCCEEDED
# ============================================================


def test_workflow_happy_path_succeeded(db_session, registry):
    """AC-1: 两个合法档案 → 模型返回合法 JSON → SUCCEEDED"""
    a1 = _make_archive(db_session, record_day="2020-09-01")
    a2 = _make_archive(db_session, record_day="2022-06-15")

    from dataclasses import replace

    gateway = FakeModelGateway(
        [
            replace(
                ModelResponse(content=_fake_success_response()),
                input_tokens=1200,
                output_tokens=3200,
            )
        ]
    )
    model_calls = ModelCallService(gateway=gateway)
    wf = BiographyWorkflow(db_session, registry, model_calls)

    result = wf.run("owner-1", [a1.id, a2.id], "大学四年")

    assert result.status == "SUCCEEDED"
    assert result.markdown.startswith("# 大学四年")
    assert result.uncertainty_note is None
    # Prompt 审计链
    assert result.prompt_id == PROMPT_ID
    assert result.prompt_version == "v1"
    assert result.prompt_sha256 == "d788074494938eca4e67c37f8e47354fe1aa87deff3cc53c408734d861ccdc4d"
    # 模型审计
    assert result.model_name == "fake-model"
    assert result.output_tokens == 3200
    assert result.latency_ms is not None and result.latency_ms >= 0
    # not_sent=False 表示确实调了外部
    assert result.not_sent is False
    # registry 被调用
    assert registry.load_count == 1
    assert registry.last_prompt_id == PROMPT_ID
    # 只调了一次模型
    assert gateway.call_count == 1


def test_workflow_input_data_shape(db_session, registry):
    """AC-1b: 组装给模型的 input_data 严格符合 prompt schema"""
    a1 = _make_archive(db_session, record_day="2021-03-15")
    a2 = _make_archive(
        db_session,
        current_text="去了北京实习，住在出租屋里。",
        record_day="2023-07-10",
    )

    gateway = FakeModelGateway(
        [ModelResponse(content=_fake_success_response())]
    )

    def _capture_input(request):
        # 把 input_data 存起来供后续断言
        gateway._captured = request.input_data
        return ModelResponse(content=_fake_success_response())

    gateway = FakeModelGateway([_capture_input])
    model_calls = ModelCallService(gateway=gateway)
    wf = BiographyWorkflow(db_session, registry, model_calls)

    result = wf.run("owner-1", [a1.id, a2.id], "大学四年")
    assert result.status == "SUCCEEDED"

    input_data = gateway._captured
    assert input_data["stage_name"] == "大学四年"
    assert len(input_data["archives"]) == 2
    for arch in input_data["archives"]:
        assert set(arch.keys()) == {
            "archive_id",
            "record_day",
            "current_text",
            "uncertainty_items",
        }
        assert arch["archive_id"] in {a1.id, a2.id}


# ============================================================
# AC-2: 输入校验 — 空 archives / 空 stage_name
# ============================================================


def test_empty_archive_ids_rejected(db_session, registry):
    """AC-2a: archive_ids=[] → FAILED_FINAL"""
    gateway = FakeModelGateway([])  # 不会被调用
    wf = BiographyWorkflow(db_session, registry, ModelCallService(gateway=gateway))

    result = wf.run("owner-1", [], "大学四年")
    assert result.status == "FAILED_FINAL"
    assert result.error_code == "BIOGRAPHY_NO_ARCHIVES"
    assert result.not_sent is True
    assert gateway.call_count == 0


def test_empty_stage_name_rejected(db_session, registry):
    """AC-2b: stage_name="" → FAILED_FINAL"""
    a1 = _make_archive(db_session)
    a2 = _make_archive(db_session, record_day="2022-01-01")
    gateway = FakeModelGateway([])
    wf = BiographyWorkflow(db_session, registry, ModelCallService(gateway=gateway))

    result = wf.run("owner-1", [a1.id, a2.id], "   ")
    assert result.status == "FAILED_FINAL"
    assert result.error_code == "BIOGRAPHY_EMPTY_STAGE"
    assert result.not_sent is True
    assert gateway.call_count == 0


def test_single_archive_rejected_min_two(db_session, registry):
    """B-1: 只选 1 条档案 → FAILED_FINAL BIOGRAPHY_MIN_TWO_ARCHIVES"""
    a1 = _make_archive(db_session, owner_id="owner-1")
    gateway = FakeModelGateway([])
    wf = BiographyWorkflow(db_session, registry, ModelCallService(gateway=gateway))

    result = wf.run("owner-1", [a1.id], "大学四年")
    assert result.status == "FAILED_FINAL"
    assert result.error_code == "BIOGRAPHY_MIN_TWO_ARCHIVES"
    assert result.not_sent is True
    assert gateway.call_count == 0


def test_fifty_one_archives_rejected_max(db_session, registry):
    """B-2: 选 51 条档案 → FAILED_FINAL BIOGRAPHY_MAX_FIFTY_ARCHIVES（不查库、不调模型）"""
    # 用 51 个假 ID，不建 archive——校验应该在 _load_archives 之前触发
    fake_ids = [f"fake-{i}" for i in range(51)]
    gateway = FakeModelGateway([])
    wf = BiographyWorkflow(db_session, registry, ModelCallService(gateway=gateway))

    result = wf.run("owner-1", fake_ids, "大学四年")
    assert result.status == "FAILED_FINAL"
    assert result.error_code == "BIOGRAPHY_MAX_FIFTY_ARCHIVES"
    assert result.not_sent is True
    assert gateway.call_count == 0


# ============================================================
# AC-3: 档案归属校验 — 别人的档案不能用
# ============================================================


def test_archive_not_found_in_owner_scope(db_session, registry):
    """AC-3: 混合 owner（至少一条不属于）→ SECURITY_BLOCKED"""
    a_ok = _make_archive(db_session, owner_id="owner-1", record_day="2020-09-01")
    a_bad = _make_archive(db_session, owner_id="other-owner", record_day="2021-01-01")
    gateway = FakeModelGateway([])
    wf = BiographyWorkflow(db_session, registry, ModelCallService(gateway=gateway))

    result = wf.run("owner-1", [a_ok.id, a_bad.id], "大学四年")
    assert result.status == "SECURITY_BLOCKED"
    assert result.error_code == "BIOGRAPHY_ARCHIVE_NOT_FOUND"
    assert result.not_sent is True
    assert gateway.call_count == 0


def test_mixed_ownership_archives_rejected(db_session, registry):
    """AC-3b: 一部分属于 owner，一部分不属于 → SECURITY_BLOCKED"""
    a_ok = _make_archive(db_session, owner_id="owner-1")
    a_bad = _make_archive(db_session, owner_id="other-owner")
    gateway = FakeModelGateway([])
    wf = BiographyWorkflow(db_session, registry, ModelCallService(gateway=gateway))

    result = wf.run("owner-1", [a_ok.id, a_bad.id], "大学四年")
    assert result.status == "SECURITY_BLOCKED"
    assert result.error_code == "BIOGRAPHY_ARCHIVE_NOT_FOUND"
    assert gateway.call_count == 0


def test_nonexistent_archive_id_rejected(db_session, registry):
    """AC-3c: archive_id 根本不存在（两个假 ID 满足 min=2）→ SECURITY_BLOCKED"""
    gateway = FakeModelGateway([])
    wf = BiographyWorkflow(db_session, registry, ModelCallService(gateway=gateway))

    result = wf.run("owner-1", ["nonexistent-1", "nonexistent-2"], "大学四年")
    assert result.status == "SECURITY_BLOCKED"
    assert result.error_code == "BIOGRAPHY_ARCHIVE_NOT_FOUND"
    assert gateway.call_count == 0


# ============================================================
# AC-4: 模型错误映射
# ============================================================


@pytest.mark.parametrize(
    "gateway_error,expected_status,expected_code",
    [
        (
            ModelGatewayError(ErrorClass.TRANSIENT),
            "FAILED_RETRYABLE",
            "TRANSIENT",
        ),
        (
            ModelGatewayError(ErrorClass.INVALID_OUTPUT),
            "FAILED_FINAL",
            "INVALID_OUTPUT",
        ),
        (
            ModelGatewayError(ErrorClass.POLICY_REFUSAL),
            "FAILED_FINAL",
            "POLICY_REFUSAL",
        ),
        (
            ModelGatewayError(ErrorClass.BUDGET_BLOCKED),
            "BUDGET_BLOCKED",
            "BUDGET_BLOCKED",
        ),
    ],
)
def test_gateway_error_mapping(
    db_session, registry, gateway_error, expected_status, expected_code
):
    """AC-4: 模型错误正确映射到 WorkflowResult.status"""
    a1 = _make_archive(db_session)
    a2 = _make_archive(db_session, record_day="2022-01-01")
    gateway = FakeModelGateway([gateway_error])
    wf = BiographyWorkflow(db_session, registry, ModelCallService(gateway=gateway))

    result = wf.run("owner-1", [a1.id, a2.id], "大学四年")
    assert result.status == expected_status
    assert result.error_code == expected_code
    # 即使失败也应该有 prompt 审计链
    assert result.prompt_id == PROMPT_ID


def test_prompt_config_error_maps_to_security_blocked(db_session):
    """AC-4b: PromptRegistry 加载失败 → SECURITY_BLOCKED"""
    registry = _FakePromptRegistry(_make_fake_prompt())
    # 让 registry.load_version 抛异常
    registry.load_version = lambda pid, v: (_ for _ in ()).throw(RuntimeError("boom"))
    a1 = _make_archive(db_session)
    a2 = _make_archive(db_session, record_day="2022-01-01")
    gateway = FakeModelGateway([])
    wf = BiographyWorkflow(db_session, registry, ModelCallService(gateway=gateway))

    result = wf.run("owner-1", [a1.id, a2.id], "大学四年")
    assert result.status == "SECURITY_BLOCKED"
    assert result.error_code == "PROMPT_CONFIGURATION_BLOCKED"
    assert result.not_sent is True
    assert gateway.call_count == 0


# ============================================================
# AC-5: 响应顺序保持 — 多 archive 按输入顺序进入 prompt
# ============================================================


def test_input_archives_order_preserved(db_session, registry):
    """AC-5: archives 数组按 archive_ids 原始顺序进入 prompt"""
    a_b = _make_archive(db_session, record_day="2022-01-01", current_text="B")
    a_a = _make_archive(db_session, record_day="2020-01-01", current_text="A")
    a_c = _make_archive(db_session, record_day="2023-01-01", current_text="C")

    captured = {}

    def _capture(req):
        captured["input_data"] = req.input_data
        return ModelResponse(content=_fake_success_response())

    gateway = FakeModelGateway([_capture])
    wf = BiographyWorkflow(db_session, registry, ModelCallService(gateway=gateway))

    result = wf.run("owner-1", [a_a.id, a_b.id, a_c.id], "大学四年")
    assert result.status == "SUCCEEDED"

    archives_in_prompt = captured["input_data"]["archives"]
    ids_in_order = [a["archive_id"] for a in archives_in_prompt]
    assert ids_in_order == [a_a.id, a_b.id, a_c.id]
