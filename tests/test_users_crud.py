import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db.crud import get_or_create_user
from app.db.models import User


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    User.__table__.create(engine)
    session = sessionmaker(bind=engine)()
    yield session
    session.close()


def test_first_sign_in_creates_a_user(db):
    user = get_or_create_user(db, "sub-1", "a@b.com", "Asha")
    assert user.id is not None and user.email == "a@b.com" and user.name == "Asha"


def test_second_sign_in_returns_the_same_user(db):
    first = get_or_create_user(db, "sub-1", "a@b.com", "Asha")
    second = get_or_create_user(db, "sub-1", "a@b.com", "Asha")
    assert first.id == second.id
    assert db.query(User).count() == 1


def test_different_google_accounts_are_different_users(db):
    a = get_or_create_user(db, "sub-1", "a@b.com", "A")
    b = get_or_create_user(db, "sub-2", "b@b.com", "B")
    assert a.id != b.id


def test_changed_email_or_name_is_updated_not_duplicated(db):
    get_or_create_user(db, "sub-1", "old@b.com", "Old")
    user = get_or_create_user(db, "sub-1", "new@b.com", "New")
    assert (user.email, user.name) == ("new@b.com", "New")
    assert db.query(User).count() == 1