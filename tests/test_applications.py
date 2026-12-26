import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db.crud import get_tracked_applications, save_application, save_resume, set_application_status
from app.db.models import ApplicationStatus, Base, Job


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    session.add(Job(id=1, source="x", external_id="1", title="ML Intern", company="Co",
                    location="Bengaluru", description="d", url="https://e.com"))
    session.commit()
    yield session
    session.close()


def saved_application(db, user_id):
    return save_application(db, 1, save_resume(db, f"resume {user_id}", "{}", user_id=user_id))


def test_untouched_matches_are_not_listed(db):
    saved_application(db, 1)
    assert get_tracked_applications(db, 1) == []


def test_owner_can_change_status_and_sees_only_their_own(db):
    mine, theirs = saved_application(db, 1), saved_application(db, 2)
    assert set_application_status(db, mine, 1, ApplicationStatus.SUBMITTED)
    assert set_application_status(db, theirs, 2, ApplicationStatus.REJECTED)
    assert [a.id for a, _ in get_tracked_applications(db, 1)] == [mine]


def test_another_user_cannot_change_it(db):
    mine = saved_application(db, 1)
    assert not set_application_status(db, mine, 2, ApplicationStatus.SUBMITTED)
    assert not set_application_status(db, 999, 1, ApplicationStatus.SUBMITTED)


def test_status_can_be_changed_back(db):
    # 1. set up: make a saved application for user 1
    mine = saved_application(db,1)
    # 2. do: set it to SUBMITTED, then to AWAITING_APPROVAL
    assert set_application_status(db,mine,1,ApplicationStatus.SUBMITTED)
    assert set_application_status(db,mine,1,ApplicationStatus.AWAITING_APPROVAL)    
    # 3. check: the listed application has AWAITING_APPROVAL
    assert [a.status for a, _ in get_tracked_applications(db, 1)] == [ApplicationStatus.AWAITING_APPROVAL]