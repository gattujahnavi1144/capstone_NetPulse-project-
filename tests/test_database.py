import pytest

from app.db.database import get_session


class FakeSession:
    def __init__(self) -> None:
        self.commit_count = 0
        self.rollback_count = 0
        self.close_count = 0

    def commit(self) -> None:
        self.commit_count += 1

    def rollback(self) -> None:
        self.rollback_count += 1

    def close(self) -> None:
        self.close_count += 1


def test_get_session_commits_and_closes(monkeypatch) -> None:
    session = FakeSession()
    monkeypatch.setattr("app.db.database.SessionLocal", lambda: session)
    dependency = get_session()

    assert next(dependency) is session
    with pytest.raises(StopIteration):
        next(dependency)

    assert session.commit_count == 1
    assert session.rollback_count == 0
    assert session.close_count == 1


def test_get_session_rolls_back_and_closes_on_exception(monkeypatch) -> None:
    session = FakeSession()
    monkeypatch.setattr("app.db.database.SessionLocal", lambda: session)
    dependency = get_session()
    assert next(dependency) is session

    with pytest.raises(RuntimeError, match="request failed"):
        dependency.throw(RuntimeError("request failed"))

    assert session.commit_count == 0
    assert session.rollback_count == 1
    assert session.close_count == 1
