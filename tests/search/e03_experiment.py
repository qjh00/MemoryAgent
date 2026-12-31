from __future__ import annotations

"""Repeatable, synthetic E03 comparison. Never connects to the real database."""

import argparse
import json
import math
import sqlite3
import statistics
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

RECORD_COUNT = 1000
REPEATS = 40
WARMUP = 5

# IDs are fixed by this synthetic corpus, not inferred from a search implementation.
CORPUS: dict[int, tuple[str, str]] = {
    1: ("2026-12-13", "今天午饭时想起小学的操场，后来和朋友聊起童年。"),
    2: ("2026-12-13", "图书馆借了《哈利波特与魔法石》，准备周末再读。"),
    3: ("2026-12-12", "100% 的进度条停在一半，a_b 与 C:\\temp 是路径测试。"),
    4: ("2026-12-12", "她写下 '单引号' 和 \"双引号\"，又记录 NEAR(a b) 操作符。"),
    5: ("2026-12-11", "海边的城市起雾了，港口的灯一盏盏亮起。"),
    6: ("2026-12-11", "小学门口的梧桐树被风吹得沙沙响。"),
    7: ("2026-12-10", "午饭是番茄鸡蛋面，吃完继续整理旧照片。"),
    8: ("2026-12-10", "会议讨论了搜索、索引和备份恢复的边界。"),
    9: ("2026-12-09", "这条记录包含换行前半句\n以及换行后的共同片段。"),
    10: ("2026-12-09", "严格私密的小学摘抄，只应在本人查询中出现。"),
    11: ("2026-12-08", "知识条目： trigram 适合部分三字以上子串匹配。"),
    12: ("2026-12-08", "没有目标词的普通中性记录，用来观察误返回。"),
}

# query, expected IDs, optional record date range. Empty expected means literal no-match.
QUERY_CASES: list[dict] = [
    {"name": "two_char", "q": "小学", "expected": [1, 6, 10]},
    {"name": "three_char", "q": "小学的", "expected": [1]},
    {"name": "full_sentence", "q": "想起小学的操场", "expected": [1]},
    {"name": "two_char_lunch", "q": "午饭", "expected": [1, 7]},
    {"name": "book_title", "q": "哈利波特与魔法石", "expected": [2]},
    {"name": "percent", "q": "100%", "expected": [3]},
    {"name": "underscore", "q": "a_b", "expected": [3]},
    {"name": "backslash", "q": "C:\\temp", "expected": [3]},
    {"name": "single_quote", "q": "'单引号'", "expected": [4]},
    {"name": "double_quote", "q": '"双引号"', "expected": [4]},
    {"name": "fts_operator_text", "q": "NEAR(a b)", "expected": [4]},
    {"name": "place", "q": "海边的城市", "expected": [5]},
    {"name": "newline_boundary", "q": "共同片段", "expected": [9]},
    {"name": "typo_no_semantic_expansion", "q": "小学校", "expected": []},
    {"name": "synonym_not_semantic", "q": "童年", "expected": [1]},
    {"name": "no_result", "q": "完全不存在的查询词", "expected": []},
    {"name": "broad_background", "q": "合成背景", "expected": list(range(13, RECORD_COUNT + 1))},
    {
        "name": "date_filtered",
        "q": "小学",
        "expected": [1, 6],
        "date_from": "2026-12-11",
        "date_to": "2026-12-13",
    },
]


def corpus() -> list[tuple[int, str, str]]:
    rows = [(row_id, item[0], item[1]) for row_id, item in CORPUS.items()]
    for row_id in range(13, RECORD_COUNT + 1):
        rows.append((row_id, "2026-12-01", f"第{row_id:04d}条合成背景记录，不含目标查询词。"))
    return rows


def escape_like(q: str) -> str:
    return q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def fts_literal(q: str) -> str:
    # FTS phrase syntax doubles embedded double quotes; never pass operators through raw.
    return '"' + q.replace('"', '""') + '"'


@dataclass
class Variant:
    name: str

    def search(self, connection: sqlite3.Connection, case: dict, q: str) -> list[int]:
        raise NotImplementedError


class LikeVariant(Variant):
    def __init__(self) -> None:
        super().__init__("LIKE")

    def search(self, connection, case, q):
        sql = (
            "SELECT id FROM e03_record WHERE deleted_at IS NULL "
            "AND body LIKE ? ESCAPE '\\'"
        )
        params: list[object] = [f"%{escape_like(q)}%"]
        if case.get("date_from"):
            sql += " AND record_date >= ?"
            params.append(case["date_from"])
        if case.get("date_to"):
            sql += " AND record_date <= ?"
            params.append(case["date_to"])
        sql += " ORDER BY id LIMIT 10"
        return [row[0] for row in connection.execute(sql, params).fetchall()]


class FtsVariant(Variant):
    def __init__(self) -> None:
        super().__init__("FTS5 trigram")

    def search(self, connection, case, q):
        sql = (
            "SELECT r.id FROM e03_fts f JOIN e03_record r ON r.id = f.rowid "
            "WHERE e03_fts MATCH ? AND r.deleted_at IS NULL"
        )
        params: list[object] = [fts_literal(q)]
        if case.get("date_from"):
            sql += " AND r.record_date >= ?"
            params.append(case["date_from"])
        if case.get("date_to"):
            sql += " AND r.record_date <= ?"
            params.append(case["date_to"])
        sql += " ORDER BY r.id LIMIT 10"
        return [row[0] for row in connection.execute(sql, params).fetchall()]


class HybridVariant(FtsVariant):
    def __init__(self) -> None:
        super().__init__()
        self.name = "FTS5 + short LIKE fallback"
        self.like = LikeVariant()

    def search(self, connection, case, q):
        if len(q) < 3:
            return self.like.search(connection, case, q)
        return super().search(connection, case, q)


def create_fixture(path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(path)
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute(
        "CREATE TABLE e03_record ("
        "id INTEGER PRIMARY KEY, record_date TEXT NOT NULL, body TEXT NOT NULL, "
        "deleted_at TEXT)"
    )
    connection.executemany(
        "INSERT INTO e03_record(id, record_date, body) VALUES (?, ?, ?)", corpus()
    )
    connection.execute(
        "CREATE VIRTUAL TABLE e03_fts USING fts5(body, content='e03_record', "
        "content_rowid='id', tokenize='trigram')"
    )
    connection.executescript(
        """
        CREATE TRIGGER e03_ai AFTER INSERT ON e03_record BEGIN
          INSERT INTO e03_fts(rowid, body) VALUES (new.id, new.body);
        END;
        CREATE TRIGGER e03_ad AFTER DELETE ON e03_record BEGIN
          INSERT INTO e03_fts(e03_fts, rowid, body) VALUES('delete', old.id, old.body);
        END;
        CREATE TRIGGER e03_au AFTER UPDATE OF body ON e03_record BEGIN
          INSERT INTO e03_fts(e03_fts, rowid, body) VALUES('delete', old.id, old.body);
          INSERT INTO e03_fts(rowid, body) VALUES (new.id, new.body);
        END;
        """
    )
    connection.execute("INSERT INTO e03_fts(e03_fts) VALUES('rebuild')")
    connection.commit()
    return connection


def percentile(values: list[float], ratio: float) -> float:
    ordered = sorted(values)
    index = max(0, math.ceil(ratio * len(ordered)) - 1)
    return round(ordered[index], 4)


def evaluate_quality(result: list[int], expected: list[int]) -> dict:
    expected_set = set(expected)
    returned_set = set(result)
    relevant_returned = expected_set & returned_set
    false_positives = sorted(returned_set - expected_set)
    return {
        "returned": result,
        "expected_count": len(expected),
        "returned_count": len(result),
        "hit_at_10": bool(relevant_returned) if expected else None,
        "recall_at_10": round(len(relevant_returned) / len(expected), 6) if expected else None,
        "precision_at_10": round(len(relevant_returned) / len(result), 6) if result else None,
        "false_positive_ids": false_positives,
        "missed_expected_ids": sorted(expected_set - returned_set),
        "exact_top10_set_match": returned_set == expected_set,
    }


def run_benchmark(
    connection: sqlite3.Connection,
    variants: list[Variant],
    *,
    repeats: int = REPEATS,
) -> dict:
    report: dict = {
        "experiment": "E03",
        "synthetic": True,
        "record_count": RECORD_COUNT,
        "query_case_count": len(QUERY_CASES),
        "repeats_per_query": repeats,
        "warmup_runs": WARMUP,
        "sqlite_version": sqlite3.sqlite_version,
        "fts5_enabled": bool(
            connection.execute("SELECT sqlite_compileoption_used('ENABLE_FTS5')").fetchone()[0]
        ),
        "notes": [
            "Top-10 retrieval quality on fixed synthetic IDs; not real-user relevance.",
            "Timing includes Python SQLite execute/fetchall, not HTTP or SQLAlchemy overhead.",
            "No approved Q11 latency target: measurements are not a pass/fail performance claim.",
            "Broad queries can have low recall@10 because only ten IDs are returned.",
        ],
        "variants": {},
    }
    try:
        page_count = connection.execute("PRAGMA page_count").fetchone()[0]
        page_size = connection.execute("PRAGMA page_size").fetchone()[0]
        report["database_bytes"] = page_count * page_size
        report["e03_fts_bytes"] = connection.execute(
            "SELECT SUM(pgsize) FROM dbstat WHERE name LIKE 'e03_fts%'"
        ).fetchone()[0]
    except sqlite3.Error:
        report["space_measurement"] = "dbstat unavailable"

    for variant in variants:
        per_query = []
        all_samples: list[float] = []
        for case in QUERY_CASES:
            q = case["q"].strip()
            for _ in range(WARMUP):
                variant.search(connection, case, q)
            samples = []
            last_result: list[int] = []
            for _ in range(repeats):
                started = time.perf_counter_ns()
                last_result = variant.search(connection, case, q)
                samples.append((time.perf_counter_ns() - started) / 1_000_000)
            all_samples.extend(samples)
            quality = evaluate_quality(last_result, case["expected"])
            per_query.append(
                {
                    "name": case["name"],
                    "q": q,
                    **quality,
                    "latency_ms": {
                        "samples": len(samples),
                        "p50": percentile(samples, 0.50),
                        "p95": percentile(samples, 0.95),
                        "max": round(max(samples), 4),
                    },
                }
            )
        report["variants"][variant.name] = {
            "overall_latency_ms": {
                "samples": len(all_samples),
                "p50": percentile(all_samples, 0.50),
                "p95": percentile(all_samples, 0.95),
            },
            "queries": per_query,
        }
    return report


def verify_sync(connection: sqlite3.Connection) -> dict:
    """Exercise insert/update/hard-delete/soft-filter/rebuild outside production migrations."""
    like = LikeVariant()
    fts = FtsVariant()
    case = {"q": "同步校验唯一词"}

    connection.execute(
        "INSERT INTO e03_record(id, record_date, body) VALUES (2001, '2026-12-13', ?)",
        ("新增同步校验唯一词",),
    )
    connection.commit()
    inserted = fts.search(connection, case, case["q"]) == [2001]

    connection.execute("UPDATE e03_record SET body=? WHERE id=2001", ("改文后的另一个唯一词",))
    connection.commit()
    old_gone = fts.search(connection, case, case["q"]) == []
    new_found = fts.search(connection, {"q": "另一个唯一词"}, "另一个唯一词") == [2001]

    connection.execute("UPDATE e03_record SET deleted_at='2026-12-13' WHERE id=2001")
    connection.commit()
    soft_hidden = fts.search(connection, {"q": "另一个唯一词"}, "另一个唯一词") == []

    connection.execute("DELETE FROM e03_record WHERE id=2001")
    connection.commit()
    hard_deleted = fts.search(connection, {"q": "另一个唯一词"}, "另一个唯一词") == []

    connection.execute("INSERT INTO e03_fts(e03_fts) VALUES('rebuild')")
    connection.commit()
    rebuilt = fts.search(connection, {"q": "小学的"}, "小学的") == [1]

    return {
        "insert_visible": inserted,
        "update_removes_old_and_indexes_new": old_gone and new_found,
        "soft_deleted_filtered_from_query": soft_hidden,
        "hard_delete_removes_index_row": hard_deleted,
        "full_rebuild_query_ok": rebuilt,
        "like_remains_consistent": like.search(connection, {"q": "小学的"}, "小学的") == [1],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("docs/specs/T06-e03-results.json"),
    )
    parser.add_argument("--repeats", type=int, default=REPEATS)
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("--repeats must be positive")

    with tempfile.TemporaryDirectory(prefix="t06_e03_", dir="data/test-dbs") as directory:
        path = Path(directory) / "synthetic.sqlite3"
        connection = create_fixture(path)
        try:
            sync = verify_sync(connection)
            report = run_benchmark(connection, [LikeVariant(), FtsVariant(), HybridVariant()], repeats=args.repeats)
            report["sync_checks"] = sync
        finally:
            connection.close()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    for name, variant in report["variants"].items():
        latency = variant["overall_latency_ms"]
        failed_exact = sum(not query["exact_top10_set_match"] for query in variant["queries"])
        print(
            f"{name}: overall p50={latency['p50']}ms p95={latency['p95']}ms; "
            f"queries differing from exact top10={failed_exact}/{len(variant['queries'])}"
        )
    print("sync:", json.dumps(sync, ensure_ascii=False))
    print("report:", args.output)


if __name__ == "__main__":
    main()
