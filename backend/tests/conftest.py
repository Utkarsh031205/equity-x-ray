import os

# Must run before any `app` import so cached settings point at the test database and no real key is used.
os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL",
                                            "postgresql+psycopg://localhost:5432/equityxray_test")
os.environ["GEMINI_API_KEY"] = ""
os.environ["STORAGE_DIR"] = os.path.join(os.path.dirname(__file__), ".storage")
os.environ["LLM_BACKOFF_BASE_SECONDS"] = "0"
# Tests must not depend on the developer's local quota settings in .env
os.environ["LLM_DAILY_REQUEST_BUDGET"] = "100000"
os.environ["EMBEDDING_DAILY_REQUEST_BUDGET"] = "100000"
os.environ["LLM_REQUESTS_PER_MINUTE"] = "100000"

import pytest

from app.core.config import get_settings

# Belt and braces: even if a real key exists in .env, tests never call the real API.
get_settings().gemini_api_key = None


@pytest.fixture(scope="session")
def seeded_db():
    from app.database.init_db import init_db
    from app.ingestion.seed import seed

    init_db(drop=True)
    seed(with_documents=True)
    yield


@pytest.fixture()
def db(seeded_db):
    from app.database.session import SessionLocal

    s = SessionLocal()
    try:
        yield s
    finally:
        s.rollback()
        s.close()
