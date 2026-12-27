from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict

from app.models.order import OrderStatus


class OrderCreate(BaseModel):
    item_id: int


class ItemSummary(BaseModel):
    id: int
    title: str
    price_cents: int
    image_url: Optional[str]

    model_config = ConfigDict(from_attributes=True)


class OrderResponse(BaseModel):
    id: int
    buyer_id: int
    item_id: int
    status: OrderStatus
    amount_cents: int
    created_at: datetime
    paid_at: Optional[datetime]
    item: ItemSummary

    model_config = ConfigDict(from_attributes=True)


class CheckoutResponse(BaseModel):
    provider: str                 # "fake" or "stripe"
    checkout_url: Optional[str]   # Stripe's hosted payment page (None for fake)
    order_id: int
