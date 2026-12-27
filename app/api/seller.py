from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.auth import get_current_seller
from app.core.dependencies import get_db
from app.models.user import User
from app.schemas.item import PaginatedItemResponse
from app.schemas.order import OrderResponse
from app.services.item_service import ItemService
from app.services.order_service import order_service

router = APIRouter(prefix="/seller", tags=["Seller"])
item_service = ItemService()


@router.get("/items", response_model=PaginatedItemResponse)
def get_seller_items(page: int = 1, limit: int = 20, db: Session = Depends(get_db),
                     seller: User = Depends(get_current_seller)):
    return item_service.list_seller_items(db, seller, page, limit)


@router.get("/orders", response_model=list[OrderResponse])
def get_seller_orders(db: Session = Depends(get_db), seller: User = Depends(get_current_seller)):
    return order_service.get_seller_orders(db, seller.id)
