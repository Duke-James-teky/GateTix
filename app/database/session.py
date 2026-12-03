from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from collections.abc import Generator

from app.core.config import get_settings

settings = get_settings()

engine = create_engine(
    settings.database_url,
    pool_pre_ping=True,
    # The hosted Supabase session pooler caps the whole project at 15 clients.
    # Keeping the API pool small leaves headroom for migrations and admin tools.
    pool_size=3,
    max_overflow=2,
    pool_recycle=300,
    pool_timeout=30,
)

SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

