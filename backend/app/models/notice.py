"""Notice Board models for organizational notices, recipients, attachments, and email logs."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import Uuid

from app.database.base import Base
from app.models.mixins import TimestampMixin

JSON_VALUE = JSON().with_variant(JSONB(), "postgresql")


class Notice(TimestampMixin, Base):
    __tablename__ = "notices"
    __table_args__ = (
        CheckConstraint(
            "status IN ('DRAFT','ACTIVE','INACTIVE')",
            name="status_valid",
        ),
        Index("ix_notices_status_published_at", "status", "published_at"),
        Index("ix_notices_created_at", "created_at"),
        {"schema": None},
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    recipient_type: Mapped[str] = mapped_column(
        String(30), nullable=False, server_default="ALL_ACTIVE_USERS"
    )
    recipient_filters: Mapped[dict] = mapped_column(
        JSON_VALUE, nullable=False, server_default=text("'{}'")
    )
    send_email: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("true")
    )
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default="DRAFT"
    )
    created_by: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    updated_by: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    published_by: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT")
    )
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deactivated_by: Mapped[UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT")
    )
    deactivated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    deactivation_reason: Mapped[str | None] = mapped_column(Text)

    recipients: Mapped[list[NoticeRecipient]] = relationship(
        back_populates="notice", cascade="all, delete-orphan"
    )
    attachments: Mapped[list[NoticeAttachment]] = relationship(
        back_populates="notice", cascade="all, delete-orphan"
    )


class NoticeRecipient(TimestampMixin, Base):
    __tablename__ = "notice_recipients"
    __table_args__ = (
        UniqueConstraint("notice_id", "user_id", name="uq_notice_recipients_notice_user"),
        Index("ix_notice_recipients_user_read", "user_id", "is_read"),
        Index("ix_notice_recipients_notice_id", "notice_id"),
        {"schema": None},
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    notice_id: Mapped[UUID] = mapped_column(
        ForeignKey("notices.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    is_read: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    notice: Mapped[Notice] = relationship(back_populates="recipients")
    email_log: Mapped[NoticeEmailLog | None] = relationship(
        back_populates="recipient", uselist=False, cascade="all, delete-orphan"
    )


class NoticeAttachment(Base):
    __tablename__ = "notice_attachments"
    __table_args__ = (
        Index("ix_notice_attachments_notice_id", "notice_id"),
        {"schema": None},
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    notice_id: Mapped[UUID] = mapped_column(
        ForeignKey("notices.id", ondelete="CASCADE"), nullable=False
    )
    original_file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    stored_file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    storage_key: Mapped[str] = mapped_column(Text, nullable=False)
    file_extension: Mapped[str] = mapped_column(String(20), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(150), nullable=False)
    file_size: Mapped[int] = mapped_column(BigInteger, nullable=False)
    uploaded_by: Mapped[UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    notice: Mapped[Notice] = relationship(back_populates="attachments")


class NoticeEmailLog(TimestampMixin, Base):
    __tablename__ = "notice_email_logs"
    __table_args__ = (
        UniqueConstraint("notice_recipient_id", name="uq_notice_email_logs_recipient"),
        CheckConstraint(
            "email_status IN ('PENDING','PROCESSING','SENT','FAILED','SKIPPED')",
            name="email_status_valid",
        ),
        CheckConstraint("retry_count >= 0", name="retry_count_nonnegative"),
        Index("ix_notice_email_logs_status", "email_status"),
        {"schema": None},
    )

    id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid4
    )
    notice_recipient_id: Mapped[UUID] = mapped_column(
        ForeignKey("notice_recipients.id", ondelete="CASCADE"), nullable=False
    )
    recipient_email: Mapped[str] = mapped_column(String(255), nullable=False)
    email_status: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default="PENDING"
    )
    retry_count: Mapped[int] = mapped_column(
        Integer, nullable=False, server_default="0"
    )
    provider_message_id: Mapped[str | None] = mapped_column(String(255))
    error_message: Mapped[str | None] = mapped_column(Text)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    recipient: Mapped[NoticeRecipient] = relationship(back_populates="email_log")
