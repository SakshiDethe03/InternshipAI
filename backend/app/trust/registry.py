from typing import Any, Dict, List, Optional
import re
from pydantic import BaseModel, Field


class CompanyRegistryEntry(BaseModel):
    """
    Authorized corporate identity profile within the trust verification registry.
    Ensures an employer is not declared legitimate merely because its name appears
    in an external job board listing.
    """
    company_name: str = Field(description="Primary official name of the organization.")
    canonical_slug: str = Field(description="Normalized identifier slug.")
    aliases: List[str] = Field(
        default_factory=list,
        description="Known operating names, brand variants, or abbreviations."
    )
    official_domains: List[str] = Field(
        default_factory=list,
        description="Verified corporate primary root domains (e.g. ['cloudflare.com'])."
    )
    careers_domains: List[str] = Field(
        default_factory=list,
        description="Verified careers or job portal domains/subdomains (e.g. ['careers.cloudflare.com'])."
    )
    authorized_ats: Dict[str, List[str]] = Field(
        default_factory=dict,
        description="Authorized Applicant Tracking System platforms and board tokens (e.g. {'greenhouse': ['cloudflare']})."
    )
    verified_hiring: bool = Field(
        default=True,
        description="Whether the organization is currently verified as an authentic hiring entity."
    )
    notes: Optional[str] = Field(
        default=None,
        description="Contextual background or verification audit notes."
    )


def _normalize_name_key(name: str) -> str:
    """Normalizes company names for fuzzy-safe key matching."""
    cleaned = re.sub(r"[^\w\s]", "", name.lower())
    cleaned = re.sub(r"\b(inc|llc|corp|corporation|ltd|limited|co|technologies|tech|ai|labs|solutions)\b", "", cleaned)
    return re.sub(r"\s+", "", cleaned).strip()


class CompanyRegistry:
    """
    Configurable registry of verified corporate employers.
    Matches company identities, official web domains, and authorized ATS board tokens.
    """

    def __init__(self, entries: Optional[List[CompanyRegistryEntry]] = None):
        self._entries_by_slug: Dict[str, CompanyRegistryEntry] = {}
        self._entries_by_name: Dict[str, CompanyRegistryEntry] = {}
        self._entries_by_domain: Dict[str, CompanyRegistryEntry] = {}

        # Load defaults
        self._load_baseline_entries()

        # Register custom or override entries
        if entries:
            for entry in entries:
                self.register(entry)

    def register(self, entry: CompanyRegistryEntry) -> None:
        """Registers or updates a verified company entry."""
        self._entries_by_slug[entry.canonical_slug] = entry

        # Index primary name & aliases
        self._entries_by_name[_normalize_name_key(entry.company_name)] = entry
        for alias in entry.aliases:
            self._entries_by_name[_normalize_name_key(alias)] = entry

        # Index official & careers domains
        for domain in entry.official_domains + entry.careers_domains:
            clean_dom = domain.strip().lower().removeprefix("https://").removeprefix("http://").split("/")[0]
            self._entries_by_domain[clean_dom] = entry

    def find_by_name(self, name: str) -> Optional[CompanyRegistryEntry]:
        """Finds a registered company by name or known aliases."""
        if not name:
            return None
        norm_key = _normalize_name_key(name)
        return self._entries_by_name.get(norm_key)

    def find_by_domain(self, domain: str) -> Optional[CompanyRegistryEntry]:
        """Finds a registered company matching an official or careers domain."""
        if not domain:
            return None
        clean_dom = domain.strip().lower().removeprefix("https://").removeprefix("http://").split("/")[0]
        # Direct domain match
        if clean_dom in self._entries_by_domain:
            return self._entries_by_domain[clean_dom]

        # Subdomain match (e.g., jobs.company.com matches company.com)
        parts = clean_dom.split(".")
        if len(parts) > 2:
            base_dom = ".".join(parts[-2:])
            if base_dom in self._entries_by_domain:
                return self._entries_by_domain[base_dom]
        return None

    def find_by_ats_board(self, ats_platform: str, board_token: str) -> Optional[CompanyRegistryEntry]:
        """Finds a registered company that has authorized a specific ATS board token."""
        clean_ats = ats_platform.strip().lower()
        clean_token = board_token.strip().lower()

        for entry in self._entries_by_slug.values():
            authorized_tokens = entry.authorized_ats.get(clean_ats, [])
            if any(t.lower() == clean_token for t in authorized_tokens):
                return entry
        return None

    def is_board_authorized(self, company_name: str, ats_platform: str, board_token: str) -> bool:
        """Verifies if a specific ATS board token is authorized for the given company."""
        company = self.find_by_name(company_name)
        if not company:
            return False
        clean_ats = ats_platform.strip().lower()
        clean_token = board_token.strip().lower()
        authorized_tokens = company.authorized_ats.get(clean_ats, [])
        return any(t.lower() == clean_token for t in authorized_tokens)

    def _load_baseline_entries(self) -> None:
        """Pre-populates verified technology companies for safe discovery."""
        defaults = [
            CompanyRegistryEntry(
                company_name="Cloudflare",
                canonical_slug="cloudflare",
                aliases=["Cloudflare, Inc.", "Cloudflare Inc"],
                official_domains=["cloudflare.com"],
                careers_domains=["careers.cloudflare.com"],
                authorized_ats={"greenhouse": ["cloudflare"]},
                notes="Verified Greenhouse board token 'cloudflare'.",
            ),
            CompanyRegistryEntry(
                company_name="Affirm",
                canonical_slug="affirm",
                aliases=["Affirm, Inc.", "Affirm Inc"],
                official_domains=["affirm.com"],
                careers_domains=["careers.affirm.com"],
                authorized_ats={"greenhouse": ["affirm"]},
                notes="Verified Greenhouse board token 'affirm'.",
            ),
            CompanyRegistryEntry(
                company_name="Canonical",
                canonical_slug="canonical",
                aliases=["Canonical Group Limited", "Ubuntu"],
                official_domains=["canonical.com", "ubuntu.com"],
                careers_domains=["canonical.com/careers"],
                authorized_ats={"greenhouse": ["canonical"]},
                notes="Verified Greenhouse board token 'canonical'.",
            ),
            CompanyRegistryEntry(
                company_name="GitHub",
                canonical_slug="github",
                aliases=["GitHub, Inc."],
                official_domains=["github.com"],
                careers_domains=["github.com/careers"],
                authorized_ats={"greenhouse": ["github"]},
                notes="Verified GitHub identity.",
            ),
            CompanyRegistryEntry(
                company_name="Scale AI",
                canonical_slug="scaleai",
                aliases=["Scale", "Scale AI Inc", "Scaleai"],
                official_domains=["scale.com", "scaleai.com"],
                careers_domains=["scale.com/careers"],
                authorized_ats={"greenhouse": ["scaleai"]},
                notes="Verified Greenhouse board token 'scaleai'.",
            ),
            CompanyRegistryEntry(
                company_name="Databricks",
                canonical_slug="databricks",
                aliases=["Databricks, Inc.", "Databricks Inc"],
                official_domains=["databricks.com"],
                careers_domains=["databricks.com/company/careers"],
                authorized_ats={"greenhouse": ["databricks"]},
                notes="Verified Greenhouse board token 'databricks'.",
            ),
            CompanyRegistryEntry(
                company_name="Stripe",
                canonical_slug="stripe",
                aliases=["Stripe, Inc."],
                official_domains=["stripe.com"],
                careers_domains=["stripe.com/jobs"],
                authorized_ats={"greenhouse": ["stripe"]},
                notes="Verified Greenhouse board token 'stripe'.",
            ),
            CompanyRegistryEntry(
                company_name="Google",
                canonical_slug="google",
                aliases=["Alphabet", "Google LLC"],
                official_domains=["google.com", "alphabet.com"],
                careers_domains=["careers.google.com"],
                authorized_ats={},
                notes="Proprietary Google Careers portal.",
            ),
            CompanyRegistryEntry(
                company_name="Microsoft",
                canonical_slug="microsoft",
                aliases=["Microsoft Corporation"],
                official_domains=["microsoft.com"],
                careers_domains=["careers.microsoft.com"],
                authorized_ats={},
                notes="Proprietary Microsoft Careers portal.",
            ),
        ]
        for item in defaults:
            self.register(item)

