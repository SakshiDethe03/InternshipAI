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
  syncLiveBtn: document.getElementById("syncLiveBtn"),
  runWorkflowBtn: document.getElementById("runWorkflowBtn"),
  openResumeBtn: document.getElementById("openResumeBtn"),
  saveProfileBtn: document.getElementById("saveProfileBtn"),
  wfResumeFileInput: document.getElementById("wfResumeFileInput"),
  wfResumeStatus: document.getElementById("wfResumeStatus"),
  draftResumeAttachment: document.getElementById("draftResumeAttachment"),
  refreshAppsBtn: document.getElementById("refreshAppsBtn"),

  // Workflow Banner & Modal
  workflowStatusBanner: document.getElementById("workflowStatusBanner"),
  workflowBannerIcon: document.getElementById("workflowBannerIcon"),
  workflowBannerTitle: document.getElementById("workflowBannerTitle"),
  workflowBannerSubtitle: document.getElementById("workflowBannerSubtitle"),
  workflowBannerActions: document.getElementById("workflowBannerActions"),
  workflowRunModal: document.getElementById("workflowRunModal"),
  closeWorkflowModalBtn: document.getElementById("closeWorkflowModalBtn"),
  cancelWorkflowModalBtn: document.getElementById("cancelWorkflowModalBtn"),
  startWorkflowSubmitBtn: document.getElementById("startWorkflowSubmitBtn"),
  wfCandidateName: document.getElementById("wfCandidateName"),
  wfCandidateEmail: document.getElementById("wfCandidateEmail"),
  wfCandidateRole: document.getElementById("wfCandidateRole"),
  wfCandidateExperience: document.getElementById("wfCandidateExperience"),
  wfCandidateSkills: document.getElementById("wfCandidateSkills"),
  wfCandidateSummary: document.getElementById("wfCandidateSummary"),
  wfTargetInternship: document.getElementById("wfTargetInternship"),
  wfAutonomousMode: document.getElementById("wfAutonomousMode"),

  // Auth Elements
  logoutBtn: document.getElementById("logoutBtn"),
  loginModal: document.getElementById("loginModal"),
  loginUsernameInput: document.getElementById("loginUsernameInput"),
  loginPasswordInput: document.getElementById("loginPasswordInput"),
  loginErrorMsg: document.getElementById("loginErrorMsg"),
  loginSubmitBtn: document.getElementById("loginSubmitBtn"),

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
  draftSubmissionPanel: document.getElementById("draftSubmissionPanel"),
  submissionModeSelect: document.getElementById("submissionModeSelect"),
  webhookUrlGroup: document.getElementById("webhookUrlGroup"),
  submissionWebhookInput: document.getElementById("submissionWebhookInput"),
  draftSubmissionReceipt: document.getElementById("draftSubmissionReceipt"),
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

async function syncOpportunities(liveMode = false) {
  const activeBtn = liveMode && elements.syncLiveBtn ? elements.syncLiveBtn : elements.syncBtn;
  if (!activeBtn || activeBtn.disabled) return;
  const originalHtml = activeBtn.innerHTML;
  activeBtn.disabled = true;
  activeBtn.innerHTML = `<span class="icon">⏳</span> ${liveMode ? "Fetching Live ATS..." : "Syncing..."}`;

  try {
    const payload = liveMode ? { mode: "live", clear_mock: true } : {};
    const res = await fetch("/api/internships/sync", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || "Sync failed");

    showToast(data.message || `Successfully synced ${data.count} opportunities!`);
    await Promise.all([fetchStats(), fetchInternships(), fetchApplications()]);
  } catch (err) {
    showToast(err.message || "Failed to synchronize opportunities", true);
  } finally {
    activeBtn.disabled = false;
    activeBtn.innerHTML = originalHtml;
  }
}

async function saveCandidateProfile() {
  try {
    const payload = {
      name: elements.wfCandidateName.value.trim(),
      email: elements.wfCandidateEmail.value.trim(),
      role: elements.wfCandidateRole.value.trim(),
      experience: elements.wfCandidateExperience.value.trim(),
      skills: elements.wfCandidateSkills.value,
      summary: elements.wfCandidateSummary.value.trim(),
    };
    const res = await fetch("/api/candidate/profile", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || "Failed to save profile.");

    const nameEl = document.getElementById("candidateName");
    const roleEl = document.getElementById("candidateRole");
    if (nameEl && data.name) nameEl.textContent = data.name;
    if (roleEl && data.role) roleEl.textContent = `${data.role} Candidate`;
    showToast("Candidate profile saved to SQLite!");
  } catch (err) {
    showToast(err.message, true);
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
  } else if (st === "MANUAL_ACTION_REQUIRED") {
    return `<span class="app-badge app-badge-manual">MANUAL APPLY NEEDED</span>`;
  } else if (st === "FAILED") {
    return `<span class="app-badge app-badge-blocked">FAILED</span>`;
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
        <button class="btn btn-success" onclick="openWorkflowModalForInternship('${escapeHtml(item.internship_id)}')">
          ▶ Run AI Workflow
        </button>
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
    const rawTitle = app.internship_title || "Application Draft";
    const companySuffix = app.company_name ? ` at ${app.company_name}` : "";
    elements.draftRoleTitle.textContent =
      companySuffix && !rawTitle.toLowerCase().endsWith(companySuffix.toLowerCase())
        ? `${rawTitle}${companySuffix}`
        : rawTitle;
    elements.draftCandidateInfo.textContent = `Candidate: ${app.candidate_name} (${app.candidate_email})`;

    const vStatus = (app.verification_status || "UNVERIFIED").toUpperCase();
    elements.draftTrustStatus.textContent = vStatus;
    elements.draftTrustStatus.className = `trust-status-badge badge-${vStatus.toLowerCase()}`;
    elements.draftStatus.textContent = app.application_status;
    elements.draftTrustReason.textContent = app.verification_reason || "Trust verification check complete.";

    if (elements.draftResumeAttachment) {
      if (app.resume_filename) {
        elements.draftResumeAttachment.classList.remove("hidden");
        elements.draftResumeAttachment.innerHTML = `
          📎 Attached Resume Copy: <strong>${escapeHtml(app.resume_filename)}</strong>
          <a href="/api/candidate/resume/download" target="_blank" style="color: inherit; text-decoration: underline;">Download</a>
        `;
      } else {
        elements.draftResumeAttachment.classList.add("hidden");
        elements.draftResumeAttachment.innerHTML = "";
      }
    }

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

    // Submission Delivery Panel & Receipt
    const appStatus = (app.application_status || "DRAFT").toUpperCase();
    const canConfigureSubmit =
      vStatus !== "SUSPICIOUS" &&
      vStatus !== "REJECTED" &&
      ["APPROVED", "FAILED", "MANUAL_ACTION_REQUIRED"].includes(appStatus);

    if (elements.draftSubmissionPanel) {
      elements.draftSubmissionPanel.classList.toggle("hidden", !canConfigureSubmit);
    }

    if (elements.draftSubmissionReceipt) {
      const subMode = app.submission_mode || "mock";
      const subMsg = app.submission_message;
      const extRef = app.external_reference;
      const targetApplyUrl = app.application_url || app.original_listing_url;

      if (appStatus === "SUBMITTED") {
        elements.draftSubmissionReceipt.className = "submission-receipt receipt-success";
        elements.draftSubmissionReceipt.innerHTML = `
          <strong>Delivery Mode:</strong> ${escapeHtml(subMode.toUpperCase())}
          ${extRef ? ` &middot; <strong>Reference ID:</strong> <code>${escapeHtml(extRef)}</code>` : ""}
          ${subMsg ? `<div style="margin-top: 0.3rem;">${escapeHtml(subMsg)}</div>` : ""}
        `;
      } else if (appStatus === "MANUAL_ACTION_REQUIRED") {
        elements.draftSubmissionReceipt.className = "submission-receipt receipt-manual";
        elements.draftSubmissionReceipt.innerHTML = `
          <strong>Manual Submission Required:</strong> ${escapeHtml(subMsg || "Complete application directly on the company portal.")}
          ${targetApplyUrl ? `<div style="margin-top: 0.5rem;"><a href="${escapeHtml(targetApplyUrl)}" target="_blank" rel="noopener noreferrer" class="btn btn-primary btn-sm">🔗 Open Official Apply Page</a></div>` : ""}
        `;
      } else if (appStatus === "FAILED") {
        elements.draftSubmissionReceipt.className = "submission-receipt receipt-error";
        elements.draftSubmissionReceipt.innerHTML = `
          <strong>Submission Failed (${escapeHtml(subMode)}):</strong> ${escapeHtml(subMsg || "Portal returned an error.")}
        `;
      } else {
        elements.draftSubmissionReceipt.className = "submission-receipt hidden";
        elements.draftSubmissionReceipt.innerHTML = "";
      }
    }

    // Dynamic Action Buttons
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
    } else if (appStatus === "APPROVED" || appStatus === "FAILED" || appStatus === "MANUAL_ACTION_REQUIRED") {
      const btnLabel = appStatus === "APPROVED" ? "🚀 Submit Application Now" : "🔄 Retry Submission";
      const targetApplyUrl = app.application_url || app.original_listing_url;
      const openPortalBtn =
        appStatus === "MANUAL_ACTION_REQUIRED" && targetApplyUrl
          ? `<a href="${escapeHtml(targetApplyUrl)}" target="_blank" rel="noopener noreferrer" class="btn btn-success">🔗 Open Official Apply Page</a>`
          : "";
      const markDoneBtn =
        appStatus === "MANUAL_ACTION_REQUIRED"
          ? `<button class="btn btn-secondary" onclick="markSubmittedManually('${app.application_id}')">✓ Mark Submitted Manually</button>`
          : "";
      buttonsHtml = `
        ${openPortalBtn}
        ${markDoneBtn}
        <button class="btn btn-primary" onclick="submitApplication('${app.application_id}')">
          ${btnLabel}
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

async function markSubmittedManually(appId) {
  try {
    const res = await fetch(`/api/applications/${appId}/mark-submitted`, {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({}),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || "Could not mark as submitted.");

    showToast("Marked as submitted on official portal!");
    await Promise.all([fetchStats(), fetchApplications()]);
    openDraftModal(appId);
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
    const mode = elements.submissionModeSelect ? elements.submissionModeSelect.value : "live";
    const webhookUrl = elements.submissionWebhookInput ? elements.submissionWebhookInput.value.trim() : "";
    const payload = { mode };
    if (webhookUrl) {
      payload.webhook_url = webhookUrl;
    }

    const res = await fetch(`/api/applications/${appId}/submit`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || "Submission failed.");

    if (data.status === "SUBMITTED") {
      showToast(data.message || "🚀 Application successfully submitted!");
    } else if (data.status === "MANUAL_ACTION_REQUIRED") {
      showToast("Manual action required on portal — use the official apply link.", true);
    } else {
      showToast(data.message || "Submission did not complete.", true);
    }

    await Promise.all([fetchStats(), fetchApplications()]);
    openDraftModal(appId); // Refresh modal view
  } catch (err) {
    showToast(err.message, true);
  }
}

async function markSubmittedManually(appId) {
  try {
    const res = await fetch(`/api/applications/${appId}/mark-submitted`, {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({}),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || "Could not mark as submitted.");

    showToast("Marked as submitted on official portal!");
    await Promise.all([fetchStats(), fetchApplications()]);
    openDraftModal(appId);
  } catch (err) {
    showToast(err.message, true);
  }
}

// ============================================================================
// Live LangGraph Workflow Execution & Polling
// ============================================================================

let workflowPollTimer = null;

async function openWorkflowModalForInternship(internshipId = "") {
  if (elements.detailsModal && !elements.detailsModal.classList.contains("hidden")) {
    closeDetailsModal();
  }

  // Populate opportunity selector with non-blocked opportunities
  if (elements.wfTargetInternship) {
    const eligibleOptions = state.internships
      .filter(i => !["SUSPICIOUS", "REJECTED"].includes((i.verification_status || "").toUpperCase()))
      .map(i => `<option value="${escapeHtml(i.internship_id)}">${escapeHtml(i.company_name)} — ${escapeHtml(i.internship_title)} (${escapeHtml(i.verification_status)})</option>`)
      .join("");
    elements.wfTargetInternship.innerHTML = `<option value="">Default Benchmark Discovery (Recent Listings)</option>${eligibleOptions}`;
    if (internshipId) {
      elements.wfTargetInternship.value = internshipId;
    }
  }

  // Prefill from backend candidate profile
  try {
    const res = await fetch("/api/candidate/profile");
    if (res.ok) {
      const profile = await res.json();
      if (profile.name && elements.wfCandidateName) elements.wfCandidateName.value = profile.name;
      if (profile.email && elements.wfCandidateEmail) elements.wfCandidateEmail.value = profile.email;
      if (profile.role && elements.wfCandidateRole) elements.wfCandidateRole.value = profile.role;
      if (profile.experience && elements.wfCandidateExperience) elements.wfCandidateExperience.value = profile.experience;
      if (Array.isArray(profile.skills) && elements.wfCandidateSkills) {
        elements.wfCandidateSkills.value = profile.skills.join(", ");
      }
      if (profile.summary && elements.wfCandidateSummary) elements.wfCandidateSummary.value = profile.summary;
      renderResumeAttachmentStatus(profile.resume_filename);
    }
  } catch (err) {
    console.warn("Could not fetch default candidate profile:", err);
  }

  if (elements.workflowRunModal) {
    elements.workflowRunModal.classList.remove("hidden");
  }
}

function renderResumeAttachmentStatus(filename) {
  if (!elements.wfResumeStatus) return;
  if (filename) {
    elements.wfResumeStatus.classList.add("attached");
    elements.wfResumeStatus.innerHTML = `
      <span>✅ Resume copy attached: <strong>${escapeHtml(filename)}</strong></span>
      <a href="/api/candidate/resume/download" target="_blank" class="btn btn-secondary btn-sm">Download Copy</a>
    `;
  } else {
    elements.wfResumeStatus.classList.remove("attached");
    elements.wfResumeStatus.textContent = "No resume copy attached yet (text-only profile active).";
  }
}

async function handleResumeFileUpload(event) {
  const file = event.target.files && event.target.files[0];
  if (!file) return;

  if (elements.wfResumeStatus) {
    elements.wfResumeStatus.textContent = `⏳ Uploading & parsing '${file.name}'...`;
  }

  try {
    const base64Data = await new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(reader.result);
      reader.onerror = () => reject(new Error("Could not read selected file."));
      reader.readAsDataURL(file);
    });

    const res = await fetch("/api/candidate/resume", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        filename: file.name,
        content_base64: base64Data,
        auto_fill: true,
      }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || "Resume upload failed.");

    const p = data.profile || {};
    if (p.name && elements.wfCandidateName) elements.wfCandidateName.value = p.name;
    if (p.email && elements.wfCandidateEmail) elements.wfCandidateEmail.value = p.email;
    if (Array.isArray(p.skills) && elements.wfCandidateSkills) {
      elements.wfCandidateSkills.value = p.skills.join(", ");
    }

    const nameEl = document.getElementById("candidateName");
    if (nameEl && p.name) nameEl.textContent = p.name;

    renderResumeAttachmentStatus(data.resume_filename);
    showToast(data.message || `Uploaded '${data.resume_filename}'!`);
  } catch (err) {
    renderResumeAttachmentStatus(null);
    showToast(err.message, true);
  } finally {
    event.target.value = "";
  }
}

function closeWorkflowModal() {
  if (elements.workflowRunModal) {
    elements.workflowRunModal.classList.add("hidden");
  }
}

function renderWorkflowBanner(run) {
  if (!elements.workflowStatusBanner || !run) return;
  elements.workflowStatusBanner.classList.remove("hidden", "status-paused", "status-success", "status-error");

  const st = (run.status || "RUNNING").toUpperCase();
  if (st === "RUNNING") {
    elements.workflowBannerIcon.textContent = "⏳";
    elements.workflowBannerTitle.textContent = `Running Live LangGraph Workflow (${run.thread_id})`;
    elements.workflowBannerSubtitle.textContent = "Running trust verification, eligibility checks, JD matching, and AI application drafting...";
    elements.workflowBannerActions.innerHTML = "";
  } else if (st === "AWAITING_APPROVAL") {
    elements.workflowStatusBanner.classList.add("status-paused");
    elements.workflowBannerIcon.textContent = "✋";
    const pending = run.pending_interrupts || [];
    const firstPending = pending[0];
    elements.workflowBannerTitle.textContent = `Workflow Paused for HITL Approval (${run.thread_id})`;
    elements.workflowBannerSubtitle.textContent = firstPending
      ? `Draft ${firstPending.application_id} (${firstPending.internship_id}) is awaiting your review.`
      : "Application drafts generated and waiting for approval.";
    elements.workflowBannerActions.innerHTML = firstPending
      ? `<button class="btn btn-primary btn-sm" onclick="openDraftModal('${escapeHtml(firstPending.application_id)}')">Review Draft (${escapeHtml(firstPending.application_id)})</button>`
      : "";
  } else if (st === "COMPLETED") {
    elements.workflowStatusBanner.classList.add("status-success");
    elements.workflowBannerIcon.textContent = "✅";
    elements.workflowBannerTitle.textContent = `Workflow Run Completed (${run.thread_id})`;
    const count = (run.applications_created || []).length;
    elements.workflowBannerSubtitle.textContent = run.workflow_message || `Processed ${count} application(s).`;
    elements.workflowBannerActions.innerHTML = `<button class="btn btn-secondary btn-sm" onclick="hideWorkflowBanner()">Dismiss</button>`;
  } else if (st === "BLOCKED_TRUST" || st === "FAILED" || st === "NO_MATCHES") {
    elements.workflowStatusBanner.classList.add("status-error");
    elements.workflowBannerIcon.textContent = st === "NO_MATCHES" ? "ℹ️" : "🚫";
    elements.workflowBannerTitle.textContent = `Workflow ${st} (${run.thread_id})`;
    elements.workflowBannerSubtitle.textContent = run.error || run.workflow_message || "Run ended without new drafts.";
    elements.workflowBannerActions.innerHTML = `<button class="btn btn-secondary btn-sm" onclick="hideWorkflowBanner()">Dismiss</button>`;
  }
}

function hideWorkflowBanner() {
  if (elements.workflowStatusBanner) {
    elements.workflowStatusBanner.classList.add("hidden");
  }
}

async function pollWorkflowRun(threadId) {
  if (workflowPollTimer) {
    clearTimeout(workflowPollTimer);
  }
  try {
    const res = await fetch(`/api/workflow/runs/${threadId}`);
    if (!res.ok) return;
    const run = await res.json();
    renderWorkflowBanner(run);

    if (run.status === "RUNNING") {
      workflowPollTimer = setTimeout(() => pollWorkflowRun(threadId), 1200);
    } else {
      await Promise.all([fetchStats(), fetchInternships(), fetchApplications()]);
      if (run.status === "AWAITING_APPROVAL") {
        showToast("AI drafts ready and paused at HITL Approval gate!");
      } else if (run.status === "FAILED") {
        showToast(run.error || "Workflow run failed.", true);
      } else {
        showToast(`Workflow finished with status: ${run.status}`);
      }
    }
  } catch (err) {
    console.error("Polling workflow error:", err);
  }
}

async function startLiveWorkflowRun() {
  if (!elements.startWorkflowSubmitBtn || elements.startWorkflowSubmitBtn.disabled) return;
  const origText = elements.startWorkflowSubmitBtn.innerHTML;
  elements.startWorkflowSubmitBtn.disabled = true;
  elements.startWorkflowSubmitBtn.innerHTML = "⏳ Starting...";

  try {
    const payload = {
      resume: {
        name: elements.wfCandidateName.value.trim(),
        email: elements.wfCandidateEmail.value.trim(),
        role: elements.wfCandidateRole.value.trim(),
        experience: elements.wfCandidateExperience.value.trim(),
        skills: elements.wfCandidateSkills.value,
        summary: elements.wfCandidateSummary.value.trim(),
      },
      autonomous_mode: Boolean(elements.wfAutonomousMode && elements.wfAutonomousMode.checked),
      background: true,
    };

    const targetId = elements.wfTargetInternship ? elements.wfTargetInternship.value : "";
    if (targetId) {
      payload.internship_ids = [targetId];
    }

    const res = await fetch("/api/workflow/run", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const run = await res.json();
    if (!res.ok) throw new Error(run.error || "Failed to start workflow run.");

    closeWorkflowModal();
    renderWorkflowBanner(run);
    pollWorkflowRun(run.thread_id);
  } catch (err) {
    showToast(err.message, true);
  } finally {
    elements.startWorkflowSubmitBtn.disabled = false;
    elements.startWorkflowSubmitBtn.innerHTML = origText;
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

  // Sync & Live Workflow triggers
  if (elements.syncLiveBtn) {
    elements.syncLiveBtn.addEventListener("click", () => syncOpportunities(true));
  }
  elements.syncBtn.addEventListener("click", () => syncOpportunities(false));
  if (elements.saveProfileBtn) {
    elements.saveProfileBtn.addEventListener("click", saveCandidateProfile);
  }
  if (elements.runWorkflowBtn) {
    elements.runWorkflowBtn.addEventListener("click", () => openWorkflowModalForInternship(""));
  }
  if (elements.openResumeBtn) {
    elements.openResumeBtn.addEventListener("click", () => openWorkflowModalForInternship(""));
  }
  if (elements.wfResumeFileInput) {
    elements.wfResumeFileInput.addEventListener("change", handleResumeFileUpload);
  }
  if (elements.closeWorkflowModalBtn) {
    elements.closeWorkflowModalBtn.addEventListener("click", closeWorkflowModal);
  }
  if (elements.cancelWorkflowModalBtn) {
    elements.cancelWorkflowModalBtn.addEventListener("click", closeWorkflowModal);
  }
  if (elements.startWorkflowSubmitBtn) {
    elements.startWorkflowSubmitBtn.addEventListener("click", startLiveWorkflowRun);
  }
  if (elements.workflowRunModal) {
    elements.workflowRunModal.addEventListener("click", (e) => {
      if (e.target === elements.workflowRunModal) closeWorkflowModal();
    });
  }
  if (elements.submissionModeSelect) {
    elements.submissionModeSelect.addEventListener("change", () => {
      const val = elements.submissionModeSelect.value;
      if (elements.webhookUrlGroup) {
        elements.webhookUrlGroup.classList.toggle("hidden", val !== "webhook");
      }
    });
  }
  elements.refreshAppsBtn.addEventListener("click", fetchApplications);

  // Modals close buttons
  elements.closeDetailsModalBtn.addEventListener("click", closeDetailsModal);
  elements.modalCloseActionBtn.addEventListener("click", closeDetailsModal);
  elements.closeDraftModalBtn.addEventListener("click", closeDraftModal);
  elements.closeDraftFooterBtn.addEventListener("click", closeDraftModal);
  const copyBtn = document.getElementById("copyCoverLetterBtn");
  if (copyBtn) {
    copyBtn.addEventListener("click", async () => {
      const text = elements.draftCoverLetter ? elements.draftCoverLetter.textContent : "";
      if (!text) return;
      try {
        await navigator.clipboard.writeText(text);
        showToast("Cover letter copied to clipboard!");
      } catch {
        showToast("Select and copy the cover letter text manually.", true);
      }
    });
  }

  // Close modals on clicking overlay backdrop
  elements.detailsModal.addEventListener("click", (e) => {
    if (e.target === elements.detailsModal) closeDetailsModal();
  });
  elements.draftModal.addEventListener("click", (e) => {
    if (e.target === elements.draftModal) closeDraftModal();
  });
}

// ============================================================================
// Authentication Check & Session Handling
// ============================================================================

async function fetchCandidateProfileHeader() {
  try {
    const res = await fetch("/api/candidate/profile", { credentials: "same-origin" });
    if (!res.ok) return;
    const p = await res.json();
    const nameEl = document.getElementById("candidateName");
    const roleEl = document.getElementById("candidateRole");
    if (nameEl && p.name) nameEl.textContent = p.name;
    if (roleEl && p.role) roleEl.textContent = `${p.role} Candidate`;
  } catch (err) {
    console.warn("Could not load candidate header:", err);
  }
}

async function checkAuthAndLoad() {
  try {
    const res = await fetch("/api/auth/status", { credentials: "same-origin" });
    if (res.ok) {
      const auth = await res.json();
      if (auth.auth_required) {
        if (!auth.authenticated) {
          if (elements.loginModal) elements.loginModal.classList.remove("hidden");
          if (elements.logoutBtn) elements.logoutBtn.classList.add("hidden");
          return;
        }
        if (elements.logoutBtn) elements.logoutBtn.classList.remove("hidden");
      }
    }
  } catch (err) {
    console.warn("Auth status check skipped:", err);
  }
  fetchCandidateProfileHeader();
  fetchStats();
  fetchInternships();
  fetchApplications();
}

async function performLogin() {
  if (!elements.loginSubmitBtn) return;
  const username = elements.loginUsernameInput ? elements.loginUsernameInput.value.trim() : "candidate";
  const password = elements.loginPasswordInput ? elements.loginPasswordInput.value : "";

  if (elements.loginErrorMsg) elements.loginErrorMsg.classList.add("hidden");

  try {
    const res = await fetch("/api/auth/login", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ username, password }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || "Sign-in failed.");

    if (elements.loginModal) elements.loginModal.classList.add("hidden");
    if (elements.logoutBtn && data.auth_required) elements.logoutBtn.classList.remove("hidden");
    showToast("Signed in successfully.");
    fetchStats();
    fetchInternships();
    fetchApplications();
  } catch (err) {
    if (elements.loginErrorMsg) {
      elements.loginErrorMsg.textContent = err.message;
      elements.loginErrorMsg.classList.remove("hidden");
    }
  }
}

async function performLogout() {
  try {
    await fetch("/api/auth/logout", { method: "POST", credentials: "same-origin" });
    if (elements.logoutBtn) elements.logoutBtn.classList.add("hidden");
    if (elements.loginPasswordInput) elements.loginPasswordInput.value = "";
    if (elements.loginModal) elements.loginModal.classList.remove("hidden");
    showToast("Signed out.");
  } catch (err) {
    showToast("Logout failed.", true);
  }
}

document.addEventListener("DOMContentLoaded", () => {
  setupEventListeners();
  if (elements.loginSubmitBtn) {
    elements.loginSubmitBtn.addEventListener("click", performLogin);
  }
  if (elements.logoutBtn) {
    elements.logoutBtn.addEventListener("click", performLogout);
  }
  checkAuthAndLoad();
});

