from __future__ import annotations

from sqlalchemy import CheckConstraint, String
from sqlalchemy.orm import Mapped, mapped_column

from app.budget.models import BudgetPolicy, BudgetUsage  # noqa: F401
from app.db.base import Base, CreatedAtMixin, UpdatedAtMixin, UUIDPrimaryKeyMixin
from app.grants.models import (  # noqa: F401
    ExternalSendApproval,
    ExternalSendApprovalItem,
    ModelGrant,
)
from app.jobs.models import AnalysisItem, AnalysisJob, ModelCall, NotificationOutbox  # noqa: F401
from app.workflows.models import FactCandidate, FactExtractionRun  # noqa: F401
from app.review.models import ArchiveSourceLink, CurrentArchive, ReviewDraft  # noqa: F401
from app.exports.models import ExportJob  # noqa: F401
from app.deletion.models import DeletionOperation, DeletionTombstone  # noqa: F401
from app.styles.models import StyleCandidate, StyleRun  # noqa: F401
from app.people.models import Person, PersonMention  # noqa: F401
from app.knowledge.models import KnowledgeItem, KnowledgeTag, KnowledgeTagPreset  # noqa: F401
from app.biography.models import Biography  # noqa: F401


class AppUser(UUIDPrimaryKeyMixin, CreatedAtMixin, UpdatedAtMixin, Base):
    __tablename__ = "app_user"
    __table_args__ = (
        CheckConstraint("status IN ('ACTIVE', 'DISABLED')", name="ck_app_user_status"),
    )

    display_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="ACTIVE")
