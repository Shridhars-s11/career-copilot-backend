"""Saves all the matched jobs of one search together, with as few database round trips as possible."""

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from app.db.models import Application, ApplicationStatus, Job
from app.tools.embeddings import embed_text


def save_matches(db: Session, jobs: list[dict], resume_id: int) -> None:
    """Saves the jobs and their applications for this resume in one transaction.

    Each job dict gets an "id". A job already in the database is reused, not added again. An
    existing application only has its match score refreshed, so its status is never reset.
    """
    if not jobs:
        return

    # 1. One query: which of these jobs do we already have? (Only ids, not descriptions or vectors.)
    wanted = {(job["source"], job["external_id"]) for job in jobs}
    rows = db.execute(
        select(Job.id, Job.source, Job.external_id)
        .where(or_(*[and_(Job.source == s, Job.external_id == e) for s, e in wanted]))
        .order_by(Job.id)
    )
    known: dict[tuple[str, str], int] = {}
    for job_id, source, external_id in rows:
        known.setdefault((source, external_id), job_id)  # oldest row wins

    # 2. Add the missing ones together.
    new_rows: dict[tuple[str, str], Job] = {}
    for job in jobs:
        key = (job["source"], job["external_id"])
        if key not in known and key not in new_rows:
            new_rows[key] = Job(
                source=job["source"],
                external_id=job["external_id"],
                title=job["title"],
                company=job["company"],
                location=job["location"],
                description=job["description"],
                url=job["url"],
                embedding=job["embedding"] if "embedding" in job else embed_text(job["description"]),
            )
    if new_rows:
        db.add_all(new_rows.values())
        db.flush()  # sends the inserts and fills in the new ids, without committing yet
        known.update({key: row.id for key, row in new_rows.items()})

    for job in jobs:
        job["id"] = known[(job["source"], job["external_id"])]

    # 3. One query for existing applications, then add or update.
    job_ids = [job["id"] for job in jobs]
    existing = {
        application.job_id: application
        for application in db.scalars(
            select(Application).where(
                Application.resume_id == resume_id, Application.job_id.in_(job_ids)
            )
        )
    }
    for job in jobs:
        application = existing.get(job["id"])
        if application:
            application.match_score = job["match_score"]
        else:
            application = Application(
                job_id=job["id"],
                resume_id=resume_id,
                match_score=job["match_score"],
                status=ApplicationStatus.DRAFT,
            )
            db.add(application)
            existing[job["id"]] = application

    for job in jobs:
        job.pop("embedding", None)  # keep the vectors out of the API response

    db.commit()  # one commit for everything