import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app.db import batch
from app.db.batch import save_matches
from app.db.models import Application, ApplicationStatus, Base, Job


@pytest.fixture
def setup(monkeypatch):
    monkeypatch.setattr(batch, "embed_text", lambda text: [0.0] * 384)
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    statements, commits = [], []
    event.listen(engine, "before_cursor_execute", lambda *a: statements.append(a[2]))
    event.listen(engine, "commit", lambda conn: commits.append(1))
    yield session, statements, commits
    session.close()


def make(n, source="lever", score=0.5):
    return {"source": source, "external_id": f"x{n}", "title": f"Job {n}", "company": "Co",
            "location": "Bengaluru", "description": "d", "url": "https://e.com", "match_score": score}


def test_new_jobs_and_applications_are_saved_in_one_commit(setup):
    db, _, commits = setup
    jobs = [make(i) for i in range(10)]
    save_matches(db, jobs, resume_id=1)
    assert len(commits) == 1
    assert db.query(Job).count() == 10 and db.query(Application).count() == 10
    assert len({j["id"] for j in jobs}) == 10


def test_saving_again_adds_nothing_and_refreshes_the_score(setup):
    db, _, _ = setup
    first = [make(1), make(2)]
    save_matches(db, first, resume_id=1)
    second = [make(1, score=0.9), make(2)]
    save_matches(db, second, resume_id=1)
    assert [j["id"] for j in second] == [j["id"] for j in first]
    assert db.query(Job).count() == 2 and db.query(Application).count() == 2
    assert db.query(Application).filter_by(job_id=first[0]["id"]).one().match_score == 0.9


def test_status_is_never_reset(setup):
    db, _, _ = setup
    save_matches(db, [make(1)], resume_id=1)
    db.query(Application).one().status = ApplicationStatus.SUBMITTED
    db.commit()
    save_matches(db, [make(1)], resume_id=1)
    assert db.query(Application).one().status == ApplicationStatus.SUBMITTED


def test_same_id_from_different_sources_are_different_jobs(setup):
    db, _, _ = setup
    save_matches(db, [make(1, "lever"), make(1, "greenhouse")], resume_id=1)
    assert db.query(Job).count() == 2


def test_the_same_job_twice_in_one_search_is_saved_once(setup):
    db, _, _ = setup
    jobs = [make(1), make(1)]
    save_matches(db, jobs, resume_id=1)
    assert jobs[0]["id"] == jobs[1]["id"]
    assert db.query(Job).count() == 1 and db.query(Application).count() == 1


def test_each_resume_gets_its_own_application(setup):
    db, _, _ = setup
    save_matches(db, [make(1)], resume_id=1)
    save_matches(db, [make(1)], resume_id=2)
    assert db.query(Job).count() == 1 and db.query(Application).count() == 2


def test_lookups_do_not_grow_with_the_number_of_jobs(setup):
    db, statements, _ = setup
    save_matches(db, [make(i) for i in range(10)], resume_id=1)
    assert sum(s.lstrip().upper().startswith("SELECT") for s in statements) == 2


def test_empty_list_does_nothing(setup):
    db, statements, commits = setup
    save_matches(db, [], resume_id=1)
    assert statements == [] and commits == []