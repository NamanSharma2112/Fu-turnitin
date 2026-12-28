"""The database tables. Everything about a thesis hangs off its project, so deleting a project deletes all of it."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import BigInteger, DateTime, ForeignKey, Index, LargeBinary, MetaData, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    metadata = MetaData(
        naming_convention={
            "pk": "pk_%(table_name)s",
            "fk": "fk_%(table_name)s_%(column_0_N_name)s",
            "uq": "uq_%(table_name)s_%(column_0_N_name)s",
            "ix": "ix_%(table_name)s_%(column_0_N_name)s",
        }
    )
    type_annotation_map = {
        str: Text,
        bytes: LargeBinary,
        datetime: DateTime(timezone=True),
        dict[str, Any]: JSONB(none_as_null=True),
    }


class RevisionState(StrEnum):
    READING = "reading"
    READY = "ready"
    UNREADABLE = "unreadable"


class CheckState(StrEnum):
    WAITING = "waiting"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"


class User(Base):
    __tablename__ = "users"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    email: Mapped[str] = mapped_column(unique=True)  # in lower case
    password_hash: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Login(Base):
    """A signed-in browser. Only a hash of its cookie is kept, so a copy of this table lets nobody in."""

    __tablename__ = "logins"

    token_hash: Mapped[bytes] = mapped_column(primary_key=True)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    expires_at: Mapped[datetime]


class FailedLogin(Base):
    """Counted to slow down anyone guessing passwords. Removed after a day."""

    __tablename__ = "failed_logins"
    __table_args__ = (Index(None, "address", "at"), Index(None, "email", "at"))

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    email: Mapped[str]
    address: Mapped[str]
    at: Mapped[datetime] = mapped_column(server_default=func.now())


class Project(Base):
    """One thesis or paper."""

    __tablename__ = "projects"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    owner_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    title: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Revision(Base):
    """One uploaded draft or reference list."""

    __tablename__ = "revisions"
    __table_args__ = (UniqueConstraint("project_id", "number"),)

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    project_id: Mapped[UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    number: Mapped[int]
    file_name: Mapped[str]
    size: Mapped[int]
    sha256: Mapped[str]
    uploaded_at: Mapped[datetime] = mapped_column(server_default=func.now())
    state: Mapped[RevisionState] = mapped_column(Text, default=RevisionState.READING)
    problem: Mapped[str | None]  # why it couldn't be read, in words for the author
    document: Mapped[dict[str, Any] | None]  # the engine's Document: references and citations, not the text


class Check(Base):
    """One run of the reference check on one draft."""

    __tablename__ = "checks"
    __table_args__ = (
        # A project has at most one check waiting or running, however many times the button is pressed.
        Index("uq_checks_underway", "project_id", unique=True, postgresql_where="state IN ('waiting', 'running')"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    project_id: Mapped[UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    revision_id: Mapped[UUID] = mapped_column(ForeignKey("revisions.id", ondelete="CASCADE"), index=True)
    state: Mapped[CheckState] = mapped_column(Text, default=CheckState.WAITING)
    problem: Mapped[str | None]
    attempts: Mapped[int] = mapped_column(default=0)
    done: Mapped[int] = mapped_column(default=0)
    total: Mapped[int]
    reused: Mapped[int] = mapped_column(default=0)  # results kept from an earlier check
    citation_problems: Mapped[dict[str, Any] | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]


class Result(Base):
    """What a check found out about one reference."""

    __tablename__ = "results"

    check_id: Mapped[UUID] = mapped_column(ForeignKey("checks.id", ondelete="CASCADE"), primary_key=True)
    position: Mapped[int] = mapped_column(primary_key=True)
    reference_key: Mapped[str] = mapped_column(index=True)  # the same in every draft, until the reference changes
    status: Mapped[str]
    result: Mapped[dict[str, Any]]  # the engine's ReferenceResult
    engine: Mapped[str]  # the version that found it
    looked_up_at: Mapped[datetime]


class CheckedByHand(Base):
    """A reference the author looked up themselves, and what they found."""

    __tablename__ = "checked_by_hand"

    project_id: Mapped[UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True)
    reference_key: Mapped[str] = mapped_column(primary_key=True)
    note: Mapped[str]
    at: Mapped[datetime] = mapped_column(server_default=func.now())


class Outbound(Base):
    """One thing that was sent to an outside service."""

    __tablename__ = "outbound_log"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    project_id: Mapped[UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    check_id: Mapped[UUID | None] = mapped_column(ForeignKey("checks.id", ondelete="SET NULL"), index=True)
    service: Mapped[str]
    purpose: Mapped[str]
    content: Mapped[str]
    at: Mapped[datetime]
