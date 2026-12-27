import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, LargeBinary, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base
from app.models.user import utcnow


class Image(Base):
    """An uploaded photo, stored in Postgres.

    Why the database and not a folder on disk? Free hosting platforms wipe the server's disk on
    every redeploy, so files saved there would vanish. Postgres keeps them. The trade-off: a real
    production app with many large photos would use object storage (S3) plus a CDN instead.
    Uploads are capped at 5 MB, which keeps this approach reasonable for a marketplace demo.
    """

    __tablename__ = "images"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    uploader_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    content_type: Mapped[str] = mapped_column(String(50), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    data: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
