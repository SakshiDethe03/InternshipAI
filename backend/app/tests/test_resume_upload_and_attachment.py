import base64
import io
import json
import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import docx
import pytest

from api.handler import DashboardRequestHandler
from db.repository import ApplicationRepository
from schemas.application_schema import ApplicationData
from tools.resume_parser import extract_resume_fields, save_and_parse_resume
from tools.submission_tool import submission_tool


class NonClosingBytesIO(io.BytesIO):
    def close(self):
        pass


class MockSocket:
    def __init__(self, raw_input: bytes):
        self.rfile = NonClosingBytesIO(raw_input)
        self.wfile = NonClosingBytesIO()

    def makefile(self, mode, *args, **kwargs):
        if "r" in mode:
            return self.rfile
        return self.wfile

    def sendall(self, b):
        self.wfile.write(b)


class MockServer:
    def __init__(self, db_path: str):
        self.db_path = db_path


def invoke_handler(method: str, path: str, body: dict = None, db_path: str = None):
    body_bytes = json.dumps(body).encode("utf-8") if body is not None else b""
    headers = [
        f"{method} {path} HTTP/1.0",
        "Host: localhost",
        "Connection: close",
        "Content-Type: application/json",
        f"Content-Length: {len(body_bytes)}",
        "",
        "",
    ]
    raw = "\r\n".join(headers).encode("utf-8") + body_bytes
    sock = MockSocket(raw)
    server = MockServer(db_path=db_path)
    DashboardRequestHandler(sock, ("127.0.0.1", 8000), server)
    response_bytes = sock.wfile.getvalue()
    header_bytes, _, body_bytes_out = response_bytes.partition(b"\r\n\r\n")
    status_line = header_bytes.decode("utf-8").splitlines()[0]
    status_code = int(status_line.split()[1])
    try:
        data = json.loads(body_bytes_out.decode("utf-8"))
    except Exception:
        data = body_bytes_out
    return status_code, data, header_bytes.decode("utf-8")


@pytest.fixture
def isolated_env(tmp_path, monkeypatch):
    monkeypatch.setenv("TESTING", "true")
    db_file = str(tmp_path / "resume_test.db")
    resume_dir = str(tmp_path / "resumes")
    monkeypatch.setenv("INTERNSHIP_AI_DB_PATH", db_file)
    monkeypatch.setenv("INTERNSHIP_AI_RESUME_DIR", resume_dir)
    repo = ApplicationRepository(db_path=db_file)
    return repo, tmp_path


def _build_sample_docx_bytes() -> bytes:
    doc = docx.Document()
    doc.add_paragraph("Riya Verma")
    doc.add_paragraph("riya.verma@example.com | +91 9876543210")
    doc.add_paragraph("https://linkedin.com/in/riyaverma https://github.com/riyaverma")
    doc.add_paragraph("Skills: Python, PyTorch, LangGraph, FastAPI, Docker, RAG")
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def test_docx_resume_parsing_and_storage(isolated_env):
    repo, tmp_path = isolated_env
    docx_bytes = _build_sample_docx_bytes()

    parsed = save_and_parse_resume("Riya_Verma_Resume.docx", docx_bytes, db_path=repo.db_path)
    assert parsed["resume_filename"] == "Riya_Verma_Resume.docx"
    assert Path(parsed["resume_file_path"]).is_file()
    assert parsed["extracted"]["name"] == "Riya Verma"
    assert parsed["extracted"]["email"] == "riya.verma@example.com"
    assert "Python" in parsed["extracted"]["skills"]
    assert "LangGraph" in parsed["extracted"]["skills"]
    assert "github.com/riyaverma" in parsed["extracted"]["github"]


def test_rejects_unsupported_extension_and_traversal(isolated_env):
    repo, _ = isolated_env
    with pytest.raises(ValueError, match="Unsupported resume format"):
        save_and_parse_resume("../../evil.exe", b"MZ...", db_path=repo.db_path)


def test_api_upload_and_download_resume_copy(isolated_env):
    repo, _ = isolated_env
    docx_bytes = _build_sample_docx_bytes()
    b64_payload = base64.b64encode(docx_bytes).decode("ascii")

    code, res, _ = invoke_handler(
        "POST",
        "/api/candidate/resume",
        body={
            "filename": "Riya_Resume.docx",
            "content_base64": f"data:application/vnd.openxmlformats-officedocument.wordprocessingml.document;base64,{b64_payload}",
            "auto_fill": True,
        },
        db_path=repo.db_path,
    )
    assert code == 200
    assert res["success"] is True
    assert res["resume_filename"] == "Riya_Resume.docx"
    assert res["profile"]["email"] == "riya.verma@example.com"
    assert "FastAPI" in res["profile"]["skills"]

    # Download endpoint returns exact file bytes
    dl_code, dl_bytes, dl_headers = invoke_handler(
        "GET", "/api/candidate/resume/download", db_path=repo.db_path
    )
    assert dl_code == 200
    assert 'filename="Riya_Resume.docx"' in dl_headers
    assert dl_bytes == docx_bytes


@patch("tools.submission_tool.httpx.post")
def test_submission_tool_attaches_resume_copy_to_greenhouse_and_webhook(mock_post, isolated_env):
    from pypdf import PdfWriter

    repo, tmp_path = isolated_env
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    pdf_buf = io.BytesIO()
    writer.write(pdf_buf)
    pdf_bytes = pdf_buf.getvalue()

    parsed = save_and_parse_resume("Sakshi_Resume.pdf", pdf_bytes, db_path=repo.db_path)

    app = ApplicationData(
        application_id="APP-ATTACH-1",
        internship_id="gh_cloudflare_881",
        status="APPROVED",
        name="Sakshi Dethe",
        email="sakshi@example.com",
        resume="Tailored summary",
        resume_filename=parsed["resume_filename"],
        resume_file_path=parsed["resume_file_path"],
        cover_letter="Dear Hiring Team...",
        answers={},
        source_name="greenhouse",
        original_listing_url="https://boards.greenhouse.io/cloudflare/jobs/881",
        verification_status="VERIFIED",
        trust_evidence={"board_token": "cloudflare"},
    )

    mock_resp = MagicMock()
    mock_resp.status_code = 201
    mock_resp.text = '{"id": "gh-app-501"}'
    mock_resp.json.return_value = {"id": "gh-app-501"}
    mock_post.return_value = mock_resp

    # 1. Greenhouse multipart file upload
    gh_res = submission_tool(
        app,
        mode="greenhouse_api",
        application_url="https://boards.greenhouse.io/cloudflare/jobs/881",
        greenhouse_api_key="gh-key-123",
    )
    assert gh_res.success is True
    assert gh_res.resume_attached is True
    assert gh_res.resume_filename == "Sakshi_Resume.pdf"
    assert "files" in mock_post.call_args.kwargs
    uploaded_tuple = mock_post.call_args.kwargs["files"]["resume"]
    assert uploaded_tuple[0] == "Sakshi_Resume.pdf"
    assert uploaded_tuple[1] == pdf_bytes

    # 2. Webhook JSON payload includes base64 resume file copy
    wh_res = submission_tool(
        app,
        mode="webhook",
        webhook_url="https://hooks.example.com/apply",
    )
    assert wh_res.success is True
    assert wh_res.resume_attached is True
    sent_json = mock_post.call_args.kwargs["json"]
    assert sent_json["materials"]["resume_filename"] == "Sakshi_Resume.pdf"
    assert base64.b64decode(sent_json["materials"]["resume_file_base64"]) == pdf_bytes


def test_submit_application_by_id_falls_back_to_uploaded_profile_resume(isolated_env):
    repo, _ = isolated_env
    txt_bytes = b"Sakshi Dethe\nsakshi@example.com\nPython, LangGraph, RAG"
    parsed = save_and_parse_resume("Sakshi_CV.txt", txt_bytes, db_path=repo.db_path)

    repo.save_candidate_profile({
        "name": "Sakshi Dethe",
        "email": "sakshi@example.com",
        "role": "AI Engineer",
        "skills": ["Python", "LangGraph"],
        "resume_filename": parsed["resume_filename"],
        "resume_file_path": parsed["resume_file_path"],
        "resume_mime_type": parsed["resume_mime_type"],
        "raw_text": parsed["raw_text"],
    })

    # Application originally drafted before resume file upload
    app = ApplicationData(
        application_id="APP-FALLBACK-01",
        internship_id="INT-FALLBACK",
        status="APPROVED",
        name="Sakshi Dethe",
        email="sakshi@example.com",
        resume="Text profile",
        cover_letter="Cover letter",
        answers={},
        verification_status="VERIFIED",
    )
    repo.create_application(app)

    submit_res = repo.submit_application_by_id("APP-FALLBACK-01", mode="mock")
    assert submit_res["status"] == "SUBMITTED"
    assert submit_res["resume_attached"] is True
    assert submit_res["resume_filename"] == "Sakshi_CV.txt"


def test_api_mark_submitted_manually_flow(isolated_env):
    repo, _ = isolated_env
    app = ApplicationData(
        application_id="APP-MANUAL-1",
        internship_id="gh_scaleai_1",
        status="APPROVED",
        name="Sakshi Dethe",
        email="sakshi@example.com",
        resume="Resume text",
        cover_letter="Cover letter",
        answers={},
        verification_status="VERIFIED",
    )
    repo.create_application(app)

    # Trigger live -> MANUAL_ACTION_REQUIRED
    code, body, _ = invoke_handler(
        "POST",
        "/api/applications/APP-MANUAL-1/submit",
        body={"mode": "live"},
        db_path=repo.db_path,
    )
    assert code == 200
    assert body["status"] == "MANUAL_ACTION_REQUIRED"

    # Candidate opens portal & marks manually submitted
    code2, body2, _ = invoke_handler(
        "POST",
        "/api/applications/APP-MANUAL-1/mark-submitted",
        body={},
        db_path=repo.db_path,
    )
    assert code2 == 200
    assert body2["status"] == "SUBMITTED"
    assert body2["submission_mode"] == "manual_portal"
