from sqlalchemy import select, update
from sqlalchemy.orm import Session, joinedload

from app.models.item import Item
from app.models.order import Order, OrderStatus


class OrderRepository:

    def create(self, db: Session, order: Order) -> Order:
        db.add(order)
        db.commit()
        db.refresh(order)
        return order

    def get_by_id(self, db: Session, order_id: int) -> Order | None:
        return db.get(Order, order_id, options=[joinedload(Order.item)])

    def get_for_update(self, db: Session, order_id: int) -> Order | None:
        """Lock this order row until commit, so two payment events can't process it at once."""
        return db.execute(
            select(Order).where(Order.id == order_id).with_for_update()
        ).scalar_one_or_none()

    def get_by_session(self, db: Session, session_id: str) -> Order | None:
        return db.execute(select(Order).where(Order.stripe_session_id == session_id)).scalar_one_or_none()

    def get_pending_for_item(self, db: Session, item_id: int) -> list[Order]:
        return list(db.execute(
            select(Order).where(Order.item_id == item_id, Order.status == OrderStatus.PENDING)
        ).scalars())

    def get_by_buyer(self, db: Session, buyer_id: int) -> list[Order]:
        return list(db.execute(
            select(Order).options(joinedload(Order.item))
            .where(Order.buyer_id == buyer_id).order_by(Order.created_at.desc())
        ).scalars())

    def get_by_seller(self, db: Session, seller_id: int) -> list[Order]:
        return list(db.execute(
            select(Order).join(Order.item).options(joinedload(Order.item))
            .where(Item.seller_id == seller_id).order_by(Order.created_at.desc())
        ).scalars())

    def claim_item_as_sold(self, db: Session, item_id: int) -> bool:
        """Mark the item sold ONLY if it isn't already. Returns True if we won.

        This is one SQL statement, `UPDATE items SET sold = true WHERE id = ? AND sold = false`.
        Postgres runs it atomically: if two payments race, one updates 1 row and the other
        updates 0 rows. Checking "is it sold?" in Python first and then setting it would leave
        a gap where both could pass the check.
        """
        result = db.execute(
            update(Item).where(Item.id == item_id, Item.sold.is_(False)).values(sold=True)
        )
        return result.rowcount == 1
