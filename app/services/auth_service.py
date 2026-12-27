from fastapi import HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.security import create_access_token, hash_password, verify_password
from app.models.user import User
from app.repositories.user_repository import UserRepository
from app.schemas.auth import Token, UserRegister


class AuthService:
    def __init__(self):
        self.users = UserRepository()

    def register_user(self, db: Session, data: UserRegister) -> User:
        email = data.email.lower()
        if self.users.get_by_email(db, email):
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Email already registered")
        if self.users.get_by_username(db, data.username):
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Username already taken")
        user = User(username=data.username, email=email,
                    password_hash=hash_password(data.password), is_seller=data.is_seller)
        try:
            return self.users.create(db, user)
        except IntegrityError:  # two sign-ups with the same email at the same instant
            db.rollback()
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Email or username already registered")

    def login_user(self, db: Session, email: str, password: str) -> Token:
        user = self.users.get_by_email(db, email.lower())
        # Same message for "no such user" and "wrong password", so attackers can't probe emails.
        if not user or not verify_password(password, user.password_hash):
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid email or password",
                                headers={"WWW-Authenticate": "Bearer"})
        token = create_access_token({"sub": str(user.id)})
        return Token(access_token=token, token_type="bearer")
