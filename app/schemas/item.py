from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, HttpUrl


class ItemCreate(BaseModel):
    title: str = Field(min_length=3, max_length=100)
    story: str = Field(min_length=1, max_length=5000)
    category: str = Field(min_length=1, max_length=100)
    price_cents: int = Field(gt=0, le=100_000_000)  # max $1,000,000
    image_url: Optional[HttpUrl] = None
    details: Optional[dict] = None


class ItemUpdate(BaseModel):
    title: Optional[str] = Field(default=None, min_length=3, max_length=100)
    story: Optional[str] = Field(default=None, min_length=1, max_length=5000)
    category: Optional[str] = Field(default=None, min_length=1, max_length=100)
    price_cents: Optional[int] = Field(default=None, gt=0, le=100_000_000)
    image_url: Optional[HttpUrl] = None
    details: Optional[dict] = None


class HoldInfo(BaseModel):
    """Whether an item is held right now. Who holds it is private: you only learn if it's you."""
    on_hold: bool
    held_by_you: bool = False
    expires_in: Optional[int] = None  # seconds


class SellerSummary(BaseModel):
    id: int
    username: str

    model_config = ConfigDict(from_attributes=True)


class ItemResponse(BaseModel):
    id: int
    title: str
    story: str
    category: str
    price_cents: int
    image_url: Optional[str]
    details: Optional[dict]
    sold: bool
    seller_id: int
    seller: SellerSummary
    created_at: datetime
    hold: HoldInfo = HoldInfo(on_hold=False)

    model_config = ConfigDict(from_attributes=True)


class PaginatedItemResponse(BaseModel):
    items: list[ItemResponse]
    page: int
    limit: int
    total: int
    has_next: bool
