import uuid
import json
import shutil
import logging
from fastapi import FastAPI, Depends ,UploadFile, File ,HTTPException,Depends
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy.orm import Session
from pydantic import BaseModel,Field
from fastapi.middleware.cors import CORSMiddleware
from pathlib import Path
from app.tools.budget import SearchBudgetExhausted
from app.tools.resume_parser import extract_raw_text, build_structured_profile
from app.db.models import User,ApplicationStatus
from app.db.crud import save_resume,save_interview_session,get_resume_by_id, get_all_resumes,get_master_resume_by_text,get_or_create_user,get_tracked_applications, set_application_status
from app.db.session import get_db
from app.agents.orchestrator_agent import app as orchestrator_app, OrchestratorState , NoJobsFound
#from app.agents.interview_coach_agent import app as interview_coach_app, InterviewCoachState,generate_interview_question, evaluate_interview_answer
from app.agents.interview_coach_agent import generate_interview_question
from app.agents.resume_tailor_agent import tailor_resume_for_job
from app.agents.performance_analyst_agent import build_score_trends
from app.guardrails.policies import check_resume_honesty,check_no_invented_content
from app.guardrails.rate_limit import rate_limit
from app.guardrails.uploads import save_upload_safely
from app.auth.security import verify_google_credential, create_access_token, decode_access_token
from langgraph.types import Command
from typing import Literal


logging.basicConfig(level=logging.INFO)
logging.getLogger("httpx").setLevel(logging.WARNING)

bearer_scheme = HTTPBearer(auto_error=False)
login_per_minute = rate_limit(10, 60, "sign-in attempts")

search_per_minute = rate_limit(5, 60, "searches")
search_per_day = rate_limit(15, 24 * 3600, "searches")
ai_per_minute = rate_limit(10, 60)
ai_per_day = rate_limit(100, 24 * 3600)


api = FastAPI(title="Career Copilot")


api.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "https://career-copilot-frontend-82uu.onrender.com"],
    allow_methods=["*"],
    allow_headers=["*"],
)


def get_current_user(
    creds: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    if creds is None:
        raise HTTPException(status_code=401, detail="Please sign in.", headers={"WWW-Authenticate": "Bearer"})
    user = db.get(User, decode_access_token(creds.credentials))
    if user is None:
        raise HTTPException(status_code=401, detail="Please sign in again.", headers={"WWW-Authenticate": "Bearer"})
    return user


def get_owned_resume(db: Session, resume_id: int, user: User):
    """Returns the resume only if it belongs to this user."""
    resume = get_resume_by_id(db, resume_id)
    if resume is None or resume.user_id != user.id:
        raise HTTPException(status_code=404, detail="Resume not found. Please upload your resume again.")
    return resume


class GoogleLoginRequest(BaseModel):
    credential: str = Field(min_length=20, max_length=4000)


@api.post("/auth/google", dependencies=[Depends(login_per_minute)])
def login_with_google(request: GoogleLoginRequest, db: Session = Depends(get_db)):
    profile = verify_google_credential(request.credential)
    user = get_or_create_user(db, profile["sub"], profile["email"], profile["name"])
    return {"access_token": create_access_token(user.id), "token_type": "bearer",
            "user": {"email": user.email, "name": user.name}}


@api.get("/auth/me")
def who_am_i(user: User = Depends(get_current_user)):
    return {"email": user.email, "name": user.name}


class OrchestratorRequest(BaseModel):
    profile_text: str = Field(max_length=5000)
    skills: list[str] = Field(max_length=60)
    query: str = Field(min_length=2, max_length=120)
    resume_id: int
    location: str = Field(default="", max_length=80)
    experience_level: Literal["any", "fresher", "experienced"] = "any"


UPLOAD_DIR = Path("data/resumes")
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
MIN_RESUME_CHARS = 250


def parse_resume(raw_text: str) -> str:
    try:
        profile = build_structured_profile(raw_text)
    except Exception:
        logging.exception("Resume parsing failed")
        raise HTTPException(status_code=503, detail="We couldn't process your resume right now. Please try again in a minute.")
    if json.loads(profile).get("is_resume") is False:
        raise HTTPException(status_code=400, detail="This doesn't look like a resume. Please upload your resume.")
    return profile


@api.post("/resume/upload", dependencies=[Depends(ai_per_minute), Depends(ai_per_day)])
def upload_resume(file: UploadFile = File(...), db: Session = Depends(get_db),user: User = Depends(get_current_user),):
    dest = save_upload_safely(file, UPLOAD_DIR)
    try:
        raw_text = extract_raw_text(str(dest))
    finally:
        dest.unlink(missing_ok=True)

    if len(raw_text.strip()) < MIN_RESUME_CHARS:
        raise HTTPException(
            status_code=400,
            detail="We couldn't read text from this file. If it's a scanned PDF, "
                   "please upload a text-based PDF or a DOCX.",
        )

    existing = get_master_resume_by_text(db, raw_text,user.id)
    if existing:
        if "skill_groups" not in json.loads(existing.profile_summary):
            # saved before we extracted name and education, so read it again
            existing.profile_summary = parse_resume(raw_text)
            db.commit()
        return {"resume_id": existing.id, "profile": json.loads(existing.profile_summary)}

    profile_json = parse_resume(raw_text)
    resume_id = save_resume(
        db, raw_text=raw_text, profile_summary=profile_json,
        version_label="master", is_master=True,user_id=user.id,
    )
    return {"resume_id": resume_id, "profile": json.loads(profile_json)}


@api.post("/run-job-search",dependencies=[Depends(search_per_minute), Depends(search_per_day)])
def run_job_search(request: OrchestratorRequest,
                db: Session = Depends(get_db),
                user: User = Depends(get_current_user),
                    ):
    """Runs the pipeline up to the approval pause point. Returns a thread_id to resume later."""
    get_owned_resume(db, request.resume_id, user)
    thread_id = str(uuid.uuid4())
    config = {"configurable": {"thread_id": thread_id}}

    try:
        result = orchestrator_app.invoke(OrchestratorState(
            profile_text=request.profile_text,
            skills=request.skills,
            query=request.query,
            resume_id=request.resume_id,
            location=request.location,
            experience_level=request.experience_level,
        ), config=config)
    except NoJobsFound:
        raise HTTPException(
        status_code=429,
        detail="Live job search is paused: this demo's free API limits are used up for the month. Please try again later.",
    )
    interrupt_data = result["__interrupt__"][0].value
    return {
        "thread_id": thread_id,
        "job_id": interrupt_data["job_id"],
        "job_title": interrupt_data["job_title"],
        "company": interrupt_data["company"],
        "apply_url": interrupt_data["apply_url"],
        "message": interrupt_data["message"],
    }


class TailorRequest(BaseModel):
    resume_id: int
    job_id: int


@api.post("/resume/tailor", dependencies=[Depends(ai_per_minute), Depends(ai_per_day)])
def tailor_resume(request: TailorRequest, 
                  db: Session = Depends(get_db),
                  user: User = Depends(get_current_user),):
    original = get_owned_resume(db, request.resume_id, user)  # check before spending an AI call
    
    try:
        tailored = tailor_resume_for_job(db, request.resume_id, request.job_id)
    except Exception:
        logging.exception("Tailoring failed")
        raise HTTPException(status_code=503, detail="We couldn't tailor your resume right now. Please try again in a minute.")

    if not tailored.get("changes_made"):  # already a good fit, so don't save an identical copy
        unchanged = {**json.loads(original.profile_summary), "changes_made": False}
        return {"new_resume_id": request.resume_id, "tailored_profile": unchanged}

    # 1. honesty check on ALL the text the model wrote
    text_to_check = " ".join(
        [tailored.get("summary", "")]
        + [p.get("description", "") for p in tailored.get("projects") or []]
    )
    honesty_check = check_resume_honesty(text_to_check)
    if not honesty_check["passed"]:
        raise HTTPException(status_code=422, detail=f"Fabrication detected: {honesty_check['flagged_terms']}")

    # 2. nothing invented: skills and projects must already exist in the original
    invention_check = check_no_invented_content(json.loads(original.profile_summary), tailored)
    if not invention_check["passed"]:
        raise HTTPException(status_code=422, detail=f"Invented content detected: {invention_check['flagged_terms']}")

    new_id = save_resume(
        db, original.raw_text, json.dumps(tailored),
        version_label=f"tailored-for-job-{request.job_id}", is_master=False, user_id=user.id,
    )
    return {"new_resume_id": new_id, "tailored_profile": tailored}


class ApprovalRequest(BaseModel):
    thread_id: str = Field(max_length=100)
    decision: Literal["approve", "reject"]


@api.post("/application/approve")
def approve_application(
    request: ApprovalRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Resumes a paused orchestrator run with the given decision."""
    config = {"configurable":{"thread_id":request.thread_id}}
    saved = orchestrator_app.get_state(config).values
    get_owned_resume(db, saved.get("resume_id"), user)
    result = orchestrator_app.invoke(Command(resume=request.decision),
                                     config = config)
    
    return {
        "thread_id":request.thread_id,
        "decision_made":request.decision,
        "workflow_finished":result.get("__interrupt__") is None,
    }


class QuestionRequest(BaseModel):
    job_id: int


@api.post("/interview/question",
          dependencies=[Depends(get_current_user), Depends(ai_per_minute), Depends(ai_per_day)],)
def get_interview_question(request: QuestionRequest, db: Session = Depends(get_db)):
    """Step 1: generates a question for this job, no answer yet."""
    return generate_interview_question(db, request.job_id)


class AnswerRequest(BaseModel):
    job_id: int
    question: str = Field(max_length=1000)
    user_answer: str= Field(max_length=4000)

@api.post("/interview/answer", dependencies=[Depends(ai_per_minute), Depends(ai_per_day)])
def submit_interview_answer(
    request: AnswerRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Step 2: evaluates the given answer, saves the session + scores."""
    result = evaluate_interview_answer(request.question, request.user_answer)
    session_id = save_interview_session(
        db, request.job_id, request.user_answer,
        result["feedback"], result["technical_score"], result["communication_score"],
        user_id=user.id,
    )
    result["session_id"] = session_id
    return result


@api.get("/performance/trends")
def get_progress_trends(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return build_score_trends(db, user.id)


@api.get("/resumes")
def list_resumes(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    resumes = get_all_resumes(db, user.id)
    return [
        {
            "id": r.id,
            "version_label": r.version_label,
            "is_master": r.is_master,
            "created_at": r.created_at.isoformat(),
        }
        for r in resumes
    ]


@api.get("/resume/{resume_id}")
def view_resume(resume_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Returns one resume in full. A tailored copy keeps the original's name, contact and education."""
    resume = get_owned_resume(db, resume_id, user)
    profile = json.loads(resume.profile_summary)
    change_summary = ""
    if not resume.is_master:
        change_summary = profile.get("change_summary", "")
        master = get_master_resume_by_text(db, resume.raw_text, user.id)
        if master:
            rewritten = {k: profile[k] for k in ("summary", "skills", "projects") if k in profile}
            profile = {**json.loads(master.profile_summary), **rewritten}
    return {"profile": profile, "change_summary": change_summary}


class StatusRequest(BaseModel):
    status: Literal["awaiting_approval", "submitted", "interview", "offer", "rejected"]


@api.get("/applications")
def list_applications(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return [
        {"id": a.id, "status": a.status.value, "job_id": j.id, "title": j.title, "company": j.company, "url": j.url}
        for a, j in get_tracked_applications(db, user.id)
    ]


@api.patch("/applications/{application_id}")
def change_application_status(
    application_id: int,
    request: StatusRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    if not set_application_status(db, application_id, user.id, ApplicationStatus(request.status)):
        raise HTTPException(status_code=404, detail="Application not found.")
    return {"id": application_id, "status": request.status}