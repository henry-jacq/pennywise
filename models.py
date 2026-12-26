from sqlalchemy import MetaData
from sqlalchemy.orm import DeclarativeBase

# base class that all models inherit from
class Base(DeclarativeBase):
    # Define the schema globally on Base metadata
    metadata = MetaData(schema="dbo")
