from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from jose import JWTError, jwt
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.dependencies import get_db
from app.models.user import User

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login")
optional_oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login", auto_error=False)

_CREDENTIALS_ERROR = HTTPException(
    status_code=status.HTTP_401_UNAUTHORIZED,
    detail="Could not validate credentials",
    headers={"WWW-Authenticate": "Bearer"},
)


def _user_from_token(token: str, db: Session) -> User:
    try:
        payload = jwt.decode(token, settings.JWT_SECRET_KEY, algorithms=[settings.JWT_ALGORITHM])
        user_id = payload.get("sub")
        if user_id is None or not str(user_id).isdigit():
            raise _CREDENTIALS_ERROR
    except JWTError:
        raise _CREDENTIALS_ERROR
    user = db.get(User, int(user_id))
    # End the read transaction now: this returns the DB connection to the pool immediately.
    # Without this, every request held a connection while queueing for a worker thread. Under a
    # burst of 1,000 requests, the 60-connection pool ran dry and requests timed out (load test).
    db.commit()
    if user is None:
        raise _CREDENTIALS_ERROR
    return user


def get_current_user(token: str = Depends(oauth2_scheme), db: Session = Depends(get_db)) -> User:
    return _user_from_token(token, db)


def get_optional_user(token: str | None = Depends(optional_oauth2_scheme),
                      db: Session = Depends(get_db)) -> User | None:
    """For public pages that show extra info when you're logged in (e.g. 'held by you')."""
    if not token:
        return None
    try:
        return _user_from_token(token, db)
    except HTTPException:
        return None


def get_current_seller(user: User = Depends(get_current_user)) -> User:
    if not user.is_seller:
        raise HTTPException(status.HTTP_403_FORBIDDEN,
                            "Only sellers can do this. Turn on selling with POST /me/become-seller.")
    return user
