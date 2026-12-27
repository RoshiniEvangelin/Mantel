from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.config import settings

engine = create_engine(
    settings.DATABASE_URL,
    echo=settings.SQL_ECHO,
    pool_pre_ping=True,  # drop dead connections instead of erroring on them
    pool_size=settings.DB_POOL_SIZE,
    max_overflow=settings.DB_MAX_OVERFLOW,
    pool_timeout=10,  # fail fast instead of making a request hang for 30 s
)

# expire_on_commit=False keeps loaded objects usable after a commit. We rely on that to hand the
# connection back to the pool right after the login check (see core/auth.py).
SessionLocal = sessionmaker(autocommit=False, autoflush=False, expire_on_commit=False, bind=engine)
