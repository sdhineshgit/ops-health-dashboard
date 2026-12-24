const VIEWS = ["track", "manage", "history", "search", "itsm", "checks", "help"];
const VIEW_TITLES = {
  track: "My track",
  manage: "Management",
  history: "History",
  search: "Search",
  itsm: "ITSM",
  checks: "Admin",
  help: "Help",
};

const state = {
  view: "track",
  today: "",
  timezone: "Asia/Kolkata",
  date: "",
  tracks: [],
  trackId: null,
  scopes: [],
  scopeId: null,
  countries: [],
  countryId: null,
  countryIds: [],
  countryAll: true,
  signedIn: false,
  username: "",
  displayName: "",
  role: "",
  users: [],
  ad: { enabled: false, host: "", port: 636, domain: "", use_tls: true, verify: false },
  tls: { installed: false, https_port: 8080 },
  logs: { lines: [], shown: 0, total: 0 },
  logSource: "app",
  submittedBy: "",
  entry: null,
  draft: {},
  board: null,
  history: null,
  historyDays: 30,
  tasks: [],
  admin: false,
  adminTracks: [],
  branding: { banner_color: "#0f5fdc", has_logo: false, logo_version: 0 },
  notice: { enabled: false, kind: "news", text: "" },
  openTrackId: null,
  query: "",
  search: null,
  itsm: null,
  database: { engine: "sqlite", host: "", port: 5432, name: "", user: "", sslmode: "prefer", has_password: false },
  mail: { host: "", port: 587, username: "", from_address: "", use_tls: true, recipients: [], has_password: false, configured: false },
  fatal: "",
};

const appEl = document.getElementById("app");

function routeFromLocation() {
  const raw = location.hash.replace(/^#/, "");
  const splitAt = raw.indexOf("?");
  const view = splitAt === -1 ? raw : raw.slice(0, splitAt);
  const params = new URLSearchParams(splitAt === -1 ? "" : raw.slice(splitAt + 1));
  return { view, q: (params.get("q") || "").trim() };
}

function writeRoute(view, q = "") {
  const next = view === "search" && q ? `#search?q=${encodeURIComponent(q)}` : `#${view}`;
  if (location.hash !== next) history.replaceState(null, "", next);
}

function esc(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function meaningful(text) {
  const stripped = (text || "").trim();
  const alnum = stripped.replace(/[^A-Za-z0-9]/g, "");
  return stripped.length >= 3 && alnum.length >= 3;
}

function referenceError(text) {
  const stripped = (text || "").trim();
  if (stripped.length > 40) {
    return "Service request or incident number must be 40 characters or fewer.";
  }
  if (stripped.length < 3 || !/[A-Za-z0-9]/.test(stripped)) {
    return "Amber and red need a service request or incident number.";
  }
  return "";
}

function addDays(iso, days) {
  const [year, month, day] = iso.split("-").map(Number);
  const date = new Date(year, month - 1, day);
  date.setDate(date.getDate() + days);
  const nextMonth = String(date.getMonth() + 1).padStart(2, "0");
  const nextDay = String(date.getDate()).padStart(2, "0");
  return `${date.getFullYear()}-${nextMonth}-${nextDay}`;
}

function formatDay(iso) {
  const [year, month, day] = iso.split("-").map(Number);
  return new Date(year, month - 1, day).toLocaleDateString(undefined, {
    weekday: "short",
    day: "numeric",
    month: "short",
    year: "numeric",
  });
}

function formatWhen(iso) {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleString(undefined, {
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function overallLabel(overall) {
  if (overall === "red") return "Red";
  if (overall === "amber") return "Amber";
  if (overall === "green") return "Green";
  return "Not filed";
}

function joinNames(names) {
  if (names.length <= 1) return names[0] || "";
  if (names.length === 2) return `${names[0]} and ${names[1]}`;
  return `${names.slice(0, -1).join(", ")}, and ${names[names.length - 1]}`;
}

function attention(tracks) {
  if (!tracks.length) return "Add a track under Checks.";
  const red = tracks.filter((track) => track.overall === "red").map((track) => track.name);
  const amber = tracks.filter((track) => track.overall === "amber").map((track) => track.name);
  const drafts = tracks.filter((track) => track.draft).map((track) => track.name);
  const missing = tracks.filter((track) => !track.overall && !track.draft).map((track) => track.name);
  const parts = [];
  if (red.length) parts.push(`${joinNames(red)} ${red.length > 1 ? "are" : "is"} red`);
  if (amber.length) parts.push(`${joinNames(amber)} ${amber.length > 1 ? "are" : "is"} amber`);
  if (drafts.length) parts.push(`${joinNames(drafts)} ${drafts.length > 1 ? "have" : "has"} a saved draft`);
  if (missing.length) parts.push(`${joinNames(missing)} ${missing.length > 1 ? "have" : "has"} not submitted`);
  if (!parts.length) return "All tracks are green.";
  return `${parts.join(". ")}.`;
}

function errorMessage(error) {
  const detail = error.payload?.detail;
  if (typeof detail === "string") return detail;
  if (detail && typeof detail.message === "string") return detail.message;
  if (Array.isArray(detail)) {
    return detail.map((item) => item.msg).filter(Boolean).join(" ") || "Check the form and try again.";
  }
  if (error.message === "Failed to fetch") return "Cannot reach the server.";
  return "Something went wrong. Try again.";
}

async function api(path, options = {}) {
  const opts = { credentials: "same-origin", ...options };
  opts.headers = {
    ...(options.body && !(options.body instanceof FormData) ? { "Content-Type": "application/json" } : {}),
    ...(options.headers || {}),
  };
  let response;
  try {
    response = await fetch(path, opts);
  } catch (error) {
    error.payload = null;
    throw error;
  }
  const text = await response.text();
  let data = null;
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = { detail: text };
    }
  }
  if (!response.ok) {
    const error = new Error("Request failed");
    error.status = response.status;
    error.payload = data;
    throw error;
  }
  return data;
}

function currentScope() {
  return state.scopes.find((item) => item.id === state.scopeId) || null;
}

function usesCountries() {
  return Boolean(currentScope()?.uses_countries);
}

function unitName(capital = false) {
  const word = usesCountries() ? "tech" : "track";
  return capital ? `${word[0].toUpperCase()}${word.slice(1)}` : word;
}

function selectedCountryIds() {
  if (!usesCountries()) return [];
  if (state.countryAll) return state.countries.map((country) => country.id);
  return state.countryIds.filter((id) => state.countries.some((country) => country.id === id));
}

function syncEditCountry() {
  const ids = selectedCountryIds();
  state.countryId = ids.length === 1 ? ids[0] : null;
}

function placeQuery() {
  const params = new URLSearchParams();
  if (state.scopeId) params.set("scope_id", String(state.scopeId));
  if (usesCountries()) params.set("country_ids", selectedCountryIds().join(","));
  return params;
}

function withPlace(path) {
  const text = placeQuery().toString();
  if (!text) return path;
  return `${path}${path.includes("?") ? "&" : "?"}${text}`;
}

function rememberPlace() {
  localStorage.setItem("health.scopeId", String(state.scopeId ?? ""));
  localStorage.setItem("health.countryId", String(state.countryId ?? ""));
  localStorage.setItem("health.countryAll", state.countryAll ? "1" : "0");
  localStorage.setItem("health.countryIds", selectedCountryIds().join(","));
}

async function loadCountries() {
  if (!usesCountries()) {
    state.countries = [];
    state.countryId = null;
    return;
  }
  state.countries = await api(`/api/countries?scope_id=${state.scopeId}`);
  const savedAll = localStorage.getItem("health.countryAll");
  const savedIds = (localStorage.getItem("health.countryIds") || "")
    .split(",")
    .map((value) => Number(value))
    .filter((value) => state.countries.some((country) => country.id === value));
  if (savedAll === "0" && savedIds.length) {
    state.countryAll = false;
    state.countryIds = savedIds;
  } else {
    state.countryAll = true;
    state.countryIds = state.countries.map((country) => country.id);
  }
  syncEditCountry();
}

function scopeBar() {
  if (!state.scopes.length) return "";
  const buttons = state.scopes.map((item) => `
    <button type="button" class="scope-pick" data-action="pick-scope" data-scope-id="${item.id}" aria-pressed="${item.id === state.scopeId}">${esc(item.name)}</button>
  `).join("");
  let country = "";
  if (usesCountries()) {
    const selected = new Set(selectedCountryIds());
    const boxes = state.countries.map((item) => `
      <label class="country-check">
        <input type="checkbox" class="country-box" value="${item.id}" ${selected.has(item.id) ? "checked" : ""}>
        <span>${esc(item.name)}</span>
      </label>
    `).join("");
    country = `
      <div class="country-checks" role="group" aria-label="Countries">
        <label class="country-check">
          <input type="checkbox" id="country-all" ${state.countryAll ? "checked" : ""}>
          <span>All countries</span>
        </label>
        ${boxes || `<span class="lede">No countries yet.</span>`}
      </div>
    `;
  }
  return `<div class="scope-bar" role="group" aria-label="Scope">${buttons}${country}</div>`;
}

function ensureTrack() {
  const stored = Number(localStorage.getItem("health.trackId"));
  if (state.tracks.some((track) => track.id === stored)) {
    state.trackId = stored;
    return;
  }
  state.trackId = state.tracks[0]?.id ?? null;
}

function setBanner(kind, text) {
  const banner = document.getElementById("banner");
  if (!banner) return;
  banner.hidden = !text;
  banner.className = `banner ${kind || ""}`.trim();
  banner.textContent = text || "";
}

function showFieldErrors(fields) {
  document.querySelectorAll(".task-card, .name-field").forEach((node) => node.classList.remove("invalid"));
  document.querySelectorAll(".field-error").forEach((node) => node.remove());
  for (const field of fields || []) {
    if (field.field === "submitted_by") {
      const wrap = document.querySelector(".name-field");
      if (!wrap) continue;
      wrap.classList.add("invalid");
      const note = document.createElement("p");
      note.className = "field-error";
      note.textContent = field.message;
      wrap.append(note);
      continue;
    }
    const card = document.querySelector(`.task-card[data-task-id="${field.task_id}"]`);
    if (!card) continue;
    card.classList.add("invalid");
    const note = document.createElement("p");
    note.className = "field-error";
    note.textContent = field.message;
    card.append(note);
  }
  document.querySelector(".invalid")?.scrollIntoView({ block: "center" });
}

async function loadEntry() {
  const entry = await api(`/api/entry?track_id=${state.trackId}&date=${state.date}`);
  state.entry = entry;
  state.draft = {};
  const prior = new Map((entry.submission?.items || []).map((item) => [item.task_id, item]));
  for (const task of entry.tasks) {
    const saved = prior.get(task.id);
    state.draft[task.id] = {
      status: saved?.status || "",
      comment: saved?.comment || "",
      reference: saved?.reference || "",
    };
  }
  state.submittedBy = entry.submission?.submitted_by
    || (state.signedIn ? (localStorage.getItem("health.submittedBy") || welcomeName()) : "")
    || "";
}

async function loadBoard() {
  state.board = await api(withPlace(`/api/board?date=${state.date}`));
}

async function loadHistory() {
  state.history = await api(withPlace(`/api/history?days=${state.historyDays}&end=${state.date}`));
}

async function loadTasks() {
  state.tasks = await api(`/api/tasks?track_id=${state.trackId}&include_inactive=true`);
}

async function refresh() {
  state.fatal = "";
  try {
    if (state.view === "help") {
      render();
      return;
    }
    if (state.view === "search") {
      await loadSearch();
      render();
      return;
    }
    if (state.view === "itsm") {
      state.itsm = await api("/api/itsm");
      render();
      return;
    }
    if (!state.trackId && state.view === "track") {
      render();
      return;
    }
    if (state.view === "track") await loadEntry();
    else if (state.view === "manage") await loadBoard();
    else if (state.view === "history") await loadHistory();
    else if (!state.admin) {
      render();
      return;
    } else {
      state.adminTracks = await api(withPlace("/api/tracks?include_inactive=true"));
      if (!state.adminTracks.some((track) => track.id === state.trackId)) {
        const active = state.adminTracks.find((track) => track.active);
        state.trackId = active?.id ?? state.adminTracks[0]?.id ?? null;
      }
      if (state.trackId) await loadTasks();
      else state.tasks = [];
      state.itsm = await api("/api/itsm");
      state.database = await api("/api/database");
      state.mail = await api("/api/mail");
      state.users = await api("/api/users");
      state.ad = await api("/api/ad");
      state.tls = await api("/api/tls");
      state.notice = await api("/api/notice");
      state.logs = await api(`/api/logs?source=${state.logSource || "app"}&lines=200`);
    }
    render();
  } catch (error) {
    state.fatal = errorMessage(error);
    render();
  }
}

function navButton(view, label) {
  const current = state.view === view ? ' aria-current="page"' : "";
  return `<button type="button" class="nav-btn" data-nav="${view}"${current}>${label}</button>`;
}

function dateBar() {
  const nextDisabled = state.date >= state.today ? "disabled" : "";
  return `
    <div class="date-bar">
      <button type="button" class="icon-btn" data-action="shift" data-days="-1" aria-label="Previous day">←</button>
      <input id="check-date" type="date" max="${esc(state.today)}" value="${esc(state.date)}" aria-label="Check date">
      <button type="button" class="icon-btn" data-action="shift" data-days="1" ${nextDisabled} aria-label="Next day">→</button>
      <button type="button" class="text-btn" data-action="today">Today</button>
    </div>
  `;
}

function inkFor(hex) {
  const red = Number.parseInt(hex.slice(1, 3), 16);
  const green = Number.parseInt(hex.slice(3, 5), 16);
  const blue = Number.parseInt(hex.slice(5, 7), 16);
  const luminance = (red * 299 + green * 587 + blue * 114) / 1000;
  return luminance > 160 ? "#1c1915" : "#f6f3ec";
}

function applyBranding() {
  const color = state.branding?.banner_color || "#0f5fdc";
  document.documentElement.style.setProperty("--banner", color);
  document.documentElement.style.setProperty("--banner-ink", inkFor(color));
}

function brandMark() {
  if (!state.branding?.has_logo) {
    return `<span class="mark" aria-hidden="true"><i></i><i></i><i></i></span>`;
  }
  const version = state.branding.logo_version || 0;
  return `<img class="logo" src="/api/branding/logo?v=${version}" alt="Company logo">`;
}

function welcomeName() {
  return state.displayName || state.username;
}

function noticeBar() {
  if (!state.notice?.enabled || !state.notice?.text) return "";
  const label = state.notice.kind === "maintenance" ? "Maintenance" : "News";
  const message = `${label}: ${state.notice.text}`;
  return `
    <div class="notice-bar notice-${esc(state.notice.kind)}" role="status" aria-live="polite">
      <div class="notice-track">
        <span>${esc(message)}</span>
        <span aria-hidden="true">${esc(message)}</span>
      </div>
    </div>
  `;
}

function welcomeBar() {
  const name = welcomeName();
  const text = state.signedIn && name ? `Welcome, ${name}` : "Welcome to Daily Health";
  return `<div class="welcome-bar"><p>${esc(text)}</p></div>`;
}

function shell(content) {
  applyBranding();
  return `
    <a class="skip" href="#content">Skip to content</a>
    ${noticeBar()}
    <header class="topbar">
      <div class="brand">
        ${brandMark()}
        <div>
          <p class="brand-kicker">Operations</p>
          <h1>Daily Health</h1>
        </div>
      </div>
      <nav class="nav" aria-label="Sections">
        ${navButton("track", usesCountries() ? "My tech" : "My track")}
        ${navButton("manage", "Management")}
        ${navButton("history", "History")}
        ${navButton("search", "Search")}
        ${navButton("itsm", "ITSM")}
        ${navButton("checks", "Admin")}
        ${navButton("help", "Help")}
        ${state.signedIn
          ? `<button type="button" class="nav-btn" data-action="logout">${esc(state.username)} · Sign out</button>`
          : `<button type="button" class="nav-btn" data-nav="checks">Sign in</button>`}
      </nav>
    </header>
    ${welcomeBar()}
    <main id="content" class="wrap">
      <div id="banner" class="banner" hidden></div>
      ${scopeBar()}
      ${content}
      <div class="foot">
        <p>A track is red when any check is red, and amber when any remaining check is amber. Comments and a service request or incident number are required for red and amber. The day boundary follows ${esc(state.timezone)}.</p>
        <p class="copyright">© 2026 HCLTech</p>
      </div>
    </main>
  `;
}

function trackLabel(track) {
  if (usesCountries() && selectedCountryIds().length !== 1) {
    const country = state.countries.find((item) => item.id === track.country_id);
    if (country) return `${country.name} · ${track.name}`;
  }
  return track.name;
}

function trackPicker(tracks = state.tracks) {
  return `
    <div class="track-picker" role="group" aria-label="${unitName(true)}s">
      ${tracks.map((track) => `
        <button type="button" class="track-pick ${track.active === false ? "inactive" : ""}" data-action="pick-track" data-track-id="${track.id}" aria-pressed="${track.id === state.trackId}">
          ${esc(trackLabel(track))}${track.active === false ? " (removed)" : ""}
        </button>
      `).join("")}
    </div>
  `;
}

function renderTrack() {
  const label = unitName();
  if (usesCountries() && !selectedCountryIds().length) {
    return `
      <div class="page-head">
        <div>
          <h2>My tech</h2>
          <p class="lede">${esc(currentScope()?.name || "SRP2")}. Choose one country, two countries, or all countries.</p>
        </div>
        ${dateBar()}
      </div>
      <section class="panel">
        <h2>No country selected</h2>
        <p class="lede">Add a country on the Admin page, then tick one country, two countries, or All countries. Each country has its own techs and checks.</p>
      </section>
    `;
  }
  if (!state.trackId) {
    return `<section class="panel"><h2>No ${label}s yet</h2><p class="lede">Add one under Admin.</p></section>`;
  }
  const entry = state.entry;
  const dayOpen = entry.editable !== false;
  const locked = !dayOpen || !state.signedIn;
  const submission = entry.submission;
  const saved = submission?.finalized
    ? `Submitted by ${submission.submitted_by} at ${formatWhen(submission.updated_at)}. Overall: ${overallLabel(submission.overall)}.`
    : submission
      ? `Draft saved${submission.submitted_by ? ` by ${submission.submitted_by}` : ""} at ${formatWhen(submission.updated_at)}. Submit when the required details are complete.`
      : "Nothing filed for this day yet.";
  const lede = !dayOpen
    ? "This day is closed and cannot be changed."
    : state.signedIn
      ? "Save a draft at any time. Submit when every check is marked and the required details are filled in. Earlier days can be read, but only today can be changed."
      : "You can read this day's checks. Sign in to file or update today.";
  const tasks = entry.tasks.map((task) => {
    const draft = state.draft[task.id];
    const required = draft.status === "red" || draft.status === "amber";
    return `
      <article class="task-card ${locked ? "locked" : ""}" data-task-id="${task.id}" data-status="${esc(draft.status)}">
        <h3>${esc(task.title)}</h3>
        <p class="guidance">${esc(task.guidance)}</p>
        <div class="rag" role="radiogroup" aria-label="${esc(task.title)} status">
          ${["green", "amber", "red"].map((value) => `
            <label class="rag-opt ${value} ${draft.status === value ? "is-selected" : ""}">
              <input type="radio" name="status-${task.id}" value="${value}" ${draft.status === value ? "checked" : ""} ${locked ? "disabled" : ""}>
              <span>${value[0].toUpperCase()}${value.slice(1)}</span>
            </label>
          `).join("")}
        </div>
        <label class="comment-field">
          <span class="comment-label">${required ? "Comment (required)" : "Note (optional)"}</span>
          <textarea rows="3" aria-required="${required}" ${locked ? "disabled" : ""} placeholder="${esc(required ? "What is wrong, who is affected, and what happens next?" : "Optional note")}">${esc(draft.comment)}</textarea>
        </label>
        <label class="comment-field reference-field"${required ? "" : " hidden"}>
          <span class="reference-label">Service request or incident number (required)</span>
          <input class="reference-input" type="text" maxlength="40" aria-required="${required}" ${locked ? "disabled" : ""} placeholder="INC0012345, SR123456, or RITM0012345" value="${esc(draft.reference)}">
        </label>
      </article>
    `;
  }).join("");
  const body = entry.tasks.length
    ? `<div class="task-list">${tasks}</div>`
    : `<p>No checks are defined for this ${label} yet. An admin can add them.</p>`;
  const done = entry.tasks.filter((task) => state.draft[task.id]?.status).length;
  return `
    <div class="page-head">
      <div>
        <h2>My ${label}</h2>
        <p class="lede">${esc(formatDay(state.date))}. ${esc(lede)}</p>
      </div>
      ${dateBar()}
    </div>
    ${trackPicker()}
    <section class="panel">
      <div class="identity">
        <label class="name-field">
          <span>Your name</span>
          <input id="submitted-by" type="text" maxlength="80" autocomplete="name" value="${esc(state.submittedBy)}" placeholder="Who is filing this check" ${locked ? "disabled" : ""}>
        </label>
        <p class="saved-line">${esc(saved)}</p>
      </div>
      ${body}
      ${!dayOpen
        ? `<p class="locked-note">Past days are locked. Only today can be filed or updated.</p>`
        : !state.signedIn
          ? `<p class="locked-note">Sign in to save a draft or submit today's checks. <button type="button" class="text-btn" data-nav="checks">Sign in</button></p>`
          : `<div class="savebar">
        <p id="progress">${done} of ${entry.tasks.length} checks marked</p>
        <div class="save-actions">
          <button type="button" class="ghost" id="save-draft" data-action="save-draft" ${entry.tasks.length ? "" : "disabled"}>Save draft</button>
          <button type="button" class="primary" id="save-entry" data-action="save-entry" ${entry.tasks.length ? "" : "disabled"}>Submit</button>
        </div>
      </div>`}
    </section>
  `;
}

function leadIssue(submission) {
  if (!submission) return "No submission for this day.";
  if (!submission.finalized) return "Saved as a draft. Not submitted yet.";
  const rank = { red: 0, amber: 1, green: 2 };
  const issues = submission.items
    .filter((item) => item.status === "red" || item.status === "amber")
    .sort((a, b) => rank[a.status] - rank[b.status]);
  if (!issues.length) return "All checks are green.";
  const first = issues[0];
  const extra = issues.length - 1;
  const line = `${first.task_title}: ${first.comment}`;
  return extra > 0 ? `${line} (+${extra} more)` : line;
}

function renderManage() {
  if (usesCountries() && !selectedCountryIds().length) {
    return `
      <div class="page-head">
        <div>
          <h2>Management</h2>
          <p class="lede">${esc(currentScope()?.name || "SRP2")}. Choose one country, two countries, or all countries.</p>
        </div>
        ${dateBar()}
      </div>
      <section class="panel">
        <h2>No country selected</h2>
        <p class="lede">Add a country on the Admin page. Each country has its own techs and checks.</p>
      </section>
    `;
  }
  const board = state.board;
  const unit = unitName();
  const Unit = unitName(true);
  const cards = board.tracks.map((track) => {
    const status = track.draft ? "draft" : (track.overall || "missing");
    const open = state.openTrackId === track.id;
    const who = track.draft
      ? `Draft${track.submission.submitted_by ? ` · ${track.submission.submitted_by}` : ""} · ${formatWhen(track.submission.updated_at)}`
      : track.submission
        ? `${track.submission.submitted_by} · ${formatWhen(track.submission.updated_at)}`
        : `Waiting for the ${unitName()}`;
    const counts = track.draft
      ? `<span class="rag-count missing">Draft</span>`
      : track.submission
        ? `<span class="rag-count red">${track.counts.red} red</span><span class="rag-count amber">${track.counts.amber} amber</span><span class="rag-count green">${track.counts.green} green</span>`
        : `<span class="rag-count missing">Not filed</span>`;
    const items = (track.submission?.items || [])
      .slice()
      .sort((a, b) => ({ red: 0, amber: 1, green: 2 })[a.status] - ({ red: 0, amber: 1, green: 2 })[b.status])
      .map((item) => `
        <div class="item">
          <span class="pill ${item.status}">${overallLabel(item.status)}</span>
          <div>
            <strong>${esc(item.task_title)}</strong>
            ${item.comment || item.reference ? `
              <p class="item-note">
                ${item.comment ? `<span>${esc(item.comment)}</span>` : ""}
                ${item.reference ? `<span class="item-ref">${esc(item.reference)}</span>` : ""}
              </p>
            ` : ""}
          </div>
        </div>
      `).join("");
    const detail = track.submission
      ? items
      : `<p class="card-issue">This ${unitName()} has not filed ${esc(formatDay(board.date))}.</p>`;
    return `
      <article class="track-card status-${status} ${open ? "is-open" : ""}" data-track-id="${track.id}">
        <button type="button" class="card-open" data-action="toggle-track" data-track-id="${track.id}" aria-expanded="${open}">
          <span class="card-kicker">${unitName(true)}</span>
          <span class="card-name">${esc(track.name)}</span>
          <span class="card-overall">${track.draft ? "Draft" : overallLabel(track.overall)}</span>
          <span class="card-counts">${counts}</span>
          <span class="card-who">${esc(who)}</span>
          <span class="card-issue">${esc(leadIssue(track.submission))}</span>
        </button>
        <div class="card-detail">${detail}</div>
      </article>
    `;
  }).join("");
  return `
    <div class="page-head">
      <div>
        <h2>Management</h2>
        <p class="lede">${Unit}-wise rollup for ${esc(formatDay(board.date))}. Open a ${unit} to read the checks behind the colour.</p>
      </div>
      <div class="head-actions">
        ${dateBar()}
        ${reportActions("day")}
        ${state.signedIn && openTracks(board.tracks).length ? `<button type="button" class="text-btn" data-action="email-report" data-report="unfiled">Email unfiled</button>` : ""}
      </div>
    </div>
    <div class="stats" aria-label="${Unit} colours">
      <div class="stat red"><strong>${board.summary.red}</strong><span>Red ${unit}s</span></div>
      <div class="stat amber"><strong>${board.summary.amber}</strong><span>Amber ${unit}s</span></div>
      <div class="stat green"><strong>${board.summary.green}</strong><span>Green ${unit}s</span></div>
      <div class="stat missing"><strong>${board.summary.missing}</strong><span>Not filed</span></div>
    </div>
    <div class="stats" aria-label="Check colours">
      <div class="stat red"><strong>${board.check_counts.red}</strong><span>Red checks</span></div>
      <div class="stat amber"><strong>${board.check_counts.amber}</strong><span>Amber checks</span></div>
      <div class="stat green"><strong>${board.check_counts.green}</strong><span>Green checks</span></div>
      <div class="stat missing"><strong>${board.summary.missing}</strong><span>${Unit}s waiting</span></div>
    </div>
    <p class="attention">${esc(attention(board.tracks))}</p>
    <div class="cards">${cards}</div>
  `;
}

function openTracks(tracks) {
  return (tracks || []).filter((track) => !track.submission?.finalized);
}

function reportActions(kind) {
  return `
    <div class="report-actions">
      <button type="button" class="text-btn" data-action="export-report" data-report="${kind}" data-format="xlsx">Excel</button>
      <button type="button" class="text-btn" data-action="export-report" data-report="${kind}" data-format="pdf">PDF</button>
      ${kind === "day" ? `<button type="button" class="text-btn" data-action="export-report" data-report="day" data-format="pptx">Slides</button>` : ""}
      ${state.signedIn ? `<button type="button" class="text-btn" data-action="email-report" data-report="${kind}">Email</button>` : ""}
    </div>
  `;
}

function renderSearch() {
  return `
    <div class="page-head">
      <div>
        <h2>Search</h2>
        <p class="lede">Find a comment, check name, person, or ticket number such as INC0012345 in ${esc(currentScope()?.name || "this scope")}, including drafts.</p>
      </div>
      ${state.search ? reportActions("search") : ""}
    </div>
    <form class="search-form" data-form="search">
      <label>
        <span class="sr-only">Search text or ticket number</span>
        <input name="q" type="search" value="${esc(state.query)}" placeholder="Search text or ticket number" maxlength="80">
      </label>
      <button type="submit" class="primary">Search</button>
    </form>
    ${renderSearchResults()}
  `;
}

function searchSummary(payload) {
  const shown = payload.shown ?? payload.results.length;
  const total = payload.total ?? shown;
  if (!payload.results.length) return "";
  if (total > shown) {
    const exported = Math.min(total, payload.export_limit || total);
    const coverage = exported < total ? `the first ${exported.toLocaleString()}` : "every match";
    return `Showing ${shown} of ${total}. Excel and PDF include ${coverage}.`;
  }
  return `${total} matching ${total === 1 ? "check" : "checks"}.`;
}

function renderSearchResults() {
  if (!state.search) return "";
  const results = state.search.results;
  if (!results.length) {
    return `<p class="search-empty">No checks match “${esc(state.search.q)}”.</p>`;
  }
  const summary = searchSummary(state.search);
  const rows = results.map((item) => `
    <button type="button" class="search-hit" data-action="open-day" data-date="${esc(item.check_date)}" data-track-id="${item.track_id}">
      <span class="pill ${item.status}">${overallLabel(item.status)}</span>
      <span>
        <strong>${esc(item.track_name)}</strong>
        <span class="search-meta">${esc([item.scope_name, item.country_name, formatDay(item.check_date)].filter(Boolean).join(" · "))}${item.submitted_by ? ` · ${esc(item.submitted_by)}` : ""}${item.finalized ? "" : " · Draft"}</span>
        <span class="search-title">${esc(item.task_title)}</span>
        ${item.comment ? `<span class="search-text">${esc(item.comment)}</span>` : ""}
        ${item.reference ? `<span class="item-ref">${esc(item.reference)}</span>` : ""}
      </span>
    </button>
  `).join("");
  return `<p class="search-count">${esc(summary)}</p><div class="search-results" aria-label="Search results">${rows}</div>`;
}

function renderHistory() {
  const history = state.history;
  const head = history.dates.map((day) => {
    const [, month, date] = day.split("-");
    const monthName = new Date(Number(day.slice(0, 4)), Number(month) - 1, 1)
      .toLocaleDateString(undefined, { month: "short" });
    return `<th title="${esc(formatDay(day))}"><span class="day-num">${Number(date)}</span><span class="day-mon">${esc(monthName)}</span></th>`;
  }).join("");
  const rows = history.tracks.map((track) => {
    const cells = track.days.map((day) => {
      const status = day.overall || "missing";
      const label = `${track.name}, ${formatDay(day.date)}, ${overallLabel(day.overall)}`;
      return `<td><button type="button" class="cell ${status}" data-action="open-day" data-date="${day.date}" data-track-id="${track.id}" title="${esc(label)}" aria-label="${esc(label)}"></button></td>`;
    }).join("");
    return `<tr><th class="track-col">${esc(track.name)}</th>${cells}</tr>`;
  }).join("");
  return `
    <div class="page-head">
      <div>
        <h2>History</h2>
        <p class="lede">Each cell is that track's overall colour. Choose a cell to open the day on the management view.</p>
      </div>
      <div>
        ${dateBar()}
        <div class="range" style="margin-top:8px">
          ${reportActions("history")}
          <button type="button" class="text-btn" data-action="history-days" data-days="14" aria-pressed="${state.historyDays === 14}">14 days</button>
          <button type="button" class="text-btn" data-action="history-days" data-days="30" aria-pressed="${state.historyDays === 30}">30 days</button>
        </div>
      </div>
    </div>
    <div class="matrix-wrap">
      <table class="matrix">
        <thead><tr><th class="track-col">Track</th>${head}</tr></thead>
        <tbody>${rows}</tbody>
      </table>
    </div>
    <div class="legend">
      <span><i class="green"></i>Green</span>
      <span><i class="amber"></i>Amber</span>
      <span><i class="red"></i>Red</span>
      <span><i class="missing"></i>Not filed</span>
    </div>
  `;
}

function itsmRows(rows) {
  if (!rows.length) return `<p class="lede">None returned.</p>`;
  return `
    <div class="matrix-wrap">
      <table class="itsm-table">
        <thead><tr><th>Number</th><th>Summary</th><th>State</th><th>Priority</th><th>Updated</th></tr></thead>
        <tbody>
          ${rows.map((row) => `
            <tr>
              <td>${esc(row.number)}</td>
              <td>${esc(row.title)}</td>
              <td>${esc(row.state)}</td>
              <td>${esc(row.priority)}</td>
              <td>${esc(row.updated)}</td>
            </tr>
          `).join("")}
        </tbody>
      </table>
    </div>
  `;
}

function renderItsm() {
  const itsm = state.itsm;
  if (!itsm) return `<section class="panel"><p class="lede">Loading the ITSM dashboard…</p></section>`;
  if (!itsm.configured) {
    return `
      <div class="page-head"><div><h2>ITSM</h2><p class="lede">This page reads open incidents and requests from the ITSM tool.</p></div></div>
      <section class="panel"><p>An admin needs to save the ITSM address on the Admin page before this dashboard can load.</p></section>
    `;
  }
  return `
    <div class="page-head">
      <div>
        <h2>ITSM</h2>
        <p class="lede">Open incidents and requests from ${esc(itsm.base_url)}.</p>
      </div>
      <button type="button" class="text-btn" data-action="reload-itsm">Refresh</button>
    </div>
    ${itsm.error ? `<p class="banner error">${esc(itsm.error)}</p>` : ""}
    <div class="stats">
      <div class="stat red"><strong>${itsm.summary.incidents}</strong><span>Open incidents</span></div>
      <div class="stat amber"><strong>${itsm.summary.requests}</strong><span>Open requests</span></div>
      <div class="stat missing"><strong>${itsm.summary.priority_one}</strong><span>Priority 1</span></div>
    </div>
    <section class="panel">
      <h3>Incidents</h3>
      ${itsmRows(itsm.incidents)}
    </section>
    <section class="panel" style="margin-top:16px">
      <h3>Requests</h3>
      ${itsmRows(itsm.requests)}
    </section>
  `;
}

function renderHelp() {
  return `
    <div class="page-head">
      <div>
        <h2>How to use Daily Health</h2>
        <p class="lede">This site is for an internal network. It is where each operations track files a daily health check, and where others read the result.</p>
      </div>
    </div>
    <section class="panel help-page">
      <div class="help-block">
        <h3>Who uses each view</h3>
        <ul>
          <li><strong>My track</strong> is for the person who files that track's checks for the day. In SRP2 this is a tech for the selected country. Anyone can read the checks. Filing needs a sign-in.</li>
          <li><strong>Management</strong> is for people who need the day's colour for every track, and the comment behind a red or amber check.</li>
          <li><strong>History</strong> is for anyone looking back across earlier days.</li>
          <li><strong>Admin</strong> is for the person who maintains tracks, checks, the logo, and the banner colour. Sign-in is required. The default username is admin.</li>
        </ul>
      </div>
      <div class="help-block">
        <h3>SRP1 and SRP2</h3>
        <p>Use the scope switch at the top of the page. SRP1 keeps the existing tracks. SRP2 is organized by country, and each country has its own techs and checks. An admin adds those countries, techs, and checks on the Admin page.</p>
      </div>
      <div class="help-block">
        <h3>Filing a daily check</h3>
        <p>Open My track, choose the day and your track, and read the checks. To file, sign in, enter your name, and mark every check green, amber, or red. Save draft keeps what you have so far, even when required details are still missing. Submit files the final result.</p>
        <p>The track colour follows the checks: red if any check is red, amber if any remaining check is amber, otherwise green.</p>
      </div>
      <div class="help-block">
        <h3>Red and amber</h3>
        <p>Red and amber need both a comment and a service request or incident number, such as INC0012345, SR123456, or RITM0012345. Green can be saved with the number left blank. Search finds that text or ticket number across every day.</p>
      </div>
      <div class="help-block">
        <h3>Past days</h3>
        <p>Past days can be opened from My track, Management, or History, but they cannot be changed. Only today can be filed or updated.</p>
      </div>
      <div class="help-block">
        <h3>Task list and reports</h3>
        <p>An admin can import the Excel task list. Management, History, and Search can export the current view as Excel or PDF. A signed-in person can email both files. Management can also download the day as slides, with the rollup, every red and amber issue, open tracks, and each check with its guidance, comment, and ticket. Search keeps the query in the address, so a link such as #search?q=INC0012345 opens the same matches. On the screen, a long search shows the first 50 and the full count. Excel and PDF include every match.</p>
        <p>Email goes only to addresses an admin has saved. Management can also email the tracks that are still a draft or not submitted.</p>
        <p>ITSM shows open incidents and requests from the connected tool. The address and token are saved on the Admin page.</p>
      </div>
      <div class="help-block">
        <h3>Admin</h3>
        <p>Anyone can read My track, Management, History, Search, and ITSM without signing in. Sign in with a local account or an Active Directory account to file a daily check or email a report. After sign-in, the page welcomes you by name. An admin can add users, choose admin or user roles, save the directory settings, install the HTTPS certificate, publish a scrolling news or maintenance notice, and read the app and container logs.</p>
      </div>
    </section>
  `;
}

function renderLogin() {
  return `
    <div class="page-head">
      <div>
        <h2>Sign in</h2>
        <p class="lede">Use a local account or an Active Directory account. Viewing stays open without this login. Filing a check, emailing a report, and admin changes need a sign-in.</p>
      </div>
    </div>
    <section class="panel login-panel">
      <form data-form="login" class="login-form">
        <label>
          <span>Username</span>
          <input name="username" type="text" autocomplete="username" required>
        </label>
        <label>
          <span>Password</span>
          <input name="password" type="password" autocomplete="current-password" required>
        </label>
        <button type="submit" class="primary">Sign in</button>
      </form>
    </section>
  `;
}

function accessAdmin() {
  const users = (state.users || []).map((user) => `
    <div class="check-row">
      <div>
        <strong>${esc(user.display_name)}</strong>
        <p class="lede">${esc(user.username)} · ${esc(user.source === "ad" ? "Active Directory" : "Local")} · ${esc(user.role)}${user.active ? "" : " · inactive"}</p>
      </div>
      <div class="row-actions">
        <button type="button" class="text-btn" data-action="toggle-role" data-user-id="${user.id}" data-role="${user.role === "admin" ? "user" : "admin"}">${user.role === "admin" ? "Make user" : "Make admin"}</button>
        <button type="button" class="text-btn" data-action="toggle-user" data-user-id="${user.id}" data-active="${user.active ? "0" : "1"}">${user.active ? "Disable" : "Enable"}</button>
      </div>
    </div>
  `).join("");
  const logLines = (state.logs?.lines || []).map((line) => esc(line)).join("\n");
  return `
    <section class="panel" style="margin-bottom:16px">
      <h3>Users and roles</h3>
      <p class="lede">Local users sign in with the password saved here. Active Directory users are added the first time they sign in, as users. An admin can then give that account the admin role.</p>
      <form data-form="add-user" class="brand-form">
        <label><span>Username</span><input name="username" type="text" maxlength="80" required></label>
        <label><span>Password</span><input name="password" type="password" minlength="8" required></label>
        <label><span>Role</span>
          <select name="role">
            <option value="user">User</option>
            <option value="admin">Admin</option>
          </select>
        </label>
        <button type="submit" class="primary">Add local user</button>
      </form>
      ${users || `<p class="lede">No users yet.</p>`}
    </section>
    <section class="panel" style="margin-bottom:16px">
      <h3>Active Directory</h3>
      <p class="lede">When this is on, a person who is not a local user can sign in with their directory account. The directory password is not stored.</p>
      <form data-form="ad" class="brand-form">
        <label class="check-line"><input name="enabled" type="checkbox" ${state.ad?.enabled ? "checked" : ""}><span>Use Active Directory sign-in</span></label>
        <label><span>Directory server</span><input name="host" type="text" value="${esc(state.ad?.host || "")}" placeholder="dc.company.com"></label>
        <label><span>Port</span><input name="port" type="number" min="1" max="65535" value="${esc(state.ad?.port || 636)}"></label>
        <label><span>Domain</span><input name="domain" type="text" value="${esc(state.ad?.domain || "")}" placeholder="company.com"></label>
        <label class="check-line"><input name="use_tls" type="checkbox" ${state.ad?.use_tls === false ? "" : "checked"}><span>Use LDAPS</span></label>
        <label class="check-line"><input name="verify" type="checkbox" ${state.ad?.verify ? "checked" : ""}><span>Verify the directory certificate</span></label>
        <button type="submit" class="primary">Save directory</button>
      </form>
    </section>
    <section class="panel" style="margin-bottom:16px">
      <h3>HTTPS certificate</h3>
      <p class="lede">${state.tls?.installed ? "A certificate is saved. Restart the site to serve HTTPS on port 8080. HTTP on that same port then redirects to HTTPS." : "Upload a PEM certificate and its private key. After a restart, the site serves HTTPS on port 8080 and redirects HTTP to HTTPS."}</p>
      <form data-form="tls" class="brand-form">
        <label><span>Certificate</span><input name="certificate" type="file" accept=".pem,.crt,.cer" required></label>
        <label><span>Private key</span><input name="private_key" type="file" accept=".pem,.key" required></label>
        <button type="submit" class="primary">Save certificate</button>
      </form>
      ${state.tls?.installed ? `<button type="button" class="text-btn danger" data-action="remove-tls">Remove certificate</button>` : ""}
    </section>
    <section class="panel" style="margin-bottom:16px">
      <h3>Logs</h3>
      <p class="lede">App logs are the site messages. Container logs are the output the container writes, the same stream shown by the container log command. Showing ${esc(state.logs?.shown || 0)} of ${esc(state.logs?.total || 0)} lines.</p>
      <div class="inline-actions">
        <button type="button" class="text-btn" data-action="show-logs" data-source="app">App logs</button>
        <button type="button" class="text-btn" data-action="show-logs" data-source="container">Container logs</button>
        <button type="button" class="text-btn" data-action="refresh-logs">Refresh</button>
        <a class="text-btn" href="/api/logs/download?source=${esc(state.logSource || "app")}">Download</a>
      </div>
      <pre class="log-view" aria-label="Logs">${logLines || "No log lines yet."}</pre>
    </section>
  `;
}

function renderChecks() {
  if (!state.signedIn) return renderLogin();
  if (!state.admin) {
    return `
      <div class="page-head">
        <div>
          <h2>Signed in</h2>
          <p class="lede">${esc(state.username)} is signed in as a user. Admin pages stay with an admin account.</p>
        </div>
        <button type="button" class="text-btn" data-action="logout">Sign out</button>
      </div>
    `;
  }
  const tracks = state.adminTracks.length ? state.adminTracks : state.tracks;
  const current = tracks.find((track) => track.id === state.trackId);
  const rows = state.tasks.map((task) => `
    <div class="check-row ${task.active ? "" : "inactive"}" data-task-id="${task.id}">
      <input class="task-title" type="text" value="${esc(task.title)}" aria-label="Check title" maxlength="120" ${task.active ? "" : "disabled"}>
      <textarea class="task-guidance" rows="2" aria-label="Guidance" maxlength="400" ${task.active ? "" : "disabled"}>${esc(task.guidance)}</textarea>
      <div class="row-actions">
        ${task.active ? `
          <button type="button" class="text-btn" data-action="move-task" data-move="up">Up</button>
          <button type="button" class="text-btn" data-action="move-task" data-move="down">Down</button>
          <button type="button" class="text-btn" data-action="save-task">Save</button>
          <button type="button" class="text-btn danger" data-action="remove-task">Remove</button>
        ` : `
          <button type="button" class="text-btn" data-action="restore-task">Restore</button>
        `}
      </div>
    </div>
  `).join("");
  return `
    <div class="page-head">
      <div>
        <h2>Admin</h2>
        <p class="lede">Add or remove ${unitName()}s and the checks each ${unitName()} answers. A removed item that was already filed stays in history.</p>
      </div>
      <button type="button" class="text-btn" data-action="logout">Sign out</button>
    </div>
    <section class="panel" style="margin-bottom:16px">
      <h3>Import a task list</h3>
      <p class="lede">Use the Excel template. Columns are Track, Check title, What good looks like, and Order. A matching check is updated. A new ${unitName()} is added to ${esc(currentScope()?.name || "SRP1")}${usesCountries() && state.countryId ? ` / ${esc(state.countries.find((country) => country.id === state.countryId)?.name || "")}` : ""}.</p>
      <form data-form="import-tasks" class="inline-actions" style="margin-top:12px">
        <input id="task-import" type="file" accept=".xlsx,.csv" aria-label="Task list file" required>
        <button type="submit" class="primary">Import</button>
      </form>
    </section>
    <section class="panel" style="margin-bottom:16px">
      <h3>ITSM connection</h3>
      <p class="lede">The ITSM page reads ServiceNow-style incident and request tables. The token stays on this server.</p>
      <form data-form="itsm" class="brand-form">
        <label>
          <span>ITSM address</span>
          <input name="base_url" type="url" required value="${esc(state.itsm?.base_url || "")}" placeholder="https://company.service-now.com">
        </label>
        <label>
          <span>API token</span>
          <input name="token" type="password" autocomplete="off" placeholder="${state.itsm?.has_secret ? "Saved. Enter a new token to replace it." : "Bearer token"}">
        </label>
        <label>
          <span>Username</span>
          <input name="username" type="text" value="${esc(state.itsm?.username || "")}" placeholder="Only when the tool uses a username and password">
        </label>
        <label>
          <span>Password</span>
          <input name="password" type="password" autocomplete="off" placeholder="Leave blank to keep the saved secret">
        </label>
        <button type="submit" class="primary">Save ITSM connection</button>
      </form>
    </section>
    <section class="panel" style="margin-bottom:16px">
      <h3>Database</h3>
      <p class="lede">Filings stay in a file on the pod volume until you point this at Postgres. The password stays on this server and is not shown again. An empty Postgres database receives a copy of the current filings.</p>
      <form data-form="database" class="brand-form">
        <label>
          <span>Where filings are stored</span>
          <select name="engine" aria-label="Database type">
            <option value="sqlite" ${state.database?.engine === "postgres" ? "" : "selected"}>Built-in file</option>
            <option value="postgres" ${state.database?.engine === "postgres" ? "selected" : ""}>Postgres</option>
          </select>
        </label>
        <label>
          <span>Host</span>
          <input name="host" type="text" value="${esc(state.database?.host || "")}" placeholder="postgres.internal" autocomplete="off">
        </label>
        <label>
          <span>Port</span>
          <input name="port" type="number" min="1" max="65535" value="${esc(state.database?.port || 5432)}">
        </label>
        <label>
          <span>Database name</span>
          <input name="name" type="text" value="${esc(state.database?.name || "")}" autocomplete="off">
        </label>
        <label>
          <span>User</span>
          <input name="user" type="text" value="${esc(state.database?.user || "")}" autocomplete="off">
        </label>
        <label>
          <span>Password</span>
          <input name="password" type="password" autocomplete="off" placeholder="${state.database?.has_password ? "Saved. Enter a new password to replace it." : "Database password"}">
        </label>
        <label>
          <span>SSL</span>
          <select name="sslmode" aria-label="SSL mode">
            ${["disable", "prefer", "require"].map((mode) => `<option value="${mode}" ${state.database?.sslmode === mode ? "selected" : ""}>${mode}</option>`).join("")}
          </select>
        </label>
        <button type="submit" class="primary">Save database</button>
      </form>
    </section>
    <section class="panel" style="margin-bottom:16px">
      <h3>Email</h3>
      <p class="lede">Reports can be emailed once this server can reach your mail server. Mail is sent only to the addresses below. The password stays on this server and is not shown again.</p>
      <form data-form="mail" class="brand-form">
        <label>
          <span>Mail server</span>
          <input name="host" type="text" value="${esc(state.mail?.host || "")}" placeholder="smtp.company.com" autocomplete="off">
        </label>
        <label>
          <span>Port</span>
          <input name="port" type="number" min="1" max="65535" value="${esc(state.mail?.port || 587)}">
        </label>
        <label>
          <span>Username</span>
          <input name="username" type="text" value="${esc(state.mail?.username || "")}" autocomplete="off">
        </label>
        <label>
          <span>Password</span>
          <input name="password" type="password" autocomplete="off" placeholder="${state.mail?.has_password ? "Saved. Enter a new password to replace it." : "Leave blank if the server needs no password"}">
        </label>
        <label>
          <span>From address</span>
          <input name="from_address" type="email" value="${esc(state.mail?.from_address || "")}" placeholder="health@company.com">
        </label>
        <label class="check-line">
          <input name="use_tls" type="checkbox" ${state.mail?.use_tls === false ? "" : "checked"}>
          <span>Use TLS</span>
        </label>
        <label>
          <span>Recipients</span>
          <textarea name="recipients" rows="3" placeholder="ops@company.com">${esc((state.mail?.recipients || []).join("\n"))}</textarea>
        </label>
        <button type="submit" class="primary">Save mail server</button>
      </form>
    </section>
    <section class="panel" style="margin-bottom:16px">
      <h3>Appearance</h3>
      <form data-form="branding" class="brand-form">
        <label>
          <span>Banner colour</span>
          <input id="banner-color" type="color" value="${esc(state.branding.banner_color)}" aria-label="Banner colour">
        </label>
        <label>
          <span>Company logo</span>
          <input id="logo-file" type="file" accept="image/png,image/jpeg,image/webp,image/gif" aria-label="Company logo">
        </label>
        ${state.branding.has_logo ? `<img class="logo-preview" src="/api/branding/logo?v=${state.branding.logo_version || 0}" alt="Current company logo">` : `<p class="lede">PNG, JPEG, WEBP, or GIF. Up to 512 KB.</p>`}
        <div class="inline-actions">
          <button type="submit" class="primary">Save appearance</button>
          ${state.branding.has_logo ? `<button type="button" class="text-btn danger" data-action="remove-logo">Remove logo</button>` : ""}
        </div>
      </form>
    </section>
    <section class="panel" style="margin-bottom:16px">
      <h3>Page notice</h3>
      <p class="lede">Show a maintenance note or news as a scrolling message at the top of every page. Leave it off to hide the message.</p>
      <form data-form="notice" class="brand-form">
        <label class="check-line"><input name="enabled" type="checkbox" ${state.notice?.enabled ? "checked" : ""}><span>Show this message on the site</span></label>
        <label><span>Type</span>
          <select name="kind">
            <option value="news" ${state.notice?.kind === "maintenance" ? "" : "selected"}>News</option>
            <option value="maintenance" ${state.notice?.kind === "maintenance" ? "selected" : ""}>Maintenance</option>
          </select>
        </label>
        <label><span>Message</span><textarea name="text" rows="3" maxlength="400" placeholder="The site will be unavailable tonight from 22:00.">${esc(state.notice?.text || "")}</textarea></label>
        <button type="submit" class="primary">Save notice</button>
      </form>
    </section>
    ${accessAdmin()}
    ${countryAdmin()}
    ${usesCountries() && !state.countryId ? `<section class="panel"><p class="lede">${selectedCountryIds().length ? "Select one country to add or change its techs and checks." : "Add a country before adding techs and checks."}</p></section>` : `
    ${trackPicker(tracks)}
    <div class="split">
      <section class="panel">
        <h3>${unitName(true)} name</h3>
        <form data-form="rename-track" class="inline-actions" style="margin-top:12px">
          <input id="track-name" type="text" value="${esc(current?.name || "")}" maxlength="120" aria-label="${unitName(true)} name" ${current ? "" : "disabled"}>
          <button type="submit" class="primary" ${current ? "" : "disabled"}>Rename</button>
          ${current?.active === false
            ? `<button type="button" class="text-btn" data-action="restore-track">Restore ${unitName()}</button>`
            : `<button type="button" class="text-btn danger" data-action="remove-track" ${current ? "" : "disabled"}>Remove ${unitName()}</button>`}
        </form>
      </section>
      <section class="panel">
        <h3>Add a ${unitName()}</h3>
        <form data-form="add-track" class="inline-actions" style="margin-top:12px">
          <input id="new-track-name" type="text" maxlength="120" placeholder="Network" aria-label="New ${unitName()} name">
          <button type="submit" class="primary">Add ${unitName()}</button>
        </form>
      </section>
    </div>
    <section class="panel" style="margin-top:16px">
      <h3>${esc(current?.name || unitName(true))} checks</h3>
      ${current?.active === false ? `<p class="lede">This ${unitName()} is removed. Restore it before adding checks.</p>` : `
        <form data-form="add-task" class="check-row">
          <input id="new-task-title" type="text" maxlength="120" placeholder="New check" aria-label="New check title">
          <textarea id="new-task-guidance" rows="2" maxlength="400" placeholder="What good looks like" aria-label="New check guidance"></textarea>
          <button type="submit" class="primary">Add check</button>
        </form>
      `}
      ${rows || `<p class="lede">No checks yet.</p>`}
    </section>
    `}
  `;
}

function countryAdmin() {
  if (!usesCountries()) return "";
  const current = state.countries.find((country) => country.id === state.countryId);
  return `
    <section class="panel" style="margin-bottom:16px">
      <h3>Countries</h3>
      <p class="lede">Each country keeps its own techs and checks. Tick one country, two countries, or All countries at the top of the page. Select one country to edit its techs.</p>
      <form data-form="add-country" class="inline-actions">
        <input id="new-country-name" type="text" maxlength="80" placeholder="Country name" aria-label="New country name">
        <button type="submit" class="primary">Add country</button>
      </form>
      ${current ? `<p><button type="button" class="text-btn danger" data-action="remove-country">Remove ${esc(current.name)}</button></p>` : ""}
    </section>
  `;
}

function render() {
  const viewTitle = state.view === "track" && usesCountries() ? "My tech" : (VIEW_TITLES[state.view] || "Daily Health");
  document.title = `${viewTitle} · Daily Health`;
  if (state.fatal) {
    appEl.innerHTML = shell(`
      <section class="panel">
        <h2>This view did not load</h2>
        <p class="lede">${esc(state.fatal)}</p>
        <button type="button" class="primary" data-action="retry" style="margin-top:12px">Try again</button>
      </section>
    `);
    return;
  }
  const views = {
    track: renderTrack,
    manage: renderManage,
    history: renderHistory,
    search: renderSearch,
    checks: renderChecks,
    itsm: renderItsm,
    help: renderHelp,
  };
  appEl.innerHTML = shell(views[state.view]());
}

function updateProgress() {
  const tasks = state.entry?.tasks || [];
  const done = tasks.filter((task) => state.draft[task.id]?.status).length;
  const progress = document.getElementById("progress");
  if (progress) progress.textContent = `${done} of ${tasks.length} checks marked`;
}

function syncCard(card) {
  const selected = card.querySelector("input[type=radio]:checked");
  const status = selected ? selected.value : "";
  state.draft[card.dataset.taskId].status = status;
  card.dataset.status = status;
  card.classList.remove("invalid");
  card.querySelector(".field-error")?.remove();
  card.querySelectorAll(".rag-opt").forEach((option) => {
    option.classList.toggle("is-selected", option.querySelector("input").checked);
  });
  const required = status === "red" || status === "amber";
  card.querySelector(".comment-label").textContent = required ? "Comment (required)" : "Note (optional)";
  const area = card.querySelector("textarea");
  area.setAttribute("aria-required", required ? "true" : "false");
  area.placeholder = required
    ? "What is wrong, who is affected, and what happens next?"
    : "Optional note";
  const referenceField = card.querySelector(".reference-field");
  referenceField.hidden = !required;
  referenceField.querySelector("input").setAttribute("aria-required", required ? "true" : "false");
  updateProgress();
}

function validateDraft() {
  const fields = [];
  if (state.submittedBy.trim().length < 2) {
    fields.push({ field: "submitted_by", message: "Enter your name." });
  }
  for (const task of state.entry.tasks) {
    const item = state.draft[task.id];
    if (!item?.status) {
      fields.push({ task_id: task.id, field: "status", message: "Choose green, amber, or red." });
    } else if ((item.status === "red" || item.status === "amber") && !meaningful(item.comment)) {
      fields.push({
        task_id: task.id,
        field: "comment",
        message: "Amber and red need a comment that describes the issue.",
      });
    } else if (item.status === "red" || item.status === "amber") {
      const message = referenceError(item.reference);
      if (message) fields.push({ task_id: task.id, field: "reference", message });
    }
  }
  return fields;
}

function showSavedDialog(message) {
  document.getElementById("saved-dialog")?.remove();
  const dialog = document.createElement("dialog");
  dialog.id = "saved-dialog";
  dialog.className = "saved-dialog";
  dialog.innerHTML = `
    <h2>Saved</h2>
    <p>${esc(message)}</p>
    <button type="button" class="primary">OK</button>
  `;
  dialog.querySelector("button").addEventListener("click", () => dialog.close());
  dialog.addEventListener("close", () => dialog.remove());
  document.body.appendChild(dialog);
  dialog.showModal();
}

function reportPath(kind, format) {
  if (kind === "history") return withPlace(`/api/reports/history?days=${state.historyDays}&end=${state.date}&format=${format}`);
  if (kind === "search") return withPlace(`/api/reports/search?q=${encodeURIComponent(state.search?.q || "")}&format=${format}`);
  return withPlace(`/api/reports/day?date=${state.date}&format=${format}`);
}

async function exportReport(kind, format) {
  if (kind === "search" && (state.search?.q || "").length < 2) {
    setBanner("error", "Search before exporting the report.");
    return;
  }
  try {
    const response = await fetch(reportPath(kind, format));
    if (!response.ok) {
      const text = await response.text();
      let message = "The report could not be downloaded.";
      try {
        const payload = JSON.parse(text);
        if (typeof payload.detail === "string") message = payload.detail;
      } catch {
        // The response was not JSON.
      }
      throw new Error(message);
    }
    const blob = await response.blob();
    const match = /filename="([^"]+)"/.exec(response.headers.get("Content-Disposition") || "");
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = match ? match[1] : `daily-health-${kind}.${format === "pdf" ? "pdf" : format === "pptx" ? "pptx" : "xlsx"}`;
    link.click();
    URL.revokeObjectURL(url);
  } catch (error) {
    setBanner("error", error.message);
  }
}

async function showEmailDialog(kind) {
  if (kind === "search" && (state.search?.q || "").length < 2) {
    setBanner("error", "Search before emailing the report.");
    return;
  }
  if (kind === "unfiled" && !openTracks(state.board?.tracks).length) {
    setBanner("error", "Every track is submitted for this day.");
    return;
  }
  let mail;
  try {
    mail = await api("/api/mail");
  } catch (error) {
    setBanner("error", errorMessage(error));
    return;
  }
  state.mail = mail;
  if (!mail.configured) {
    setBanner("error", "An admin needs to save the mail server on the Admin page.");
    return;
  }
  const recipients = mail.recipients || [];
  if (!recipients.length) {
    setBanner("error", "An admin needs to add the people who can receive reports.");
    return;
  }
  document.getElementById("saved-dialog")?.remove();
  const dialog = document.createElement("dialog");
  dialog.id = "saved-dialog";
  dialog.className = "saved-dialog";
  const options = recipients.map((address) => `<option value="${esc(address)}">${esc(address)}</option>`).join("");
  const heading = kind === "unfiled" ? "Email unfiled tracks" : "Email report";
  const lede = kind === "unfiled"
    ? "Tracks that are still a draft or not submitted are attached as Excel and PDF."
    : "The Excel and PDF files are attached.";
  dialog.innerHTML = `
    <h2>${heading}</h2>
    <p>${lede}</p>
    <form>
      <label>
        <span>To</span>
        <select name="to">${options}</select>
      </label>
      <div class="inline-actions">
        <button type="submit" class="primary">Send</button>
        <button type="button" class="text-btn">Cancel</button>
      </div>
    </form>
  `;
  dialog.querySelector(".text-btn").addEventListener("click", () => dialog.close());
  dialog.querySelector("form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const to = String(new FormData(event.target).get("to") || "").trim();
    const button = event.target.querySelector("button[type=submit]");
    button.disabled = true;
    try {
      await api("/api/reports/email", {
        method: "POST",
        body: JSON.stringify({
          kind,
          to,
          date: state.date,
          days: state.historyDays,
          q: state.search?.q || "",
          scope_id: state.scopeId,
          country_id: usesCountries() ? state.countryId : null,
          country_ids: usesCountries() ? selectedCountryIds().join(",") : null,
        }),
      });
      dialog.close();
      setBanner("ok", `Report sent to ${to}.`);
    } catch (error) {
      button.disabled = false;
      setBanner("error", errorMessage(error));
    }
  });
  dialog.addEventListener("close", () => dialog.remove());
  document.body.appendChild(dialog);
  dialog.showModal();
}

async function saveEntry(finalize = true) {
  if (!state.signedIn) {
    setBanner("error", "Sign in to make changes.");
    return;
  }
  if (state.entry?.editable === false || state.date < state.today) {
    setBanner("error", "A past day cannot be changed.");
    return;
  }
  const submitButton = document.getElementById("save-entry");
  const draftButton = document.getElementById("save-draft");
  if (finalize) {
    const fields = validateDraft();
    if (fields.length) {
      showFieldErrors(fields);
      setBanner("error", "Some checks still need attention.");
      return;
    }
  }
  for (const button of [submitButton, draftButton]) {
    if (!button) continue;
    button.disabled = true;
    if (button === (finalize ? submitButton : draftButton)) button.textContent = "Saving…";
  }
  try {
    await api("/api/submissions", {
      method: "POST",
      body: JSON.stringify({
        track_id: state.trackId,
        check_date: state.date,
        submitted_by: state.submittedBy.trim(),
        finalize,
        items: state.entry.tasks.flatMap((task) => {
          const draft = state.draft[task.id];
          if (!finalize && !draft.status) return [];
          const attention = draft.status === "red" || draft.status === "amber";
          return [{
            task_id: task.id,
            status: draft.status,
            comment: draft.comment,
            reference: attention ? draft.reference.trim() : "",
          }];
        }),
      }),
    });
    if (state.submittedBy.trim()) localStorage.setItem("health.submittedBy", state.submittedBy.trim());
    await loadEntry();
    render();
    const trackName = state.entry.track.name;
    showSavedDialog(
      finalize
        ? `${trackName} for ${formatDay(state.date)} has been submitted. Overall: ${overallLabel(state.entry.submission?.overall)}.`
        : `${trackName} for ${formatDay(state.date)} has been saved as a draft. Submit it when the required details are complete.`,
    );
  } catch (error) {
    const fieldsFromServer = error.payload?.detail?.fields;
    if (Array.isArray(fieldsFromServer) && fieldsFromServer.length) showFieldErrors(fieldsFromServer);
    if (error.status === 422 && /checklist changed/i.test(errorMessage(error))) {
      await loadEntry();
      render();
    } else {
      if (submitButton) {
        submitButton.disabled = false;
        submitButton.textContent = "Submit";
      }
      if (draftButton) {
        draftButton.disabled = false;
        draftButton.textContent = "Save draft";
      }
    }
    setBanner("error", errorMessage(error));
  }
}

async function pickScope(id) {
  if (!id || id === state.scopeId) return;
  state.scopeId = id;
  state.countryId = null;
  await loadCountries();
  rememberPlace();
  await reloadTrackLists();
  await refresh();
}

async function applyCountrySelection() {
  syncEditCountry();
  rememberPlace();
  await reloadTrackLists();
  await refresh();
}

async function setCountryAll(checked) {
  state.countryAll = checked;
  state.countryIds = checked ? state.countries.map((country) => country.id) : [];
  await applyCountrySelection();
}

async function toggleCountry(id, checked) {
  const ids = new Set(selectedCountryIds());
  if (checked) ids.add(id);
  else ids.delete(id);
  state.countryIds = [...ids];
  state.countryAll = state.countries.length > 0 && state.countryIds.length === state.countries.length;
  await applyCountrySelection();
}

async function pickCountry(id) {
  state.countryAll = false;
  state.countryIds = id ? [id] : [];
  await applyCountrySelection();
}

async function addCountry(form) {
  const name = form.querySelector("input").value.trim();
  try {
    const country = await api("/api/countries", {
      method: "POST",
      body: JSON.stringify({ scope_id: state.scopeId, name }),
    });
    await loadCountries();
    state.countryAll = false;
    state.countryIds = [country.id];
    syncEditCountry();
    rememberPlace();
    await reloadTrackLists();
    await refresh();
    setBanner("ok", `${country.name} added.`);
  } catch (error) {
    setBanner("error", errorMessage(error));
  }
}

async function removeCountry() {
  if (!state.countryId) return;
  try {
    await api(`/api/countries/${state.countryId}`, { method: "DELETE" });
    state.countryId = null;
    await loadCountries();
    rememberPlace();
    await reloadTrackLists();
    await refresh();
    setBanner("ok", "Country removed.");
  } catch (error) {
    setBanner("error", errorMessage(error));
  }
}

async function pickTrack(id) {
  state.trackId = id;
  localStorage.setItem("health.trackId", String(id));
  if (state.view === "track") await loadEntry();
  if (state.view === "checks" && state.admin) await loadTasks();
  render();
}

async function reloadTrackLists() {
  state.tracks = await api(withPlace("/api/tracks"));
  if (state.admin) state.adminTracks = await api(withPlace("/api/tracks?include_inactive=true"));
  const pool = state.admin && state.view === "checks" ? state.adminTracks : state.tracks;
  if (!pool.some((track) => track.id === state.trackId)) {
    state.trackId = pool.find((track) => track.active !== false)?.id ?? pool[0]?.id ?? null;
    localStorage.setItem("health.trackId", String(state.trackId ?? ""));
  }
}

async function shiftDate(days) {
  const next = addDays(state.date, days);
  if (next > state.today) return;
  state.date = next;
  await refresh();
}

async function goToday() {
  const meta = await api("/api/meta");
  state.today = meta.today;
  state.timezone = meta.timezone;
  state.date = meta.today;
  await refresh();
}

async function importTasks(form) {
  const file = form.querySelector("#task-import").files[0];
  if (!file) return;
  if (usesCountries() && !state.countryId) {
    setBanner("error", "Choose a country before importing.");
    return;
  }
  const body = new FormData();
  body.append("file", file);
  if (state.scopeId) body.append("scope_id", String(state.scopeId));
  if (usesCountries() && state.countryId) body.append("country_id", String(state.countryId));
  const button = form.querySelector("button");
  button.disabled = true;
  try {
    const result = await api("/api/tasks/import", { method: "POST", body, headers: {} });
    await reloadTrackLists();
    if (state.trackId) await loadTasks();
    render();
    const problems = result.errors?.length ? ` ${result.errors.length} row${result.errors.length === 1 ? "" : "s"} need attention.` : "";
    setBanner("ok", `Imported ${result.created_checks} new checks and updated ${result.updated_checks}. Tracks added: ${result.created_tracks}.${problems}`);
  } catch (error) {
    setBanner("error", errorMessage(error));
    button.disabled = false;
  }
}

async function saveDatabase(form) {
  const payload = {
    engine: form.engine.value,
    host: form.host.value.trim(),
    port: Number(form.port.value || 5432),
    name: form.name.value.trim(),
    user: form.user.value.trim(),
    sslmode: form.sslmode.value,
  };
  if (form.password.value) payload.password = form.password.value;
  try {
    state.database = await api("/api/database", { method: "PUT", body: JSON.stringify(payload) });
    form.password.value = "";
    render();
    const copied = state.database.copied ? " Existing filings were copied." : "";
    setBanner("ok", state.database.engine === "postgres" ? `Postgres is now in use.${copied}` : "The built-in database is now in use.");
  } catch (error) {
    setBanner("error", errorMessage(error));
  }
}

async function saveItsm(form) {
  const payload = {
    base_url: form.base_url.value.trim(),
    username: form.username.value.trim(),
  };
  if (form.token.value.trim()) payload.token = form.token.value.trim();
  if (form.password.value.trim()) payload.password = form.password.value.trim();
  try {
    state.itsm = { ...(await api("/api/itsm", { method: "PUT", body: JSON.stringify(payload) })) };
    form.token.value = "";
    form.password.value = "";
    render();
    setBanner("ok", "ITSM connection saved.");
  } catch (error) {
    setBanner("error", errorMessage(error));
  }
}

async function addTrack(form) {
  const name = form.querySelector("input").value.trim();
  const payload = { name, scope_id: state.scopeId };
  if (usesCountries()) payload.country_id = state.countryId;
  try {
    const track = await api("/api/tracks", { method: "POST", body: JSON.stringify(payload) });
    state.trackId = track.id;
    await reloadTrackLists();
    localStorage.setItem("health.trackId", String(track.id));
    await loadTasks();
    render();
    setBanner("ok", `${track.name} added.`);
  } catch (error) {
    setBanner("error", errorMessage(error));
  }
}

async function renameTrack(form) {
  const name = form.querySelector("input").value.trim();
  try {
    const track = await api(`/api/tracks/${state.trackId}`, {
      method: "PATCH",
      body: JSON.stringify({ name }),
    });
    await reloadTrackLists();
    render();
    setBanner("ok", `Track renamed to ${track.name}.`);
  } catch (error) {
    setBanner("error", errorMessage(error));
  }
}

async function addTask(form) {
  const title = form.querySelector("#new-task-title").value.trim();
  const guidance = form.querySelector("#new-task-guidance").value.trim();
  try {
    await api("/api/tasks", {
      method: "POST",
      body: JSON.stringify({ track_id: state.trackId, title, guidance }),
    });
    await loadTasks();
    render();
    setBanner("ok", "Check added.");
  } catch (error) {
    setBanner("error", errorMessage(error));
  }
}

async function saveTask(row) {
  const title = row.querySelector(".task-title").value.trim();
  const guidance = row.querySelector(".task-guidance").value.trim();
  try {
    await api(`/api/tasks/${row.dataset.taskId}`, {
      method: "PATCH",
      body: JSON.stringify({ title, guidance }),
    });
    await loadTasks();
    render();
    setBanner("ok", "Check saved.");
  } catch (error) {
    setBanner("error", errorMessage(error));
  }
}

async function moveTask(row, direction) {
  try {
    await api(`/api/tasks/${row.dataset.taskId}`, {
      method: "PATCH",
      body: JSON.stringify({ move: direction }),
    });
    await loadTasks();
    render();
  } catch (error) {
    setBanner("error", errorMessage(error));
  }
}

async function login(form) {
  try {
    const session = await api("/api/login", {
      method: "POST",
      body: JSON.stringify({
        username: form.querySelector("[name=username]").value,
        password: form.querySelector("[name=password]").value,
      }),
    });
    state.admin = Boolean(session.admin);
    state.signedIn = true;
    state.username = session.username || "";
    state.displayName = session.display_name || session.username || "";
    state.role = session.role || "";
    await refresh();
    setBanner("ok", "Signed in.");
  } catch (error) {
    setBanner("error", errorMessage(error));
  }
}

function readLogoFile(file) {
  return new Promise((resolve, reject) => {
    if (!file) {
      resolve(null);
      return;
    }
    if (file.size > 512000) {
      reject(new Error("Logo must be 512 KB or smaller."));
      return;
    }
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = () => reject(new Error("Could not read that logo."));
    reader.readAsDataURL(file);
  });
}

async function saveBranding(form) {
  try {
    const logo = await readLogoFile(form.querySelector("#logo-file").files[0]);
    const saved = await api("/api/branding", {
      method: "PUT",
      body: JSON.stringify({
        banner_color: form.querySelector("#banner-color").value,
        ...(logo ? { logo_data_url: logo } : {}),
      }),
    });
    state.branding = { ...saved, logo_version: Date.now() };
    render();
    setBanner("ok", "Appearance saved.");
  } catch (error) {
    setBanner("error", error.payload ? errorMessage(error) : error.message);
  }
}

async function saveNotice(form) {
  try {
    state.notice = await api("/api/notice", {
      method: "PUT",
      body: JSON.stringify({
        enabled: form.enabled.checked,
        kind: form.kind.value,
        text: form.text.value,
      }),
    });
    render();
    setBanner("ok", state.notice.enabled ? "Notice saved." : "Notice hidden.");
  } catch (error) {
    setBanner("error", errorMessage(error));
  }
}

async function removeLogo() {
  try {
    const saved = await api("/api/branding", {
      method: "PUT",
      body: JSON.stringify({
        banner_color: state.branding.banner_color,
        remove_logo: true,
      }),
    });
    state.branding = { ...saved, logo_version: Date.now() };
    render();
    setBanner("ok", "Logo removed.");
  } catch (error) {
    setBanner("error", errorMessage(error));
  }
}

async function logout() {
  try {
    await api("/api/logout", { method: "POST" });
  } catch (error) {
    setBanner("error", errorMessage(error));
    return;
  }
  state.admin = false;
  state.signedIn = false;
  state.username = "";
  state.displayName = "";
  state.role = "";
  state.adminTracks = [];
  state.tasks = [];
  render();
}

async function removeTrack() {
  if (!state.trackId) return;
  try {
    const result = await api(`/api/tracks/${state.trackId}`, { method: "DELETE" });
    await reloadTrackLists();
    if (state.trackId) await loadTasks();
    else state.tasks = [];
    render();
    setBanner("ok", result.kept_history
      ? "Track removed from the daily form. Days already filed stay in history."
      : "Track removed.");
  } catch (error) {
    setBanner("error", errorMessage(error));
  }
}

async function restoreTrack() {
  try {
    await api(`/api/tracks/${state.trackId}`, {
      method: "PATCH",
      body: JSON.stringify({ active: true }),
    });
    await reloadTrackLists();
    await loadTasks();
    render();
    setBanner("ok", "Track restored.");
  } catch (error) {
    setBanner("error", errorMessage(error));
  }
}

async function removeTask(row) {
  try {
    const result = await api(`/api/tasks/${row.dataset.taskId}`, { method: "DELETE" });
    await loadTasks();
    render();
    setBanner("ok", result.kept_history
      ? "Check removed from new updates. Past days still show it."
      : "Check removed.");
  } catch (error) {
    setBanner("error", errorMessage(error));
  }
}

async function restoreTask(row) {
  try {
    await api(`/api/tasks/${row.dataset.taskId}`, {
      method: "PATCH",
      body: JSON.stringify({ active: true }),
    });
    await loadTasks();
    render();
    setBanner("ok", "Check restored.");
  } catch (error) {
    setBanner("error", errorMessage(error));
  }
}

function onClick(event) {
  const nav = event.target.closest("[data-nav]");
  if (nav) {
    if (location.hash !== `#${nav.dataset.nav}`) location.hash = nav.dataset.nav;
    return;
  }
  const action = event.target.closest("[data-action]");
  if (!action) return;
  const name = action.dataset.action;
  if (name === "retry") refresh();
  if (name === "today") goToday();
  if (name === "shift") shiftDate(Number(action.dataset.days));
  if (name === "pick-track") pickTrack(Number(action.dataset.trackId));
  if (name === "pick-scope") pickScope(Number(action.dataset.scopeId));
  if (name === "pick-country") pickCountry(Number(action.dataset.countryId));
  if (name === "remove-country") removeCountry();
  if (name === "save-draft") saveEntry(false);
  if (name === "save-entry") saveEntry(true);
  if (name === "export-report") exportReport(action.dataset.report, action.dataset.format);
  if (name === "email-report") {
    if (!state.signedIn) {
      setBanner("error", "Sign in to email a report.");
      return;
    }
    showEmailDialog(action.dataset.report);
  }
  if (name === "reload-itsm") refresh();
  if (name === "toggle-track") {
    const id = Number(action.dataset.trackId);
    state.openTrackId = state.openTrackId === id ? null : id;
    render();
  }
  if (name === "open-day") {
    state.date = action.dataset.date;
    state.openTrackId = Number(action.dataset.trackId);
    if (location.hash !== "#manage") location.hash = "manage";
    else refresh();
  }
  if (name === "history-days") {
    state.historyDays = Number(action.dataset.days);
    refresh();
  }
  if (name === "save-task") saveTask(action.closest(".check-row"));
  if (name === "move-task") moveTask(action.closest(".check-row"), action.dataset.move);
  if (name === "remove-task") removeTask(action.closest(".check-row"));
  if (name === "restore-task") restoreTask(action.closest(".check-row"));
  if (name === "remove-track") removeTrack();
  if (name === "restore-track") restoreTrack();
  if (name === "logout") logout();
  if (name === "remove-logo") removeLogo();
  if (name === "toggle-role") setUserRole(Number(action.dataset.userId), action.dataset.role);
  if (name === "toggle-user") setUserActive(Number(action.dataset.userId), action.dataset.active === "1");
  if (name === "remove-tls") removeTls();
  if (name === "show-logs") showLogs(action.dataset.source);
  if (name === "refresh-logs") showLogs(state.logSource || "app");
}

function onInput(event) {
  if (event.target.id === "banner-color") {
    document.documentElement.style.setProperty("--banner", event.target.value);
    document.documentElement.style.setProperty("--banner-ink", inkFor(event.target.value));
    return;
  }
  if (event.target.id === "submitted-by") {
    state.submittedBy = event.target.value;
    document.querySelector(".name-field")?.classList.remove("invalid");
    return;
  }
  const card = event.target.closest(".task-card");
  if (!card || card.classList.contains("locked")) return;
  if (event.target.matches("textarea")) {
    state.draft[card.dataset.taskId].comment = event.target.value;
  } else if (event.target.matches(".reference-input")) {
    state.draft[card.dataset.taskId].reference = event.target.value;
  } else {
    return;
  }
  card.classList.remove("invalid");
  card.querySelector(".field-error")?.remove();
}

function onChange(event) {
  if (event.target.id === "country-all") {
    setCountryAll(event.target.checked);
    return;
  }
  if (event.target.classList.contains("country-box")) {
    toggleCountry(Number(event.target.value), event.target.checked);
    return;
  }
  if (event.target.id === "check-date") {
    const next = event.target.value;
    if (!next || next > state.today) {
      event.target.value = state.date;
      return;
    }
    state.date = next;
    refresh();
    return;
  }
  const card = event.target.closest(".task-card");
  if (card?.classList.contains("locked")) return;
  if (card && event.target.matches("input[type=radio]")) syncCard(card);
}

function onSubmit(event) {
  event.preventDefault();
  const form = event.target;
  if (form.dataset.form === "add-track") addTrack(form);
  if (form.dataset.form === "add-country") addCountry(form);
  if (form.dataset.form === "rename-track") renameTrack(form);
  if (form.dataset.form === "add-task") addTask(form);
  if (form.dataset.form === "login") login(form);
  if (form.dataset.form === "branding") saveBranding(form);
  if (form.dataset.form === "notice") saveNotice(form);
  if (form.dataset.form === "import-tasks") importTasks(form);
  if (form.dataset.form === "itsm") saveItsm(form);
  if (form.dataset.form === "database") saveDatabase(form);
  if (form.dataset.form === "mail") saveMail(form);
  if (form.dataset.form === "add-user") addUser(form);
  if (form.dataset.form === "ad") saveAd(form);
  if (form.dataset.form === "tls") saveTls(form);
  if (form.dataset.form === "search") runSearch(form);
}

async function addUser(form) {
  const data = Object.fromEntries(new FormData(form));
  try {
    await api("/api/users", {
      method: "POST",
      body: JSON.stringify({
        username: data.username,
        password: data.password,
        role: data.role,
      }),
    });
    await refresh();
    setBanner("ok", "Local user added.");
  } catch (error) {
    setBanner("error", errorMessage(error));
  }
}

async function setUserRole(id, role) {
  try {
    await api(`/api/users/${id}`, { method: "PATCH", body: JSON.stringify({ role }) });
    await refresh();
    setBanner("ok", "Role saved.");
  } catch (error) {
    setBanner("error", errorMessage(error));
  }
}

async function setUserActive(id, active) {
  try {
    await api(`/api/users/${id}`, { method: "PATCH", body: JSON.stringify({ active }) });
    await refresh();
    setBanner("ok", active ? "User enabled." : "User disabled.");
  } catch (error) {
    setBanner("error", errorMessage(error));
  }
}

async function saveAd(form) {
  try {
    state.ad = await api("/api/ad", {
      method: "PUT",
      body: JSON.stringify({
        enabled: form.enabled.checked,
        host: form.host.value.trim(),
        port: Number(form.port.value || 636),
        domain: form.domain.value.trim(),
        use_tls: form.use_tls.checked,
        verify: form.verify.checked,
      }),
    });
    render();
    setBanner("ok", "Directory settings saved.");
  } catch (error) {
    setBanner("error", errorMessage(error));
  }
}

async function saveTls(form) {
  const body = new FormData();
  body.append("certificate", form.certificate.files[0]);
  body.append("private_key", form.private_key.files[0]);
  try {
    state.tls = await api("/api/tls", { method: "POST", body, headers: {} });
    render();
    setBanner("ok", "Certificate saved. Restart the site to serve HTTPS on port 8080.");
  } catch (error) {
    setBanner("error", errorMessage(error));
  }
}

async function removeTls() {
  try {
    state.tls = await api("/api/tls", { method: "DELETE" });
    render();
    setBanner("ok", "Certificate removed. Restart the site to stop HTTPS.");
  } catch (error) {
    setBanner("error", errorMessage(error));
  }
}

async function showLogs(source) {
  state.logSource = source === "container" ? "container" : "app";
  try {
    state.logs = await api(`/api/logs?source=${state.logSource}&lines=200`);
    render();
  } catch (error) {
    setBanner("error", errorMessage(error));
  }
}

async function saveMail(form) {
  const data = Object.fromEntries(new FormData(form));
  try {
    state.mail = await api("/api/mail", {
      method: "PUT",
      body: JSON.stringify({
        host: data.host || "",
        port: Number(data.port || 587),
        username: data.username || "",
        password: data.password || "",
        from_address: data.from_address || "",
        use_tls: Boolean(form.querySelector("[name=use_tls]").checked),
        recipients: data.recipients || "",
      }),
    });
    render();
    setBanner("ok", "Mail server saved.");
  } catch (error) {
    setBanner("error", errorMessage(error));
  }
}

async function loadSearch() {
  const q = state.query.trim();
  if (q.length < 2) {
    state.search = null;
    return;
  }
  state.search = await api(withPlace(`/api/search?q=${encodeURIComponent(q)}`));
}

async function runSearch(form) {
  const q = String(new FormData(form).get("q") || "").trim();
  state.query = q;
  writeRoute("search", q.length >= 2 ? q : "");
  if (q.length < 2) {
    state.search = null;
    render();
    setBanner("error", "Enter at least 2 characters.");
    return;
  }
  try {
    await loadSearch();
    render();
  } catch (error) {
    setBanner("error", errorMessage(error));
  }
}

window.addEventListener("hashchange", () => {
  const route = routeFromLocation();
  if (!VIEWS.includes(route.view)) return;
  const query = route.view === "search" ? route.q : state.query;
  if (route.view === state.view && query === state.query) return;
  state.view = route.view;
  if (route.view === "search") state.query = route.q;
  refresh();
});

window.addEventListener("click", onClick, true);
appEl.addEventListener("input", onInput);
appEl.addEventListener("change", onChange);
appEl.addEventListener("submit", onSubmit);

async function init() {
  try {
    const meta = await api("/api/meta");
    state.branding = { ...(await api("/api/branding")), logo_version: Date.now() };
    state.notice = await api("/api/notice");
    const session = await api("/api/session");
    state.admin = Boolean(session.admin);
    state.signedIn = Boolean(session.signed_in);
    state.username = session.username || "";
    state.displayName = session.display_name || session.username || "";
    state.role = session.role || "";
    state.today = meta.today;
    state.timezone = meta.timezone;
    state.date = meta.today;
    state.scopes = await api("/api/scopes");
    const savedScope = Number(localStorage.getItem("health.scopeId"));
    state.scopeId = state.scopes.some((item) => item.id === savedScope)
      ? savedScope
      : state.scopes.find((item) => item.name === "SRP1")?.id ?? state.scopes[0]?.id ?? null;
    const savedCountry = Number(localStorage.getItem("health.countryId"));
    state.countryId = Number.isFinite(savedCountry) && savedCountry > 0 ? savedCountry : null;
    await loadCountries();
    rememberPlace();
    state.tracks = await api(withPlace("/api/tracks"));
    ensureTrack();
    const route = routeFromLocation();
    state.view = VIEWS.includes(route.view) ? route.view : "track";
    if (state.view === "search") state.query = route.q;
    writeRoute(state.view, state.view === "search" ? state.query : "");
    await refresh();
  } catch (error) {
    state.fatal = errorMessage(error);
    render();
  }
}

init();
