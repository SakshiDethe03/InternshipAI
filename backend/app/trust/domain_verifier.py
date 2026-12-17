import re
import unicodedata
from urllib.parse import urlparse, parse_qs
from typing import Dict, List, Optional, Tuple

# Common top-level domains and known multi-part suffixes
MULTI_PART_TLDS = {
    "co.uk", "org.uk", "gov.uk", "ac.uk",
    "com.au", "net.au", "org.au",
    "co.in", "net.in", "org.in", "gov.in",
    "co.jp", "ne.jp", "ac.jp",
    "com.br", "com.mx", "co.za",
}

# Known legitimate ATS platforms and their verified hosting domains
KNOWN_ATS_DOMAINS = {
    "greenhouse": [
        "boards.greenhouse.io",
        "boards-api.greenhouse.io",
        "job-boards.greenhouse.io",
    ],
    "lever": [
        "jobs.lever.co",
    ],
    "ashby": [
        "jobs.ashbyhq.com",
    ],
    "workday": [
        "myworkdayjobs.com",
    ],
}

# Suspicious TLDs frequently abused in career scams
SUSPICIOUS_TLDS = {
    ".xyz", ".top", ".tk", ".click", ".buzz", ".loan", ".work", ".cf", ".ga", ".ml"
}

# Common lookalike / spoofing keywords
SPOOFING_KEYWORDS = [
    "careers", "jobs", "hiring", "recruiting", "interview", "portal", "work", "apply"
]

# Characters frequently used in IDN homograph impersonations (e.g., Cyrillic 'а', 'е', 'о', 'р', 'с')
CYRILLIC_LOOKALIKES = {
    "\u0430": "a", "\u0441": "c", "\u0435": "e", "\u043e": "o",
    "\u0440": "p", "\u0455": "s", "\u0445": "x", "\u0443": "y",
    "\u0456": "i", "\u0458": "j",
}


class DomainVerifier:
    """
    Evaluates web domains for authenticity, subdomain legitimacy,
    homograph attacks, and lookalike domain impersonation.
    """

    @staticmethod
    def normalize_url(url: Optional[str]) -> str:
        """Standardizes a URL string (strips trailing slashes, enforces lowercase scheme/host)."""
        if not url or not str(url).strip():
            return ""
        clean = url.strip()
        if not clean.lower().startswith(("http://", "https://")):
            clean = f"https://{clean}"
        parsed = urlparse(clean)
        scheme = parsed.scheme.lower()
        netloc = parsed.netloc.lower()
        path = parsed.path.rstrip("/")
        normalized = f"{scheme}://{netloc}{path}"
        if parsed.query:
            normalized = f"{normalized}?{parsed.query}"
        return normalized

    @classmethod
    def extract_domain(cls, url_or_domain: Optional[str]) -> str:
        """Extracts the clean, lowercase hostname from a URL or raw domain string."""
        if not url_or_domain:
            return ""
        clean = url_or_domain.strip().lower()
        if not clean.startswith(("http://", "https://")):
            clean = f"https://{clean}"
        parsed = urlparse(clean)
        host = parsed.netloc or parsed.path
        # Strip port if present
        return host.split(":")[0].strip()

    @classmethod
    def extract_base_domain(cls, domain: str) -> str:
        """
        Extracts the registrable base domain (e.g., 'careers.cloudflare.com' -> 'cloudflare.com',
        'jobs.bbc.co.uk' -> 'bbc.co.uk').
        """
        clean = cls.extract_domain(domain)
        parts = clean.split(".")
        if len(parts) <= 2:
            return clean

        # Check for multi-part TLD (e.g. .co.uk)
        last_two = ".".join(parts[-2:])
        if last_two in MULTI_PART_TLDS and len(parts) >= 3:
            return ".".join(parts[-3:])

        return ".".join(parts[-2:])

    @classmethod
    def is_same_or_subdomain(cls, candidate_domain: str, trusted_parent: str) -> bool:
        """
        Verifies whether candidate_domain is equal to or an authentic subdomain of trusted_parent.
        e.g., 'careers.cloudflare.com' of 'cloudflare.com' -> True.
        'cloudflare-jobs.com' of 'cloudflare.com' -> False.
        """
        cand = cls.extract_domain(candidate_domain)
        parent = cls.extract_domain(trusted_parent)
        if not cand or not parent:
            return False

        if cand == parent:
            return True

        return cand.endswith(f".{parent}")

    @classmethod
    def check_homograph_attack(cls, domain_or_url: str) -> Tuple[bool, str]:
        """
        Detects Internationalized Domain Name (IDN) homograph attacks where non-Latin
        characters (like Cyrillic 'а') impersonate Latin characters in legitimate brands.
        """
        host = cls.extract_domain(domain_or_url)
        if not host:
            return False, ""

        # Check for Punycode representation (e.g. xn--)
        if "xn--" in host:
            return True, f"Domain '{host}' uses Punycode encoding, a high-risk indicator for homograph spoofing."

        # Check for lookalike Cyrillic characters mixed with Latin
        has_lookalike = False
        suspicious_chars = []
        for char in host:
            if char in CYRILLIC_LOOKALIKES:
                has_lookalike = True
                suspicious_chars.append(char)

        if has_lookalike:
            return True, f"Domain '{host}' contains Unicode lookalike characters ({suspicious_chars}) impersonating Latin text."

        return False, ""

    @classmethod
    def check_lookalike_domain(
        cls, candidate_domain: str, known_brand_names: List[str]
    ) -> Tuple[bool, Optional[str], str]:
        """
        Detects typosquatting, hyphenated domain impersonation, and brand spoofing.
        e.g. 'cloudflare-jobs.com' or 'google-careers-portal.com' claiming to be official.
        """
        cand_base = cls.extract_base_domain(candidate_domain)

        for brand in known_brand_names:
            brand_clean = brand.strip().lower()
            if not brand_clean or len(brand_clean) < 3:
                continue

            # If it IS the legitimate brand domain (e.g. cloudflare.com), it's not a lookalike!
            if cand_base == f"{brand_clean}.com" or cand_base.startswith(f"{brand_clean}."):
                continue

            # 1. Hyphenated brand spoofing: e.g. cloudflare-careers.com, google-jobs.net
            for kw in SPOOFING_KEYWORDS:
                pattern_1 = f"{brand_clean}-{kw}"
                pattern_2 = f"{kw}-{brand_clean}"
                if pattern_1 in cand_base or pattern_2 in cand_base:
                    return (
                        True,
                        brand,
                        f"Domain '{cand_base}' is an unauthorized lookalike combining brand '{brand}' with career keywords.",
                    )

            # 2. Number substitutions: g00gle.com, amaz0n.com
            substituted_brand = (
                brand_clean.replace("o", "0")
                .replace("l", "1")
                .replace("e", "3")
                .replace("i", "1")
            )
            if substituted_brand != brand_clean and substituted_brand in cand_base:
                return (
                    True,
                    brand,
                    f"Domain '{cand_base}' uses character substitution mimicking brand '{brand}'.",
                )

        return False, None, ""

    @classmethod
    def is_known_ats_domain(cls, domain_or_url: str) -> Optional[str]:
        """Returns the ATS platform name if domain is a known legitimate ATS provider."""
        domain = cls.extract_domain(domain_or_url)
        for platform, ats_hosts in KNOWN_ATS_DOMAINS.items():
            for ats_host in ats_hosts:
                if domain == ats_host or domain.endswith(f".{ats_host}"):
                    return platform
        return None

    @classmethod
    def extract_greenhouse_board_token(cls, url: str) -> Optional[str]:
        """
        Extracts the company board token from a Greenhouse application or listing URL.
        Formats:
        - https://boards.greenhouse.io/{board_token}/jobs/{id}
        - https://boards.greenhouse.io/embed/job_app?for={board_token}&token={id}
        - https://boards-api.greenhouse.io/v1/boards/{board_token}/jobs/...
        """
        if not url:
            return None
        parsed = urlparse(url)
        host = parsed.netloc.lower()

        if not any(gh in host for gh in ["greenhouse.io"]):
            return None

        # Format 1: Query parameter ?for=board_token
        query_params = parse_qs(parsed.query)
        if "for" in query_params and query_params["for"]:
            return query_params["for"][0].strip().lower()

        # Format 2: Path segment: /v1/boards/{board_token}/... or /{board_token}/jobs/...
        path_parts = [p for p in parsed.path.split("/") if p]
        if not path_parts:
            return None

        if path_parts[0] == "v1" and len(path_parts) >= 3 and path_parts[1] == "boards":
            return path_parts[2].strip().lower()

        if path_parts[0] not in ["embed", "v1", "api"]:
            return path_parts[0].strip().lower()

        return None

    @classmethod
    def extract_lever_company_slug(cls, url: str) -> Optional[str]:
        """Extracts company slug from https://jobs.lever.co/{company_slug}/..."""
        if not url:
            return None
        parsed = urlparse(url)
        host = parsed.netloc.lower()
        if "lever.co" not in host:
            return None
        path_parts = [p for p in parsed.path.split("/") if p]
        if not path_parts:
            return None
        if host == "api.lever.co" and len(path_parts) >= 3 and path_parts[0] == "v0":
            return path_parts[2].strip().lower()
        return path_parts[0].strip().lower()

    @classmethod
    def extract_ashby_board_name(cls, url: str) -> Optional[str]:
        """Extracts job board name from https://jobs.ashbyhq.com/{board_name}/..."""
        if not url:
            return None
        parsed = urlparse(url)
        host = parsed.netloc.lower()
        if "ashbyhq.com" not in host:
            return None
        path_parts = [p for p in parsed.path.split("/") if p]
        if not path_parts:
            return None
        if host == "api.ashbyhq.com" and len(path_parts) >= 3 and path_parts[0] == "posting-api":
            return path_parts[2].strip().lower()
        return path_parts[0].strip().lower()

    @classmethod
    def extract_ats_board(cls, url: str, source_hint: str = "") -> Tuple[Optional[str], Optional[str]]:
        """Uniformly extracts (ats_platform, board_token) for Greenhouse, Lever, or Ashby."""
        hint = (source_hint or "").strip().lower()
        lowered_url = (url or "").lower()

        if hint == "greenhouse" or "greenhouse.io" in lowered_url:
            return "greenhouse", cls.extract_greenhouse_board_token(url)
        if hint == "lever" or "lever.co" in lowered_url:
            return "lever", cls.extract_lever_company_slug(url)
        if hint == "ashby" or "ashbyhq.com" in lowered_url:
            return "ashby", cls.extract_ashby_board_name(url)
        return None, None
