import argparse
import os
import sys
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Optional

_APP_ROOT = str(Path(__file__).resolve().parent.parent)
if _APP_ROOT not in sys.path:
    sys.path.insert(0, _APP_ROOT)

try:
    from api.auth import DashboardAuthManager
    from api.handler import DashboardRequestHandler, _get_effective_candidate_resume
    from db.repository import get_application_repository
except ModuleNotFoundError:
    from app.api.auth import DashboardAuthManager
    from app.api.handler import DashboardRequestHandler, _get_effective_candidate_resume
    from app.db.repository import get_application_repository


def create_dashboard_server(
    host: str = "127.0.0.1",
    port: int = 8000,
    db_path: Optional[str] = None,
    auth_enabled: Optional[bool] = None,
    auth_password: Optional[str] = None,
) -> ThreadingHTTPServer:
    """
    Factory creating a ThreadingHTTPServer bound to the dashboard request handler.
    Injects custom db_path and DashboardAuthManager onto the server object.
    """
    server = ThreadingHTTPServer((host, port), DashboardRequestHandler)
    server.db_path = db_path
    server.host = host
    server.auth_manager = DashboardAuthManager(
        host=host,
        auth_enabled=auth_enabled,
        password=auth_password,
    )
    return server


def run_server(
    host: str = "127.0.0.1",
    port: int = 8000,
    db_path: Optional[str] = None,
    sync_on_start: bool = True,
    live_mode: bool = False,
    auth_enabled: Optional[bool] = None,
    auth_password: Optional[str] = None,
):
    """
    Runs the candidate dashboard HTTP server.
    Synchronizes discovered opportunities on startup if requested.
    When live_mode=True, enables INTERNSHIP_AI_LIVE_MODE=true and fetches real ATS boards.
    """
    if live_mode:
        os.environ["INTERNSHIP_AI_LIVE_MODE"] = "true"

    repo = get_application_repository(db_path=db_path)

    server = create_dashboard_server(
        host=host,
        port=port,
        db_path=db_path,
        auth_enabled=auth_enabled,
        auth_password=auth_password,
    )
    actual_port = server.server_address[1]
    url = f"http://{host}:{actual_port}"
    print(f"\n=======================================================")
    print(f"🚀 InternshipAI Candidate Opportunity Dashboard Running")
    print(f"=======================================================")
    print(f"👉 Local URL: {url}")
    print(f"📊 API Root:  {url}/api/dashboard/stats")
    if server.auth_manager.auth_required:
        print(f"🔒 Authentication: ENABLED (user: {server.auth_manager.username})")
        generated_pw = server.auth_manager.get_startup_password_notice()
        if generated_pw:
            print(f"🔑 Generated Session Password: {generated_pw}")
    else:
        print(f"🔓 Authentication: Localhost-only mode (127.0.0.1)")
    print(f"Press Ctrl+C to terminate.")
    print(f"=======================================================\n", flush=True)

    if sync_on_start:
        def _bg_sync():
            mode_label = "LIVE ATS" if live_mode else "standard"
            print(f"[*] Synchronizing ({mode_label}) internship opportunities into SQLite ({repo.db_path})...")
            try:
                resume = _get_effective_candidate_resume(repo)
                synced = repo.sync_discovered_internships(
                    candidate_resume=resume,
                    live_only=live_mode if live_mode else None,
                    clear_mock=live_mode,
                )
                print(f"[+] Synchronized {len(synced)} opportunities.", flush=True)
            except Exception as exc:
                print(f"[!] Initial sync failed: {exc}", flush=True)

        threading.Thread(target=_bg_sync, daemon=True).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping dashboard server...")
    finally:
        server.server_close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="InternshipAI Candidate Opportunity Dashboard")
    parser.add_argument("--host", default="127.0.0.1", help="Host binding address (default: 127.0.0.1)")
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.getenv("PORT", "8000")),
        help="Port to listen on (default: $PORT or 8000)",
    )
    parser.add_argument("--no-sync", action="store_true", help="Skip initial discovery and trust sync")
    parser.add_argument("--live", action="store_true", help="Run in real live ATS mode (no mock/benchmark listings)")
    parser.add_argument("--db-path", default=None, help="Custom SQLite database file path")
    parser.add_argument("--auth", action="store_true", help="Require dashboard login authentication")

    args = parser.parse_args()
    run_server(
        host=args.host,
        port=args.port,
        db_path=args.db_path,
        sync_on_start=not args.no_sync,
        live_mode=args.live,
        auth_enabled=True if args.auth else None,
    )

