import pytest
import sqlite3
from schemas.internship import Internship
from schemas.trust_verification import TrustStatus, TrustVerification
from schemas.application_schema import ApplicationData
from trust.registry import CompanyRegistry, CompanyRegistryEntry
from trust.domain_verifier import DomainVerifier
from trust.company_verifier import CompanyVerifier
from trust.listing_verifier import ListingVerifier
from trust.scam_detector import ScamDetector
from trust.policies import TrustPolicy
from trust.engine import TrustVerificationEngine
from db.repository import ApplicationRepository, reset_global_repository


# =====================================================================
# Fixture: Isolated Test Repository
# =====================================================================

@pytest.fixture
def temp_repo(tmp_path, monkeypatch):
    """Provides a fresh isolated SQLite DB for trust persistence testing."""
    db_file = str(tmp_path / "test_trust.db")
    monkeypatch.setenv("INTERNSHIP_AI_DB_PATH", db_file)
    reset_global_repository()
    repo = ApplicationRepository(db_path=db_file)
    yield repo
    reset_global_repository()


# =====================================================================
# 1. Domain Normalization & Extraction Tests
# =====================================================================

def test_domain_normalization():
    """Verify URL scheme normalization, lowercase conversion, and trailing slash removal."""
    url = "HTTPS://Careers.Cloudflare.Com/jobs/123/   "
    normalized = DomainVerifier.normalize_url(url)
    assert normalized == "https://careers.cloudflare.com/jobs/123"

    domain = DomainVerifier.extract_domain(url)
    assert domain == "careers.cloudflare.com"

    base_domain = DomainVerifier.extract_base_domain(domain)
    assert base_domain == "cloudflare.com"


def test_multi_part_tld_base_domain():
    """Verify multi-part TLDs (e.g., .co.uk, .com.au, .co.in) are parsed correctly."""
    assert DomainVerifier.extract_base_domain("jobs.bbc.co.uk") == "bbc.co.uk"
    assert DomainVerifier.extract_base_domain("careers.company.co.in") == "company.co.in"
    assert DomainVerifier.extract_base_domain("portal.firm.com.au") == "firm.com.au"


# =====================================================================
# 2. Subdomain Matching Tests
# =====================================================================

def test_subdomain_matching():
    """Verify authentic subdomains pass while lookalikes and suffix attacks fail."""
    # Authentic subdomains
    assert DomainVerifier.is_same_or_subdomain("careers.cloudflare.com", "cloudflare.com") is True
    assert DomainVerifier.is_same_or_subdomain("jobs.cloudflare.com", "cloudflare.com") is True
    assert DomainVerifier.is_same_or_subdomain("cloudflare.com", "cloudflare.com") is True

    # Suffix attack / hyphen lookalike (MUST FAIL)
    assert DomainVerifier.is_same_or_subdomain("cloudflare-jobs.com", "cloudflare.com") is False
    assert DomainVerifier.is_same_or_subdomain("notcloudflare.com", "cloudflare.com") is False
    assert DomainVerifier.is_same_or_subdomain("cloudflare.com.fakeportal.xyz", "cloudflare.com") is False


# =====================================================================
# 3. Homograph & Unicode Attack Detection
# =====================================================================

def test_homograph_attack_detection():
    """Verify IDN homograph attacks using Cyrillic lookalikes or Punycode are caught."""
    # Cyrillic 'с' (\u0441) replacing Latin 'c'
    cyrillic_domain = "\u0441loudflare.com"
    is_homo, reason = DomainVerifier.check_homograph_attack(cyrillic_domain)
    assert is_homo is True
    assert "lookalike" in reason.lower()

    # Punycode domain
    punycode_domain = "xn--loudflare-xxa.com"
    is_homo, reason = DomainVerifier.check_homograph_attack(punycode_domain)
    assert is_homo is True
    assert "punycode" in reason.lower()

    # Legitimate clean domain
    is_homo, _ = DomainVerifier.check_homograph_attack("cloudflare.com")
    assert is_homo is False


# =====================================================================
# 4. Lookalike Domain & Typosquatting Detection
# =====================================================================

def test_lookalike_domain_detection():
    """Verify typosquatting, hyphenated brand spoofing, and number substitutions are flagged."""
    known_brands = ["Cloudflare", "Google", "Amazon", "Microsoft"]

    # Hyphenated brand lookalike
    is_spoof, brand, reason = DomainVerifier.check_lookalike_domain("cloudflare-careers.com", known_brands)
    assert is_spoof is True
    assert brand == "Cloudflare"

    is_spoof, brand, reason = DomainVerifier.check_lookalike_domain("google-jobs.net", known_brands)
    assert is_spoof is True
    assert brand == "Google"

    # Number substitutions (g00gle.com, amaz0n.com)
    is_spoof, brand, reason = DomainVerifier.check_lookalike_domain("amaz0n.com", known_brands)
    assert is_spoof is True
    assert brand == "Amazon"

    # Legitimate brand domain must NOT be flagged
    is_spoof, _, _ = DomainVerifier.check_lookalike_domain("cloudflare.com", known_brands)
    assert is_spoof is False


# =====================================================================
# 5. Greenhouse Board Token Verification
# =====================================================================

def test_greenhouse_board_token_extraction():
    """Verify board token extraction from various Greenhouse URL formats."""
    url1 = "https://boards.greenhouse.io/cloudflare/jobs/881001"
    assert DomainVerifier.extract_greenhouse_board_token(url1) == "cloudflare"

    url2 = "https://boards.greenhouse.io/embed/job_app?for=cloudflare&token=881001"
    assert DomainVerifier.extract_greenhouse_board_token(url2) == "cloudflare"

    url3 = "https://boards-api.greenhouse.io/v1/boards/affirm/jobs?content=true"
    assert DomainVerifier.extract_greenhouse_board_token(url3) == "affirm"

    # Non-Greenhouse URL
    assert DomainVerifier.extract_greenhouse_board_token("https://example.com/jobs/1") is None


def test_greenhouse_board_authorization():
    """Verify authorized board tokens pass while unauthorized board tokens are flagged SUSPICIOUS."""
    verifier = CompanyVerifier()

    # Case 1: Cloudflare using authorized 'cloudflare' Greenhouse board -> VERIFIED
    res_auth = verifier.verify(
        company_name="Cloudflare",
        source_name="greenhouse",
        application_url="https://boards.greenhouse.io/cloudflare/jobs/881001",
    )
    assert res_auth.status == TrustStatus.VERIFIED
    assert res_auth.confidence >= 0.90
    assert "authorized" in res_auth.reason.lower()

    # Case 2: Claims to be 'Cloudflare', but uses unauthorized 'fakefirm' board -> SUSPICIOUS
    res_unauth = verifier.verify(
        company_name="Cloudflare",
        source_name="greenhouse",
        application_url="https://boards.greenhouse.io/fakefirm/jobs/881001",
    )
    assert res_unauth.status == TrustStatus.SUSPICIOUS
    assert "unauthorized greenhouse board" in res_unauth.reason.lower()


# =====================================================================
# 6. Company Registry Matching
# =====================================================================

def test_company_registry_name_and_aliases():
    """Verify company registry matches primary names and aliases case-insensitively."""
    registry = CompanyRegistry()

    # Primary name
    cf = registry.find_by_name("Cloudflare")
    assert cf is not None
    assert cf.canonical_slug == "cloudflare"

    # Alias with punctuation
    cf_alias = registry.find_by_name("Cloudflare, Inc.")
    assert cf_alias is not None
    assert cf_alias.canonical_slug == "cloudflare"

    # Unregistered company
    unregistered = registry.find_by_name("Unknown Boutique Studio")
    assert unregistered is None


# =====================================================================
# 7. Listing Verification & Missing Information
# =====================================================================

def test_missing_company_name_rejected():
    """Verify listing missing employer name is rejected."""
    verifier = CompanyVerifier()
    res = verifier.verify(company_name="", source_name="greenhouse")
    assert res.status == TrustStatus.REJECTED
    assert "missing" in res.reason.lower()


def test_listing_verifier_missing_url_suspicious():
    """Verify listing missing application and original URLs is flagged as suspicious."""
    listing = Internship(
        internship_id="TEST-NO-URL",
        source_name="greenhouse",
        internship_title="Software Intern",
        company_name="Acme Corp",
        description="Write code.",
        posted_at="2026-11-07T00:00:00Z",
        application_url=None,
        original_listing_url=None,
    )
    res = ListingVerifier.verify(listing)
    assert res.status == TrustStatus.SUSPICIOUS


def test_listing_verifier_insecure_scheme_rejected():
    """Verify listing with insecure/invalid scheme is rejected."""
    listing = Internship(
        internship_id="TEST-INSECURE",
        internship_title="SWE Intern",
        company_name="Acme Corp",
        description="Coding role.",
        posted_at="2026-11-07T00:00:00Z",
        application_url="ftp://acme.example.com/apply",
        original_listing_url="ftp://acme.example.com/apply",
    )
    res = ListingVerifier.verify(listing)
    assert res.status == TrustStatus.REJECTED


def test_listing_verifier_contradictory_brand():
    """Verify listing claiming to be Microsoft in title but registered under another entity is flagged."""
    listing = Internship(
        internship_id="TEST-CONTRADICTION",
        internship_title="Microsoft Software Engineering Intern",
        company_name="Random Staffing Solutions",
        description="Work for Microsoft through our staffing agency.",
        posted_at="2026-11-07T00:00:00Z",
        application_url="https://randomstaffing.example.com/apply/1",
        original_listing_url="https://randomstaffing.example.com/jobs/1",
    )
    res = ListingVerifier.verify(listing)
    assert res.status == TrustStatus.SUSPICIOUS
    assert "contradictory" in res.reason.lower()


# =====================================================================
# 8. Scam Detection (Critical vs Warning)
# =====================================================================

def test_scam_detection_registration_fee():
    """Verify mandatory fee requests are detected as critical scam indicators."""
    desc = "Welcome to the internship! Selected candidates must pay Rs 1000 registration fee before starting."
    res = ScamDetector.evaluate(title="Web Dev Intern", description=desc)
    assert res.has_critical_indicators is True
    assert res.risk_score == 1.0
    assert any("fee" in flag.lower() for flag in res.critical_indicators)


def test_scam_detection_equipment_purchase():
    """Verify requests to purchase equipment from company vendor are critical scam indicators."""
    desc = "Candidates are required to buy equipment from our vendor for $250 prior to remote onboarding."
    res = ScamDetector.evaluate(title="AI Intern", description=desc)
    assert res.has_critical_indicators is True
    assert any("equipment" in flag.lower() for flag in res.critical_indicators)


def test_scam_detection_personal_webmail_warning():
    """Verify corporate recruiting using generic Gmail address is flagged as a warning."""
    desc = "Submit your resume directly to our hiring team at acme.careers.recruiter@gmail.com."
    res = ScamDetector.evaluate(title="Python Intern", description=desc)
    assert res.has_critical_indicators is False
    assert len(res.warning_indicators) > 0
    assert any("gmail" in flag.lower() or "personal email" in flag.lower() for flag in res.warning_indicators)


def test_scam_detection_telegram_only_warning():
    """Verify 'Apply only on Telegram' is flagged as a suspicious warning."""
    desc = "We are hiring interns immediately! Apply only via Telegram: t.me/fast_hire_intern."
    res = ScamDetector.evaluate(title="AI Intern", description=desc)
    assert len(res.warning_indicators) > 0
    assert any("telegram" in flag.lower() for flag in res.warning_indicators)


def test_scam_detection_clean_listing_no_false_positives():
    """Verify legitimate corporate descriptions do not produce false positive scam flags."""
    desc = (
        "Join our engineering team as an AI intern. You will work on Python, PyTorch, and RAG pipelines. "
        "We offer competitive stipends of ₹25,000/month, comprehensive health benefits, and mentorship."
    )
    res = ScamDetector.evaluate(title="AI/ML Intern", description=desc, application_url="https://company.com/apply")
    assert res.has_critical_indicators is False
    assert len(res.warning_indicators) == 0
    assert res.risk_score == 0.0


# =====================================================================
# 9. Trust Engine Synthesis Tests (VERIFIED, UNVERIFIED, SUSPICIOUS, REJECTED)
# =====================================================================

def test_trust_engine_verified_listing():
    """Verify registered company with authorized Greenhouse board token is marked VERIFIED."""
    engine = TrustVerificationEngine()

    internship = Internship(
        internship_id="greenhouse_cloudflare_881001",
        source_name="greenhouse",
        source_listing_id="881001",
        internship_title="Machine Learning Engineer Intern",
        company_name="Cloudflare",
        description="Train deep learning models using Python and PyTorch. No fees required.",
        required_skills=["Python", "PyTorch"],
        posted_at="2026-11-07T00:00:00Z",
        application_url="https://boards.greenhouse.io/cloudflare/jobs/881001",
        original_listing_url="https://boards.greenhouse.io/cloudflare/jobs/881001",
    )

    trust = engine.verify_internship(internship)
    assert trust.verification_status == TrustStatus.VERIFIED.value
    assert trust.company_verification_status == TrustStatus.VERIFIED.value
    assert trust.listing_verification_status == TrustStatus.VERIFIED.value
    assert trust.confidence >= 0.90
    assert len(trust.risk_indicators) == 0

    # Internship instance synchronized
    assert internship.verification_status == TrustStatus.VERIFIED.value


def test_trust_engine_unverified_listing():
    """Verify unknown legitimate startup without registry entry defaults to UNVERIFIED."""
    engine = TrustVerificationEngine()

    internship = Internship(
        internship_id="mock_portal_101",
        source_name="mock_portal",
        source_listing_id="101",
        internship_title="AI Research Intern",
        company_name="Boutique AI Studio",
        description="Work on generative models. Normal interview process.",
        required_skills=["Python"],
        posted_at="2026-11-07T00:00:00Z",
        application_url="https://boutiquestudio.example.com/careers/101",
        original_listing_url="https://boutiquestudio.example.com/jobs/101",
    )

    trust = engine.verify_internship(internship)
    assert trust.verification_status == TrustStatus.UNVERIFIED.value
    assert "not registered in the verified company registry" in trust.verification_reason.lower()


def test_trust_engine_suspicious_listing_unauthorized_board():
    """Verify claimed company with unauthorized board token is marked SUSPICIOUS."""
    engine = TrustVerificationEngine()

    internship = Internship(
        internship_id="greenhouse_fakefirm_999",
        source_name="greenhouse",
        source_listing_id="999",
        internship_title="Software Intern",
        company_name="Cloudflare",  # In registry, but board token is 'scamportal'
        description="Standard coding job.",
        posted_at="2026-11-07T00:00:00Z",
        application_url="https://boards.greenhouse.io/scamportal/jobs/999",
        original_listing_url="https://boards.greenhouse.io/scamportal/jobs/999",
    )

    trust = engine.verify_internship(internship)
    assert trust.verification_status == TrustStatus.SUSPICIOUS.value
    assert "unauthorized greenhouse board" in trust.verification_reason.lower()


def test_trust_engine_rejected_listing_due_to_fee():
    """Verify listing requiring application fee is marked REJECTED."""
    engine = TrustVerificationEngine()

    internship = Internship(
        internship_id="mock_portal_scam_fee",
        source_name="mock_portal",
        source_listing_id="SCAM-1",
        internship_title="Web Development Intern",
        company_name="FastHire Corp",
        description="Applicants must transfer Rs. 1500 application fee to proceed.",
        posted_at="2026-11-07T00:00:00Z",
        application_url="https://fasthire.example.com/apply",
        original_listing_url="https://fasthire.example.com/apply",
    )

    trust = engine.verify_internship(internship)
    assert trust.verification_status == TrustStatus.REJECTED.value
    assert "critical scam indicators" in trust.verification_reason.lower()


# =====================================================================
# 10. Autonomous Application Safety Policy Tests
# =====================================================================

def test_autonomous_safety_policy():
    """Verify autonomous application safety blocks UNVERIFIED, SUSPICIOUS, and REJECTED opportunities."""
    # 1. VERIFIED can apply
    v_trust = TrustVerification(verification_status=TrustStatus.VERIFIED.value)
    allowed, msg = TrustPolicy.can_apply_autonomously(v_trust)
    assert allowed is True
    assert "eligible" in msg.lower()

    # 2. UNVERIFIED blocked from autonomous submission
    u_trust = TrustVerification(verification_status=TrustStatus.UNVERIFIED.value)
    allowed, msg = TrustPolicy.can_apply_autonomously(u_trust)
    assert allowed is False
    assert "blocked" in msg.lower()

    # 3. SUSPICIOUS blocked
    s_trust = TrustVerification(verification_status=TrustStatus.SUSPICIOUS.value)
    allowed, msg = TrustPolicy.can_apply_autonomously(s_trust)
    assert allowed is False
    assert "suspicious" in msg.lower()

    # 4. REJECTED blocked
    r_trust = TrustVerification(verification_status=TrustStatus.REJECTED.value)
    allowed, msg = TrustPolicy.can_apply_autonomously(r_trust)
    assert allowed is False
    assert "rejected" in msg.lower()


# =====================================================================
# 11. SQLite Persistence of Trust Verification Evidence
# =====================================================================

def test_sqlite_persistence_of_trust_metadata(temp_repo):
    """Verify trust verification status, explanation, and evidence persist in SQLite across restarts."""
    app_data = ApplicationData(
        application_id="APP-TRUST-TEST-001",
        internship_id="INT-VERIFIED-01",
        status="AWAITING APPROVAL",
        name="Sakshi Dethe",
        email="sakshi@example.com",
        resume="Verified resume",
        cover_letter="Verified cover letter",
        answers={"q1": "a1"},
        source_name="greenhouse",
        original_listing_url="https://boards.greenhouse.io/cloudflare/jobs/881001",
        verification_status="VERIFIED",
        verification_reason="Authenticity verified with authorized Greenhouse board token 'cloudflare'.",
        trust_evidence={"verified_by": "TrustVerificationEngine", "board_token": "cloudflare"},
    )

    temp_repo.create_application(
        app_data,
        internship_title="ML Intern at Cloudflare",
        source_name=app_data.source_name,
        original_listing_url=app_data.original_listing_url,
        verification_status=app_data.verification_status,
        verification_reason=app_data.verification_reason,
        trust_evidence=app_data.trust_evidence,
    )

    # Fetch from repository
    retrieved = temp_repo.get_application_by_id("APP-TRUST-TEST-001")
    assert retrieved is not None
    assert retrieved.verification_status == "VERIFIED"
    assert retrieved.verification_reason == "Authenticity verified with authorized Greenhouse board token 'cloudflare'."
    assert retrieved.trust_evidence.get("board_token") == "cloudflare"

    # Raw database dictionary verification
    raw = temp_repo.get_application_record_by_id("APP-TRUST-TEST-001")
    assert raw["verification_status"] == "VERIFIED"
    assert "cloudflare" in raw["trust_evidence_json"]

