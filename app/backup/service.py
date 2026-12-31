from __future__ import annotations

import hashlib
import json
import re
import shutil
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from app.db.base import new_uuid, utc_now

BACKUP_SCHEMA = "backup-manifest-v1"


class BackupError(RuntimeError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


def _detect_current_revision() -> str:
    """从 Alembic 动态查询当前 head revision，避免硬编码常量与迁移不同步。

    优先使用 alembic.config + ScriptDirectory API；失败时回退到
    migrations/versions/ 目录文件名排序 + 读 revision = "xxx" 行的方案。
    模块加载时执行一次，结果缓存到 CURRENT_REVISION。
    """
    try:
        from alembic.config import Config
        from alembic.script import ScriptDirectory

        root = Path(__file__).resolve().parent.parent.parent
        ini_path = root / "alembic.ini"
        cfg = Config(str(ini_path))
        script = ScriptDirectory.from_config(cfg)
        head = script.get_current_head()
        if head:
            return head
    except Exception:
        pass

    root = Path(__file__).resolve().parent.parent.parent
    versions_dir = root / "migrations" / "versions"
    pattern = re.compile(r"^(\d+)_.*\.py$")
    heads: list[tuple[int, Path]] = []
    for f in versions_dir.glob("*.py"):
        m = pattern.match(f.name)
        if m:
            heads.append((int(m.group(1)), f))
    if not heads:
        raise BackupError("NO_ALEMBIC_VERSIONS")
    heads.sort(key=lambda x: x[0])
    highest_file = heads[-1][1]
    for line in highest_file.read_text(encoding="utf-8").splitlines():
        if line.startswith("revision = "):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    raise BackupError("NO_REVISION_IN_VERSION_FILE")


CURRENT_REVISION = _detect_current_revision()
RETENTION = timedelta(days=7)


@dataclass(frozen=True)
class BackupInfo:
    backup_id: str
    database_path: Path
    manifest_path: Path
    created_at: datetime
    reason: str
    sha256: str


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def deletion_watermark(connection: sqlite3.Connection) -> dict:
    """Bind a backup to the deletion operations committed in its snapshot."""
    try:
        rows = connection.execute(
            "SELECT id FROM deletion_operation ORDER BY id"
        ).fetchall()
    except sqlite3.DatabaseError as exc:
        raise BackupError("BACKUP_DELETION_WATERMARK_UNREADABLE") from exc
    ids = [row[0] for row in rows]
    canonical = json.dumps(ids, separators=(",", ":")).encode("utf-8")
    return {"operation_count": len(ids), "operation_ids_sha256": hashlib.sha256(canonical).hexdigest()}


def database_revision(connection: sqlite3.Connection) -> str:
    try:
        row = connection.execute("SELECT version_num FROM alembic_version").fetchone()
    except sqlite3.DatabaseError as exc:
        raise BackupError("BACKUP_REVISION_UNREADABLE") from exc
    if row is None or not isinstance(row[0], str):
        raise BackupError("BACKUP_REVISION_MISSING")
    return row[0]


class BackupService:
    def __init__(
        self,
        database_path: Path | str,
        backup_root: Path | str,
        clock=utc_now,
        secondary_root: Path | str | None = None,
    ):
        self.database_path = Path(database_path).resolve()
        self.backup_root = Path(backup_root).resolve()
        self.secondary_root = (
            Path(secondary_root).expanduser().resolve()
            if secondary_root is not None else None
        )
        self.clock = clock

    def _connect_source(self) -> sqlite3.Connection:
        if not self.database_path.is_file():
            raise BackupError("BACKUP_SOURCE_MISSING")
        try:
            connection = sqlite3.connect(self.database_path, timeout=5)
            connection.execute("PRAGMA foreign_keys=ON")
            return connection
        except sqlite3.DatabaseError as exc:
            raise BackupError("BACKUP_SOURCE_UNREADABLE") from exc

    def create_backup(self, *, reason: str = "MANUAL") -> BackupInfo:
        if reason not in {"DAILY", "PRE_HIGH_IMPACT", "MANUAL"}:
            raise BackupError("BACKUP_REASON_INVALID")
        now = self.clock()
        if reason == "DAILY":
            existing = self._find_daily(now)
            if existing is not None:
                self.verify_backup(existing.manifest_path)
                if self.secondary_root is not None:
                    self.replicate_verified_backup(
                        existing.manifest_path, self.secondary_root
                    )
                return existing
        self.backup_root.mkdir(parents=True, exist_ok=True)
        backup_id = new_uuid()
        filename = f"memory-backup-{backup_id}.sqlite3"
        target = self.backup_root / filename
        temporary = self.backup_root / f".{filename}.tmp"
        source = self._connect_source()
        try:
            revision = database_revision(source)
            if revision != CURRENT_REVISION:
                raise BackupError("BACKUP_SCHEMA_MISMATCH")
            destination = sqlite3.connect(temporary)
            try:
                source.backup(destination)
                watermark = deletion_watermark(destination)
                destination.execute("PRAGMA foreign_keys=ON")
                result = destination.execute("PRAGMA integrity_check").fetchone()
                if result is None or result[0] != "ok":
                    raise BackupError("BACKUP_CORRUPT")
            finally:
                destination.close()
            temporary.replace(target)
        except Exception:
            temporary.unlink(missing_ok=True)
            raise
        finally:
            source.close()
        checksum = sha256_file(target)
        manifest_path = self.backup_root / f"{backup_id}.json"
        payload = {
            "schema_version": BACKUP_SCHEMA,
            "backup_id": backup_id,
            "created_at": now.isoformat(),
            "reason": reason,
            "database_file": filename,
            "size": target.stat().st_size,
            "sha256": checksum,
            "alembic_revision": CURRENT_REVISION,
            "encrypted": False,
            "deletion_manifest": "deletion-log/deletions.jsonl",
            "deletion_watermark": watermark,
        }
        manifest_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True),
            encoding="utf-8",
        )
        self.verify_backup(manifest_path)
        if self.secondary_root is not None:
            self.replicate_verified_backup(manifest_path, self.secondary_root)
        return BackupInfo(
            backup_id, target, manifest_path, now, reason, checksum
        )

    def _read_manifest(self, path: Path) -> dict:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise BackupError("BACKUP_MANIFEST_INVALID") from exc
        if not isinstance(payload, dict) or payload.get("schema_version") != BACKUP_SCHEMA:
            raise BackupError("BACKUP_MANIFEST_INVALID")
        if payload.get("backup_id") != path.stem:
            raise BackupError("BACKUP_MANIFEST_INVALID")
        return payload

    def _find_daily(self, now: datetime) -> BackupInfo | None:
        day = now.date().isoformat()
        if not self.backup_root.exists():
            return None
        for path in sorted(self.backup_root.glob("*.json")):
            try:
                item = self._read_manifest(path)
            except BackupError:
                continue
            if item.get("reason") != "DAILY":
                continue
            created = datetime.fromisoformat(item["created_at"])
            if created.date().isoformat() != day:
                continue
            database = self.backup_root / item["database_file"]
            if database.is_file() and sha256_file(database) == item["sha256"]:
                return BackupInfo(
                    item["backup_id"], database, path, created, "DAILY", item["sha256"]
                )
        return None

    def replicate_verified_backup(
        self, manifest_path: Path | str, secondary_root: Path | str
    ) -> Path:
        """Copy an already verified backup pair to a second disk and verify bytes.

        The secondary location is not called off-site or encrypted.  The caller
        decides whether replication failure blocks a high-impact deletion.
        """
        verified = self.verify_backup(manifest_path)
        source_db = verified["database_path"]
        source_manifest = Path(manifest_path).resolve()
        target_root = Path(secondary_root).expanduser().resolve()
        if target_root == self.backup_root:
            raise BackupError("BACKUP_SECONDARY_MUST_DIFFER")
        try:
            target_root.mkdir(parents=True, exist_ok=True)
            if not target_root.is_dir():
                raise OSError("not a directory")
            target_db = target_root / source_db.name
            target_manifest = target_root / source_manifest.name
            shutil.copy2(source_db, target_db)
            shutil.copy2(source_manifest, target_manifest)
            if target_db.stat().st_size != source_db.stat().st_size:
                raise BackupError("BACKUP_SECONDARY_SIZE_MISMATCH")
            if sha256_file(target_db) != verified["manifest"]["sha256"]:
                raise BackupError("BACKUP_SECONDARY_CHECKSUM_MISMATCH")
            if sha256_file(target_manifest) != sha256_file(source_manifest):
                raise BackupError("BACKUP_SECONDARY_MANIFEST_MISMATCH")
            return target_manifest
        except (OSError, BackupError) as exc:
            if isinstance(exc, BackupError):
                raise
            raise BackupError("BACKUP_SECONDARY_COPY_FAILED") from exc

    def verify_backup(self, manifest_path: Path | str, *, root: Path | str | None = None) -> dict:
        verification_root = self.backup_root if root is None else Path(root).resolve()
        manifest_path = Path(manifest_path).resolve()
        if manifest_path.parent != verification_root:
            raise BackupError("BACKUP_PATH_INVALID")
        item = self._read_manifest(manifest_path)
        filename = item.get("database_file")
        if not isinstance(filename, str) or Path(filename).name != filename:
            raise BackupError("BACKUP_PATH_INVALID")
        database = verification_root / filename
        if not database.is_file() or database.suffix != ".sqlite3":
            raise BackupError("BACKUP_FILE_MISSING")
        if database.stat().st_size != item.get("size"):
            raise BackupError("BACKUP_SIZE_MISMATCH")
        if sha256_file(database) != item.get("sha256"):
            raise BackupError("BACKUP_CHECKSUM_MISMATCH")
        connection = sqlite3.connect(database)
        try:
            integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
            foreign = connection.execute("PRAGMA foreign_key_check").fetchall()
            revision = database_revision(connection)
            actual_watermark = deletion_watermark(connection)
        finally:
            connection.close()
        if integrity != "ok":
            raise BackupError("BACKUP_CORRUPT")
        if foreign:
            raise BackupError("BACKUP_FOREIGN_KEY_VIOLATION")
        if revision != item.get("alembic_revision") or revision != CURRENT_REVISION:
            raise BackupError("BACKUP_SCHEMA_MISMATCH")
        if item.get("deletion_watermark") != actual_watermark:
            raise BackupError("BACKUP_DELETION_WATERMARK_MISMATCH")
        return {
            "manifest": item, "database_path": database,
            "integrity": integrity, "foreign_key_violations": len(foreign),
            "alembic_revision": revision,
            "deletion_watermark": actual_watermark,
        }

    def _apply_retention_to_root(self, root: Path) -> dict:
        deleted = 0
        retained = 0
        errors = 0
        if not root.exists():
            return {"deleted": 0, "retained": 0, "errors": 0}
        for manifest_path in list(root.glob("*.json")):
            try:
                verified = self.verify_backup(manifest_path, root=root)
                created = datetime.fromisoformat(verified["manifest"]["created_at"])
                if self.clock() - created <= RETENTION:
                    retained += 1
                    continue
                database = verified["database_path"]
                if database.parent != root or not database.is_file():
                    raise BackupError("BACKUP_RETENTION_PATH_OUTSIDE_ROOT")
                database.unlink()
                manifest_path.unlink()
                deleted += 1
            except (BackupError, OSError, ValueError):
                # 无有效元数据、损坏或无法删除的文件一律保留并计数，不猜测用户文件。
                errors += 1
        return {"deleted": deleted, "retained": retained, "errors": errors}

    def apply_retention(self) -> dict:
        primary = self._apply_retention_to_root(self.backup_root)
        if self.secondary_root is None or self.secondary_root == self.backup_root:
            return primary
        secondary = self._apply_retention_to_root(self.secondary_root)
        return {
            "deleted": primary["deleted"] + secondary["deleted"],
            "retained": primary["retained"] + secondary["retained"],
            "errors": primary["errors"] + secondary["errors"],
            "primary": primary,
            "secondary": secondary,
        }
