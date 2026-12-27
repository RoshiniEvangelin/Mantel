"""Photo uploads. Sellers upload a file; listings store the returned URL."""

from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile, status
from sqlalchemy.orm import Session

from app.core.auth import get_current_seller
from app.core.config import settings
from app.core.dependencies import get_db
from app.models.image import Image
from app.models.user import User

router = APIRouter(prefix="/images", tags=["Images"])

# Identify the real file type from its first bytes. The browser-supplied type can't be trusted:
# anyone can upload a script and call it "image/png".
_SIGNATURES = [
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"GIF87a", "image/gif"),
    (b"GIF89a", "image/gif"),
]


def sniff_image_type(head: bytes) -> str | None:
    for sig, kind in _SIGNATURES:
        if head.startswith(sig):
            return kind
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    return None


@router.post("", status_code=status.HTTP_201_CREATED)
async def upload_image(file: UploadFile = File(...), db: Session = Depends(get_db),
                       seller: User = Depends(get_current_seller)):
    data = await file.read(settings.MAX_UPLOAD_BYTES + 1)
    if len(data) > settings.MAX_UPLOAD_BYTES:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE,
                            f"Photos can be at most {settings.MAX_UPLOAD_BYTES // (1024 * 1024)} MB.")
    kind = sniff_image_type(data[:16])
    if kind is None:
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "Upload a JPEG, PNG, WebP or GIF photo.")
    image = Image(uploader_id=seller.id, content_type=kind, size_bytes=len(data), data=data)
    db.add(image)
    db.commit()
    return {"id": image.id, "url": f"{settings.PUBLIC_API_URL.rstrip('/')}/images/{image.id}"}


@router.get("/{image_id}")
def get_image(image_id: str, db: Session = Depends(get_db)):
    image = db.get(Image, image_id)
    if image is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Image not found.")
    # Image ids never change content, so browsers can cache them for a year.
    return Response(content=image.data, media_type=image.content_type,
                    headers={"Cache-Control": "public, max-age=31536000, immutable"})
