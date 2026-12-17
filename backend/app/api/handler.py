import json
import mimetypes
import os
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse
from typing import Optional

try:
    from db.repository import get_application_repository
    from schemas.resume import Resume
except ModuleNotFoundError:
    from app.db.repository import get_application_repository
    from app.schemas.resume import Resume


def get_default_candidate_resume() -> Resume:
    """Provides standard candidate profile for scoring and matching."""
    return Resume(
        name="Sakshi Dethe",
        email="sakshi@example.com",
        phone="1234567890",
        linkedin="linkedin.com/in/sakshi",
        github="github.com/SakshiDethe03",
        role="AI Engineer",
        experience="Fresher",
        skills=["Python", "LangGraph", "LLMS", "RAG"],
        projects=["AI Support Agent", "AI Recruitment Agent"],
        summary="Final-year B.Tech student interested in Agentic AI.",
    )


class DashboardRequestHandler(BaseHTTPRequestHandler):
    """
    HTTP Request Handler serving candidate dashboard REST API and static UI assets.
    """

    def _get_repo(self):
        db_path = getattr(self.server, "db_path", None)
        return get_application_repository(db_path=db_path)

    def _send_cors_headers(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")

    def _send_json_response(self, status_code: int, data: dict | list):
        body = json.dumps(data, indent=2).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self._send_cors_headers()
        self.end_headers()
        self.wfile.write(body)

    def _send_error_json(self, status_code: int, error_message: str, detail: Optional[str] = None):
        payload = {"error": error_message}
        if detail:
            payload["detail"] = detail
        self._send_json_response(status_code, payload)

    def _get_static_dir(self) -> Path:
        return Path(__file__).resolve().parent.parent / "static"

    def do_OPTIONS(self):
        """Handle preflight CORS requests."""
        self.send_response(204)
        self._send_cors_headers()
        self.end_headers()

    def do_GET(self):
        """Routes GET requests for dashboard API and static UI."""
        parsed = urlparse(self.path)
        path = parsed.path
        query = parse_qs(parsed.query)

        # ---------------------------------------------------------
        # API Endpoints
        # ---------------------------------------------------------
        if path == "/api/dashboard/stats":
            email = query.get("email", [None])[0]
            repo = self._get_repo()
            stats = repo.get_dashboard_stats(candidate_email=email)
            self._send_json_response(200, stats)
            return

        elif path == "/api/internships":
            search = query.get("search", [None])[0]
            status = query.get("status", [None])[0]
            location = query.get("location", [None])[0]
            work_mode = query.get("work_mode", [None])[0]
            source = query.get("source", [None])[0]
            eligibility = query.get("eligibility", [None])[0]

            repo = self._get_repo()
            items = repo.get_all_internships(
                search=search,
                status=status,
                location=location,
                work_mode=work_mode,
                source=source,
                eligibility=eligibility,
            )
            self._send_json_response(200, items)
            return

        elif path.startswith("/api/internships/"):
            internship_id = unquote(path[len("/api/internships/"):].strip("/"))
            if not internship_id:
                self._send_error_json(400, "Internship ID required.")
                return

            repo = self._get_repo()
            item = repo.get_internship_by_id(internship_id)
            if not item:
                self._send_error_json(404, f"Internship '{internship_id}' not found.")
                return

            self._send_json_response(200, item)
            return

        elif path == "/api/applications":
            email = query.get("email", [None])[0]
            repo = self._get_repo()
            apps = repo.get_all_applications(candidate_email=email)
            self._send_json_response(200, apps)
            return

        elif path.startswith("/api/applications/"):
            application_id = unquote(path[len("/api/applications/"):].strip("/"))
            if not application_id:
                self._send_error_json(400, "Application ID required.")
                return

            repo = self._get_repo()
            app = repo.get_application_draft(application_id)
            if not app:
                self._send_error_json(404, f"Application '{application_id}' not found.")
                return

            self._send_json_response(200, app)
            return

        # ---------------------------------------------------------
        # Static Assets (Frontend)
        # ---------------------------------------------------------
        static_dir = self._get_static_dir()

        if path in ["/", "/index.html"]:
            target_file = static_dir / "index.html"
        elif path == "/style.css":
            target_file = static_dir / "style.css"
        elif path == "/app.js":
            target_file = static_dir / "app.js"
        elif path.startswith("/static/"):
            rel_file = unquote(path[len("/static/"):].lstrip("/"))
            target_file = (static_dir / rel_file).resolve()
            # Prevent path traversal
            if not str(target_file).startswith(str(static_dir)):
                self._send_error_json(403, "Forbidden path.")
                return
        else:
            self._send_error_json(404, f"Route '{path}' not found.")
            return

        if not target_file.exists() or not target_file.is_file():
            self._send_error_json(404, f"Static asset '{target_file.name}' not found.")
            return

        mime_type, _ = mimetypes.guess_type(str(target_file))
        if not mime_type:
            mime_type = "application/octet-stream"
        if mime_type.startswith("text/") or mime_type in ["application/javascript", "application/json"]:
            mime_type += "; charset=utf-8"

        try:
            with open(target_file, "rb") as f:
                content = f.read()
            self.send_response(200)
            self.send_header("Content-Type", mime_type)
            self.send_header("Content-Length", str(len(content)))
            self._send_cors_headers()
            self.end_headers()
            self.wfile.write(content)
        except Exception as e:
            self._send_error_json(500, "Failed to read static file.", detail=str(e))

    def do_POST(self):
        """Routes POST actions (sync, approve, reject, submit)."""
        parsed = urlparse(self.path)
        path = parsed.path

        # Parse request body if present
        content_length = int(self.headers.get("Content-Length", 0))
        body_data = {}
        if content_length > 0:
            try:
                raw_body = self.rfile.read(content_length).decode("utf-8")
                body_data = json.loads(raw_body)
            except Exception:
                self._send_error_json(400, "Invalid JSON in request body.")
                return

        repo = self._get_repo()

        # 1. Sync Internships Trigger
        if path == "/api/internships/sync":
            resume = get_default_candidate_resume()
            try:
                synced = repo.sync_discovered_internships(candidate_resume=resume)
                self._send_json_response(200, {
                    "success": True,
                    "count": len(synced),
                    "message": f"Successfully synchronized {len(synced)} opportunities.",
                })
            except Exception as e:
                self._send_error_json(500, "Sync operation failed.", detail=str(e))
            return

        # 2. Application Actions
        if path.startswith("/api/applications/"):
            sub_path = path[len("/api/applications/"):].strip("/")
            parts = sub_path.split("/")

            if len(parts) == 2:
                app_id, action = parts[0], parts[1].lower()

                if action == "approve":
                    try:
                        res = repo.approve_application_by_id(app_id)
                        self._send_json_response(200, res)
                    except ValueError as ve:
                        self._send_error_json(400, str(ve))
                    except Exception as e:
                        self._send_error_json(500, "Approval failed.", detail=str(e))
                    return

                elif action == "reject":
                    reason = body_data.get("reason")
                    try:
                        res = repo.reject_application_by_id(app_id, reason=reason)
                        self._send_json_response(200, res)
                    except ValueError as ve:
                        self._send_error_json(400, str(ve))
                    except Exception as e:
                        self._send_error_json(500, "Rejection failed.", detail=str(e))
                    return

                elif action == "submit":
                    try:
                        res = repo.submit_application_by_id(app_id)
                        self._send_json_response(200, res)
                    except ValueError as ve:
                        self._send_error_json(400, str(ve))
                    except Exception as e:
                        self._send_error_json(500, "Submission failed.", detail=str(e))
                    return

        self._send_error_json(404, f"POST endpoint '{path}' not found.")

    def address_string(self):
        """Avoid reverse DNS resolution delays."""
        return str(self.client_address[0])

    def log_message(self, format, *args):
        """Suppress standard HTTP logging to console during unit tests and workflow execution."""
        if os.getenv("TESTING", "").lower() == "true":
            return
        super().log_message(format, *args)
