from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.item import Item
from app.models.order import Order
from app.models.user import User
from app.repositories.item_repository import ItemRepository
from app.schemas.item import HoldInfo, ItemCreate, ItemResponse, ItemUpdate, PaginatedItemResponse
from app.services.reservation_service import reservation_service

MAX_LIMIT = 100


def _check_paging(page: int, limit: int) -> int:
    if page < 1:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Page must be greater than 0")
    if limit < 1 or limit > MAX_LIMIT:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Limit must be between 1 and {MAX_LIMIT}")
    return (page - 1) * limit


class ItemService:

    def __init__(self):
        self.items = ItemRepository()

    # ------------------------------------------------------------------ helpers
    def with_holds(self, items: list[Item], viewer: User | None) -> list[ItemResponse]:
        """Attach live hold status to each item (one Redis round trip for the whole page)."""
        holds = reservation_service.get_holds([i.id for i in items if not i.sold])
        out = []
        for item in items:
            resp = ItemResponse.model_validate(item)
            h = holds.get(item.id)
            if h:
                resp.hold = HoldInfo(on_hold=True, held_by_you=bool(viewer and viewer.id == h.user_id),
                                     expires_in=h.expires_in)
            out.append(resp)
        return out

    def _owned_item(self, db: Session, item_id: int, user: User, action: str) -> Item:
        item = self.items.get_by_id(db, item_id)
        if not item:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Item not found")
        if item.seller_id != user.id:
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"You can only {action} your own items")
        if item.sold:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Sold items cannot be {action}d")
        return item

    # ------------------------------------------------------------------ actions
    def create_item(self, db: Session, data: ItemCreate, seller: User) -> Item:
        payload = data.model_dump(mode="json")  # turns the image URL into a plain string
        item = Item(**{**payload, "details": payload.get("details") or {}}, seller_id=seller.id)
        return self.items.create(db, item)

    def list_items(self, db: Session, viewer: User | None, page: int = 1, limit: int = 20,
                   **filters) -> PaginatedItemResponse:
        offset = _check_paging(page, limit)
        lo, hi = filters.get("min_price"), filters.get("max_price")
        if lo is not None and hi is not None and lo > hi:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "min_price cannot be greater than max_price")
        items, total = self.items.search(db, offset=offset, limit=limit, **filters)
        return PaginatedItemResponse(items=self.with_holds(items, viewer), page=page, limit=limit,
                                     total=total, has_next=offset + len(items) < total)

    def list_seller_items(self, db: Session, seller: User, page: int = 1, limit: int = 20) -> PaginatedItemResponse:
        offset = _check_paging(page, limit)
        items, total = self.items.get_seller_items(db, seller.id, offset, limit)
        return PaginatedItemResponse(items=self.with_holds(items, seller), page=page, limit=limit,
                                     total=total, has_next=offset + len(items) < total)

    def get_item(self, db: Session, item_id: int, viewer: User | None) -> ItemResponse:
        item = self.items.get_by_id(db, item_id)
        if not item:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Item not found")
        return self.with_holds([item], viewer)[0]

    def update_item(self, db: Session, item_id: int, data: ItemUpdate, user: User) -> Item:
        item = self._owned_item(db, item_id, user, "update")
        if reservation_service.get_hold(item_id):
            # Changing the price while a buyer is checking out would be unfair to them.
            raise HTTPException(status.HTTP_409_CONFLICT, "This item is on hold; try again after the hold ends.")
        for field, value in data.model_dump(mode="json", exclude_unset=True).items():
            if value is None and field in ("title", "story", "category", "price_cents"):
                raise HTTPException(status.HTTP_400_BAD_REQUEST, f"{field} cannot be empty")
            setattr(item, field, value if field != "details" else (value or {}))
        return self.items.update(db, item)

    def delete_item(self, db: Session, item_id: int, user: User) -> dict:
        item = self._owned_item(db, item_id, user, "delete")
        if reservation_service.get_hold(item_id):
            raise HTTPException(status.HTTP_409_CONFLICT, "This item is on hold; try again after the hold ends.")
        if db.execute(select(Order.id).where(Order.item_id == item_id).limit(1)).first():
            raise HTTPException(status.HTTP_409_CONFLICT, "Items with order history can't be deleted.")
        self.items.delete(db, item)
        return {"message": "Item deleted successfully"}

    def categories(self, db: Session) -> list[str]:
        return self.items.categories(db)
