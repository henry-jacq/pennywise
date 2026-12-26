"""Shared setup for tests that need Postgres.

Set TEST_DATABASE_URL to an empty, disposable database. Without it these tests are skipped.
"""

import os
import unittest

from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.schema import CreateSchema

from app.models import SCHEMA, Base

TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL")


@unittest.skipUnless(TEST_DATABASE_URL, "TEST_DATABASE_URL is not set")
class DatabaseTestCase(unittest.TestCase):
    """Gives each test a session whose changes are rolled back afterwards."""

    def setUp(self):
        engine = create_engine(TEST_DATABASE_URL)
        self.addCleanup(engine.dispose)
        connection = engine.connect()
        self.addCleanup(connection.close)  # closing rolls everything back
        connection.execute(CreateSchema(SCHEMA, if_not_exists=True))
        Base.metadata.create_all(connection)
        self.session = Session(connection)
        self.addCleanup(self.session.close)
