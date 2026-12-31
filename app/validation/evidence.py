from __future__ import annotations

from dataclasses import dataclass

from app.schemas.fact_candidate import FactCandidate

# start/end 是 Python str 的 Unicode 码点下标：[start, end)，不是 UTF-8 字节偏移。
# 模型返回的 quote 必须与 source_text[start:end] 完全一致；空白也不做模糊归一化。


@dataclass(frozen=True)
class EvidenceValidation:
    valid: bool
    code: str | None = None


def validate_candidate_evidence(
    candidate: FactCandidate,
    *,
    expected_record_id: str,
    source_text: str,
    content_hash: str,
) -> EvidenceValidation:
    if not candidate.evidence:
        return EvidenceValidation(False, "EVIDENCE_MISSING")
    for evidence in candidate.evidence:
        if evidence.record_id != expected_record_id:
            return EvidenceValidation(False, "EVIDENCE_RECORD_OUT_OF_SCOPE")
        if not content_hash:
            return EvidenceValidation(False, "EVIDENCE_SOURCE_VERSION_MISSING")
        if evidence.start >= evidence.end or evidence.end > len(source_text):
            return EvidenceValidation(False, "EVIDENCE_OFFSET_OUT_OF_RANGE")
        actual = source_text[evidence.start:evidence.end]
        if actual != evidence.quote:
            return EvidenceValidation(False, "EVIDENCE_QUOTE_MISMATCH")
        if not actual.strip():
            return EvidenceValidation(False, "EVIDENCE_BLANK")
    # 时间若明确标为 UNKNOWN，不允许同时给出确定日期。
    time = candidate.time
    if time.precision == "UNKNOWN" and time.date is not None:
        return EvidenceValidation(False, "UNKNOWN_TIME_HAS_DATE")
    if time.uncertainty == "INFERRED" and not time.text:
        return EvidenceValidation(False, "INFERRED_TIME_MISSING_TEXT")
    return EvidenceValidation(True)
