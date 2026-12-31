from __future__ import annotations

import re

import pytest

from app.capture.models import SourceRecord
from app.db.base import utc_now
from app.jobs.models import AnalysisJob, ModelCall
from app.jobs.service import JobService
from tests.grants.factories import create_test_policy
from tests.identity.conftest import login_authenticated
from tests.jobs.factories import make_confirmed_grant


def test_job_web_create_detail_cancel_and_csrf(
    identity_client, identity_session_factory, initialized_owner
):
    with identity_session_factory() as session:
        grant = make_confirmed_grant(session, initialized_owner)
        grant_id = grant.id
        session.commit()
    csrf = login_authenticated(identity_client)
    denied = identity_client.post("/analysis/jobs", data={"grant_id": grant_id})
    assert denied.status_code == 403
    response = identity_client.post(
        "/analysis/jobs",
        data={
            "csrf_token": csrf, "grant_id": grant_id,
            "max_attempts": 2, "form_key": "web-job-key",
        },
        follow_redirects=False,
    )
    assert response.status_code == 303
    location = response.headers["location"]
    job_id = location.rsplit("/", 1)[-1]
    page = identity_client.get(location)
    assert page.status_code == 200
    assert "排队中" in page.text
    assert "尚未调用模型" in page.text
    assert "当前原话" in page.text
    assert "合成记忆原文" in page.text

    cancelled = identity_client.post(
        f"/analysis/jobs/{job_id}/cancel",
        data={"csrf_token": csrf},
        follow_redirects=False,
    )
    assert cancelled.status_code == 303
    with identity_session_factory() as session:
        assert session.get(AnalysisJob, job_id).status == "CANCELLED"


def test_real_web_confirm_creates_single_attempt_job(
    identity_client, identity_session_factory, initialized_owner
):
    from datetime import timedelta

    from app.budget.service import BudgetService
    from app.db.base import utc_now
    from app.grants.external_policy import ExternalApprovalService
    from tests.grants.factories import create_record

    with identity_session_factory() as session:
        record = create_record(session, initialized_owner, text="V02 web single attempt")
        expires_at = utc_now() + timedelta(minutes=15)
        policy = BudgetService(session).create_external_synthetic_policy(
            initialized_owner, max_total_calls=1,
            max_total_output_tokens=2000, expires_at=expires_at,
        )
        ExternalApprovalService(session).create(
            initialized_owner, policy=policy, provider="bailian",
            model="qwen3.8-flash", action="FACT_EXTRACT", records=[record],
            max_calls=1, max_attempts=1, expires_at=expires_at,
        )
        record_id = record.id
        session.commit()

    identity_client.app.state.settings.app_env = "dev"
    identity_client.app.state.settings.model_runtime_mode = "real"
    identity_client.app.state.settings.model_name = "qwen3.8-flash"
    csrf = login_authenticated(identity_client)
    preview = identity_client.post(
        "/analysis/grants/preview",
        data={
            "csrf_token": csrf, "action": "FACT_EXTRACT",
            "record_ids": [record_id], "schema_version": "fact-candidate-v1",
        },
        follow_redirects=False,
    )
    assert preview.status_code == 200, preview.text
    assert "外部模型发送审批已绑定" in preview.text
    assert "qwen3.8-flash" in preview.text
    assert "最多 1 次调用、每条任务最多 1 次尝试" in preview.text
    assert "每次 output 预留 2000 tokens" in preview.text
    assert "不含真实个人记录" in preview.text
    import re

    def hidden_value(name: str) -> str:
        match = re.search(
            rf'<input[^>]*name="{name}"[^>]*value="([^"]+)"', preview.text
        )
        if match is None:
            match = re.search(
                rf'<input[^>]*value="([^"]+)"[^>]*name="{name}"', preview.text
            )
        assert match is not None, name
        return match.group(1)

    action = re.search(r'action="/analysis/grants/([^/]+)/review"', preview.text)
    assert action is not None
    grant_id = action.group(1)
    fingerprint = hidden_value("fingerprint")
    confirmed = identity_client.post(
        f"/analysis/grants/{grant_id}/review",
        data={
            "csrf_token": csrf, "fingerprint": fingerprint,
            "confirm_key": "v02-web-confirm-single", "job_key": "v02-web-job-single",
            # Undocumented extra fields must be ignored, not elevate this grant.
            "external_approval_id": "forged-approval",
            "max_attempts": 99,
            "record_ids": ["forged-record"],
        },
        follow_redirects=False,
    )
    assert confirmed.status_code == 303, confirmed.text
    job_id = confirmed.headers["location"].rsplit("/", 1)[-1]
    with identity_session_factory() as session:
        job = session.get(AnalysisJob, job_id)
        assert job.max_attempts == 1
        assert job.provider == "bailian"


def test_unresolved_only_job_links_to_explanation_not_fact_confirmation(
    identity_client, identity_session_factory, initialized_owner
):
    from tests.review.test_web_review import make_unresolved_only_run

    with identity_session_factory() as session:
        record, run = make_unresolved_only_run(session, initialized_owner)
        job = session.get(AnalysisJob, run.job_id)
        item = job.items[0]
        item.status = "SUCCEEDED"
        item.error_code = "UNRESOLVED_ONLY"
        job.status = "NEEDS_REVIEW"
        job_id = job.id
        record_id = record.id
        session.commit()
    login_authenticated(identity_client)
    page = identity_client.get(f"/analysis/jobs/{job_id}")
    assert page.status_code == 200
    assert f"/reviews/{record_id}" in page.text
    assert "查看原话与待确认项" in page.text
    assert "只有待确认项" in page.text
    assert "核对这条生成的候选" not in page.text
    assert "核对已生成的候选" not in page.text


def test_job_other_owner_is_404(identity_client, identity_session_factory, initialized_owner):
    other_owner = "e" * 36
    with identity_session_factory() as session:
        create_test_policy(session, other_owner)
        grant = make_confirmed_grant(session, other_owner)
        job = JobService(session).create(
            other_owner, grant.id, max_attempts=1, idempotency_key="other-job"
        )
        job_id = job.id
        session.commit()
    login_authenticated(identity_client)
    response = identity_client.get(f"/analysis/jobs/{job_id}")
    assert response.status_code == 404
    assert "任务不存在" in response.text


def _status_page(client, factory, owner_id, status, *, item_status=None):
    with factory() as session:
        grant = make_confirmed_grant(session, owner_id)
        job = JobService(session).create(
            owner_id, grant.id, max_attempts=1, idempotency_key=f"status-{status}"
        )
        job.status = status
        job.error_code = "TEST_SAFE_CODE"
        for item in job.items:
            item.status = item_status or status
        if status == "UNKNOWN_OUTCOME":
            job.unknown_outcome = True
        job_id, record_id = job.id, job.items[0].source_record_id
        session.commit()
    page = client.get(f"/analysis/jobs/{job_id}")
    assert page.status_code == 200
    return page, record_id


def test_all_job_statuses_have_safe_guidance_and_valid_record_exit(
    identity_client, identity_session_factory, initialized_owner
):
    login_authenticated(identity_client)
    expectations = {
        "QUEUED": ("尚未调用模型", "/records/"),
        "RUNNING": ("已经发出的请求无法撤回", "/records/"),
        "FAILED_RETRYABLE": ("不会自动重试", "/records/"),
        "FAILED_FINAL": ("没有生成可核对的候选", "/records/"),
        "PARTIAL_SUCCESS": ("已成功的内容保留", "/reviews/"),
        "BUDGET_BLOCKED": ("未开始的记录没有发送", "/records/"),
        "SECURITY_BLOCKED": ("已停止新的调用", "/records/"),
        "UNKNOWN_OUTCOME": ("可能已发出且可能已计费", "/records/"),
        "CANCEL_REQUESTED": ("正在停止后续记录", "/records/"),
        "CANCELLED": ("未开始项已取消", "/records/"),
        "SUCCEEDED": ("核对", "/reviews/"),
    }
    for status, (text, link) in expectations.items():
        item_status = "SUCCEEDED" if status in {"PARTIAL_SUCCESS", "SUCCEEDED"} else None
        page, record_id = _status_page(
            identity_client, identity_session_factory, initialized_owner,
            status, item_status=item_status,
        )
        assert text in page.text, (status, text)
        assert f"{link}{record_id}" in page.text, status
        assert "TEST_SAFE_CODE" in page.text, status
        technical = page.text.split('<details class="technical-details"', 1)[1]
        assert "TEST_SAFE_CODE" in technical, status
        if status == "BUDGET_BLOCKED":
            default_area = page.text.split('<details class="technical-details"', 1)[0]
            assert 'href="#job-technical-details"' in default_area
            assert "查看技术详情" in default_area
        if status == "CANCEL_REQUESTED":
            assert "请求取消任务" in page.text
        if status == "UNKNOWN_OUTCOME":
            assert 'class="button-link" href="/analysis/grants/new"' not in page.text
            assert 'action="/analysis/jobs/' not in page.text.split("技术详情")[0]
            assert "请重新发起" not in page.text
            assert "请重新提交" not in page.text
            assert "确定未执行" not in page.text
            assert "前往核对已有候选或原话" in page.text
        if status in {"QUEUED", "FAILED_FINAL", "BUDGET_BLOCKED", "UNKNOWN_OUTCOME"}:
            assert "当前原话" in page.text, status
            assert "合成记忆原文" in page.text, status


def test_job_page_keeps_technical_metadata_out_of_default_area(
    identity_client, identity_session_factory, initialized_owner
):
    login_authenticated(identity_client)
    page, _record_id = _status_page(
        identity_client, identity_session_factory, initialized_owner, "FAILED_FINAL"
    )
    default_area = page.text.split('<details class="technical-details"', 1)[0]
    assert "TEST_SAFE_CODE" not in default_area
    assert "已尝试 0 次" not in default_area
    assert "调用预留 / 已消耗" not in default_area
    assert "技术详情" in page.text


def test_job_page_warns_when_current_record_version_changed(
    identity_client, identity_session_factory, initialized_owner
):
    login_authenticated(identity_client)
    with identity_session_factory() as session:
        grant = make_confirmed_grant(session, initialized_owner)
        record = grant.input_snapshot_json[0]
        job = JobService(session).create(
            initialized_owner, grant.id, max_attempts=1, idempotency_key="changed-preview"
        )
        job_id = job.id
        source = session.get(SourceRecord, record["record_id"])
        source.current_text = "修改后的当前原话，不是本次发送版本。"
        source.content_version += 1
        source.content_hash = "b" * 64
        session.commit()

    page = identity_client.get(f"/analysis/jobs/{job_id}")
    assert page.status_code == 200
    assert "修改后的当前原话，不是本次发送版本。" in page.text
    assert "原话在任务创建后修改过" in page.text
    assert "不是本次发送版本" in page.text


def test_job_page_truncates_long_current_text_and_handles_deleted_record(
    identity_client, identity_session_factory, initialized_owner
):
    from tests.grants.factories import create_record

    login_authenticated(identity_client)
    with identity_session_factory() as session:
        create_test_policy(session, initialized_owner)
        long_text = "长原话预览开始：" + "内容" * 300
        record = create_record(session, initialized_owner, text=long_text)
        grant = make_confirmed_grant(session, initialized_owner, records=[record])
        job = JobService(session).create(
            initialized_owner, grant.id, max_attempts=1, idempotency_key="long-preview"
        )
        long_job_id = job.id
        assert len(long_text) > 320
        session.commit()

    page = identity_client.get(f"/analysis/jobs/{long_job_id}")
    assert page.status_code == 200
    assert "长原话预览开始" in page.text
    preview = re.search(r'<div class="job-original-text"[^>]*>(.*?)</div>', page.text, re.S)
    assert preview is not None
    plain = re.sub(r"<[^>]+>", "", preview.group(1)).strip()
    assert len(plain) <= 321
    assert "查看完整原文" in page.text

    with identity_session_factory() as session:
        from app.db.base import utc_now

        deleted = create_record(
            session, initialized_owner, text="稍后删除，不应在任务页显示。"
        )
        deleted_grant = make_confirmed_grant(session, initialized_owner, records=[deleted])
        deleted_job = JobService(session).create(
            initialized_owner, deleted_grant.id, max_attempts=1,
            idempotency_key="deleted-preview",
        )
        deleted_job_id = deleted_job.id
        deleted.deleted_at = utc_now()
        session.commit()

    missing_page = identity_client.get(f"/analysis/jobs/{deleted_job_id}")
    assert missing_page.status_code == 200
    assert "稍后删除，不应在任务页显示。" not in missing_page.text
    assert "原话已删除或不可用" in missing_page.text


def test_job_page_links_technical_details_without_opening_by_default(
    identity_client, identity_session_factory, initialized_owner
):
    login_authenticated(identity_client)
    page, _record_id = _status_page(
        identity_client, identity_session_factory, initialized_owner, "BUDGET_BLOCKED"
    )
    assert '<details class="technical-details" id="job-technical-details">' in page.text
    technical_tag = re.search(r'<details class="technical-details"[^>]*>', page.text)
    assert technical_tag is not None
    assert "open" not in technical_tag.group(0)


def test_job_page_does_not_leak_another_owners_current_text(
    identity_client, identity_session_factory, initialized_owner
):
    from tests.grants.factories import create_record

    login_authenticated(identity_client)
    with identity_session_factory() as session:
        grant = make_confirmed_grant(session, initialized_owner)
        job = JobService(session).create(
            initialized_owner, grant.id, max_attempts=1, idempotency_key="owner-preview"
        )
        item = job.items[0]
        other = create_record(
            session, "e" * 36, text="其他 owner 的正文绝不能显示。"
        )
        item.source_record_id = other.id
        session.commit()
        job_id = job.id

    page = identity_client.get(f"/analysis/jobs/{job_id}")
    assert page.status_code == 200
    assert "其他 owner 的正文绝不能显示。" not in page.text
    assert "原话已删除或不可用" in page.text


def test_model_mismatch_default_page_explains_not_sent_and_web_worker_check(
    identity_client, identity_session_factory, initialized_owner
):
    from app.jobs.worker import SingleWorker

    login_authenticated(identity_client)
    external_calls = []
    with identity_session_factory() as session:
        grant = make_confirmed_grant(session, initialized_owner)
        job = JobService(session).create(
            initialized_owner, grant.id, max_attempts=1, idempotency_key="mismatch-page"
        )
        job_id = job.id
        session.commit()

    def unexpected_handler(item, attempt, sink):
        external_calls.append((item.id, attempt))
        raise AssertionError("model mismatch must stop before the handler")

    worker = SingleWorker(identity_session_factory, unexpected_handler)
    worker.handler.gateway_identity = ("bailian", "qa-different-model")
    assert worker.run_once() == job_id
    assert external_calls == []

    with identity_session_factory() as session:
        item = session.get(AnalysisJob, job_id).items[0]
        assert item.error_code == "GRANT_MODEL_MISMATCH"

    page = identity_client.get(f"/analysis/jobs/{job_id}")
    assert page.status_code == 200
    default_area = page.text.split('<details class="technical-details"', 1)[0]
    assert "运行配置不一致" in default_area
    assert "尚未发送" in default_area
    assert "先核对 Web 与 Worker 的运行模式" in default_area
    assert "不要继续提交同一旧授权" in default_area


@pytest.mark.parametrize("unavailable", ["deleted", "other_owner"])
@pytest.mark.parametrize("kind", ["candidate", "unresolved"])
def test_unavailable_record_has_no_dead_review_link_anywhere(
    identity_client, identity_session_factory, initialized_owner, unavailable, kind
):
    from tests.grants.factories import create_record

    login_authenticated(identity_client)
    with identity_session_factory() as session:
        create_test_policy(session, initialized_owner)
        record = create_record(session, initialized_owner, text="QA C3 original")
        grant = make_confirmed_grant(session, initialized_owner, records=[record])
        job = JobService(session).create(
            initialized_owner, grant.id, max_attempts=1,
            idempotency_key=f"unavailable-{kind}-{unavailable}",
        )
        job.status = "SUCCEEDED" if kind == "candidate" else "NEEDS_REVIEW"
        item = job.items[0]
        item.status = "SUCCEEDED"
        if kind == "unresolved":
            item.error_code = "UNRESOLVED_ONLY"
        record_id = record.id
        job_id = job.id
        if unavailable == "deleted":
            record.deleted_at = utc_now()
        else:
            other = create_record(session, "e" * 36, text="其他 owner 的 C3 正文")
            item.source_record_id = other.id
            record_id = other.id
        session.commit()

    page = identity_client.get(f"/analysis/jobs/{job_id}")
    assert page.status_code == 200
    assert f"/reviews/{record_id}" not in page.text
    assert "审核入口不可用" in page.text
    assert "返回整理页" in page.text
    assert "其他 owner 的 C3 正文" not in page.text
    review = identity_client.get(f"/reviews/{record_id}")
    assert review.status_code == 404


def test_job_detail_progressive_enhancement_is_same_origin_and_csp_compatible(
    identity_client, identity_session_factory, initialized_owner
):
    login_authenticated(identity_client)
    page, _record_id = _status_page(
        identity_client, identity_session_factory, initialized_owner, "BUDGET_BLOCKED"
    )
    assert '/static/job-detail.js?v=20261216-qa1' in page.text
    response = identity_client.get("/static/job-detail.js")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/javascript")
    assert "data-open-details" in response.text
    csp = page.headers["Content-Security-Policy"]
    assert "script-src 'self'" in csp
    assert "'unsafe-inline'" not in csp


def test_unknown_page_explains_late_unsent_budget_correction_without_rewriting_result(
    identity_client, identity_session_factory, initialized_owner
):
    login_authenticated(identity_client)
    with identity_session_factory() as session:
        create_test_policy(session, initialized_owner)
        grant = make_confirmed_grant(session, initialized_owner)
        job = JobService(session).create(
            initialized_owner, grant.id, max_attempts=1, idempotency_key="unknown-c2-page"
        )
        job.status = "UNKNOWN_OUTCOME"
        job.unknown_outcome = True
        job.error_code = "LEASE_EXPIRED_OUTCOME_UNKNOWN"
        item = job.items[0]
        item.status = "UNKNOWN_OUTCOME"
        now = utc_now()
        call = ModelCall(
            job_id=job.id, item_id=item.id, attempt_no=1,
            call_id="c2-late-unsent", trace_id="test", provider="fake",
            model="fake-model", prompt_id="fact.v1", prompt_version="v1",
            prompt_sha256="a" * 64, schema_version="fact-candidate-v1",
            status="NOT_SENT", error_class="GRANT_SCOPE_CHANGED",
            reserved_output_tokens=2000, settlement_status="UNSENT_REFUNDED",
            settlement_version=2, settled_at=now, latency_ms=0,
            started_at=now, finished_at=now,
        )
        session.add(call)
        job_id = job.id
        session.commit()

    page = identity_client.get(f"/analysis/jobs/{job_id}")
    assert page.status_code == 200
    default_area = page.text.split('<details class="technical-details"', 1)[0]
    assert "请求可能已发出且可能已计费" in default_area
    assert "业务结果仍为 UNKNOWN" in page.text
    assert "确定未发送的新证据已退回本次调用预留" in page.text
    assert "不会自动改写为成功或重新发起请求" in page.text
    assert "UNSENT_REFUNDED" in page.text


def test_job_requires_login(identity_client):
    response = identity_client.get("/analysis/jobs/not-a-real-id", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"].startswith("/login?next=")
