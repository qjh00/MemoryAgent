from __future__ import annotations

import json
import sys

import pytest

import evaluation.run_real_evaluation as real_eval
from app.model_gateway.base import ErrorClass, ModelGatewayError, ModelResponse
from app.prompts.registry import PromptError, PromptRegistry
from evaluation.run_real_evaluation import execute, input_data_for, PHASE9_CASE_IDS
from evaluation.run_evaluation import DEFAULT_DATASET

# PHASE9_CASE_IDS 已从 evaluation.run_real_evaluation 直接导入，
# 避免本地副本与白名单不同步（之前 P0-1 CURRENT_REVISION 和 P1 扩展 S/K 案例时均因此踩坑）
FROZEN_DATASET_SHA256 = "63ecde701690659a3d486b334d7b966f027cc9341b3fdd57935f87bad3c78e78"
F01 = "F01-exact-single"
APPROVAL_PHRASE = "I_AUTHORIZE_EXTERNAL_SYNTHETIC_EVALUATION"


class FakeGateway:
    provider = "fake-eval"
    model = "expected-model"
    _max_output_tokens = 2000
    _timeout = 60

    def __init__(self, fail_at=None, response=None, error_class=ErrorClass.UNKNOWN_OUTCOME):
        self.requests = []
        self.fail_at = fail_at
        self.response = response
        self.error_class = error_class

    def generate(self, request):
        self.requests.append(request)
        if self.fail_at == len(self.requests):
            raise ModelGatewayError(self.error_class)
        if self.response is not None:
            return self.response
        return ModelResponse(
            content='{"ok": true}', input_tokens=11, output_tokens=7,
            finish_reason="stop",
        )


def patch_cli_gateway(monkeypatch, *, runtime_mode="real"):
    gateway = FakeGateway()

    class FakeSettings:
        app_env = "dev"
        model_runtime_mode = runtime_mode
        model_calls_enabled = True
        model_name = "expected-model"

        @classmethod
        def from_env(cls):
            return cls()

    monkeypatch.setattr("app.config.Settings", FakeSettings)
    monkeypatch.setattr(
        "app.model_gateway.bailian.BailianGateway", lambda settings: gateway
    )
    return gateway


def cli_argv(output, *extra):
    return [
        "run_real_evaluation.py",
        "--run-id", "cli-run-001",
        "--expected-model", "expected-model",
        "--approval-phrase", APPROVAL_PHRASE,
        "--approval-budget-cny", "5",
        "--output", str(output),
        *extra,
    ]


def test_execute_records_versions_inputs_and_stops_on_auth(tmp_path):
    """AUTH_ERROR 应触发提前停止；UNKNOWN_OUTCOME 不再提前停止（R02 held-out 超时不阻断后续）。"""
    gateway = FakeGateway(fail_at=2, error_class=ErrorClass.AUTH_ERROR)
    output = tmp_path / "run.json"
    doc = execute(
        dataset_path=DEFAULT_DATASET, output_path=output,
        run_id="fake-run-001", max_calls=2,
        expected_model="expected-model", case_ids=PHASE9_CASE_IDS,
        approval_budget_cny=5, gateway=gateway, registry=PromptRegistry(),
    )
    assert len(doc["responses"]) == 2
    assert doc["run"]["status"] == "PARTIAL_STOPPED"
    assert doc["run"]["stopped_early"] is True
    assert doc["responses"][1]["error_class"] == "AUTH_ERROR"
    assert len(gateway.requests) == 2
    assert gateway.requests[0].prompt_sha256
    assert gateway.requests[0].input_data["record_id"].startswith("eval-F")
    saved = json.loads(output.read_text(encoding="utf-8"))
    assert saved["dataset_sha256"] == doc["dataset_sha256"]
    assert saved["run"]["generation_parameters"]["tools"] == "NONE"


def test_fact_prompt_version_defaults_to_v1_and_explicit_v2_is_recorded(tmp_path):
    v1_gateway = FakeGateway()
    v1_doc = run_single(tmp_path, v1_gateway, run_id="fake-prompt-v1-default")
    v1_registry = PromptRegistry().load_version("memory.fact.extract", "v1")
    assert v1_gateway.requests[0].prompt_version == "v1"
    assert v1_gateway.requests[0].prompt_sha256 == v1_registry.sha256
    assert v1_doc["run"]["prompt_versions"]["memory.fact.extract"] == {
        "version": "v1", "sha256": v1_registry.sha256,
    }

    v2_gateway = FakeGateway()
    v2_doc = run_single(
        tmp_path, v2_gateway,
        run_id="fake-prompt-v2-explicit",
        output_path=tmp_path / "v2.json",
        fact_prompt_version="v2",
    )
    v2_registry = PromptRegistry().load_version("memory.fact.extract", "v2")
    assert v2_gateway.requests[0].prompt_version == "v2"
    assert v2_gateway.requests[0].prompt_sha256 == v2_registry.sha256
    assert v2_doc["run"]["prompt_versions"]["memory.fact.extract"] == {
        "version": "v2", "sha256": v2_registry.sha256,
    }


def test_unregistered_fact_prompt_version_blocks_before_gateway_and_output(tmp_path):
    gateway = FakeGateway()
    output = tmp_path / "bad-prompt-version.json"
    with pytest.raises(PromptError, match="PROMPT_VERSION_NOT_REGISTERED"):
        run_single(
            tmp_path, gateway, output_path=output,
            fact_prompt_version="v999",
        )
    assert gateway.requests == []
    assert not output.exists()


def test_case_whitelist_limits_approved_external_send(tmp_path):
    gateway = FakeGateway()
    # 使用数据集中真实的 F01—F05 ID，避免依赖显示名称缩写。
    dataset = json.loads(DEFAULT_DATASET.read_text(encoding="utf-8"))
    ids = {case["case_id"] for case in dataset["cases"][:5]}
    # 前 5 案 F01—F05 必须都在白名单内（白名单已扩展到 held-out 首批）
    assert ids <= PHASE9_CASE_IDS
    doc = execute(
        dataset_path=DEFAULT_DATASET, output_path=tmp_path / "run2.json",
        run_id="fake-run-whitelist-2", max_calls=5,
        expected_model="expected-model", case_ids=ids,
        approval_budget_cny=5, gateway=gateway, registry=PromptRegistry(),
    )
    assert {row["case_id"] for row in doc["responses"]} == ids
    assert len(gateway.requests) == 5
    assert doc["run"]["approval_budget_cny_human_only"] == 5
    assert doc["run"]["approved_case_ids"] == sorted(ids)


def test_unknown_case_id_is_rejected_before_gateway(tmp_path):
    gateway = FakeGateway()
    with pytest.raises(ValueError, match="UNKNOWN_CASE_IDS"):
        execute(
            dataset_path=DEFAULT_DATASET, output_path=tmp_path / "run.json",
            run_id="fake-run-unknown-id", max_calls=1,
            expected_model="expected-model", case_ids={"NOT-APPROVED"},
            approval_budget_cny=5, gateway=gateway, registry=PromptRegistry(),
        )
    assert gateway.requests == []


def test_execute_refuses_to_overwrite_evidence(tmp_path):
    output = tmp_path / "run.json"
    output.write_text("{}", encoding="utf-8")
    with pytest.raises(FileExistsError):
        execute(
            dataset_path=DEFAULT_DATASET, output_path=output,
            run_id="fake-run-002", max_calls=1,
            expected_model="expected-model", approval_budget_cny=5,
            gateway=FakeGateway(), registry=PromptRegistry(),
        )


def test_task_inputs_do_not_include_database_or_other_records():
    dataset = json.loads(DEFAULT_DATASET.read_text(encoding="utf-8"))
    for case in dataset["cases"]:
        data = input_data_for(case)
        assert "text" in data
        assert all("api_key" not in key and "secret" not in key for key in data)
        assert len(data) in {4, 5, 7}


def run_single(tmp_path, gateway, **overrides):
    options = {
        "dataset_path": DEFAULT_DATASET,
        "output_path": tmp_path / "single.json",
        "run_id": "fake-run-single-001",
        "max_calls": 1,
        "expected_model": "expected-model",
        "case_ids": {F01},
        "approval_budget_cny": 5,
        "gateway": gateway,
        "registry": PromptRegistry(),
    }
    options.update(overrides)
    return execute(**options)


def test_default_run_does_not_store_raw_response_or_claim_approval(tmp_path):
    gateway = FakeGateway()
    output = tmp_path / "default-no-raw.json"
    doc = run_single(tmp_path, gateway, output_path=output)

    assert doc["run"]["raw_response_storage_approved"] is False
    assert all("raw_response" not in row for row in doc["responses"])
    assert '"raw_response"' not in output.read_text(encoding="utf-8")
    saved = json.loads(output.read_text(encoding="utf-8"))
    assert saved["run"]["raw_response_storage_approved"] is False


def test_explicit_raw_response_storage_records_content_and_approval(tmp_path):
    raw = '{"private_test_marker":"raw-response-visible-only-with-approval"}'
    gateway = FakeGateway(response=ModelResponse(content=raw, finish_reason="stop"))
    output = tmp_path / "approved-raw.json"
    doc = run_single(
        tmp_path, gateway, output_path=output, store_raw_response=True
    )

    assert doc["run"]["raw_response_storage_approved"] is True
    assert doc["responses"][0]["raw_response"] == raw
    saved = json.loads(output.read_text(encoding="utf-8"))
    assert saved["run"]["raw_response_storage_approved"] is True
    assert saved["responses"][0]["raw_response"] == raw


def test_cli_default_denies_raw_response_and_explicit_flag_approves_it(
    tmp_path, monkeypatch
):
    gateway = patch_cli_gateway(monkeypatch)
    monkeypatch.setattr(sys, "argv", cli_argv(tmp_path / "cli-default.json"))
    assert real_eval.main() == 0
    default_doc = json.loads(
        (tmp_path / "cli-default.json").read_text(encoding="utf-8")
    )
    assert default_doc["run"]["raw_response_storage_approved"] is False
    assert default_doc["run"]["calls_attempted"] == len(PHASE9_CASE_IDS)
    assert all("raw_response" not in row for row in default_doc["responses"])

    monkeypatch.setattr(
        sys,
        "argv",
        cli_argv(tmp_path / "cli-approved.json", "--store-raw-response"),
    )
    assert real_eval.main() == 0
    approved_doc = json.loads(
        (tmp_path / "cli-approved.json").read_text(encoding="utf-8")
    )
    assert approved_doc["run"]["raw_response_storage_approved"] is True
    assert approved_doc["responses"][0]["raw_response"] == '{"ok": true}'
    assert len(gateway.requests) == len(PHASE9_CASE_IDS) * 2  # 两次 CLI run 共用同一 gateway


def test_cli_can_explicitly_select_fact_prompt_v2(tmp_path, monkeypatch):
    gateway = patch_cli_gateway(monkeypatch)
    output = tmp_path / "cli-v2.json"
    monkeypatch.setattr(
        sys,
        "argv",
        cli_argv(
            output,
            "--case-ids", F01,
            "--max-calls", "1",
            "--fact-prompt-version", "v2",
        ),
    )
    assert real_eval.main() == 0
    assert gateway.requests[0].prompt_version == "v2"
    saved = json.loads(output.read_text(encoding="utf-8"))
    assert saved["run"]["prompt_versions"]["memory.fact.extract"]["version"] == "v2"


def test_frozen_dataset_hash_is_verified_before_gateway_and_output(tmp_path):
    dataset_path = tmp_path / "mutated.json"
    dataset = json.loads(DEFAULT_DATASET.read_text(encoding="utf-8"))
    dataset["cases"] = [case for case in dataset["cases"] if case["case_id"] == F01]
    dataset_path.write_text(json.dumps(dataset), encoding="utf-8")
    output = tmp_path / "hash-blocked.json"
    gateway = FakeGateway()

    with pytest.raises(ValueError, match="DATASET_HASH_MISMATCH"):
        run_single(tmp_path, gateway, dataset_path=dataset_path, output_path=output)

    assert gateway.requests == []
    assert not output.exists()


def test_phase9_whitelist_rejects_other_frozen_case_before_gateway(tmp_path):
    gateway = FakeGateway()
    output = tmp_path / "case-blocked.json"

    with pytest.raises(ValueError, match=r"CASE_IDS_NOT_APPROVED|UNKNOWN_CASE_IDS"):
        run_single(
            tmp_path,
            gateway,
            output_path=output,
            case_ids={"S999-nonexistent-case"},  # 不存在于冻结数据集的伪造 case_id
        )

    assert gateway.requests == []
    assert not output.exists()


@pytest.mark.parametrize("budget", [None, 0, -1, 5.01])
def test_missing_or_over_five_yuan_approval_blocks_before_gateway(tmp_path, budget):
    gateway = FakeGateway()
    with pytest.raises(ValueError, match="APPROVAL_BUDGET_CNY_REQUIRED_AND_MAX_5"):
        run_single(tmp_path, gateway, approval_budget_cny=budget)
    assert gateway.requests == []
    assert not (tmp_path / "single.json").exists()


def test_cli_rejects_fake_runtime_before_gateway(tmp_path, monkeypatch):
    gateway = patch_cli_gateway(monkeypatch, runtime_mode="fake")
    monkeypatch.setattr(sys, "argv", cli_argv(tmp_path / "fake-runtime.json"))
    with pytest.raises(SystemExit, match="EVAL_REQUIRES_DEV_REAL_RUNTIME"):
        real_eval.main()
    assert gateway.requests == []
    assert not (tmp_path / "fake-runtime.json").exists()


def test_phase9_execution_runs_whitelist_and_records_default_max_calls(tmp_path):
    gateway = FakeGateway()
    doc = execute(
        dataset_path=DEFAULT_DATASET,
        output_path=tmp_path / "phase9-default.json",
        run_id="fake-run-phase9-default-001",
        expected_model="expected-model",
        case_ids=None,
        approval_budget_cny=5,
        gateway=gateway,
        registry=PromptRegistry(),
    )

    expected_count = len(PHASE9_CASE_IDS)
    assert doc["dataset_sha256"] == FROZEN_DATASET_SHA256
    assert set(doc["run"]["approved_case_ids"]) == PHASE9_CASE_IDS
    assert doc["run"]["approval_max_calls"] == expected_count
    assert doc["run"]["calls_attempted"] == expected_count
    assert len(gateway.requests) == expected_count
    assert len({request.trace_id for request in gateway.requests}) == expected_count


def test_more_than_five_calls_is_rejected_even_without_case_filter(tmp_path):
    gateway = FakeGateway()

    with pytest.raises(ValueError, match="MAX_CALLS"):
        execute(
            dataset_path=DEFAULT_DATASET,
            output_path=tmp_path / "too-many.json",
            run_id="fake-run-too-many-001",
            max_calls=33,  # MAX_PHASE9_CALLS=32，33 应该被拒绝
            expected_model="expected-model",
            approval_budget_cny=5,
            gateway=gateway,
            registry=PromptRegistry(),
        )

    assert gateway.requests == []
    assert not (tmp_path / "too-many.json").exists()


@pytest.mark.parametrize(
    ("response", "expected_class"),
    [
        (
            ModelResponse(content='{"ok": true}', finish_reason="length"),
            "OUTPUT_TRUNCATED",
        ),
        (
            ModelResponse(content=None, finish_reason="content_filter"),
            "CONTENT_FILTERED",
        ),
        (
            ModelResponse(
                content=None, refusal="policy refusal", finish_reason="stop"
            ),
            "POLICY_REFUSAL",
        ),
    ],
)
def test_terminal_reason_classification(tmp_path, response, expected_class):
    doc = run_single(tmp_path, FakeGateway(response=response))
    row = doc["responses"][0]
    assert row["status"] == "FAILED"
    assert row["error_class"] == expected_class


@pytest.mark.parametrize("error_class,expect_stop", [
    (ErrorClass.AUTH_ERROR, True),
    (ErrorClass.UNKNOWN_OUTCOME, False),
])
def test_auth_stops_but_unknown_continues_without_retry(tmp_path, error_class, expect_stop):
    """AUTH_ERROR 触发提前停止；UNKNOWN_OUTCOME（超时）不阻断后续案例。"""
    gateway = FakeGateway(fail_at=1, error_class=error_class)
    doc = execute(
        dataset_path=DEFAULT_DATASET,
        output_path=tmp_path / f"stop-{error_class.value}.json",
        run_id=f"fake-run-stop-{error_class.value.lower().replace('_', '-')}",
        max_calls=5,
        expected_model="expected-model",
        case_ids=PHASE9_CASE_IDS,
        approval_budget_cny=5,
        gateway=gateway,
        registry=PromptRegistry(),
    )

    assert doc["run"]["stopped_early"] is expect_stop
    if expect_stop:
        assert len(gateway.requests) == 1
        assert doc["run"]["calls_attempted"] == 1
        assert len(doc["responses"]) == 1
        assert doc["responses"][0]["attempt"] == 1
    else:
        assert len(gateway.requests) == 5  # max_calls 未提前停止
        assert doc["run"]["stopped_early"] is False


def test_existing_run_is_neither_overwritten_nor_retried(tmp_path):
    output = tmp_path / "history.json"
    original = '{"run":{"status":"HISTORICAL"}}\n'
    output.write_text(original, encoding="utf-8")
    gateway = FakeGateway(fail_at=1, error_class=ErrorClass.TRANSIENT)

    with pytest.raises(FileExistsError):
        run_single(tmp_path, gateway, output_path=output)

    assert output.read_text(encoding="utf-8") == original
    assert gateway.requests == []
