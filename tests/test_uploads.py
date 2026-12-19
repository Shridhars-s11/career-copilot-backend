import io

import pytest
from fastapi import HTTPException, UploadFile

from app.guardrails import uploads
from app.guardrails.uploads import save_upload_safely


def make_upload(filename: str, content: bytes) -> UploadFile:
    return UploadFile(filename=filename, file=io.BytesIO(content))


def test_valid_pdf_is_saved_under_a_generated_name(tmp_path):
    saved = save_upload_safely(make_upload("My Resume.pdf", b"%PDF-1.7 body"), tmp_path)
    assert saved.parent == tmp_path
    assert saved.suffix == ".pdf" and "Resume" not in saved.name
    assert saved.read_bytes() == b"%PDF-1.7 body"


def test_path_traversal_filename_cannot_escape_the_folder(tmp_path):
    saved = save_upload_safely(make_upload("../../evil.pdf", b"%PDF-1.4"), tmp_path)
    assert saved.parent == tmp_path and "evil" not in saved.name


def test_unsupported_extension_is_rejected(tmp_path):
    with pytest.raises(HTTPException) as error:
        save_upload_safely(make_upload("run.exe", b"MZ..."), tmp_path)
    assert error.value.status_code == 400
    assert list(tmp_path.iterdir()) == []


def test_contents_must_match_the_extension(tmp_path):
    with pytest.raises(HTTPException) as error:
        save_upload_safely(make_upload("fake.pdf", b"<script>alert(1)</script>"), tmp_path)
    assert error.value.status_code == 400
    assert list(tmp_path.iterdir()) == []


def test_docx_signature_is_accepted(tmp_path):
    saved = save_upload_safely(make_upload("cv.docx", b"PK\x03\x04rest"), tmp_path)
    assert saved.suffix == ".docx"


def test_empty_file_is_rejected(tmp_path):
    with pytest.raises(HTTPException) as error:
        save_upload_safely(make_upload("empty.pdf", b""), tmp_path)
    assert error.value.status_code == 400
    assert list(tmp_path.iterdir()) == []


def test_oversized_file_is_rejected_and_removed(tmp_path, monkeypatch):
    monkeypatch.setattr(uploads, "MAX_UPLOAD_BYTES", 1000)
    with pytest.raises(HTTPException) as error:
        save_upload_safely(make_upload("big.pdf", b"%PDF-" + b"x" * 5000), tmp_path)
    assert error.value.status_code == 413
    assert list(tmp_path.iterdir()) == []