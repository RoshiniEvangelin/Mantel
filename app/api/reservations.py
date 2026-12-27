from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.core.auth import get_current_user, get_optional_user
from app.core.dependencies import get_db
from app.models.item import Item
from app.models.user import User
from app.schemas.item import HoldInfo
from app.schemas.reservation import MyReservation, ReservationResponse
from app.services.reservation_service import reservation_service

router = APIRouter(prefix="/reservations", tags=["Reservations"])


@router.get("/mine", response_model=list[MyReservation])
def my_reservations(db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    out = []
    for h in reservation_service.holds_for_user(current_user.id):
        item = db.get(Item, h.item_id)
        if item and not item.sold:
            out.append(MyReservation(item_id=item.id, title=item.title, price_cents=item.price_cents,
                                     image_url=item.image_url, expires_in=h.expires_in))
    return out


@router.post("/{item_id}", response_model=ReservationResponse, status_code=status.HTTP_201_CREATED)
def reserve_item(item_id: int, db: Session = Depends(get_db), current_user: User = Depends(get_current_user)):
    hold = reservation_service.reserve_item(db, item_id, current_user)
    return ReservationResponse(item_id=item_id, expires_in=hold.expires_in, message="Item reserved successfully.")


@router.get("/{item_id}", response_model=HoldInfo)
def get_reservation(item_id: int, viewer: User | None = Depends(get_optional_user)):
    """Public: anyone can see IF an item is on hold, but not WHO holds it."""
    hold = reservation_service.get_hold(item_id)
    if hold is None:
        return HoldInfo(on_hold=False)
    return HoldInfo(on_hold=True, held_by_you=bool(viewer and viewer.id == hold.user_id), expires_in=hold.expires_in)


@router.delete("/{item_id}")
def cancel_reservation(item_id: int, current_user: User = Depends(get_current_user)):
    reservation_service.cancel_reservation(item_id, current_user.id)
    return {"message": "Reservation cancelled."}
