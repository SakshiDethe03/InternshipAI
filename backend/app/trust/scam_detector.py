import re
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field

# Critical fraud indicators (Hard signals -> lead to immediate REJECTED status)
CRITICAL_SCAM_PATTERNS = [
    # 1. Mandatory application / registration fees
    (
        r"\b(?:application\s+fee|registration\s+fee|processing\s+fee|pay\s+to\s+apply|security\s+deposit|refundable\s+fee)\b",
        "Mandatory application or registration fee required to apply",
    ),
    (
        r"\b(?:send|deposit|transfer|pay)\s+(?:rs\.?|inr|usd|\$|₹)\s*\d+",
        "Direct monetary payment requested in application text",
    ),
    # 2. Payment for training or equipment
    (
        r"\b(?:pay\s+for\s+(?:training|equipment|laptop|software\s+license)|buy\s+equipment\s+from\s+our\s+vendor|mandatory\s+paid\s+training)\b",
        "Applicant required to pay for company training, hardware, or equipment",
    ),
    # 3. High-risk sensitive personal identification / financial data upfront
    (
        r"\b(?:bank\s+account\s+(?:number|details)|credit\s+card\s+number|cvv|aadhaar\s+otp|passport\s+otp)\b",
        "Demanding sensitive financial credentials or verification OTPs upfront",
    ),
    # 4. Check cashing or money transfer schemes
    (
        r"\b(?:wire\s+transfer|cashier['’]s?\s+check|crypto\s+wallet|bitcoin\s+transfer)\b",
        "Involves wire transfers, cryptocurrency deposits, or check handling",
    ),
]

# Warning indicators (Soft signals -> accumulate toward SUSPICIOUS status)
WARNING_SCAM_PATTERNS = [
    # 1. Corporate recruiting using generic free personal webmail
    (
        r"\b[a-zA-Z0-9._%+-]+@(?:gmail|yahoo|hotmail|outlook|rediffmail|aol)\.com\b",
        "Free personal email address used for formal corporate correspondence",
    ),
    # 2. Unofficial communication channels as sole application route
    (
        r"\b(?:apply\s+(?:only\s+)?(?:via|on|through)\s+telegram|contact\s+(?:us\s+)?on\s+telegram|t\.me/[a-zA-Z0-9_]+)\b",
        "Unofficial chat channel (Telegram) used as the sole application gateway",
    ),
    (
        r"\b(?:apply\s+(?:only\s+)?(?:via|on|through)\s+whatsapp|send\s+resume\s+on\s+whatsapp|wa\.me/\d+)\b",
        "Direct messaging app (WhatsApp) specified as the sole application route",
    ),
    # 3. Aggressive urgency or unrealistic claims
    (
        r"\b(?:guaranteed\s+selection|no\s+interview\s+needed|instant\s+hire|immediate\s+joining\s+bonus\s+before\s+work)\b",
        "Unrealistic employment promises (guaranteed selection without evaluation)",
    ),
]

# URL Shorteners frequently abused in phishing
URL_SHORTENER_DOMAINS = {
    "bit.ly", "tinyurl.com", "t.me", "wa.me", "cutt.ly", "is.gd", "rb.gy", "shorturl.at"
}


class ScamCheckResult(BaseModel):
    """Evaluation result detailing scam indicators and risk score."""
    has_critical_indicators: bool = Field(default=False)
    critical_indicators: List[str] = Field(default_factory=list)
    warning_indicators: List[str] = Field(default_factory=list)
    risk_score: float = Field(default=0.0, ge=0.0, le=1.0)
    details: Dict[str, Any] = Field(default_factory=dict)


class ScamDetector:
    """
    Rule-based engine detecting fraudulent career postings, monetary fee requests,
    impersonation signals, and unverified communication gateways.
    """

    @classmethod
    def evaluate(
        cls,
        title: str,
        description: str,
        application_url: Optional[str] = None,
        original_listing_url: Optional[str] = None,
        company_name: Optional[str] = None,
    ) -> ScamCheckResult:
        """
        Scans title, description, and application destination for scam signals.
        Separates high-severity fraud (critical) from suspicious patterns (warnings).
        """
        critical_flags: List[str] = []
        warning_flags: List[str] = []

        combined_text = f"{title}\n{description}".lower()

        # 1. Critical Pattern Matching
        for pattern, reason in CRITICAL_SCAM_PATTERNS:
            if re.search(pattern, combined_text, re.IGNORECASE):
                critical_flags.append(reason)

        # 2. Warning Pattern Matching
        for pattern, reason in WARNING_SCAM_PATTERNS:
            if re.search(pattern, combined_text, re.IGNORECASE):
                # Contextual check: if company is a verified micro-startup or small entity,
                # free email is still a warning, but not confirmed fraud.
                warning_flags.append(reason)

        # 3. Application URL Destination Checks
        urls_to_check = [u for u in [application_url, original_listing_url] if u]
        for url in urls_to_check:
            url_clean = url.lower()
            # Check URL shorteners
            if any(shortener in url_clean for shortener in URL_SHORTENER_DOMAINS):
                warning_flags.append(f"Application destination uses a URL shortener: {url}")

            # Check suspicious TLDs
            if any(url_clean.startswith(f"http://") or f"{tld}/" in url_clean or url_clean.endswith(tld) for tld in [".xyz", ".top", ".tk", ".buzz"]):
                warning_flags.append(f"Application destination uses a suspicious top-level domain: {url}")

        # Compute numerical risk score
        risk_score = 0.0
        if critical_flags:
            risk_score = 1.0  # Immediate high risk
        elif warning_flags:
            # Each warning accumulates 0.35 risk
            risk_score = min(0.9, len(warning_flags) * 0.35)

        has_critical = len(critical_flags) > 0

        return ScamCheckResult(
            has_critical_indicators=has_critical,
            critical_indicators=critical_flags,
            warning_indicators=warning_flags,
            risk_score=risk_score,
            details={
                "critical_count": len(critical_flags),
                "warning_count": len(warning_flags),
            },
        )

