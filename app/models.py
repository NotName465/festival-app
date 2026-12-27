from __future__ import annotations
from datetime import datetime
from sqlalchemy import String, Integer, DateTime, ForeignKey, Boolean, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship
from .db import Base

class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    full_name: Mapped[str] = mapped_column(String(120))
    email: Mapped[str] = mapped_column(String(120), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(20), default="visitor")  # organizer|visitor
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    registrations: Mapped[list["Registration"]] = relationship(back_populates="user", cascade="all, delete-orphan")

class Venue(Base):
    __tablename__ = "venues"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True)
    capacity: Mapped[int] = mapped_column(Integer)
    location: Mapped[str] = mapped_column(String(200), default="")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    description: Mapped[str] = mapped_column(Text, default="")

    events: Mapped[list["Event"]] = relationship(back_populates="venue")

class Resource(Base):
    __tablename__ = "resources"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True)
    kind: Mapped[str] = mapped_column(String(80), default="equipment")  # one kind is enough per TZ, keep flexible
    total_quantity: Mapped[int] = mapped_column(Integer, default=1)
    description: Mapped[str] = mapped_column(Text, default="")

    event_links: Mapped[list["EventResource"]] = relationship(back_populates="resource", cascade="all, delete-orphan")

class Event(Base):
    __tablename__ = "events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    theme_track: Mapped[str] = mapped_column(String(120), default="General")
    genre: Mapped[str] = mapped_column(String(80), default="")  # thematic field (music festival)
    speaker: Mapped[str] = mapped_column(String(120), default="")  # performer / speaker
    duration_minutes: Mapped[int] = mapped_column(Integer, default=60)
    required_capacity: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(30), default="draft")  # draft|scheduled|cancelled|completed
    start_time: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    end_time: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    venue_id: Mapped[int | None] = mapped_column(ForeignKey("venues.id"), nullable=True)
    unplaced_reason: Mapped[str] = mapped_column(Text, default="", server_default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    venue: Mapped[Venue | None] = relationship(back_populates="events")
    registrations: Mapped[list["Registration"]] = relationship(back_populates="event", cascade="all, delete-orphan")
    resource_links: Mapped[list["EventResource"]] = relationship(back_populates="event", cascade="all, delete-orphan")
    tech_rider: Mapped["TechRider | None"] = relationship(back_populates="event", cascade="all, delete-orphan", uselist=False)

class TechRider(Base):
    # Наша дополнительная сущность: технический райдер выступления.
    __tablename__ = "tech_riders"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    event_id: Mapped[int] = mapped_column(ForeignKey("events.id"), unique=True)
    sound_check_minutes: Mapped[int] = mapped_column(Integer, default=15)
    needs_sound: Mapped[bool] = mapped_column(Boolean, default=True)
    needs_light: Mapped[bool] = mapped_column(Boolean, default=False)
    needs_projector: Mapped[bool] = mapped_column(Boolean, default=False)
    stage_notes: Mapped[str] = mapped_column(Text, default="")
    contact_name: Mapped[str] = mapped_column(String(120), default="")
    contact_phone: Mapped[str] = mapped_column(String(60), default="")

    event: Mapped[Event] = relationship(back_populates="tech_rider")

class EventResource(Base):
    __tablename__ = "event_resources"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    event_id: Mapped[int] = mapped_column(ForeignKey("events.id"))
    resource_id: Mapped[int] = mapped_column(ForeignKey("resources.id"))
    quantity: Mapped[int] = mapped_column(Integer, default=1)

    __table_args__ = (UniqueConstraint("event_id", "resource_id", name="uq_event_resource"),)

    event: Mapped[Event] = relationship(back_populates="resource_links")
    resource: Mapped[Resource] = relationship(back_populates="event_links")

class Registration(Base):
    __tablename__ = "registrations"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    event_id: Mapped[int] = mapped_column(ForeignKey("events.id"))
    status: Mapped[str] = mapped_column(String(20), default="active")  # active|cancelled
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    __table_args__ = (UniqueConstraint("user_id", "event_id", name="uq_user_event"),)

    user: Mapped[User] = relationship(back_populates="registrations")
    event: Mapped[Event] = relationship(back_populates="registrations")
