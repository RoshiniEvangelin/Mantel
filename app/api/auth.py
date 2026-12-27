from fastapi import APIRouter, Depends, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.orm import Session

from app.core.auth import get_current_user
from app.core.dependencies import get_db
from app.models.user import User
from app.schemas.auth import Token, UserRegister, UserResponse
from app.services.auth_service import AuthService

router = APIRouter(tags=["Authentication"])
auth_service = AuthService()


@router.post("/auth/register", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
def register(user: UserRegister, db: Session = Depends(get_db)):
    return auth_service.register_user(db, user)


@router.post("/auth/login", response_model=Token)
def login(form_data: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)):
    # OAuth2 forms call the field "username"; we put the email in it.
    return auth_service.login_user(db=db, email=form_data.username, password=form_data.password)


@router.get("/me", response_model=UserResponse)
def get_me(current_user: User = Depends(get_current_user)):
    return current_user


@router.post("/me/become-seller", response_model=UserResponse)
def become_seller(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    current_user.is_seller = True
    db.commit()
    db.refresh(current_user)
    return current_user
