from datetime import datetime
from enum import Enum

from sqlalchemy import DateTime, Enum as SQLEnum, ForeignKey, Index, Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base
from app.models.user import utcnow


class OrderStatus(str, Enum):
    PENDING = "PENDING"      # created, waiting for payment
    PAID = "PAID"            # money received, item is sold
    CANCELLED = "CANCELLED"  # buyer cancelled, or their hold ran out and someone else took over
    FAILED = "FAILED"        # payment session expired without paying
    REFUNDED = "REFUNDED"    # paid, but the item had already sold, so the money went back


class Order(Base):
    __tablename__ = "orders"
    __table_args__ = (
        # SAFETY NET #1: the database itself refuses a second PAID order for one item.
        # Even if the application code had a bug, Postgres would reject the double sale.
        Index("uq_orders_one_paid_per_item", "item_id", unique=True,
              postgresql_where=text("status = 'PAID'")),
        # SAFETY NET #2: at most one order per item can be waiting for payment at a time.
        Index("uq_orders_one_pending_per_item", "item_id", unique=True,
              postgresql_where=text("status = 'PENDING'")),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    buyer_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"), nullable=False, index=True)
    status: Mapped[OrderStatus] = mapped_column(SQLEnum(OrderStatus, name="orderstatus"),
                                                default=OrderStatus.PENDING, nullable=False)
    # Price is copied at order time, so a seller editing the price later can't change what you pay.
    amount_cents: Mapped[int] = mapped_column(Integer, nullable=False)
    stripe_session_id: Mapped[str | None] = mapped_column(String(255), nullable=True, unique=True)
    stripe_payment_intent: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow,
                                                 nullable=False)
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    buyer = relationship("User", back_populates="orders")
    item = relationship("Item", back_populates="orders")
