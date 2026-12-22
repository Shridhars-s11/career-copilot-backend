from datetime import datetime, timezone

from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError
from app.tools.embeddings import embed_text
from app.db.models import (
    Resume, Job, Application, ApplicationStatus, InterviewSession, PerformanceScore,
    SearchCache, ApiUsage, User
)
from sqlalchemy import select, update


def get_or_create_user(db: Session, google_sub: str, email: str, name: str = "") -> User:
    user = db.query(User).filter(User.google_sub == google_sub).first()
    if user is None:
        user = User(google_sub=google_sub, email=email, name=name)
        db.add(user)
        try:
            db.commit()
        except IntegrityError:  # two sign-ins at the same moment
            db.rollback()
            return db.query(User).filter(User.google_sub == google_sub).one()
        db.refresh(user)
        return user
    if user.email != email or user.name != name:
        user.email, user.name = email, name
        db.commit()
        db.refresh(user)
    return user


def save_resume(db: Session, raw_text: str, profile_summary: str, version_label: str = "master", is_master: bool = True) -> int:
    """Creates a new Resume row, returns its id."""
    resume = Resume(
        version_label=version_label,
        raw_text=raw_text,
        profile_summary=profile_summary,
        is_master=is_master,
    )
    db.add(resume)
    db.commit()
    db.refresh(resume)
    return resume.id


def get_job_by_source_id(db: Session, source: str, external_id: str) -> Job | None:
    """Returns the job a source already gave us under this id, or None. Oldest row wins."""
    statement = (
        select(Job)
        .where(Job.source == source, Job.external_id == external_id)
        .order_by(Job.id)
    )
    return db.scalars(statement).first()


def save_job(db: Session, job: dict) -> int:
    """Returns the id of the Job row for this normalized job dict.

    If this source has already given us this job, the existing row's id is returned and nothing
    is added (so repeated searches don't pile up duplicates). Otherwise a new row is created.
    """
    existing = get_job_by_source_id(db, job['source'], job['external_id'])
    if existing:
        return existing.id

    job_embeds = embed_text(job['description'])

    new_job = Job(
        source = job['source'],
        external_id = job['external_id'],
        title = job['title'],
        company = job['company'],
        location = job['location'],
        description = job['description'],
        url = job['url'],
        embedding = job_embeds
    )
    db.add(new_job)
    db.commit()
    db.refresh(new_job)
    return new_job.id


def save_application(db: Session, job_id: int, resume_id: int, match_score: float | None = None) -> int:
    """Returns the id of the Application row linking this job and resume.

    If one already exists, only its match score is refreshed. Its status is left alone, so
    searching again never resets an application that was already approved or submitted.
    """
    statement = select(Application).where(
        Application.job_id == job_id,
        Application.resume_id == resume_id,
    )
    application = db.scalars(statement).first()

    if application:
        application.match_score = match_score
    else:
        application = Application(
            job_id = job_id,
            resume_id = resume_id,
            match_score=match_score,
            status = ApplicationStatus.DRAFT
            )
        db.add(application)

    db.commit()
    db.refresh(application)

    return application.id


def save_interview_session(db: Session, job_id: int, transcript: str, feedback: str,
                             technical_score: float, communication_score: float) -> int:
    """Creates an InterviewSession row plus two linked PerformanceScore rows (technical + communication)."""
    interview_sessions = InterviewSession(
        job_id = job_id,
        transcript = transcript,
        feedback = feedback
    )
    db.add(interview_sessions)
    db.commit()
    db.refresh(interview_sessions)

    technical_score_row = PerformanceScore(
        session_id = interview_sessions.id,
        category = "technical",
        score = technical_score
    )

    communication_score_row = PerformanceScore(
        session_id = interview_sessions.id,
        category = "communication",
        score = communication_score
    )

    db.add(technical_score_row)
    db.add(communication_score_row)
    db.commit()

    return interview_sessions.id


def get_resume_by_id(db: Session, resume_id: int) -> Resume | None:
    return db.get(Resume,resume_id)


def get_job_by_id(db: Session, job_id: int) -> Job | None:
    return db.get(Job,job_id)


def get_all_performance_scores(db: Session) -> list[PerformanceScore]:
    """Returns every PerformanceScore row across all sessions, oldest first."""
    statement = select(PerformanceScore).order_by(PerformanceScore.created_at)
    scores = db.scalars(statement).all()
    return scores


def get_application_by_job_id(db: Session, job_id: int) -> Application | None:
    """Returns the Application row linked to a given job_id, or None."""
    statement = select(Application).where(Application.job_id == job_id)
    return db.scalars(statement).first()


def update_application_status(db: Session, application_id: int, new_status: ApplicationStatus) -> None:
    """Updates an existing Application's status."""
    application = db.get(Application,application_id)
    if application:
        application.status = new_status
    db.commit()


def get_all_resumes(db: Session) -> list[Resume]:
    """Returns every resume, newest first."""
    statement = select(Resume).order_by(Resume.created_at.desc())
    return db.scalars(statement).all()


def get_search_cache(db: Session, cache_key: str) -> SearchCache | None:
    """Returns the cached search stored under this key, or None."""
    statement = select(SearchCache).where(SearchCache.cache_key == cache_key)
    return db.scalars(statement).first()


def save_search_cache(db: Session, cache_key: str, jobs: list[dict]) -> None:
    """Stores (or refreshes) the jobs fetched for one search and restarts its freshness clock."""
    now = datetime.now(timezone.utc)
    row = get_search_cache(db, cache_key)
    if row:
        row.jobs = jobs
        row.created_at = now
    else:
        db.add(SearchCache(cache_key=cache_key, jobs=jobs, created_at=now))
    try:
        db.commit()
    except IntegrityError:
        # Another request stored the same search at the same moment; its copy is just as good.
        db.rollback()


def get_api_usage(db: Session, source: str, month: str) -> int:
    """Returns how many calls this source has been sent in the given month ("2026-12")."""
    statement = select(ApiUsage).where(ApiUsage.source == source, ApiUsage.month == month)
    row = db.scalars(statement).first()
    return row.calls if row else 0


def record_api_call(db: Session, source: str, month: str) -> None:
    """Adds one to this month's call count for a source, creating the row on first use."""
    increment = (
        update(ApiUsage)
        .where(ApiUsage.source == source, ApiUsage.month == month)
        .values(calls=ApiUsage.calls + 1)
    )
    if db.execute(increment).rowcount == 0:
        try:
            db.add(ApiUsage(source=source, month=month, calls=1))
            db.flush()
        except IntegrityError:
            # Another request created the row first, so count ours on top of it.
            db.rollback()
            db.execute(increment)
    db.commit()


def get_master_resume_by_text(db: Session, raw_text: str):
    """Returns the existing master resume with exactly this text, or None."""
    return (
        db.query(Resume)
        .filter(Resume.raw_text == raw_text, Resume.is_master == True)  # noqa: E712
        .order_by(Resume.id)
        .first()
    )