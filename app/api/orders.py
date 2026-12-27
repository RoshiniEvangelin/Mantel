from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.auth import get_current_user
from app.core.dependencies import get_db
from app.models.user import User
from app.schemas.order import CheckoutResponse, OrderCreate, OrderResponse
from app.services.order_service import order_service
from app.services.payment_service import payment_service

router = APIRouter(prefix="/orders", tags=["Orders"])


@router.post("", response_model=OrderResponse, status_code=status.HTTP_201_CREATED)
def create_order(order: OrderCreate, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    return order_service.create_order(db, order.item_id, current_user)


@router.get("", response_model=list[OrderResponse])
def get_orders(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    return order_service.get_orders(db, current_user.id)


@router.get("/{order_id}", response_model=OrderResponse)
def get_order(order_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    return order_service.get_order_for_buyer(db, order_id, current_user.id)


@router.post("/{order_id}/checkout", response_model=CheckoutResponse)
def start_checkout(order_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Begin payment. With Stripe this returns the hosted payment page URL to send the buyer to."""
    return payment_service.start_checkout(db, order_id, current_user.id)


@router.post("/{order_id}/pay", response_model=OrderResponse)
def pay_order(order_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    """Simulated payment. Disabled when real Stripe payments are switched on."""
    if payment_service.provider != "fake":
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Use /orders/{id}/checkout to pay with Stripe.")
    return order_service.pay_order(db, order_id, current_user.id)


@router.post("/{order_id}/cancel", response_model=OrderResponse)
def cancel_order(order_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    return order_service.cancel_order(db, order_id, current_user.id)
