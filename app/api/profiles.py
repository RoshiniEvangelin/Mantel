"""Public seller profiles, your own profile edits, saved items, and homepage stats."""

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.core.auth import get_current_user, get_optional_user
from app.core.dependencies import get_db
from app.models.item import Item
from app.models.saved_item import SavedItem
from app.models.user import User
from app.schemas.auth import UserResponse, UserUpdate
from app.schemas.item import ItemResponse
from app.services.item_service import ItemService

router = APIRouter(tags=["Profiles"])
item_service = ItemService()


class PublicProfile(BaseModel):
    username: str
    bio: str | None
    is_seller: bool
    joined_at: datetime
    items_sold: int
    items: list[ItemResponse]  # unsold first, newest first


class Stats(BaseModel):
    items_available: int
    items_sold: int
    sellers: int


@router.put("/me", response_model=UserResponse)
def update_me(data: UserUpdate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    if "bio" in data.model_fields_set:
        current_user.bio = (data.bio or "").strip() or None
    db.add(current_user)
    db.commit()
    db.refresh(current_user)
    return current_user


@router.get("/users/{username}", response_model=PublicProfile)
def get_profile(username: str, db: Session = Depends(get_db), viewer: User | None = Depends(get_optional_user)):
    user = db.execute(select(User).where(User.username == username)).scalar_one_or_none()
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No one goes by that name here.")
    items = db.execute(
        select(Item).options(selectinload(Item.seller)).where(Item.seller_id == user.id)
        .order_by(Item.sold.asc(), Item.created_at.desc()).limit(60)
    ).scalars().all()
    sold = db.execute(select(func.count()).where(Item.seller_id == user.id, Item.sold.is_(True))).scalar_one()
    return PublicProfile(username=user.username, bio=user.bio, is_seller=user.is_seller, joined_at=user.created_at,
                         items_sold=sold, items=item_service.with_holds(list(items), viewer))


@router.get("/me/saved", response_model=list[ItemResponse])
def list_saved(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    items = db.execute(
        select(Item).join(SavedItem, SavedItem.item_id == Item.id).options(selectinload(Item.seller))
        .where(SavedItem.user_id == current_user.id).order_by(SavedItem.created_at.desc())
    ).scalars().all()
    return item_service.with_holds(list(items), current_user)


@router.put("/me/saved/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
def save_item(item_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Idempotent: saving something twice is fine."""
    if db.get(Item, item_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Item not found.")
    db.add(SavedItem(user_id=current_user.id, item_id=item_id))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()  # already saved


@router.delete("/me/saved/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
def unsave_item(item_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    row = db.execute(select(SavedItem).where(SavedItem.user_id == current_user.id,
                                             SavedItem.item_id == item_id)).scalar_one_or_none()
    if row:
        db.delete(row)
        db.commit()


@router.get("/stats", response_model=Stats)
def stats(db: Session = Depends(get_db)):
    available = db.execute(select(func.count()).where(Item.sold.is_(False))).scalar_one()
    sold = db.execute(select(func.count()).where(Item.sold.is_(True))).scalar_one()
    sellers = db.execute(select(func.count(func.distinct(Item.seller_id)))).scalar_one()
    return Stats(items_available=available, items_sold=sold, sellers=sellers)
