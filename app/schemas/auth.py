from pydantic import BaseModel, ConfigDict, EmailStr, Field


class UserRegister(BaseModel):
    username: str = Field(min_length=3, max_length=50, pattern=r"^[A-Za-z0-9_.-]+$")
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    is_seller: bool = False


class UserResponse(BaseModel):
    id: int
    username: str
    email: EmailStr
    is_seller: bool
    bio: str | None = None

    model_config = ConfigDict(from_attributes=True)


class Token(BaseModel):
    access_token: str
    token_type: str


class UserUpdate(BaseModel):
    bio: str | None = Field(default=None, max_length=500)
