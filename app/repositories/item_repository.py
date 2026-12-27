from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.models.item import Item


def _escape_like(text: str) -> str:
    """So a search for '50%' means the characters '50%', not '50 followed by anything'."""
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


class ItemRepository:

    def create(self, db: Session, item: Item) -> Item:
        db.add(item)
        db.commit()
        db.refresh(item)
        return item

    def get_by_id(self, db: Session, item_id: int) -> Item | None:
        return db.get(Item, item_id)

    def search(self, db: Session, search: str | None = None, category: str | None = None,
               min_price: int | None = None, max_price: int | None = None, sold: bool | None = None,
               offset: int = 0, limit: int = 20) -> tuple[list[Item], int]:
        query = select(Item)
        if search:
            term = f"%{_escape_like(search.strip())}%"
            query = query.where(or_(Item.title.ilike(term, escape="\\"), Item.story.ilike(term, escape="\\")))
        if category:
            query = query.where(func.lower(Item.category) == category.strip().lower())
        if min_price is not None:
            query = query.where(Item.price_cents >= min_price)
        if max_price is not None:
            query = query.where(Item.price_cents <= max_price)
        if sold is not None:
            query = query.where(Item.sold.is_(sold))

        total = db.execute(select(func.count()).select_from(query.subquery())).scalar_one()
        items = db.execute(
            query.options(selectinload(Item.seller))
            .order_by(Item.created_at.desc(), Item.id.desc()).offset(offset).limit(limit)
        ).scalars().all()
        return list(items), total

    def get_seller_items(self, db: Session, seller_id: int, offset: int = 0,
                         limit: int = 20) -> tuple[list[Item], int]:
        query = select(Item).where(Item.seller_id == seller_id)
        total = db.execute(select(func.count()).select_from(query.subquery())).scalar_one()
        items = db.execute(
            query.options(selectinload(Item.seller))
            .order_by(Item.sold.asc(), Item.created_at.desc(), Item.id.desc()).offset(offset).limit(limit)
        ).scalars().all()
        return list(items), total

    def categories(self, db: Session) -> list[str]:
        rows = db.execute(select(Item.category).distinct().order_by(Item.category)).scalars().all()
        return list(rows)

    def update(self, db: Session, item: Item) -> Item:
        db.commit()
        db.refresh(item)
        return item

    def delete(self, db: Session, item: Item) -> None:
        db.delete(item)
        db.commit()
