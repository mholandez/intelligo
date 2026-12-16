"""Shared fixtures: an isolated in-memory DB and mocked LLM agents.

No test touches ``novels.db``, the ``translations/`` folder, or OpenRouter.
"""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

import app.db
import app.pipeline
from app.main import app as fastapi_app
from app.types import GlossaryUpdate


@pytest.fixture
def engine(monkeypatch):
    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(test_engine)
    # Both the request sessions and the background pipeline use these globals.
    monkeypatch.setattr(app.db, "engine", test_engine)
    monkeypatch.setattr(app.pipeline, "engine", test_engine)
    yield test_engine
    test_engine.dispose()


class FakeLLM:
    """Stand-in for the two agents; records calls and returns canned output."""

    def __init__(self):
        self.terms: list[GlossaryUpdate] = []
        self.translation = "Translated text."
        self.error: Exception | None = None
        self.extract_calls: list[dict] = []
        self.translate_calls: list[dict] = []
        self.written_files: list[tuple[int, int, str]] = []

    def extract_terms(self, source, existing_terms):
        self.extract_calls.append({"source": source, "existing_terms": existing_terms})
        if self.error:
            raise self.error
        return list(self.terms)

    def translate_text(self, source, glossary_lines=None):
        self.translate_calls.append({"source": source, "glossary_lines": glossary_lines})
        return self.translation

    def write_translation_file(self, novel_id, chapter_number, translated):
        self.written_files.append((novel_id, chapter_number, translated))


@pytest.fixture
def llm(monkeypatch):
    fake = FakeLLM()
    monkeypatch.setattr(app.pipeline, "extract_terms", fake.extract_terms)
    monkeypatch.setattr(app.pipeline, "translate_text", fake.translate_text)
    monkeypatch.setattr(
        app.pipeline, "write_translation_file", fake.write_translation_file
    )
    return fake


@pytest.fixture
def client(engine, llm):
    # Context manager runs the lifespan (create tables, reconcile chapters).
    with TestClient(fastapi_app) as c:
        yield c


@pytest.fixture
def session(engine):
    with Session(engine) as s:
        yield s


@pytest.fixture
def novel(client):
    res = client.post("/novels", json={"name": "Test Novel"})
    assert res.status_code == 200
    return res.json()
