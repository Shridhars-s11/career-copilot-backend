"""Safe handling of uploaded resume files."""

import uuid
from pathlib import Path

from fastapi import HTTPException, UploadFile

# Allowed extensions, with the first bytes a genuine file of that type starts with.
ALLOWED_TYPES = {".pdf": b"%PDF-", ".docx": b"PK\x03\x04"}
MAX_UPLOAD_BYTES = 5 * 1024 * 1024
CHUNK_BYTES = 64 * 1024


def save_upload_safely(file: UploadFile, upload_dir: Path) -> Path:
    """Saves an upload under a generated name and returns its path.

    Rejects unsupported types, files whose contents don't match their extension, empty files and
    files over MAX_UPLOAD_BYTES. The user's own filename is never used on disk, so it can't be used
    to write outside `upload_dir`. A rejected upload leaves nothing behind.
    """
    suffix = Path(file.filename or "").suffix.lower()
    signature = ALLOWED_TYPES.get(suffix)
    if signature is None:
        raise HTTPException(status_code=400, detail="Only PDF or DOCX resumes are accepted.")

    upload_dir.mkdir(parents=True, exist_ok=True)
    dest = upload_dir / f"{uuid.uuid4().hex}{suffix}"
    written = 0
    try:
        with open(dest, "wb") as out:
            while chunk := file.file.read(CHUNK_BYTES):
                if written == 0 and not chunk.startswith(signature):
                    raise HTTPException(
                        status_code=400, detail=f"That file doesn't look like a real {suffix} file."
                    )
                written += len(chunk)
                if written > MAX_UPLOAD_BYTES:
                    raise HTTPException(
                        status_code=413,
                        detail=f"File too large. The maximum is {MAX_UPLOAD_BYTES // (1024 * 1024)} MB.",
                    )
                out.write(chunk)
        if written == 0:
            raise HTTPException(status_code=400, detail="The uploaded file is empty.")
    except Exception:
        dest.unlink(missing_ok=True)
        raise
    return dest