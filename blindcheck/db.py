"""Persistence: tickets, locked requirements, verifications, transcripts.

PostgreSQL in production (DATABASE_URL=postgresql+psycopg://...), SQLite locally.
"""

from __future__ import annotations

from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    DateTime,
    Integer,
    String,
    Text,
    UniqueConstraint,
    create_engine,
    select,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from .config import get_settings


def utcnow() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    pass


class Ticket(Base):
    __tablename__ = "tickets"
    __table_args__ = (UniqueConstraint("repo", "issue_number"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    installation_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    repo: Mapped[str] = mapped_column(String(200), index=True)
    issue_number: Mapped[int] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(Text, default="")
    body: Mapped[str] = mapped_column(Text, default="")
    # draft -> awaiting_confirmation -> locked
    status: Mapped[str] = mapped_column(String(32), default="draft")
    interpretation: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    comment_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    locked_by: Mapped[str | None] = mapped_column(String(100), nullable=True)
    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class Verification(Base):
    __tablename__ = "verifications"
    __table_args__ = (UniqueConstraint("repo", "pr_number", "head_sha"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    installation_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    repo: Mapped[str] = mapped_column(String(200), index=True)
    pr_number: Mapped[int] = mapped_column(Integer)
    head_sha: Mapped[str] = mapped_column(String(64))
    base_sha: Mapped[str] = mapped_column(String(64), default="")
    head_branch: Mapped[str] = mapped_column(String(255), default="")
    ticket_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # generating -> ready -> completed | error
    status: Mapped[str] = mapped_column(String(32), default="generating")
    interface_hash: Mapped[str] = mapped_column(String(32), default="")
    vault_key: Mapped[str] = mapped_column(String(300), default="")
    check_run_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    tamper: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # static analysis + restore files
    dependency_findings: Mapped[list | None] = mapped_column(JSON, nullable=True)
    skipped_requirements: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    report: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    verdict: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class TranscriptRecord(Base):
    __tablename__ = "transcripts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    repo: Mapped[str] = mapped_column(String(200), index=True)
    branch: Mapped[str] = mapped_column(String(255), index=True)
    content: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


_engine = None
_Session: sessionmaker | None = None


def init_db(url: str | None = None):
    global _engine, _Session
    url = url or get_settings().database_url
    kwargs: dict[str, Any] = {}
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False}
        if url in ("sqlite://", "sqlite:///:memory:"):
            from sqlalchemy.pool import StaticPool

            kwargs["poolclass"] = StaticPool
    _engine = create_engine(url, future=True, **kwargs)
    Base.metadata.create_all(_engine)
    _Session = sessionmaker(_engine, expire_on_commit=False, future=True)
    return _engine


@contextmanager
def session_scope():
    if _Session is None:
        init_db()
    assert _Session is not None
    session: Session = _Session()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def get_ticket(session: Session, repo: str, issue_number: int) -> Ticket | None:
    return session.scalar(select(Ticket).where(Ticket.repo == repo, Ticket.issue_number == issue_number))


def latest_transcript(session: Session, repo: str, branch: str) -> TranscriptRecord | None:
    return session.scalar(
        select(TranscriptRecord)
        .where(TranscriptRecord.repo == repo, TranscriptRecord.branch == branch)
        .order_by(TranscriptRecord.id.desc())
        .limit(1)
    )
