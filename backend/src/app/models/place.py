# ======================================================================
# OWNER:  Person 1 (Anay)
# PART:   Part 2 - Models
# STATUS: DONE
# ======================================================================

from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, Enum, Float, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.enums import PlaceCategory
from app.models.user import utcnow


class Place(Base):
    """A location users can discover, bookmark, add to trips and review
    (restaurants, parks, shops, viewpoints...)."""

    __tablename__ = "places"
    __table_args__ = (
        UniqueConstraint("google_place_id", name="uq_places_google_place_id"),
        CheckConstraint("source IN ('local', 'google')", name="ck_places_source"),
        CheckConstraint(
            "source <> 'local' OR (name IS NOT NULL AND city IS NOT NULL)", name="ck_places_local_has_name"
        ),
        CheckConstraint("source <> 'google' OR google_place_id IS NOT NULL", name="ck_places_google_has_id"),
        # Google data rule: a google row stores no Google-provided content.
        CheckConstraint(
            "source <> 'google' OR (name IS NULL AND address IS NULL AND description IS NULL "
            "AND image_url IS NULL AND neighborhood IS NULL)",
            name="ck_places_google_no_content",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    # name and city are NULL for source='google' rows (we never store Google's text).
    name: Mapped[str | None] = mapped_column(String(150), index=True, nullable=True)
    source: Mapped[str] = mapped_column(String(16), default="local", server_default="local", nullable=False)
    google_place_id: Mapped[str | None] = mapped_column(String(255))
    provider_refreshed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    category: Mapped[PlaceCategory] = mapped_column(
        Enum(PlaceCategory, values_callable=lambda e: [m.value for m in e]), index=True, nullable=False
    )
    subcategory: Mapped[str | None] = mapped_column(String(100))  # e.g. "Gardens", "Coffee"
    description: Mapped[str | None] = mapped_column(Text)

    # Location - used for search by neighborhood/city and for route building
    address: Mapped[str | None] = mapped_column(String(255))
    neighborhood: Mapped[str | None] = mapped_column(String(100), index=True)
    city: Mapped[str | None] = mapped_column(String(100), index=True, nullable=True)
    latitude: Mapped[float | None] = mapped_column(Float)
    longitude: Mapped[float | None] = mapped_column(Float)

    # Budgeting - estimated cost for ONE person in USD (0 = free)
    estimated_cost: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    # Typical time spent here, used as the default stop duration in the route builder
    typical_duration_minutes: Mapped[int | None] = mapped_column(Integer)

    image_url: Mapped[str | None] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    reviews: Mapped[list["Review"]] = relationship(back_populates="place", cascade="all, delete-orphan")
    bookmarks: Mapped[list["Bookmark"]] = relationship(back_populates="place", cascade="all, delete-orphan")
    trip_stops: Mapped[list["TripStop"]] = relationship(back_populates="place")

    # Live Google data fetched for one response; never stored (see services/enrich.py).
    _live_name = None
    _live_maps_url = None

    @property
    def display_name(self) -> str:
        """Our own name, or a live Google name for the response, or a neutral label."""
        from app.integrations.google_data import GOOGLE_PLACE_LABEL  # local import: avoids an import cycle

        if self.source == "google":
            return self._live_name or GOOGLE_PLACE_LABEL
        return self.name or ""

    @property
    def maps_url(self) -> str | None:
        from app.integrations.google_data import maps_link

        if self.source != "google" or not self.google_place_id:
            return None
        return self._live_maps_url or maps_link(self.google_place_id)

    @property
    def attribution(self) -> str | None:
        from app.integrations.google_data import GOOGLE_ATTRIBUTION

        return GOOGLE_ATTRIBUTION if self.source == "google" else None

    @property
    def cost_is_estimate(self) -> bool:
        return self.source == "google"

    @property
    def average_rating(self) -> float | None:
        """Average review rating (1-5), or None if nobody has reviewed it yet."""
        if not self.reviews:
            return None
        return round(sum(r.rating for r in self.reviews) / len(self.reviews), 2)

    @property
    def review_count(self) -> int:
        return len(self.reviews)

    def __repr__(self) -> str:
        return f"<Place id={self.id} name={self.name!r} category={self.category.value}>"
