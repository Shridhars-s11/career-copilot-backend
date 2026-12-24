import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db.crud import get_all_resumes, get_master_resume_by_text, save_resume
from app.db.models import Base


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    yield session
    session.close()


def test_each_user_sees_only_their_own_resumes(db):
    mine = save_resume(db, "my resume", "{}", user_id=1)
    save_resume(db, "other resume", "{}", user_id=2)
    save_resume(db, "old resume from before login", "{}")
    assert [r.id for r in get_all_resumes(db, 1)] == [mine]


def test_duplicate_check_never_matches_another_users_resume(db):
    mine = save_resume(db, "same text", "{}", user_id=1)
    assert get_master_resume_by_text(db, "same text", 1).id == mine
    assert get_master_resume_by_text(db, "same text", 2) is None