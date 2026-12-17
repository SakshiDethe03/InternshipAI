import json
import mimetypes
import os
import sys
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse
from typing import Optional

_APP_ROOT = str(Path(__file__).resolve().parent.parent)
if _APP_ROOT not in sys.path:
    sys.path.insert(0, _APP_ROOT)

try:
    from api.auth import DashboardAuthManager, SESSION_COOKIE_NAME
    from db.repository import get_application_repository
    from schemas.resume import Resume
    from tools.resume_parser import decode_base64_file_payload, save_and_parse_resume
except ModuleNotFoundError:
    from app.api.auth import DashboardAuthManager, SESSION_COOKIE_NAME
    from app.db.repository import get_application_repository
    from app.schemas.resume import Resume
    from app.tools.resume_parser import decode_base64_file_payload, save_and_parse_resume


def _get_graph_module():
    """Resolves the active internship_graph module consistently across import styles."""
    mod = sys.modules.get("graph.internship_graph") or sys.modules.get("app.graph.internship_graph")
    if mod is not None:
        return mod
    try:
        import graph.internship_graph as mod
        return mod
    except ModuleNotFoundError:
        import app.graph.internship_graph as mod
        return mod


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


def _get_effective_candidate_resume(repo) -> Resume:
    """Returns candidate profile saved in SQLite if present, otherwise default profile."""
    saved = repo.get_candidate_profile()
    if saved:
        try:
            return Resume(
                name=saved["name"],
                email=saved["email"],
                phone=saved.get("phone"),
                linkedin=saved.get("linkedin"),
                github=saved.get("github"),
                role=saved.get("role") or "AI Engineer",
                experience=saved.get("experience") or "Fresher",
                skills=saved.get("skills") or [],
                projects=saved.get("projects") or [],
                summary=saved.get("summary") or "",
                resume_filename=saved.get("resume_filename"),
                resume_file_path=saved.get("resume_file_path"),
                raw_text=saved.get("raw_text"),
            )
        except Exception:
            pass
    return get_default_candidate_resume()


def _parse_token_list(raw_val) -> Optional[list[str]]:
    if raw_val is None:
        return None
    if isinstance(raw_val, list):
        cleaned = [str(x).strip() for x in raw_val if str(x).strip()]
        return cleaned or None
    if isinstance(raw_val, str):
        cleaned = [x.strip() for x in raw_val.split(",") if x.strip()]
        return cleaned or None
    return None


class DashboardRequestHandler(BaseHTTPRequestHandler):
    """
    HTTP Request Handler serving candidate dashboard REST API and static UI assets.
    """

    def _get_repo(self):
        db_path = getattr(self.server, "db_path", None)
        return get_application_repository(db_path=db_path)

    def _get_auth_manager(self) -> DashboardAuthManager:
        mgr = getattr(self.server, "auth_manager", None)
        if mgr is not None:
            return mgr
        host = getattr(self.server, "host", "127.0.0.1")
        return DashboardAuthManager(host=host)

    def _require_auth(self) -> bool:
        """Enforces authentication for protected /api/* routes when enabled."""
        auth_mgr = self._get_auth_manager()
        allowed, _ = auth_mgr.authenticate_request(self.headers)
        if not allowed:
            self._send_error_json(401, "Authentication required. Please log in.")
            return False
        return True

    def _send_cors_headers(self):
        auth_mgr = self._get_auth_manager()
        if auth_mgr.auth_required:
            origin = self.headers.get("Origin")
            extra_origins = {
                o.strip().rstrip("/")
                for o in os.getenv("INTERNSHIP_AI_CORS_ORIGINS", "").split(",")
                if o.strip()
            }
            if origin and (
                origin.startswith(("http://127.0.0.1", "http://localhost"))
                or origin.rstrip("/") in extra_origins
            ):
                self.send_header("Access-Control-Allow-Origin", origin)
                self.send_header("Access-Control-Allow-Credentials", "true")
        else:
            self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")

    def _send_json_response(
        self,
        status_code: int,
        data: dict | list,
        extra_headers: Optional[list[tuple[str, str]]] = None,
    ):
        body = json.dumps(data, indent=2).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        if extra_headers:
            for k, v in extra_headers:
                self.send_header(k, v)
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
        # Auth Status (Always Public)
        # ---------------------------------------------------------
        if path == "/api/auth/status":
            auth_mgr = self._get_auth_manager()
            allowed, user = auth_mgr.authenticate_request(self.headers)
            self._send_json_response(200, {
                "auth_required": auth_mgr.auth_required,
                "authenticated": allowed,
                "username": user if allowed else None,
            })
            return

        # ---------------------------------------------------------
        # Protected API Endpoints
        # ---------------------------------------------------------
        if path.startswith("/api/"):
            if not self._require_auth():
                return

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

        elif path == "/api/candidate/profile":
            repo = self._get_repo()
            resume = _get_effective_candidate_resume(repo)
            self._send_json_response(200, resume.model_dump())
            return

        elif path == "/api/candidate/resume/download":
            repo = self._get_repo()
            saved = repo.get_candidate_profile() or {}
            file_path = saved.get("resume_file_path")
            if not file_path or not Path(file_path).is_file():
                self._send_error_json(404, "No uploaded resume copy found.")
                return
            filename = saved.get("resume_filename") or Path(file_path).name
            mime = saved.get("resume_mime_type") or "application/octet-stream"
            data = Path(file_path).read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
            self._send_cors_headers()
            self.end_headers()
            self.wfile.write(data)
            return

        elif path == "/api/workflow/runs":
            graph_mod = _get_graph_module()
            runs = graph_mod.list_workflow_runs()
            self._send_json_response(200, runs)
            return

        elif path.startswith("/api/workflow/runs/"):
            thread_id = unquote(path[len("/api/workflow/runs/"):].strip("/"))
            if not thread_id:
                self._send_error_json(400, "Thread ID required.")
                return
            graph_mod = _get_graph_module()
            run_info = graph_mod.get_workflow_run_status(thread_id)
            if not run_info:
                self._send_error_json(404, f"Workflow run '{thread_id}' not found.")
                return
            self._send_json_response(200, run_info)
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
        """Routes POST actions (auth, sync, workflow runs, approve, reject, submit)."""
        parsed = urlparse(self.path)
        path = parsed.path

        content_length = int(self.headers.get("Content-Length", 0))
        body_data = {}
        if content_length > 0:
            try:
                raw_body = self.rfile.read(content_length).decode("utf-8")
                body_data = json.loads(raw_body)
            except Exception:
                self._send_error_json(400, "Invalid JSON in request body.")
                return

        # ---------------------------------------------------------
        # Authentication Endpoints (Public)
        # ---------------------------------------------------------
        if path == "/api/auth/login":
            auth_mgr = self._get_auth_manager()
            if not auth_mgr.auth_required:
                self._send_json_response(200, {
                    "authenticated": True,
                    "auth_required": False,
                    "username": auth_mgr.username,
                })
                return
            username = str(body_data.get("username") or auth_mgr.username)
            password = str(body_data.get("password") or "")
            if not auth_mgr.verify_credentials(username, password):
                self._send_error_json(401, "Invalid username or password.")
                return
            token = auth_mgr.create_session(username=auth_mgr.username)
            cookie_val = f"{SESSION_COOKIE_NAME}={token}; HttpOnly; SameSite=Lax; Path=/; Max-Age=43200"
            self._send_json_response(
                200,
                {
                    "authenticated": True,
                    "auth_required": True,
                    "username": auth_mgr.username,
                    "token": token,
                },
                extra_headers=[("Set-Cookie", cookie_val)],
            )
            return

        if path == "/api/auth/logout":
            auth_mgr = self._get_auth_manager()
            token = auth_mgr.extract_token_from_headers(self.headers)
            auth_mgr.revoke_token(token)
            clear_cookie = f"{SESSION_COOKIE_NAME}=; HttpOnly; SameSite=Lax; Path=/; Max-Age=0"
            self._send_json_response(
                200,
                {"authenticated": False, "message": "Logged out successfully."},
                extra_headers=[("Set-Cookie", clear_cookie)],
            )
            return

        # Enforce authentication on all other POST /api/* routes
        if path.startswith("/api/"):
            if not self._require_auth():
                return

        repo = self._get_repo()

        # 0. Candidate Profile Persistence
        if path == "/api/candidate/profile":
            base = _get_effective_candidate_resume(repo).model_dump()
            for key in ("name", "email", "phone", "linkedin", "github", "role", "experience", "summary"):
                if key in body_data and body_data[key] is not None:
                    base[key] = body_data[key]
            for list_key in ("skills", "projects"):
                if list_key in body_data and body_data[list_key] is not None:
                    raw = body_data[list_key]
                    if isinstance(raw, str):
                        base[list_key] = [x.strip() for x in raw.split(",") if x.strip()]
                    elif isinstance(raw, list):
                        base[list_key] = [str(x).strip() for x in raw if str(x).strip()]
            try:
                validated = Resume(**base)
                saved = repo.save_candidate_profile(validated.model_dump())
                self._send_json_response(200, saved)
            except Exception as exc:
                self._send_error_json(400, "Invalid candidate profile.", detail=str(exc))
            return

        # 0.5 Candidate Resume File Copy Upload & Parsing
        if path == "/api/candidate/resume":
            filename = str(body_data.get("filename") or "").strip()
            content_base64 = body_data.get("content_base64")
            auto_fill = bool(body_data.get("auto_fill", True))
            if not filename or not content_base64:
                self._send_error_json(400, "Both 'filename' and 'content_base64' are required.")
                return

            try:
                file_bytes = decode_base64_file_payload(str(content_base64))
                parsed_res = save_and_parse_resume(
                    filename=filename,
                    file_bytes=file_bytes,
                    db_path=getattr(self.server, "db_path", None),
                )
            except ValueError as ve:
                self._send_error_json(400, str(ve))
                return
            except Exception as exc:
                self._send_error_json(500, "Failed to parse resume file.", detail=str(exc))
                return

            profile_update = _get_effective_candidate_resume(repo).model_dump()
            profile_update["resume_filename"] = parsed_res["resume_filename"]
            profile_update["resume_file_path"] = parsed_res["resume_file_path"]
            profile_update["resume_mime_type"] = parsed_res["resume_mime_type"]
            profile_update["raw_text"] = parsed_res["raw_text"]

            if auto_fill and isinstance(parsed_res.get("extracted"), dict):
                ext = parsed_res["extracted"]
                for k in ("name", "email", "phone", "linkedin", "github"):
                    if ext.get(k):
                        profile_update[k] = ext[k]
                if ext.get("skills"):
                    profile_update["skills"] = ext["skills"]

            saved_profile = repo.save_candidate_profile(profile_update)
            self._send_json_response(200, {
                "success": True,
                "resume_filename": parsed_res["resume_filename"],
                "resume_size_bytes": parsed_res["resume_size_bytes"],
                "extracted": parsed_res["extracted"],
                "profile": saved_profile,
                "message": f"Uploaded and parsed '{parsed_res['resume_filename']}' ({parsed_res['resume_size_bytes'] // 1024 or 1} KB).",
            })
            return

        # 1. Sync Internships Trigger (Demo/Default or Live Real ATS Mode)
        if path == "/api/internships/sync":
            resume = _get_effective_candidate_resume(repo)
            mode = str(body_data.get("mode") or "").strip().lower()
            live_only = True if mode == "live" else None
            clear_mock = bool(body_data.get("clear_mock", mode == "live"))
            board_tokens = _parse_token_list(body_data.get("board_tokens"))
            lever_slugs = _parse_token_list(body_data.get("lever_slugs"))
            ashby_boards = _parse_token_list(body_data.get("ashby_boards"))

            try:
                synced = repo.sync_discovered_internships(
                    candidate_resume=resume,
                    live_only=live_only,
                    clear_mock=clear_mock,
                    board_tokens=board_tokens,
                    lever_slugs=lever_slugs,
                    ashby_boards=ashby_boards,
                )
                self._send_json_response(200, {
                    "success": True,
                    "mode": "live" if (live_only or os.getenv("INTERNSHIP_AI_LIVE_MODE", "").lower() == "true") else "standard",
                    "count": len(synced),
                    "message": f"Successfully synchronized {len(synced)} opportunities.",
                })
            except Exception as e:
                self._send_error_json(500, "Sync operation failed.", detail=str(e))
            return

        # 1.5 Trigger Live LangGraph Workflow Run
        if path == "/api/workflow/run":
            base_resume = _get_effective_candidate_resume(repo).model_dump()
            override = body_data.get("resume") or body_data.get("candidate") or {}
            if isinstance(override, dict):
                for key in ("name", "email", "phone", "linkedin", "github", "role", "experience", "summary"):
                    if key in override and override[key] is not None:
                        base_resume[key] = override[key]
                if "skills" in override and override["skills"] is not None:
                    raw_skills = override["skills"]
                    if isinstance(raw_skills, str):
                        base_resume["skills"] = [s.strip() for s in raw_skills.split(",") if s.strip()]
                    elif isinstance(raw_skills, list):
                        base_resume["skills"] = [str(s).strip() for s in raw_skills if str(s).strip()]
                if "projects" in override and isinstance(override["projects"], list):
                    base_resume["projects"] = override["projects"]

            try:
                resume_obj = Resume(**base_resume)
            except Exception as exc:
                self._send_error_json(400, "Invalid candidate resume payload.", detail=str(exc))
                return

            raw_ids = body_data.get("internship_ids")
            if raw_ids is None and body_data.get("internship_id"):
                raw_ids = [body_data["internship_id"]]
            internship_ids = [str(i).strip() for i in raw_ids if str(i).strip()] if isinstance(raw_ids, list) else None

            autonomous_mode = bool(body_data.get("autonomous_mode", False))
            background = bool(body_data.get("background", True))
            thread_id = body_data.get("thread_id")
            db_path = getattr(self.server, "db_path", None)

            prev_env_db = os.environ.get("INTERNSHIP_AI_DB_PATH")
            if db_path:
                os.environ["INTERNSHIP_AI_DB_PATH"] = db_path

            try:
                graph_mod = _get_graph_module()
                run_info = graph_mod.start_workflow_run(
                    resume=resume_obj,
                    internship_ids=internship_ids,
                    autonomous_mode=autonomous_mode,
                    thread_id=thread_id,
                    db_path=db_path,
                    background=background,
                )
                status_code = 202 if background else 200
                self._send_json_response(status_code, run_info)
            except ValueError as ve:
                self._send_error_json(400, str(ve))
            except Exception as e:
                self._send_error_json(500, "Failed to start workflow run.", detail=str(e))
            finally:
                if db_path and not background:
                    if prev_env_db is None:
                        os.environ.pop("INTERNSHIP_AI_DB_PATH", None)
                    else:
                        os.environ["INTERNSHIP_AI_DB_PATH"] = prev_env_db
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
                    mode = body_data.get("mode")
                    webhook_url = body_data.get("webhook_url")
                    try:
                        res = repo.submit_application_by_id(
                            app_id, mode=mode, webhook_url=webhook_url
                        )
                        self._send_json_response(200, res)
                    except ValueError as ve:
                        self._send_error_json(400, str(ve))
                    except Exception as e:
                        self._send_error_json(500, "Submission failed.", detail=str(e))
                    return

                elif action == "mark-submitted":
                    try:
                        res = repo.mark_application_submitted_manually(app_id)
                        self._send_json_response(200, res)
                    except ValueError as ve:
                        self._send_error_json(400, str(ve))
                    except Exception as e:
                        self._send_error_json(500, "Failed to update submission status.", detail=str(e))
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
