from fastapi import APIRouter, Depends, Header, Request
from sqlalchemy.orm import Session

from app.core.dependencies import get_db
from app.services.payment_service import payment_service

router = APIRouter(prefix="/payments", tags=["Payments"])


@router.get("/config")
def payment_config():
    """Tells the frontend which payment flow to show."""
    return {"provider": payment_service.provider}


@router.post("/webhook", include_in_schema=False)
async def stripe_webhook(request: Request, stripe_signature: str | None = Header(default=None),
                         db: Session = Depends(get_db)):
    # The signature is computed over the RAW bytes, so we must not parse the JSON first.
    payload = await request.body()
    return payment_service.handle_webhook(db, payload, stripe_signature)
