from __future__ import annotations

import tempfile
from pathlib import Path

from tests.search.e03_experiment import (
    FtsVariant,
    HybridVariant,
    LikeVariant,
    QUERY_CASES,
    create_fixture,
    evaluate_quality,
    verify_sync,
)


def test_e03_like_and_hybrid_cover_short_and_literal_queries() -> None:
    with tempfile.TemporaryDirectory(prefix="t06_e03_test_", dir="data/test-dbs") as directory:
        connection = create_fixture(Path(directory) / "synthetic.sqlite3")
        try:
            for variant in (LikeVariant(), HybridVariant()):
                for case in QUERY_CASES:
                    if case["name"] == "broad_background":
                        continue
                    result = variant.search(connection, case, case["q"])
                    quality = evaluate_quality(result, case["expected"])
                    assert not quality["false_positive_ids"], (variant.name, case["name"])
                    assert not quality["missed_expected_ids"], (variant.name, case["name"])

            for case in QUERY_CASES:
                if case["name"] not in {"two_char", "two_char_lunch", "synonym_not_semantic", "date_filtered"}:
                    continue
                result = FtsVariant().search(connection, case, case["q"])
                assert result == [], case["name"]
        finally:
            connection.close()


def test_e03_fts_insert_update_delete_rebuild_checks() -> None:
    with tempfile.TemporaryDirectory(prefix="t06_e03_sync_", dir="data/test-dbs") as directory:
        connection = create_fixture(Path(directory) / "synthetic.sqlite3")
        try:
            checks = verify_sync(connection)
            assert all(checks.values()), checks
        finally:
            connection.close()
