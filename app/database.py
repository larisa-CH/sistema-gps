"""Conexión SQLAlchemy a PostgreSQL configurado por variable de entorno."""
import os
from collections.abc import Generator

from dotenv import load_dotenv
from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

load_dotenv()

def database_url() -> str:
    value = os.getenv("DATABASE_URL", "").strip()
    if not value:
        raise RuntimeError(
            "Falta DATABASE_URL. Configura la cadena de conexión de PostgreSQL de Neon "
            "en el archivo .env local o en las variables de entorno del servidor."
        )

    # Render y algunos proveedores entregan el esquema heredado postgres://.
    if value.startswith("postgres://"):
        value = value.replace("postgres://", "postgresql+psycopg://", 1)
    elif value.startswith("postgresql://"):
        value = value.replace("postgresql://", "postgresql+psycopg://", 1)
    elif not value.startswith("postgresql+psycopg://"):
        raise RuntimeError("DATABASE_URL debe apuntar a PostgreSQL; SQLite no está habilitado.")
    return value


URL = database_url()
engine = create_engine(URL, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


def get_db() -> Generator[Session, None, None]:
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
