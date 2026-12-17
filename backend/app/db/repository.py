import json
import sqlite3
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
try:
    from schemas.application_schema import ApplicationData
    from schemas.internship import Internship
    from schemas.trust_verification import TrustStatus
    from db.connection import get_connection, get_default_db_path
except ModuleNotFoundError:
    from app.schemas.application_schema import ApplicationData
    from app.schemas.internship import Internship
    from app.schemas.trust_verification import TrustStatus
    from app.db.connection import get_connection, get_default_db_path


class ApplicationRepository:
    """
    SQLite repository handling persistent storage and lifecycle for internship applications.
    Implements idempotent insertion, status tracking, and duplicate prevention.
    """

    def __init__(self, db_path: Optional[str] = None):
        self.db_path = db_path if db_path is not None else get_default_db_path()
        self.init_db()

    def _get_conn(self) -> sqlite3.Connection:
        return get_connection(self.db_path)

    def _migrate_schema(self, conn: sqlite3.Connection) -> None:
        """
        Safely applies non-destructive schema migrations to the applications table.
        Uses PRAGMA table_info to inspect existing columns and ALTER TABLE to add
        new columns without dropping or modifying existing data.
        """
        cur = conn.execute("PRAGMA table_info(applications);")
        existing_columns = {row["name"] for row in cur.fetchall()}

        columns_to_add = [
            ("source_name", "TEXT DEFAULT 'internal'"),
            ("original_listing_url", "TEXT"),
            ("verification_status", "TEXT DEFAULT 'UNVERIFIED'"),
            ("verification_reason", "TEXT"),
            ("trust_evidence_json", "TEXT"),
            ("submission_mode", "TEXT DEFAULT 'mock'"),
            ("external_reference", "TEXT"),
            ("submission_message", "TEXT"),
        ]

        for col_name, col_def in columns_to_add:
            if col_name not in existing_columns:
                conn.execute(f"ALTER TABLE applications ADD COLUMN {col_name} {col_def};")

    def init_db(self) -> None:
        """Initializes tables, indexes, and applies safe migrations."""
        with self._get_conn() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS applications (
                    application_id TEXT PRIMARY KEY,
                    candidate_email TEXT NOT NULL,
                    internship_id TEXT NOT NULL,
                    candidate_name TEXT NOT NULL,
                    internship_title TEXT NOT NULL,
                    application_status TEXT NOT NULL,
                    cover_letter TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    submitted_at TEXT,
                    phone TEXT,
                    linkedin TEXT,
                    github TEXT,
                    resume_text TEXT,
                    answers_json TEXT,
                    source_name TEXT DEFAULT 'internal',
                    original_listing_url TEXT,
                    verification_status TEXT DEFAULT 'UNVERIFIED',
                    verification_reason TEXT,
                    trust_evidence_json TEXT,
                    submission_mode TEXT DEFAULT 'mock',
                    external_reference TEXT,
                    submission_message TEXT,
                    UNIQUE(candidate_email, internship_id)
                );
                """
            )
            # Safely migrate existing databases if columns are absent
            self._migrate_schema(conn)

            # Create indexes for frequently queried fields
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_applications_candidate_email ON applications(candidate_email);"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_applications_internship_id ON applications(internship_id);"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_applications_status ON applications(application_status);"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_applications_source ON applications(source_name);"
            )

            # Create internships table for discovered opportunities
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS internships (
                    internship_id TEXT PRIMARY KEY,
                    source_name TEXT NOT NULL DEFAULT 'internal',
                    source_listing_id TEXT,
                    internship_title TEXT NOT NULL,
                    company_name TEXT NOT NULL,
                    description TEXT,
                    required_skills_json TEXT,
                    eligibility_criteria_json TEXT,
                    location TEXT DEFAULT 'Remote',
                    work_mode TEXT,
                    stipend TEXT,
                    duration TEXT,
                    posted_at TEXT,
                    application_deadline TEXT,
                    application_url TEXT,
                    original_listing_url TEXT,
                    verification_status TEXT DEFAULT 'UNVERIFIED',
                    company_verification_status TEXT DEFAULT 'UNVERIFIED',
                    listing_verification_status TEXT DEFAULT 'UNVERIFIED',
                    verification_reason TEXT,
                    trust_evidence_json TEXT,
                    risk_indicators_json TEXT,
                    verified_domains_json TEXT,
                    confidence REAL DEFAULT 0.0,
                    eligibility_status TEXT DEFAULT 'PENDING',
                    eligibility_reason TEXT,
                    match_score REAL,
                    match_reason TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_internships_status ON internships(verification_status);"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_internships_source ON internships(source_name);"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_internships_location ON internships(location);"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_internships_work_mode ON internships(work_mode);"
            )
            conn.commit()

    @staticmethod
    def _normalize_email(email: str) -> str:
        return email.strip().lower()

    @staticmethod
    def _normalize_id(id_val: str) -> str:
        return id_val.strip()

    def _row_to_application_data(self, row: sqlite3.Row) -> ApplicationData:
        """Converts an SQLite row back into a pydantic ApplicationData instance."""
        answers = {}
        if row["answers_json"]:
            try:
                answers = json.loads(row["answers_json"])
            except Exception:
                answers = {}

        keys = row.keys()
        trust_evidence = {}
        if "trust_evidence_json" in keys and row["trust_evidence_json"]:
            try:
                trust_evidence = json.loads(row["trust_evidence_json"])
            except Exception:
                trust_evidence = {}

        return ApplicationData(
            application_id=row["application_id"],
            internship_id=row["internship_id"],
            status=row["application_status"],
            name=row["candidate_name"],
            email=row["candidate_email"],
            phone=row["phone"] if "phone" in keys else None,
            linkedin=row["linkedin"] if "linkedin" in keys else None,
            github=row["github"] if "github" in keys else None,
            resume=row["resume_text"] if ("resume_text" in keys and row["resume_text"]) else "",
            cover_letter=row["cover_letter"] or "",
            answers=answers,
            source_name=row["source_name"] if ("source_name" in keys and row["source_name"]) else "internal",
            original_listing_url=row["original_listing_url"] if "original_listing_url" in keys else None,
            verification_status=row["verification_status"] if ("verification_status" in keys and row["verification_status"]) else "UNVERIFIED",
            verification_reason=row["verification_reason"] if "verification_reason" in keys else None,
            trust_evidence=trust_evidence,
        )

    def create_application(
        self,
        application: ApplicationData,
        internship_title: str = "",
        source_name: Optional[str] = None,
        original_listing_url: Optional[str] = None,
        verification_status: Optional[str] = None,
        verification_reason: Optional[str] = None,
        trust_evidence: Optional[dict] = None,
    ) -> ApplicationData:
        """
        Creates a new persistent application record or preserves an existing one.
        Enforces UNIQUE(candidate_email, internship_id).
        Stores source metadata and trust verification status.
        """
        now_iso = datetime.now(timezone.utc).isoformat()
        clean_email = self._normalize_email(application.email)
        clean_internship_id = self._normalize_id(application.internship_id)
        answers_str = json.dumps(application.answers) if application.answers else "{}"
        title = internship_title or clean_internship_id

        final_source_name = (
            source_name
            or getattr(application, "source_name", None)
            or "internal"
        )
        final_listing_url = (
            original_listing_url
            or getattr(application, "original_listing_url", None)
        )
        final_verification_status = (
            verification_status
            or getattr(application, "verification_status", None)
            or "UNVERIFIED"
        )
        final_verification_reason = (
            verification_reason
            or getattr(application, "verification_reason", None)
        )
        final_trust_evidence = (
            trust_evidence
            or getattr(application, "trust_evidence", None)
            or {}
        )
        evidence_str = json.dumps(final_trust_evidence) if final_trust_evidence else "{}"

        with self._get_conn() as conn:
            # Check if record already exists by candidate_email + internship_id
            cur = conn.execute(
                """
                SELECT * FROM applications
                WHERE candidate_email = ? AND internship_id = ?
                """,
                (clean_email, clean_internship_id),
            )
            existing = cur.fetchone()
            if existing:
                # Reuse existing record without overwriting
                return self._row_to_application_data(existing)

            # Insert new record using parameterized query
            conn.execute(
                """
                INSERT INTO applications (
                    application_id,
                    candidate_email,
                    internship_id,
                    candidate_name,
                    internship_title,
                    application_status,
                    cover_letter,
                    created_at,
                    updated_at,
                    submitted_at,
                    phone,
                    linkedin,
                    github,
                    resume_text,
                    answers_json,
                    source_name,
                    original_listing_url,
                    verification_status,
                    verification_reason,
                    trust_evidence_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    application.application_id,
                    clean_email,
                    clean_internship_id,
                    application.name,
                    title,
                    application.status,
                    application.cover_letter,
                    now_iso,
                    now_iso,
                    None,
                    application.phone,
                    application.linkedin,
                    application.github,
                    application.resume,
                    answers_str,
                    final_source_name,
                    final_listing_url,
                    final_verification_status,
                    final_verification_reason,
                    evidence_str,
                ),
            )
            conn.commit()

        # Update application instance attributes to match saved values
        application.source_name = final_source_name
        application.original_listing_url = final_listing_url
        application.verification_status = final_verification_status
        application.verification_reason = final_verification_reason
        application.trust_evidence = final_trust_evidence
        return application

    def get_application_by_id(self, application_id: str) -> Optional[ApplicationData]:
        """Retrieves an application using its application ID."""
        with self._get_conn() as conn:
            cur = conn.execute(
                "SELECT * FROM applications WHERE application_id = ?",
                (application_id.strip(),),
            )
            row = cur.fetchone()
            if row:
                return self._row_to_application_data(row)
        return None

    def get_application_record_by_id(self, application_id: str) -> Optional[dict]:
        """Retrieves raw record dictionary for an application ID."""
        with self._get_conn() as conn:
            cur = conn.execute(
                "SELECT * FROM applications WHERE application_id = ?",
                (application_id.strip(),),
            )
            row = cur.fetchone()
            if row:
                return dict(row)
        return None

    def get_applications_by_candidate_email(
        self, candidate_email: str
    ) -> List[ApplicationData]:
        """Retrieves all applications for a given candidate email."""
        clean_email = self._normalize_email(candidate_email)
        with self._get_conn() as conn:
            cur = conn.execute(
                "SELECT * FROM applications WHERE candidate_email = ? ORDER BY created_at ASC",
                (clean_email,),
            )
            rows = cur.fetchall()
            return [self._row_to_application_data(row) for row in rows]

    def get_application_by_candidate_and_internship(
        self, candidate_email: str, internship_id: str
    ) -> Optional[ApplicationData]:
        """Checks and retrieves an application matching candidate email and internship ID."""
        clean_email = self._normalize_email(candidate_email)
        clean_internship_id = self._normalize_id(internship_id)
        with self._get_conn() as conn:
            cur = conn.execute(
                "SELECT * FROM applications WHERE candidate_email = ? AND internship_id = ?",
                (clean_email, clean_internship_id),
            )
            row = cur.fetchone()
            if row:
                return self._row_to_application_data(row)
        return None

    def has_candidate_applied(
        self, candidate_email: str, internship_id: str, only_submitted: bool = False
    ) -> bool:
        """
        Checks whether a candidate has already applied to an internship.
        If only_submitted is True, only counts applications with status 'SUBMITTED'.
        """
        clean_email = self._normalize_email(candidate_email)
        clean_internship_id = self._normalize_id(internship_id)
        with self._get_conn() as conn:
            if only_submitted:
                cur = conn.execute(
                    """
                    SELECT 1 FROM applications
                    WHERE candidate_email = ? AND internship_id = ? AND application_status = 'SUBMITTED'
                    LIMIT 1
                    """,
                    (clean_email, clean_internship_id),
                )
            else:
                cur = conn.execute(
                    """
                    SELECT 1 FROM applications
                    WHERE candidate_email = ? AND internship_id = ?
                    LIMIT 1
                    """,
                    (clean_email, clean_internship_id),
                )
            return cur.fetchone() is not None

    def update_application_status(
        self,
        application_id: str,
        new_status: str,
        submitted_at: Optional[str] = None,
        submission_mode: Optional[str] = None,
        external_reference: Optional[str] = None,
        submission_message: Optional[str] = None,
    ) -> bool:
        """Updates the status, timestamps, and submission metadata for an application."""
        now_iso = datetime.now(timezone.utc).isoformat()
        clean_app_id = application_id.strip()

        set_clauses = ["application_status = ?", "updated_at = ?"]
        params: list = [new_status, now_iso]

        if submitted_at:
            set_clauses.append("submitted_at = ?")
            params.append(submitted_at)
        if submission_mode is not None:
            set_clauses.append("submission_mode = ?")
            params.append(submission_mode)
        if external_reference is not None:
            set_clauses.append("external_reference = ?")
            params.append(external_reference)
        if submission_message is not None:
            set_clauses.append("submission_message = ?")
            params.append(submission_message)

        params.append(clean_app_id)
        query = f"UPDATE applications SET {', '.join(set_clauses)} WHERE application_id = ?"

        with self._get_conn() as conn:
            cur = conn.execute(query, tuple(params))
            conn.commit()
            return cur.rowcount > 0

    def update_application_details(
        self,
        application_id: str,
        cover_letter: Optional[str] = None,
        answers: Optional[dict] = None,
    ) -> bool:
        """Updates the cover letter or answers for an application draft."""
        now_iso = datetime.now(timezone.utc).isoformat()
        clean_app_id = application_id.strip()
        updates = ["updated_at = ?"]
        params = [now_iso]

        if cover_letter is not None:
            updates.append("cover_letter = ?")
            params.append(cover_letter)
        if answers is not None:
            updates.append("answers_json = ?")
            params.append(json.dumps(answers))

        params.append(clean_app_id)
        query = f"UPDATE applications SET {', '.join(updates)} WHERE application_id = ?"

        with self._get_conn() as conn:
            cur = conn.execute(query, tuple(params))
            conn.commit()
            return cur.rowcount > 0

    def count_applications(self) -> int:
        """Returns the total number of applications stored in the database."""
        with self._get_conn() as conn:
            cur = conn.execute("SELECT COUNT(*) FROM applications")
            return cur.fetchone()[0]

    # -------------------------------------------------------------
    # Internship Management & Persistence
    # -------------------------------------------------------------

    def _row_to_internship_dict(self, row: sqlite3.Row) -> dict:
        """Converts an SQLite row from internships table into a clean dictionary."""
        def _parse_json(val, default):
            if not val:
                return default
            try:
                return json.loads(val)
            except Exception:
                return default

        return {
            "internship_id": row["internship_id"],
            "source_name": row["source_name"],
            "source_listing_id": row["source_listing_id"],
            "internship_title": row["internship_title"],
            "company_name": row["company_name"],
            "description": row["description"] or "",
            "required_skills": _parse_json(row["required_skills_json"], []),
            "eligibility_criteria": _parse_json(row["eligibility_criteria_json"], []),
            "location": row["location"] or "Remote",
            "work_mode": row["work_mode"] or "Remote",
            "stipend": row["stipend"],
            "duration": row["duration"],
            "posted_at": row["posted_at"],
            "application_deadline": row["application_deadline"],
            "application_url": row["application_url"],
            "original_listing_url": row["original_listing_url"],
            "verification_status": row["verification_status"] or "UNVERIFIED",
            "company_verification_status": row["company_verification_status"] or "UNVERIFIED",
            "listing_verification_status": row["listing_verification_status"] or "UNVERIFIED",
            "verification_reason": row["verification_reason"] or "Pending trust verification.",
            "trust_evidence": _parse_json(row["trust_evidence_json"], {}),
            "risk_indicators": _parse_json(row["risk_indicators_json"], []),
            "verified_domains": _parse_json(row["verified_domains_json"], []),
            "confidence": float(row["confidence"]) if row["confidence"] is not None else 0.0,
            "eligibility_status": row["eligibility_status"] or "PENDING",
            "eligibility_reason": row["eligibility_reason"],
            "match_score": float(row["match_score"]) if row["match_score"] is not None else None,
            "match_reason": row["match_reason"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def upsert_internship(
        self,
        internship: Any,
        eligibility_status: Optional[str] = None,
        eligibility_reason: Optional[str] = None,
        match_score: Optional[float] = None,
        match_reason: Optional[str] = None,
        extra_verified_domains: Optional[List[str]] = None,
        extra_risk_indicators: Optional[List[str]] = None,
        extra_confidence: Optional[float] = None,
    ) -> dict:
        """
        Inserts or updates an internship listing in persistent SQLite storage.
        Preserves existing eligibility / matching scores unless explicitly updated.
        """
        now_iso = datetime.now(timezone.utc).isoformat()

        if isinstance(internship, dict):
            i_id = str(internship.get("internship_id", "")).strip()
            source_name = internship.get("source_name", "internal")
            source_listing_id = internship.get("source_listing_id")
            title = internship.get("internship_title") or internship.get("role") or ""
            company = internship.get("company_name") or internship.get("company") or ""
            description = internship.get("description", "")
            skills = internship.get("required_skills") or internship.get("requirements") or []
            eligibility_criteria = internship.get("eligibility_criteria") or []
            location = internship.get("location") or "Remote"
            work_mode = internship.get("work_mode") or "Remote"
            stipend = internship.get("stipend")
            duration = internship.get("duration")
            posted_at = internship.get("posted_at") or now_iso
            deadline = internship.get("application_deadline")
            app_url = internship.get("application_url")
            orig_url = internship.get("original_listing_url")
            ver_status = (internship.get("verification_status") or "UNVERIFIED").upper()
            comp_ver = (internship.get("company_verification_status") or "UNVERIFIED").upper()
            list_ver = (internship.get("listing_verification_status") or "UNVERIFIED").upper()
            ver_reason = internship.get("verification_reason") or "Pending trust verification."
            evidence = internship.get("trust_evidence") or internship.get("evidence") or {}
            risk_indicators = internship.get("risk_indicators") or []
            verified_domains = internship.get("verified_domains") or []
            confidence = float(internship.get("confidence", 0.0))
            e_status = eligibility_status or internship.get("eligibility_status")
            e_reason = eligibility_reason or internship.get("eligibility_reason")
            m_score = match_score if match_score is not None else internship.get("match_score")
            m_reason = match_reason or internship.get("match_reason")
        else:
            i_id = str(getattr(internship, "internship_id", "")).strip()
            source_name = getattr(internship, "source_name", "internal")
            source_listing_id = getattr(internship, "source_listing_id", None)
            title = getattr(internship, "internship_title", None) or getattr(internship, "role", "")
            company = getattr(internship, "company_name", None) or getattr(internship, "company", "")
            description = getattr(internship, "description", "")
            skills = getattr(internship, "required_skills", None) or getattr(internship, "requirements", [])
            eligibility_criteria = getattr(internship, "eligibility_criteria", []) or []
            location = getattr(internship, "location", "Remote") or "Remote"
            work_mode = getattr(internship, "work_mode", "Remote") or "Remote"
            stipend = getattr(internship, "stipend", None)
            duration = getattr(internship, "duration", None)
            posted_at = getattr(internship, "posted_at", None) or now_iso
            deadline = getattr(internship, "application_deadline", None)
            app_url = getattr(internship, "application_url", None)
            orig_url = getattr(internship, "original_listing_url", None)
            ver_status = (getattr(internship, "verification_status", "UNVERIFIED") or "UNVERIFIED").upper()
            comp_ver = (getattr(internship, "company_verification_status", "UNVERIFIED") or "UNVERIFIED").upper()
            list_ver = (getattr(internship, "listing_verification_status", "UNVERIFIED") or "UNVERIFIED").upper()
            ver_reason = getattr(internship, "verification_reason", "Pending trust verification.")
            evidence = getattr(internship, "trust_evidence", None) or getattr(internship, "evidence", {}) or {}
            risk_indicators = getattr(internship, "risk_indicators", []) or []
            verified_domains = getattr(internship, "verified_domains", []) or []
            confidence = float(
                getattr(internship, "confidence", None)
                or getattr(internship, "trust_confidence", None)
                or 0.0
            )
            e_status = eligibility_status
            e_reason = eligibility_reason
            m_score = match_score
            m_reason = match_reason

        final_verified_domains = extra_verified_domains if extra_verified_domains is not None else verified_domains
        final_risk_indicators = extra_risk_indicators if extra_risk_indicators is not None else risk_indicators
        final_confidence = extra_confidence if extra_confidence is not None else confidence

        skills_json = json.dumps(skills) if isinstance(skills, list) else "[]"
        elig_criteria_json = json.dumps(eligibility_criteria) if isinstance(eligibility_criteria, list) else "[]"
        evidence_json = json.dumps(evidence) if isinstance(evidence, dict) else "{}"
        risks_json = json.dumps(final_risk_indicators) if isinstance(final_risk_indicators, list) else "[]"
        domains_json = json.dumps(final_verified_domains) if isinstance(final_verified_domains, list) else "[]"

        query = """
        INSERT INTO internships (
            internship_id, source_name, source_listing_id, internship_title, company_name,
            description, required_skills_json, eligibility_criteria_json, location, work_mode,
            stipend, duration, posted_at, application_deadline, application_url, original_listing_url,
            verification_status, company_verification_status, listing_verification_status,
            verification_reason, trust_evidence_json, risk_indicators_json, verified_domains_json,
            confidence, eligibility_status, eligibility_reason, match_score, match_reason,
            created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(internship_id) DO UPDATE SET
            source_name=excluded.source_name,
            source_listing_id=excluded.source_listing_id,
            internship_title=excluded.internship_title,
            company_name=excluded.company_name,
            description=excluded.description,
            required_skills_json=excluded.required_skills_json,
            eligibility_criteria_json=excluded.eligibility_criteria_json,
            location=excluded.location,
            work_mode=excluded.work_mode,
            stipend=excluded.stipend,
            duration=excluded.duration,
            posted_at=excluded.posted_at,
            application_deadline=excluded.application_deadline,
            application_url=excluded.application_url,
            original_listing_url=excluded.original_listing_url,
            verification_status=excluded.verification_status,
            company_verification_status=excluded.company_verification_status,
            listing_verification_status=excluded.listing_verification_status,
            verification_reason=excluded.verification_reason,
            trust_evidence_json=excluded.trust_evidence_json,
            risk_indicators_json=excluded.risk_indicators_json,
            verified_domains_json=excluded.verified_domains_json,
            confidence=excluded.confidence,
            eligibility_status=COALESCE(excluded.eligibility_status, internships.eligibility_status),
            eligibility_reason=COALESCE(excluded.eligibility_reason, internships.eligibility_reason),
            match_score=COALESCE(excluded.match_score, internships.match_score),
            match_reason=COALESCE(excluded.match_reason, internships.match_reason),
            updated_at=excluded.updated_at;
        """

        with self._get_conn() as conn:
            conn.execute(
                query,
                (
                    i_id, source_name, source_listing_id, title, company,
                    description, skills_json, elig_criteria_json, location, work_mode,
                    stipend, duration, posted_at, deadline, app_url, orig_url,
                    ver_status, comp_ver, list_ver,
                    ver_reason, evidence_json, risks_json, domains_json,
                    final_confidence, e_status, e_reason, m_score, m_reason,
                    now_iso, now_iso,
                ),
            )
            conn.commit()

        return self.get_internship_by_id(i_id)

    def get_internship_by_id(self, internship_id: str) -> Optional[dict]:
        """Retrieves a single internship record by its ID, with deserialized JSON attributes."""
        clean_id = internship_id.strip()
        with self._get_conn() as conn:
            cur = conn.execute(
                "SELECT * FROM internships WHERE internship_id = ?",
                (clean_id,),
            )
            row = cur.fetchone()
            if row:
                return self._row_to_internship_dict(row)
        return None

    def get_all_internships(
        self,
        search: Optional[str] = None,
        status: Optional[str] = None,
        location: Optional[str] = None,
        work_mode: Optional[str] = None,
        source: Optional[str] = None,
        eligibility: Optional[str] = None,
    ) -> List[dict]:
        """
        Retrieves all internship opportunities matching the provided filters.
        Supports text search across title, company, description, and required skills.
        """
        conditions = []
        params = []

        if status:
            conditions.append("UPPER(verification_status) = ?")
            params.append(status.strip().upper())

        if location:
            conditions.append("LOWER(location) LIKE ?")
            params.append(f"%{location.strip().lower()}%")

        if work_mode:
            conditions.append("UPPER(work_mode) = ?")
            params.append(work_mode.strip().upper())

        if source:
            conditions.append("LOWER(source_name) = ?")
            params.append(source.strip().lower())

        if eligibility:
            conditions.append("UPPER(eligibility_status) = ?")
            params.append(eligibility.strip().upper())

        if search:
            s = f"%{search.strip().lower()}%"
            conditions.append(
                "(LOWER(internship_title) LIKE ? OR LOWER(company_name) LIKE ? OR LOWER(description) LIKE ? OR LOWER(required_skills_json) LIKE ?)"
            )
            params.extend([s, s, s, s])

        where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        query = f"SELECT * FROM internships {where_clause} ORDER BY posted_at DESC, created_at DESC"

        with self._get_conn() as conn:
            cur = conn.execute(query, tuple(params))
            rows = cur.fetchall()
            return [self._row_to_internship_dict(row) for row in rows]

    def count_internships(self) -> int:
        """Returns the total number of internships in the database."""
        with self._get_conn() as conn:
            cur = conn.execute("SELECT COUNT(*) FROM internships")
            return cur.fetchone()[0]

    def get_dashboard_stats(self, candidate_email: Optional[str] = None) -> dict:
        """
        Calculates and returns candidate dashboard summary metrics using actual database values.
        Cards:
        - Total internships discovered
        - Verified opportunities
        - Unverified opportunities
        - Suspicious or rejected opportunities
        - Applications drafted
        - Applications submitted
        """
        with self._get_conn() as conn:
            cur = conn.execute("SELECT COUNT(*) FROM internships")
            total_internships = cur.fetchone()[0]

            cur = conn.execute(
                "SELECT COUNT(*) FROM internships WHERE UPPER(verification_status) = 'VERIFIED'"
            )
            verified_count = cur.fetchone()[0]

            cur = conn.execute(
                "SELECT COUNT(*) FROM internships WHERE UPPER(verification_status) = 'UNVERIFIED'"
            )
            unverified_count = cur.fetchone()[0]

            cur = conn.execute(
                "SELECT COUNT(*) FROM internships WHERE UPPER(verification_status) IN ('SUSPICIOUS', 'REJECTED')"
            )
            suspicious_rejected_count = cur.fetchone()[0]

            if candidate_email:
                clean_email = self._normalize_email(candidate_email)
                cur = conn.execute(
                    """
                    SELECT COUNT(*) FROM applications
                    WHERE candidate_email = ? AND UPPER(application_status) IN ('DRAFT', 'AWAITING APPROVAL', 'PENDING')
                    """,
                    (clean_email,),
                )
                drafted_count = cur.fetchone()[0]

                cur = conn.execute(
                    """
                    SELECT COUNT(*) FROM applications
                    WHERE candidate_email = ? AND UPPER(application_status) = 'SUBMITTED'
                    """,
                    (clean_email,),
                )
                submitted_count = cur.fetchone()[0]
            else:
                cur = conn.execute(
                    """
                    SELECT COUNT(*) FROM applications
                    WHERE UPPER(application_status) IN ('DRAFT', 'AWAITING APPROVAL', 'PENDING')
                    """
                )
                drafted_count = cur.fetchone()[0]

                cur = conn.execute(
                    "SELECT COUNT(*) FROM applications WHERE UPPER(application_status) = 'SUBMITTED'"
                )
                submitted_count = cur.fetchone()[0]

            return {
                "total_internships": total_internships,
                "verified_opportunities": verified_count,
                "unverified_opportunities": unverified_count,
                "suspicious_rejected_opportunities": suspicious_rejected_count,
                "applications_drafted": drafted_count,
                "applications_submitted": submitted_count,
            }

    def get_all_applications(
        self, candidate_email: Optional[str] = None
    ) -> List[dict]:
        """
        Retrieves all application records for candidate tracking.
        Enriches records with joined company name and internship details where available.
        """
        with self._get_conn() as conn:
            query = """
                SELECT a.*, i.company_name AS joined_company, i.location AS joined_location,
                       i.application_url AS joined_application_url
                FROM applications a
                LEFT JOIN internships i ON a.internship_id = i.internship_id
            """
            params = []
            if candidate_email:
                query += " WHERE a.candidate_email = ?"
                params.append(self._normalize_email(candidate_email))
            query += " ORDER BY a.created_at DESC"

            cur = conn.execute(query, tuple(params))
            rows = cur.fetchall()
            results = []
            for row in rows:
                answers = {}
                if row["answers_json"]:
                    try:
                        answers = json.loads(row["answers_json"])
                    except Exception:
                        answers = {}
                evidence = {}
                if "trust_evidence_json" in row.keys() and row["trust_evidence_json"]:
                    try:
                        evidence = json.loads(row["trust_evidence_json"])
                    except Exception:
                        evidence = {}

                company = row["joined_company"] if "joined_company" in row.keys() and row["joined_company"] else ""
                if not company:
                    title = row["internship_title"] or ""
                    if " at " in title:
                        company = title.split(" at ")[-1].strip()
                    else:
                        company = "Hiring Organization"

                keys = row.keys()
                results.append({
                    "application_id": row["application_id"],
                    "candidate_email": row["candidate_email"],
                    "candidate_name": row["candidate_name"],
                    "internship_id": row["internship_id"],
                    "internship_title": row["internship_title"],
                    "company_name": company,
                    "application_status": row["application_status"],
                    "created_at": row["created_at"],
                    "submitted_at": row["submitted_at"],
                    "updated_at": row["updated_at"],
                    "source_name": row["source_name"] if "source_name" in keys else "internal",
                    "original_listing_url": row["original_listing_url"] if "original_listing_url" in keys else None,
                    "application_url": row["joined_application_url"] if "joined_application_url" in keys else None,
                    "verification_status": row["verification_status"] if "verification_status" in keys else "UNVERIFIED",
                    "verification_reason": row["verification_reason"] if "verification_reason" in keys else None,
                    "submission_mode": row["submission_mode"] if ("submission_mode" in keys and row["submission_mode"]) else "mock",
                    "external_reference": row["external_reference"] if "external_reference" in keys else None,
                    "submission_message": row["submission_message"] if "submission_message" in keys else None,
                    "cover_letter": row["cover_letter"] or "",
                    "answers": answers,
                    "trust_evidence": evidence,
                })
            return results

    def get_application_draft(self, application_id: str) -> Optional[dict]:
        """Retrieves complete draft details for an application ID."""
        apps = self.get_all_applications()
        for a in apps:
            if a["application_id"] == application_id.strip():
                return a
        return None

    def approve_application_by_id(self, application_id: str) -> dict:
        """
        Human-in-the-Loop approval action from candidate dashboard.
        Strictly enforces safety: SUSPICIOUS and REJECTED opportunities CANNOT be approved.
        Resumes active LangGraph workflow thread if paused at HITL interrupt.
        """
        clean_id = application_id.strip()
        app = self.get_application_by_id(clean_id)
        if not app:
            raise ValueError(f"Application '{clean_id}' not found.")

        ver_status = (getattr(app, "verification_status", "UNVERIFIED") or "UNVERIFIED").upper()
        if ver_status in ["SUSPICIOUS", "REJECTED"]:
            raise ValueError(
                f"Security policy violation: Cannot approve a {ver_status} opportunity. "
                "Application has been flagged by the trust verification engine."
            )

        # Idempotent handling: If already approved
        if getattr(app, "status", None) == "APPROVED":
            return {
                "application_id": clean_id,
                "status": "APPROVED",
                "message": "Application is already approved.",
                "resumed_graph": False,
            }

        # Check for active LangGraph workflow thread paused at HITL interrupt
        resumed_info = None
        try:
            import sys
            mod = sys.modules.get("graph.internship_graph") or sys.modules.get("app.graph.internship_graph")
            if not mod:
                try:
                    import graph.internship_graph as mod
                except Exception:
                    import app.graph.internship_graph as mod
            resume_workflow_for_application = getattr(mod, "resume_workflow_for_application", None)
        except Exception:
            resume_workflow_for_application = None

        if resume_workflow_for_application:
            resumed_info = resume_workflow_for_application(clean_id, "YES")

        # Update persistent SQLite status
        self.update_application_status(clean_id, "APPROVED")
        res = {
            "application_id": clean_id,
            "status": "APPROVED",
            "message": "Application approved successfully.",
            "resumed_graph": bool(resumed_info and resumed_info.get("resumed")),
        }
        if resumed_info:
            res["workflow"] = resumed_info
        return res

    def reject_application_by_id(self, application_id: str, reason: Optional[str] = None) -> dict:
        """
        Human-in-the-Loop rejection action from candidate dashboard.
        Resumes active LangGraph workflow thread if paused at HITL interrupt with rejection.
        """
        clean_id = application_id.strip()
        app = self.get_application_by_id(clean_id)
        if not app:
            raise ValueError(f"Application '{clean_id}' not found.")

        # Idempotent handling: If already rejected
        if getattr(app, "status", None) == "REJECTED":
            return {
                "application_id": clean_id,
                "status": "REJECTED",
                "message": "Application is already rejected.",
                "resumed_graph": False,
            }

        # Check for active LangGraph workflow thread paused at HITL interrupt
        resumed_info = None
        try:
            import sys
            mod = sys.modules.get("graph.internship_graph") or sys.modules.get("app.graph.internship_graph")
            if not mod:
                try:
                    import graph.internship_graph as mod
                except Exception:
                    import app.graph.internship_graph as mod
            resume_workflow_for_application = getattr(mod, "resume_workflow_for_application", None)
        except Exception:
            resume_workflow_for_application = None

        if resume_workflow_for_application:
            resumed_info = resume_workflow_for_application(clean_id, "NO")

        # Update persistent SQLite status
        self.update_application_status(clean_id, "REJECTED")
        res = {
            "application_id": clean_id,
            "status": "REJECTED",
            "message": "Application marked as REJECTED.",
            "resumed_graph": bool(resumed_info and resumed_info.get("resumed")),
        }
        if resumed_info:
            res["workflow"] = resumed_info
        return res

    def submit_application_by_id(
        self,
        application_id: str,
        mode: Optional[str] = None,
        webhook_url: Optional[str] = None,
    ) -> dict:
        """
        Submits an approved application using the modular submission boundary.
        Strict safety:
        1. Must be in APPROVED (or retryable FAILED / MANUAL_ACTION_REQUIRED) status
           (or already SUBMITTED for idempotent repeat).
        2. Must NOT be SUSPICIOUS or REJECTED.
        """
        clean_id = application_id.strip()
        app = self.get_application_by_id(clean_id)
        if not app:
            raise ValueError(f"Application '{clean_id}' not found.")

        ver_status = (getattr(app, "verification_status", "UNVERIFIED") or "UNVERIFIED").upper()
        if ver_status in ["SUSPICIOUS", "REJECTED"]:
            self.update_application_status(
                clean_id,
                "BLOCKED_UNSAFE",
                submission_mode="blocked",
                submission_message=f"Blocked unsafe submission for {ver_status} listing.",
            )
            raise ValueError(
                f"Security policy violation: Cannot submit a {ver_status} opportunity. Blocked unsafe submission."
            )

        # Idempotent handling: If already submitted
        if app.status == "SUBMITTED":
            record = self.get_application_record_by_id(clean_id) or {}
            return {
                "application_id": clean_id,
                "status": "SUBMITTED",
                "submitted_at": record.get("submitted_at"),
                "submission_mode": record.get("submission_mode") or "mock",
                "external_reference": record.get("external_reference"),
                "message": "Application already submitted.",
            }

        if app.status not in ("APPROVED", "FAILED", "MANUAL_ACTION_REQUIRED"):
            raise ValueError(
                f"Application must be APPROVED before submission. Current status: '{app.status}'."
            )

        try:
            from tools.submission_tool import submission_tool
        except ModuleNotFoundError:
            from app.tools.submission_tool import submission_tool

        internship_rec = self.get_internship_by_id(app.internship_id) or {}
        app_url = internship_rec.get("application_url") or getattr(app, "original_listing_url", None)
        src_name = internship_rec.get("source_name") or getattr(app, "source_name", "internal")
        src_listing_id = internship_rec.get("source_listing_id")

        result = submission_tool(
            app,
            mode=mode,
            application_url=app_url,
            source_name=src_name,
            source_listing_id=src_listing_id,
            webhook_url=webhook_url,
        )
        now_iso = datetime.now(timezone.utc).isoformat()
        if result.success:
            self.update_application_status(
                clean_id,
                "SUBMITTED",
                submitted_at=now_iso,
                submission_mode=result.submission_mode,
                external_reference=result.external_reference,
                submission_message=result.message,
            )
            return {
                "application_id": clean_id,
                "status": "SUBMITTED",
                "submitted_at": now_iso,
                "submission_mode": result.submission_mode,
                "external_reference": result.external_reference,
                "application_url": result.application_url,
                "message": result.message,
            }
        else:
            final_status = (
                result.status
                if result.status in ("MANUAL_ACTION_REQUIRED", "BLOCKED_UNSAFE")
                else "FAILED"
            )
            self.update_application_status(
                clean_id,
                final_status,
                submission_mode=result.submission_mode,
                external_reference=result.external_reference,
                submission_message=result.message,
            )
            return {
                "application_id": clean_id,
                "status": final_status,
                "submission_mode": result.submission_mode,
                "external_reference": result.external_reference,
                "application_url": result.application_url,
                "http_status": result.http_status,
                "message": result.message,
            }

    def sync_discovered_internships(
        self, candidate_resume: Optional[Any] = None
    ) -> List[dict]:
        """
        Discovers internships from benchmark, mock, and external sources,
        evaluates trust using TrustVerificationEngine, runs eligibility and
        resume matching against candidate resume if provided, and persists
        records to SQLite.
        """
        try:
            from trust.engine import TrustVerificationEngine
            from sources.mock_source import MockInternshipSource
            from data.internships import internships as benchmark_internships
        except ModuleNotFoundError:
            from app.trust.engine import TrustVerificationEngine
            from app.sources.mock_source import MockInternshipSource
            from app.data.internships import internships as benchmark_internships

        try:
            from nodes.eligibility import check_eligibility
        except Exception:
            try:
                from app.nodes.eligibility import check_eligibility
            except Exception:
                check_eligibility = None

        try:
            from nodes.jd_matching import match_resume_to_jd
        except Exception:
            try:
                from app.nodes.jd_matching import match_resume_to_jd
            except Exception:
                match_resume_to_jd = None

        trust_engine = TrustVerificationEngine()
        all_raw: List[Any] = []

        # 1. Internal benchmark listings (INT001, INT002, INT003)
        all_raw.extend(benchmark_internships)

        # 2. Mock portal + configured ATS sources (Lever, Ashby)
        try:
            mock_src = MockInternshipSource()
            all_raw.extend(mock_src.get_internships())
        except Exception:
            pass

        try:
            from sources.lever_source import LeverSource
            from sources.ashby_source import AshbySource
        except ModuleNotFoundError:
            from app.sources.lever_source import LeverSource
            from app.sources.ashby_source import AshbySource

        for ats_src in (LeverSource(), AshbySource()):
            try:
                all_raw.extend(ats_src.get_internships())
            except Exception:
                pass

        # 3. Dedicated Trust Evaluation Benchmark Samples (Verified, Suspicious, Rejected)
        # To demonstrate candidate dashboard trust filtering and safety indicators
        now_iso = datetime.now(timezone.utc).isoformat()
        verified_sample = {
            "internship_id": "VERIF-101",
            "source_name": "greenhouse",
            "source_listing_id": "gh-cloudflare-881",
            "internship_title": "Systems Engineering & AI Intern",
            "company_name": "Cloudflare",
            "description": "Build edge computing and AI infrastructure at Cloudflare. Work with Rust, Go, Python, and Workers AI to build global distributed systems.",
            "required_skills": ["Python", "Go", "Systems", "Networking"],
            "eligibility_criteria": ["Enrolled in B.Tech / M.Tech in CS or related field", "Graduation in 2026/2027"],
            "location": "Remote",
            "work_mode": "Remote",
            "stipend": "$5,000/month",
            "duration": "3 months",
            "posted_at": now_iso,
            "application_deadline": (datetime.now(timezone.utc)).isoformat(),
            "original_listing_url": "https://careers.cloudflare.com/jobs/881",
            "application_url": "https://boards.greenhouse.io/cloudflare/jobs/881",
            "verification_status": "VERIFIED",
            "company_verification_status": "VERIFIED",
            "listing_verification_status": "VERIFIED",
            "verification_reason": "Verified official employer domain (cloudflare.com) and authorized Greenhouse board token ('cloudflare').",
            "trust_evidence": {
                "verified_domains": ["cloudflare.com", "careers.cloudflare.com"],
                "authorized_ats": "greenhouse",
                "board_token": "cloudflare",
                "matched_company": "Cloudflare",
            },
            "risk_indicators": [],
            "verified_domains": ["cloudflare.com", "careers.cloudflare.com"],
            "confidence": 0.98,
            "eligibility_status": "ELIGIBLE",
            "eligibility_reason": "Candidate meets technical prerequisites and graduation timeframe.",
            "match_score": 90.0,
            "match_reason": "Strong alignment with Python, distributed systems, and agentic workflows.",
        }

        suspicious_sample = {
            "internship_id": "SUSP-201",
            "source_name": "greenhouse",
            "source_listing_id": "gh-9912",
            "internship_title": "Blockchain Trading Analyst Intern",
            "company_name": "QuickToken Global",
            "description": "High-frequency crypto trading intern. Contact via Telegram @quicktoken_hr.",
            "required_skills": ["Crypto", "Python", "Telegram"],
            "location": "Remote",
            "work_mode": "Remote",
            "stipend": "$3,000/month",
            "duration": "3 months",
            "posted_at": now_iso,
            "original_listing_url": "https://quicktoken-careers-lookalike.biz/job/9912",
            "application_url": "https://quicktoken-careers-lookalike.biz/apply/9912",
            "verification_status": "SUSPICIOUS",
            "verification_reason": "High-risk domain with unofficial TLD (.biz); Telegram-only communication channel flagged.",
            "trust_evidence": {
                "flagged_keywords": ["Telegram @quicktoken_hr"],
                "domain": "quicktoken-careers-lookalike.biz",
                "risk_level": "SUSPICIOUS",
            },
            "risk_indicators": ["Personal webmail or messaging-only channel", "Suspicious lookalike TLD (.biz)"],
            "confidence": 0.35,
            "eligibility_status": "PENDING",
            "match_score": 45.0,
        }

        rejected_sample = {
            "internship_id": "REJ-301",
            "source_name": "external_scraped",
            "source_listing_id": "scam-8821",
            "internship_title": "Associate AI Research Intern",
            "company_name": "Apex Core Informatics",
            "description": "Work on deep learning and NLP projects. Mandatory ₹2,500 training registration fee required upon selection for security clearance.",
            "required_skills": ["Python", "PyTorch", "NLP"],
            "location": "Mumbai",
            "work_mode": "Hybrid",
            "stipend": "₹25,000/month",
            "duration": "6 months",
            "posted_at": now_iso,
            "original_listing_url": "https://apex-core-informatics.fakejobs.com/intern",
            "application_url": "https://apex-core-informatics.fakejobs.com/apply",
            "verification_status": "REJECTED",
            "verification_reason": "Listing violates core employment trust policy: requires candidate payment of registration/training fee.",
            "trust_evidence": {
                "detected_fee": "₹2,500 training registration fee",
                "rule_violation": "FEES_OR_EQUIPMENT_PURCHASE_DEMAND",
            },
            "risk_indicators": ["Candidate fee or payment demand detected", "Fraudulent employment listing"],
            "confidence": 0.98,
            "eligibility_status": "INELIGIBLE",
            "match_score": 20.0,
        }

        synced_results = []

        # Process standard listings
        for item in all_raw:
            trust_ver = trust_engine.verify_internship(item)

            e_status = "PENDING"
            e_reason = None
            m_score = None
            m_reason = None

            if candidate_resume is not None:
                # Deterministic skill matching & eligibility (100% offline, zero network latency, zero paid APIs)
                candidate_skills = {str(s).strip().lower() for s in getattr(candidate_resume, "skills", [])}
                reqs = getattr(item, "required_skills", None) or getattr(item, "requirements", []) or []
                if reqs:
                    matched = [r for r in reqs if str(r).strip().lower() in candidate_skills]
                    m_score = round((len(matched) / len(reqs)) * 100.0, 1)
                    m_reason = f"Candidate matches {len(matched)} of {len(reqs)} key technical requirements."
                else:
                    m_score = 80.0
                    m_reason = "Standard baseline opportunity fit."

                # Check experience criteria
                exp_req = getattr(item, "experience", None)
                cand_exp = getattr(candidate_resume, "experience", None)
                if exp_req and str(exp_req).strip().lower() == "fresher" and cand_exp and str(cand_exp).strip().lower() != "fresher":
                    e_status = "INELIGIBLE"
                    e_reason = "Listing strictly requires Fresher candidates."
                else:
                    e_status = "ELIGIBLE" if m_score >= 30.0 else "INELIGIBLE"
                    e_reason = f"Candidate profile alignment score: {m_score}%."

            # Update item attributes with verified trust data
            item.verification_status = trust_ver.verification_status
            item.company_verification_status = trust_ver.company_verification_status
            item.listing_verification_status = trust_ver.listing_verification_status
            item.verification_reason = trust_ver.verification_reason
            if hasattr(item, "trust_evidence"):
                item.trust_evidence = trust_ver.evidence
            if hasattr(item, "risk_indicators"):
                item.risk_indicators = trust_ver.risk_indicators
            if hasattr(item, "trust_confidence"):
                item.trust_confidence = trust_ver.confidence

            saved = self.upsert_internship(
                internship=item,
                eligibility_status=e_status,
                eligibility_reason=e_reason,
                match_score=m_score,
                match_reason=m_reason,
                extra_verified_domains=trust_ver.verified_domains,
                extra_risk_indicators=trust_ver.risk_indicators,
                extra_confidence=trust_ver.confidence,
            )
            synced_results.append(saved)

        # Upsert dedicated samples (verified, suspicious, rejected)
        saved_verif = self.upsert_internship(verified_sample)
        saved_susp = self.upsert_internship(suspicious_sample)
        saved_rej = self.upsert_internship(rejected_sample)
        synced_results.extend([saved_verif, saved_susp, saved_rej])

        return synced_results


_global_repository: Optional[ApplicationRepository] = None


def get_application_repository(
    db_path: Optional[str] = None,
) -> ApplicationRepository:
    """
    Factory function for obtaining an ApplicationRepository instance.
    Checks environment configuration and recreates instance if path has changed.
    """
    global _global_repository
    target_path = db_path if db_path is not None else get_default_db_path()

    if _global_repository is not None and _global_repository.db_path != target_path:
        _global_repository = None

    if db_path is not None:
        return ApplicationRepository(db_path=db_path)

    if _global_repository is None:
        _global_repository = ApplicationRepository(db_path=target_path)
    return _global_repository


def reset_global_repository() -> None:
    """Helper to reset the global repository instance (used in test teardown/setup)."""
    global _global_repository
    _global_repository = None
