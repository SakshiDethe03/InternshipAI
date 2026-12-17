import argparse
import sys
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Optional

try:
    from api.handler import DashboardRequestHandler, get_default_candidate_resume
    from db.repository import get_application_repository
except ModuleNotFoundError:
    from app.api.handler import DashboardRequestHandler, get_default_candidate_resume
    from app.db.repository import get_application_repository


def create_dashboard_server(
    host: str = "127.0.0.1",
    port: int = 8000,
    db_path: Optional[str] = None,
) -> ThreadingHTTPServer:
    """
    Factory creating a ThreadingHTTPServer bound to the dashboard request handler.
    Injects custom db_path onto the server object for isolated testing or custom DBs.
    """
    server = ThreadingHTTPServer((host, port), DashboardRequestHandler)
    server.db_path = db_path
    return server


def run_server(
    host: str = "127.0.0.1",
    port: int = 8000,
    db_path: Optional[str] = None,
    sync_on_start: bool = True,
):
    """
    Runs the candidate dashboard HTTP server.
    Synchronizes discovered opportunities on startup if requested.
    """
    repo = get_application_repository(db_path=db_path)

    if sync_on_start:
        print(f"[*] Synchronizing internship opportunities into SQLite database ({repo.db_path})...")
        resume = get_default_candidate_resume()
        synced = repo.sync_discovered_internships(candidate_resume=resume)
        print(f"[+] Synchronized {len(synced)} opportunities.")

    server = create_dashboard_server(host=host, port=port, db_path=db_path)
    actual_port = server.server_address[1]
    url = f"http://{host}:{actual_port}"
    print(f"\n=======================================================")
    print(f"🚀 InternshipAI Candidate Opportunity Dashboard Running")
    print(f"=======================================================")
    print(f"👉 Local URL: {url}")
    print(f"📊 API Root:  {url}/api/dashboard/stats")
    print(f"Press Ctrl+C to terminate.")
    print(f"=======================================================\n")

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping dashboard server...")
    finally:
        server.server_close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="InternshipAI Candidate Opportunity Dashboard")
    parser.add_argument("--host", default="127.0.0.1", help="Host binding address (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8000, help="Port to listen on (default: 8000)")
    parser.add_argument("--no-sync", action="store_true", help="Skip initial discovery and trust sync")
    parser.add_argument("--db-path", default=None, help="Custom SQLite database file path")

    args = parser.parse_args()
    run_server(
        host=args.host,
        port=args.port,
        db_path=args.db_path,
        sync_on_start=not args.no_sync,
    )

