from sqlalchemy import create_engine, text

engine = create_engine('postgresql+psycopg://career_copilot_db_rdgf_user:VhR7SX330XQKdS4Udqtpu4p62ykPyucZ@dpg-d99jk0d7vvec73fm7ht0-a.ohio-postgres.render.com/career_copilot_db_rdgf')

with engine.connect() as conn:
    conn.execute(text("TRUNCATE TABLE applications, interview_sessions, performance_scores, jobs, resumes RESTART IDENTITY CASCADE"))
    conn.commit()

print("done - all test data cleared, ids reset to 1")