from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.core.auth import get_current_seller, get_current_user, get_optional_user
from app.core.dependencies import get_db
from app.models.user import User
from app.schemas.item import ItemCreate, ItemResponse, ItemUpdate, PaginatedItemResponse
from app.services.item_service import ItemService

router = APIRouter(prefix="/items", tags=["Items"])
item_service = ItemService()


@router.post("/", response_model=ItemResponse, status_code=status.HTTP_201_CREATED)
def create_item(item: ItemCreate, db: Session = Depends(get_db), seller: User = Depends(get_current_seller)):
    return item_service.create_item(db, item, seller)


@router.get("/", response_model=PaginatedItemResponse)
def list_items(
    search: str | None = Query(default=None, max_length=100),
    category: str | None = None,
    min_price: int | None = Query(default=None, ge=0),
    max_price: int | None = Query(default=None, ge=0),
    sold: bool | None = None,
    page: int = 1,
    limit: int = 20,
    db: Session = Depends(get_db),
    viewer: User | None = Depends(get_optional_user),
):
    return item_service.list_items(db, viewer, page=page, limit=limit, search=search, category=category,
                                   min_price=min_price, max_price=max_price, sold=sold)


@router.get("/categories", response_model=list[str])
def list_categories(db: Session = Depends(get_db)):
    return item_service.categories(db)


@router.get("/{item_id}", response_model=ItemResponse)
def get_item(item_id: int, db: Session = Depends(get_db), viewer: User | None = Depends(get_optional_user)):
    return item_service.get_item(db, item_id, viewer)


@router.put("/{item_id}", response_model=ItemResponse)
def update_item(item_id: int, item: ItemUpdate, db: Session = Depends(get_db),
                current_user: User = Depends(get_current_user)):
    return item_service.update_item(db, item_id, item, current_user)


@router.delete("/{item_id}")
def delete_item(item_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    return item_service.delete_item(db, item_id, current_user)
