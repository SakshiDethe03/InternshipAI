/**
 * InternshipAI - Candidate Opportunity Dashboard JavaScript
 * Handles real-time API communication, filtering, modals, and HITL actions.
 */

// Global Dashboard State
const state = {
  stats: {},
  internships: [],
  applications: [],
  activeTab: "discoveryTab",
  selectedInternship: null,
  selectedApplication: null,
  candidateEmail: "sakshi@example.com",
};

// DOM Element Selectors
const elements = {
  // Stats
  statTotal: document.getElementById("statTotal"),
  statVerified: document.getElementById("statVerified"),
  statUnverified: document.getElementById("statUnverified"),
  statBlocked: document.getElementById("statBlocked"),
  statDrafted: document.getElementById("statDrafted"),
  statSubmitted: document.getElementById("statSubmitted"),
  discoveryCountBadge: document.getElementById("discoveryCountBadge"),
  trackingCountBadge: document.getElementById("trackingCountBadge"),

  // Filters & Search
  searchInput: document.getElementById("searchInput"),
  trustFilter: document.getElementById("trustFilter"),
  workModeFilter: document.getElementById("workModeFilter"),
  sourceFilter: document.getElementById("sourceFilter"),
  eligibilityFilter: document.getElementById("eligibilityFilter"),
  resetFiltersBtn: document.getElementById("resetFiltersBtn"),
  syncBtn: document.getElementById("syncBtn"),
  refreshAppsBtn: document.getElementById("refreshAppsBtn"),

  // Containers
  internshipsContainer: document.getElementById("internshipsContainer"),
  applicationsTableBody: document.getElementById("applicationsTableBody"),
  toast: document.getElementById("toast"),

  // Tabs
  tabButtons: document.querySelectorAll(".tab-btn"),
  tabContents: document.querySelectorAll(".tab-content"),

  // Details Modal Elements
  detailsModal: document.getElementById("detailsModal"),
  closeDetailsModalBtn: document.getElementById("closeDetailsModalBtn"),
  modalCloseActionBtn: document.getElementById("modalCloseActionBtn"),
  modalSource: document.getElementById("modalSource"),
  modalTitle: document.getElementById("modalTitle"),
  modalCompany: document.getElementById("modalCompany"),
  modalTrustBanner: document.getElementById("modalTrustBanner"),
  modalTrustStatus: document.getElementById("modalTrustStatus"),
  modalTrustConfidence: document.getElementById("modalTrustConfidence"),
  modalTrustReason: document.getElementById("modalTrustReason"),
  modalVerifiedDomains: document.getElementById("modalVerifiedDomains"),
  modalRiskIndicators: document.getElementById("modalRiskIndicators"),
  modalEvidenceJson: document.getElementById("modalEvidenceJson"),
  modalLocation: document.getElementById("modalLocation"),
  modalWorkMode: document.getElementById("modalWorkMode"),
  modalStipend: document.getElementById("modalStipend"),
  modalDuration: document.getElementById("modalDuration"),
  modalDeadline: document.getElementById("modalDeadline"),
  modalScorePill: document.getElementById("modalScorePill"),
  modalEligibilityStatus: document.getElementById("modalEligibilityStatus"),
  modalEligibilityReason: document.getElementById("modalEligibilityReason"),
  modalDescription: document.getElementById("modalDescription"),
  modalSkills: document.getElementById("modalSkills"),
  modalCriteria: document.getElementById("modalCriteria"),
  modalOriginalLink: document.getElementById("modalOriginalLink"),
  modalApplyLink: document.getElementById("modalApplyLink"),
  modalFooterActions: document.getElementById("modalFooterActions"),

  // Draft Modal Elements
  draftModal: document.getElementById("draftModal"),
  closeDraftModalBtn: document.getElementById("closeDraftModalBtn"),
  closeDraftFooterBtn: document.getElementById("closeDraftFooterBtn"),
  draftAppId: document.getElementById("draftAppId"),
  draftRoleTitle: document.getElementById("draftRoleTitle"),
  draftCandidateInfo: document.getElementById("draftCandidateInfo"),
  draftTrustStatus: document.getElementById("draftTrustStatus"),
  draftStatus: document.getElementById("draftStatus"),
  draftTrustReason: document.getElementById("draftTrustReason"),
  draftCoverLetter: document.getElementById("draftCoverLetter"),
  draftAnswers: document.getElementById("draftAnswers"),
  draftAnswersSection: document.getElementById("draftAnswersSection"),
  draftActionButtons: document.getElementById("draftActionButtons"),
};

// ============================================================================
// Notification / Toast Feedback
// ============================================================================

function showToast(message, isError = false) {
  if (!elements.toast) return;
  elements.toast.textContent = (isError ? "⚠️ " : "✅ ") + message;
  elements.toast.style.background = isError ? "var(--danger)" : "var(--neutral-900)";
  elements.toast.classList.remove("hidden");

  setTimeout(() => {
    elements.toast.classList.add("hidden");
  }, 4000);
}

// ============================================================================
// API Calls
// ============================================================================

async function fetchStats() {
  try {
    const res = await fetch("/api/dashboard/stats");
    if (!res.ok) throw new Error("Failed to fetch stats");
    const data = await res.json();
    state.stats = data;
    renderStats();
  } catch (err) {
    console.error("Error loading stats:", err);
  }
}

async function fetchInternships() {
  try {
    const params = new URLSearchParams();
    if (elements.searchInput.value.trim()) {
      params.append("search", elements.searchInput.value.trim());
    }
    if (elements.trustFilter.value) {
      params.append("status", elements.trustFilter.value);
    }
    if (elements.workModeFilter.value) {
      params.append("work_mode", elements.workModeFilter.value);
    }
    if (elements.sourceFilter.value) {
      params.append("source", elements.sourceFilter.value);
    }
    if (elements.eligibilityFilter.value) {
      params.append("eligibility", elements.eligibilityFilter.value);
    }

    const res = await fetch(`/api/internships?${params.toString()}`);
    if (!res.ok) throw new Error("Failed to fetch internships");
    const data = await res.json();
    state.internships = data;
    renderInternships();
  } catch (err) {
    console.error("Error loading internships:", err);
    elements.internshipsContainer.innerHTML = `
      <div class="empty-state">
        <div class="empty-icon">⚠️</div>
        <div class="empty-title">Failed to load opportunities</div>
        <div class="empty-subtitle">Check backend connection and retry.</div>
      </div>
    `;
  }
}

async function fetchApplications() {
  try {
    const res = await fetch("/api/applications");
    if (!res.ok) throw new Error("Failed to fetch applications");
    const data = await res.json();
    state.applications = data;
    renderApplications();
  } catch (err) {
    console.error("Error loading applications:", err);
  }
}

async function syncOpportunities() {
  if (elements.syncBtn.disabled) return;
  const originalHtml = elements.syncBtn.innerHTML;
  elements.syncBtn.disabled = true;
  elements.syncBtn.innerHTML = `<span class="icon">⏳</span> Syncing...`;

  try {
    const res = await fetch("/api/internships/sync", { method: "POST" });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || "Sync failed");

    showToast(data.message || `Successfully synced ${data.count} opportunities!`);
    await Promise.all([fetchStats(), fetchInternships(), fetchApplications()]);
  } catch (err) {
    showToast(err.message || "Failed to synchronize opportunities", true);
  } finally {
    elements.syncBtn.disabled = false;
    elements.syncBtn.innerHTML = originalHtml;
  }
}

// ============================================================================
// Render Functions
// ============================================================================

function renderStats() {
  const s = state.stats;
  elements.statTotal.textContent = s.total_internships ?? 0;
  elements.statVerified.textContent = s.verified_opportunities ?? 0;
  elements.statUnverified.textContent = s.unverified_opportunities ?? 0;
  elements.statBlocked.textContent = s.suspicious_rejected_opportunities ?? 0;
  elements.statDrafted.textContent = s.applications_drafted ?? 0;
  elements.statSubmitted.textContent = s.applications_submitted ?? 0;
}

function getTrustBadge(status) {
  const st = (status || "UNVERIFIED").toUpperCase();
  if (st === "VERIFIED") {
    return `<span class="badge badge-verified">🛡️ VERIFIED</span>`;
  } else if (st === "UNVERIFIED") {
    return `<span class="badge badge-unverified">⚠️ UNVERIFIED</span>`;
  } else if (st === "SUSPICIOUS") {
    return `<span class="badge badge-suspicious">🚫 SUSPICIOUS</span>`;
  } else if (st === "REJECTED") {
    return `<span class="badge badge-rejected">⛔ REJECTED</span>`;
  }
  return `<span class="badge badge-pending">${st}</span>`;
}

function getEligibilityBadge(status) {
  const st = (status || "PENDING").toUpperCase();
  if (st === "ELIGIBLE") {
    return `<span class="badge badge-eligible">✓ ELIGIBLE</span>`;
  } else if (st === "INELIGIBLE") {
    return `<span class="badge badge-ineligible">✕ INELIGIBLE</span>`;
  }
  return `<span class="badge badge-pending">PENDING</span>`;
}

function getApplicationBadge(status) {
  const st = (status || "DRAFT").toUpperCase();
  if (st === "SUBMITTED") {
    return `<span class="app-badge app-badge-submitted">SUBMITTED</span>`;
  } else if (st === "APPROVED") {
    return `<span class="app-badge app-badge-approved">APPROVED</span>`;
  } else if (st === "REJECTED") {
    return `<span class="app-badge app-badge-rejected">REJECTED</span>`;
  } else if (st === "BLOCKED_UNSAFE") {
    return `<span class="app-badge app-badge-blocked">BLOCKED UNSAFE</span>`;
  }
  return `<span class="app-badge app-badge-draft">${st}</span>`;
}

function renderInternships() {
  const items = state.internships;
  elements.discoveryCountBadge.textContent = items.length;

  if (items.length === 0) {
    elements.internshipsContainer.innerHTML = `
      <div class="empty-state">
        <div class="empty-icon">🔍</div>
        <div class="empty-title">No opportunities found</div>
        <div class="empty-subtitle">Try adjusting your filters or click "Sync Opportunities" to discover listings.</div>
      </div>
    `;
    return;
  }

  elements.internshipsContainer.innerHTML = items.map((item) => {
    const matchScore = item.match_score !== null && item.match_score !== undefined
      ? Math.round(item.match_score)
      : null;
    const skillsList = Array.isArray(item.required_skills) ? item.required_skills : [];
    const skillsPreview = skillsList.slice(0, 4);

    return `
      <div class="internship-card" data-id="${item.internship_id}">
        <div class="card-top">
          <div class="company-title-wrap">
            <div class="card-company">
              <span>${escapeHtml(item.company_name)}</span>
              <span class="card-source-tag">${escapeHtml(item.source_name)}</span>
            </div>
            <h3 class="card-title">${escapeHtml(item.internship_title)}</h3>
          </div>
          <div>
            ${getTrustBadge(item.verification_status)}
          </div>
        </div>

        <div class="card-meta-row">
          <span class="card-meta-item">📍 ${escapeHtml(item.location || "Remote")}</span>
          <span class="card-meta-item">💼 ${escapeHtml(item.work_mode || "Remote")}</span>
          ${item.stipend ? `<span class="card-meta-item">💰 ${escapeHtml(item.stipend)}</span>` : ""}
          <span class="card-meta-item">${getEligibilityBadge(item.eligibility_status)}</span>
        </div>

        ${matchScore !== null ? `
          <div class="card-match-section">
            <div class="match-header">
              <span>Candidate Match</span>
              <span><strong>${matchScore}%</strong></span>
            </div>
            <div class="match-bar-bg">
              <div class="match-bar-fill" style="width: ${Math.min(100, matchScore)}%;"></div>
            </div>
          </div>
        ` : ""}

        <div class="skills-preview">
          ${skillsPreview.map(s => `<span class="skill-tag">${escapeHtml(s)}</span>`).join("")}
          ${skillsList.length > 4 ? `<span class="skill-tag">+${skillsList.length - 4} more</span>` : ""}
        </div>

        <div class="card-footer">
          <span class="posted-date">Posted: ${formatDate(item.posted_at)}</span>
          <button class="btn btn-secondary btn-sm view-details-btn" data-id="${item.internship_id}">
            View Details →
          </button>
        </div>
      </div>
    `;
  }).join("");

  // Attach click listeners to cards
  elements.internshipsContainer.querySelectorAll(".view-details-btn").forEach(btn => {
    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      openDetailsModal(btn.dataset.id);
    });
  });

  elements.internshipsContainer.querySelectorAll(".internship-card").forEach(card => {
    card.addEventListener("click", () => {
      openDetailsModal(card.dataset.id);
    });
  });
}

function renderApplications() {
  const apps = state.applications;
  elements.trackingCountBadge.textContent = apps.length;

  if (apps.length === 0) {
    elements.applicationsTableBody.innerHTML = `
      <tr>
        <td colspan="8" class="text-center empty-cell" style="padding: 2.5rem;">
          <div style="font-size: 1.5rem; margin-bottom: 0.5rem;">📭</div>
          <div style="font-weight: 600; color: var(--neutral-700);">No applications recorded yet</div>
          <div style="font-size: 0.8rem; color: var(--neutral-500);">
            Discovered opportunities will appear here once drafted or submitted.
          </div>
        </td>
      </tr>
    `;
    return;
  }

  elements.applicationsTableBody.innerHTML = apps.map((app) => {
    return `
      <tr>
        <td><span class="app-id-cell">${escapeHtml(app.application_id)}</span></td>
        <td><strong>${escapeHtml(app.company_name)}</strong></td>
        <td>${escapeHtml(app.internship_title)}</td>
        <td>${getTrustBadge(app.verification_status)}</td>
        <td>${getApplicationBadge(app.application_status)}</td>
        <td>${formatDate(app.created_at)}</td>
        <td>${app.submitted_at ? formatDate(app.submitted_at) : "—"}</td>
        <td>
          <button class="btn btn-secondary btn-sm view-draft-btn" data-id="${app.application_id}">
            View Draft
          </button>
        </td>
      </tr>
    `;
  }).join("");

  elements.applicationsTableBody.querySelectorAll(".view-draft-btn").forEach(btn => {
    btn.addEventListener("click", () => {
      openDraftModal(btn.dataset.id);
    });
  });
}

// ============================================================================
// Modal Handlers
// ============================================================================

async function openDetailsModal(internshipId) {
  try {
    const res = await fetch(`/api/internships/${internshipId}`);
    if (!res.ok) throw new Error("Could not load internship details.");
    const item = await res.json();
    state.selectedInternship = item;

    elements.modalSource.textContent = item.source_name || "Source";
    elements.modalTitle.textContent = item.internship_title;
    elements.modalCompany.textContent = item.company_name;

    // Trust Banner
    const vStatus = (item.verification_status || "UNVERIFIED").toUpperCase();
    elements.modalTrustStatus.textContent = vStatus;
    elements.modalTrustStatus.className = `trust-status-badge badge-${vStatus.toLowerCase()}`;
    elements.modalTrustConfidence.textContent = `Confidence: ${(item.confidence * 100).toFixed(0)}%`;
    elements.modalTrustReason.textContent = item.verification_reason || "Pending trust evaluation.";

    // Verified Domains
    const domains = Array.isArray(item.verified_domains) && item.verified_domains.length
      ? item.verified_domains.map(d => `<span class="skill-tag">${escapeHtml(d)}</span>`).join(" ")
      : '<span class="text-neutral-500">None detected</span>';
    elements.modalVerifiedDomains.innerHTML = domains;

    // Risk Indicators
    const risks = Array.isArray(item.risk_indicators) && item.risk_indicators.length
      ? item.risk_indicators.map(r => `<span class="risk-tag">⚠️ ${escapeHtml(r)}</span>`).join("")
      : '<span class="text-neutral-500">None detected</span>';
    elements.modalRiskIndicators.innerHTML = risks;

    // Evidence JSON
    elements.modalEvidenceJson.textContent = JSON.stringify(item.trust_evidence || {}, null, 2);

    // Meta details
    elements.modalLocation.textContent = item.location || "Remote";
    elements.modalWorkMode.textContent = item.work_mode || "Remote";
    elements.modalStipend.textContent = item.stipend || "Unspecified";
    elements.modalDuration.textContent = item.duration || "Standard";
    elements.modalDeadline.textContent = item.application_deadline ? formatDate(item.application_deadline) : "Rolling";

    // Candidate Evaluation
    const mScore = item.match_score !== null && item.match_score !== undefined
      ? Math.round(item.match_score)
      : null;
    elements.modalScorePill.textContent = mScore !== null ? `Match Score: ${mScore}%` : "Not Scored";
    elements.modalEligibilityStatus.textContent = item.eligibility_status || "PENDING";
    elements.modalEligibilityReason.textContent = item.eligibility_reason || item.match_reason || "Evaluated by InternshipAI Agent.";

    // Description & Skills
    elements.modalDescription.textContent = item.description || "No full description provided.";
    const skills = Array.isArray(item.required_skills) ? item.required_skills : [];
    elements.modalSkills.innerHTML = skills.length
      ? skills.map(s => `<span class="skill-tag">${escapeHtml(s)}</span>`).join("")
      : "<span>No required skills listed</span>";

    // Criteria
    const criteria = Array.isArray(item.eligibility_criteria) ? item.eligibility_criteria : [];
    if (criteria.length) {
      document.getElementById("modalCriteriaSection").style.display = "block";
      elements.modalCriteria.innerHTML = criteria.map(c => `<li>${escapeHtml(c)}</li>`).join("");
    } else {
      document.getElementById("modalCriteriaSection").style.display = "none";
    }

    // Links
    if (item.original_listing_url) {
      elements.modalOriginalLink.href = item.original_listing_url;
      elements.modalOriginalLink.style.display = "inline-flex";
    } else {
      elements.modalOriginalLink.style.display = "none";
    }

    if (item.application_url) {
      elements.modalApplyLink.href = item.application_url;
      elements.modalApplyLink.style.display = "inline-flex";
    } else {
      elements.modalApplyLink.style.display = "none";
    }

    // Dynamic Actions in Details Modal
    if (vStatus === "SUSPICIOUS" || vStatus === "REJECTED") {
      elements.modalFooterActions.innerHTML = `
        <span class="badge badge-rejected" style="font-size: 0.8rem; padding: 0.45rem 0.85rem;">
          🚫 Application Blocked by Trust Safety Policy
        </span>
      `;
    } else {
      elements.modalFooterActions.innerHTML = `
        <button class="btn btn-secondary" onclick="closeDetailsModal()">Close</button>
      `;
    }

    elements.detailsModal.classList.remove("hidden");
  } catch (err) {
    showToast(err.message, true);
  }
}

function closeDetailsModal() {
  elements.detailsModal.classList.add("hidden");
  state.selectedInternship = null;
}

async function openDraftModal(applicationId) {
  try {
    const res = await fetch(`/api/applications/${applicationId}`);
    if (!res.ok) throw new Error("Could not load application draft.");
    const app = await res.json();
    state.selectedApplication = app;

    elements.draftAppId.textContent = app.application_id;
    elements.draftRoleTitle.textContent = `${app.internship_title} at ${app.company_name}`;
    elements.draftCandidateInfo.textContent = `Candidate: ${app.candidate_name} (${app.candidate_email})`;

    const vStatus = (app.verification_status || "UNVERIFIED").toUpperCase();
    elements.draftTrustStatus.textContent = vStatus;
    elements.draftTrustStatus.className = `trust-status-badge badge-${vStatus.toLowerCase()}`;
    elements.draftStatus.textContent = app.application_status;
    elements.draftTrustReason.textContent = app.verification_reason || "Trust verification check complete.";

    elements.draftCoverLetter.textContent = app.cover_letter || "No cover letter generated.";

    // Answers
    const answers = app.answers && Object.keys(app.answers).length ? app.answers : null;
    if (answers) {
      elements.draftAnswersSection.style.display = "block";
      elements.draftAnswers.innerHTML = Object.entries(answers).map(([q, a]) => `
        <div class="answer-item">
          <div class="answer-question">Q: ${escapeHtml(q)}</div>
          <div class="answer-text">A: ${escapeHtml(a)}</div>
        </div>
      `).join("");
    } else {
      elements.draftAnswersSection.style.display = "none";
    }

    // Dynamic Action Buttons
    const appStatus = (app.application_status || "DRAFT").toUpperCase();
    let buttonsHtml = "";

    if (vStatus === "SUSPICIOUS" || vStatus === "REJECTED") {
      buttonsHtml = `
        <span class="badge badge-rejected" style="padding: 0.5rem 1rem;">
          🚫 Submissions Blocked for ${vStatus} Opportunity
        </span>
      `;
    } else if (appStatus === "SUBMITTED") {
      buttonsHtml = `
        <span class="badge badge-verified" style="padding: 0.5rem 1rem;">
          ✓ Submitted on ${formatDate(app.submitted_at)}
        </span>
      `;
    } else if (appStatus === "APPROVED") {
      buttonsHtml = `
        <button class="btn btn-primary" onclick="submitApplication('${app.application_id}')">
          🚀 Submit Application Now
        </button>
      `;
    } else if (appStatus === "REJECTED") {
      buttonsHtml = `
        <span class="badge badge-pending" style="padding: 0.5rem 1rem;">
          Candidate Declined Application
        </span>
      `;
    } else {
      // DRAFT or AWAITING APPROVAL
      buttonsHtml = `
        <button class="btn btn-danger" onclick="rejectApplication('${app.application_id}')">
          ✕ Reject
        </button>
        <button class="btn btn-success" onclick="approveApplication('${app.application_id}')">
          ✓ Approve (HITL)
        </button>
      `;
    }

    elements.draftActionButtons.innerHTML = buttonsHtml;
    elements.draftModal.classList.remove("hidden");
  } catch (err) {
    showToast(err.message, true);
  }
}

function closeDraftModal() {
  elements.draftModal.classList.add("hidden");
  state.selectedApplication = null;
}

// ============================================================================
// Actions: Approve, Reject, Submit
// ============================================================================

async function approveApplication(appId) {
  try {
    const res = await fetch(`/api/applications/${appId}/approve`, { method: "POST" });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || "Approval failed.");

    showToast("Application approved! You may now submit it.");
    await Promise.all([fetchStats(), fetchApplications()]);
    openDraftModal(appId); // Refresh modal view
  } catch (err) {
    showToast(err.message, true);
  }
}

async function rejectApplication(appId) {
  try {
    const res = await fetch(`/api/applications/${appId}/reject`, { method: "POST" });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || "Rejection failed.");

    showToast("Application marked as REJECTED.");
    await Promise.all([fetchStats(), fetchApplications()]);
    closeDraftModal();
  } catch (err) {
    showToast(err.message, true);
  }
}

async function submitApplication(appId) {
  try {
    const res = await fetch(`/api/applications/${appId}/submit`, { method: "POST" });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || "Submission failed.");

    showToast("🚀 Application successfully submitted!");
    await Promise.all([fetchStats(), fetchApplications()]);
    openDraftModal(appId); // Refresh modal view
  } catch (err) {
    showToast(err.message, true);
  }
}

// ============================================================================
// Utility Functions
// ============================================================================

function escapeHtml(str) {
  if (!str) return "";
  return String(str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#039;");
}

function formatDate(dateStr) {
  if (!dateStr) return "N/A";
  try {
    const d = new Date(dateStr);
    if (isNaN(d.getTime())) return dateStr;
    return d.toLocaleDateString(undefined, {
      month: "short",
      day: "numeric",
      year: "numeric",
    });
  } catch {
    return dateStr;
  }
}

// ============================================================================
// Initialization & Event Listeners
// ============================================================================

function setupEventListeners() {
  // Tabs
  elements.tabButtons.forEach(btn => {
    btn.addEventListener("click", () => {
      elements.tabButtons.forEach(b => b.classList.remove("active"));
      elements.tabContents.forEach(c => c.classList.remove("active"));

      btn.classList.add("active");
      const targetId = btn.dataset.tab;
      document.getElementById(targetId).classList.add("active");
      state.activeTab = targetId;
    });
  });

  // Filters & Search
  let searchTimeout = null;
  elements.searchInput.addEventListener("input", () => {
    clearTimeout(searchTimeout);
    searchTimeout = setTimeout(fetchInternships, 250);
  });

  elements.trustFilter.addEventListener("change", fetchInternships);
  elements.workModeFilter.addEventListener("change", fetchInternships);
  elements.sourceFilter.addEventListener("change", fetchInternships);
  elements.eligibilityFilter.addEventListener("change", fetchInternships);

  elements.resetFiltersBtn.addEventListener("click", () => {
    elements.searchInput.value = "";
    elements.trustFilter.value = "";
    elements.workModeFilter.value = "";
    elements.sourceFilter.value = "";
    elements.eligibilityFilter.value = "";
    fetchInternships();
  });

  // Sync button
  elements.syncBtn.addEventListener("click", syncOpportunities);
  elements.refreshAppsBtn.addEventListener("click", fetchApplications);

  // Modals close buttons
  elements.closeDetailsModalBtn.addEventListener("click", closeDetailsModal);
  elements.modalCloseActionBtn.addEventListener("click", closeDetailsModal);
  elements.closeDraftModalBtn.addEventListener("click", closeDraftModal);
  elements.closeDraftFooterBtn.addEventListener("click", closeDraftModal);

  // Close modals on clicking overlay backdrop
  elements.detailsModal.addEventListener("click", (e) => {
    if (e.target === elements.detailsModal) closeDetailsModal();
  });
  elements.draftModal.addEventListener("click", (e) => {
    if (e.target === elements.draftModal) closeDraftModal();
  });
}

document.addEventListener("DOMContentLoaded", () => {
  setupEventListeners();
  fetchStats();
  fetchInternships();
  fetchApplications();
});

