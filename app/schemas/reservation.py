from pydantic import BaseModel


class ReservationResponse(BaseModel):
    item_id: int
    expires_in: int  # seconds until the hold ends
    message: str


class MyReservation(BaseModel):
    item_id: int
    title: str
    price_cents: int
    image_url: str | None
    expires_in: int
