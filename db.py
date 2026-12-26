from sqlalchemy import create_engine, text
from sqlalchemy.schema import CreateSchema

from config import settings


# Create the SQLAlchemy engine
engine = create_engine(settings.get("DB_URL"))

# Test the connection
with engine.connect() as connection:
    result = connection.execute(text("SELECT version();"))
    print("Connected to:", result.scalar())

# Create the schema if not exists
with engine.begin() as conn:
    conn.execute(CreateSchema("dbo", if_not_exists=True))

# Create all tables
from models import Base
Base.metadata.create_all(bind=engine)

