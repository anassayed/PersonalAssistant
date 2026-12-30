const el = (id) => document.getElementById(id);
const dayFormat = new Intl.DateTimeFormat("en-GB", {
  weekday: "long", day: "numeric", month: "long", timeZone: "Asia/Kolkata",
});
const timeFormat = new Intl.DateTimeFormat("en-GB", {
  hour: "2-digit", minute: "2-digit", hourCycle: "h23", timeZone: "Asia/Kolkata",
});
const dateTimeFormat = new Intl.DateTimeFormat("en-GB", {
  day: "numeric", month: "short", hour: "2-digit", minute: "2-digit",
  hourCycle: "h23", timeZone: "Asia/Kolkata",
});
const state = { active: null, detail: null, plans: [], settings: null, busy: false };

function item(tag, text, className) {
  const element = document.createElement(tag);
  element.textContent = text;
  if (className) element.className = className;
  return element;
}

async function api(path, body) {
  const response = await fetch(path, body === undefined ? {} : {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Workday-Request": "1" },
    body: JSON.stringify(body),
  });
  if (!response.ok) {
    const error = await response.json().catch(() => ({}));
    const detail = Array.isArray(error.detail) ? error.detail.map((part) => part.msg).join(" ") : error.detail;
    throw new Error(detail || `Request failed (${response.status}).`);
  }
  return response.json();
}

function showStatus(message, error = false) {
  el("status").textContent = message;
  el("status").dataset.error = String(error);
  el("status").hidden = !message;
}

function setBusy(busy) {
  state.busy = busy;
  for (const button of document.querySelectorAll("[data-action], .plan-button, #new-toggle")) {
    button.disabled = busy;
  }
}

function renderPlans() {
  el("plans").replaceChildren();
  if (!state.plans.length) el("plans").append(item("p", "No plans saved yet.", "muted"));
  for (const id of state.plans) {
    const button = item("button", id, "plan-button");
    button.type = "button";
    button.disabled = state.busy;
    if (id === state.active) button.setAttribute("aria-current", "true");
    button.addEventListener("click", () => selectPlan(id).catch((error) => showStatus(error.message, true)));
    el("plans").append(button);
  }
}

function range(slot) {
  return `${timeFormat.format(new Date(slot[0]))}–${timeFormat.format(new Date(slot[1]))}`;
}

function safeSource(raw) {
  try {
    const url = new URL(raw);
    const hosts = ["mail.google.com", "calendar.google.com", "www.google.com"];
    if (url.protocol === "https:" && (hosts.includes(url.hostname) || url.hostname.endsWith(".atlassian.net"))) {
      return url.href;
    }
  } catch {}
  return null;
}

function renderReview(review) {
  el("preview-form").hidden = !!review;
  el("review-detail").hidden = !review;
  el("review-status").hidden = !review;
  if (!review) return;

  const complete = review.applied_event_ids.length === review.additions.length;
  const status = complete ? "applied" : review.status;
  el("review-status").textContent = status[0].toUpperCase() + status.slice(1);
  el("review-status").dataset.status = status;
  const calendar = review.additions[0].calendar;
  const target = calendar === "primary" ? "Primary calendar" : calendar;
  el("review-meta").textContent = `Version ${review.plan_version} · ${target}`
    + (review.seed_fixture ? " · Synthetic batch with intentional overlaps" : "");
  el("additions").replaceChildren(...review.additions.map((addition) => {
    const row = item("li", "");
    row.append(item("strong", addition.title), item("span",
      `${dateTimeFormat.format(new Date(addition.start))}–${timeFormat.format(new Date(addition.end))} IST`));
    return row;
  }));
  const specific = calendar !== "primary";
  el("decision-actions").hidden = review.status !== "pending";
  el("apply").hidden = review.status !== "approved" || complete || !specific;
  const verified = review.applied_event_ids.length;
  const note = complete ? `${verified} ${verified === 1 ? "addition" : "additions"} verified in Calendar.`
    : !specific ? "Revise the plan to create a preview with a specific Calendar ID."
      : review.status === "approved" ? "Apply checks Calendar availability again before creating events."
        : review.status === "rejected" ? "Revise this plan before requesting a new review."
          : "Approval records a local decision.";
  el("review-note").textContent = note;
  el("review-note").hidden = false;
}

function renderPlan(detail) {
  state.detail = detail;
  const { plan, review } = detail;
  el("empty").hidden = true;
  el("workspace").hidden = false;
  el("plan-id").textContent = state.active;
  el("day-title").textContent = dayFormat.format(new Date(`${plan.day}T12:00:00+05:30`));
  el("version").textContent = `Version ${plan.version}`;
  el("revise-panel").hidden = Boolean(plan.seed_fixture);

  const scheduled = Object.entries(plan.schedule)
    .filter(([, slot]) => slot !== null)
    .sort((a, b) => new Date(a[1][0]) - new Date(b[1][0]));
  el("block-count").textContent = `${scheduled.length} proposed ${scheduled.length === 1 ? "block" : "blocks"}`;
  el("schedule").replaceChildren(...scheduled.map(([title, slot]) => {
    const row = item("li", "");
    const label = plan.task_titles?.[title] ? `${title} · ${plan.task_titles[title]}` : title;
    row.append(item("span", range(slot), "slot-time"), item("span", label, "slot-title"));
    return row;
  }));
  const unscheduled = new Set(Object.entries(plan.schedule).filter(([, slot]) => slot === null).map(([title]) => title));
  if (!plan.seed_fixture && plan.source_refs.jira && !plan.durations["KAN-2"]) unscheduled.add("KAN-2");
  el("unscheduled").replaceChildren();
  for (const title of unscheduled) {
    el("unscheduled").append(item("p", plan.durations[title] ? `${title} · no available slot` : `${title} · needs an estimate`));
  }
  el("unscheduled").hidden = unscheduled.size === 0;

  const sourceNames = { gmail: "Gmail", jira: "Jira", calendar: "Google Calendar" };
  const links = Object.entries(plan.source_refs).flatMap(([kind, raw]) => {
    const url = safeSource(raw);
    if (!url) return [];
    const link = item("a", kind.startsWith("jira:") ? kind.split(":")[1] : sourceNames[kind] || kind);
    link.href = url;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    return [link];
  });
  if (!plan.source_refs.calendar) links.push(item("span", "Primary Calendar checked", "muted"));
  el("source-links").replaceChildren(...links);
  renderReview(review);
}

async function selectPlan(id, keepChanges = false) {
  state.active = id;
  const detail = await api(`/api/plans/${encodeURIComponent(id)}`);
  if (state.active !== id) return;
  renderPlans();
  if (!keepChanges) el("changes").hidden = true;
  renderPlan(detail);
}

function showChanges(before, after) {
  if (!before || !after) return;
  const changed = [];
  for (const title of new Set([...Object.keys(before), ...Object.keys(after)])) {
    const oldSlot = before[title];
    const newSlot = after[title];
    if (JSON.stringify(oldSlot ?? null) === JSON.stringify(newSlot ?? null)) continue;
    if (!oldSlot && newSlot) changed.push(`${title} added at ${range(newSlot)}`);
    else if (oldSlot && !newSlot) changed.push(`${title} dropped from ${range(oldSlot)}`);
    else changed.push(`${title} moved from ${range(oldSlot)} to ${range(newSlot)}`);
  }
  el("changes").replaceChildren(...(changed.length ? changed : ["Time blocks stayed in place."]).map((text) => item("li", text)));
  el("changes").hidden = false;
}

async function finishJob(path, body, planId, success, before = null) {
  if (state.busy) return false;
  setBusy(true);
  try {
    const start = await api(path, body);
    let job;
    do {
      await new Promise((resolve) => setTimeout(resolve, 700));
      job = await api(`/api/jobs/${start.job_id}`);
      showStatus(job.message, job.status === "failed");
    } while (job.status === "running");
    el("operation-output").textContent = job.output || "";
    el("activity").hidden = !job.output;
    if (job.status === "failed") return false;
    state.plans = await api("/api/plans");
    await selectPlan(planId);
    if (before) showChanges(before, state.detail.plan.schedule);
    showStatus(success);
    return true;
  } catch (error) {
    showStatus(error.message, true);
    return false;
  } finally {
    setBusy(false);
  }
}

async function updateReview(action, body) {
  if (state.busy || !state.active) return;
  setBusy(true);
  try {
    const review = await api(`/api/plans/${encodeURIComponent(state.active)}/${action}`, body);
    state.detail.review = review;
    renderReview(review);
    showStatus(action === "decision" ? `Review ${review.status}.` : "");
  } catch (error) {
    showStatus(error.message, true);
  } finally {
    setBusy(false);
  }
}

function openNew() {
  el("new-panel").hidden = false;
  el("new-plan").elements.namedItem("id").focus();
}
el("new-toggle").addEventListener("click", openNew);
el("new-close").addEventListener("click", () => { el("new-panel").hidden = true; });

el("new-plan").addEventListener("submit", async (event) => {
  event.preventDefault();
  const values = new FormData(event.currentTarget);
  const planId = values.get("id").trim();
  const created = await finishJob("/api/plans", {
    id: planId, day: values.get("day"), request: values.get("request"),
    prep_minutes: Number(values.get("prep")), from_time: values.get("from") || null,
    use_example_notes: values.has("notes"),
    agent_loop: values.has("agent"),
  }, planId, "Plan generated and saved.");
  if (created) el("new-panel").hidden = true;
});

el("revise-plan").addEventListener("submit", async (event) => {
  event.preventDefault();
  const values = new FormData(event.currentTarget);
  const jira = values.get("jira");
  const urgent = values.get("urgent");
  if (!jira && !urgent) {
    showStatus("Enter a Jira estimate or an urgent task duration.", true);
    return;
  }
  await finishJob(`/api/plans/${encodeURIComponent(state.active)}/revise`, {
    jira_minutes: jira ? Number(jira) : null, urgent_minutes: urgent ? Number(urgent) : null,
  }, state.active, "Plan revised. Review the new version before applying it.", state.detail.plan.schedule);
});

el("preview-form").addEventListener("submit", (event) => {
  event.preventDefault();
  updateReview("preview", { calendar_id: new FormData(event.currentTarget).get("calendar").trim() });
});
el("approve").addEventListener("click", () => updateReview("decision", {
  review_id: state.detail.review.id, decision: "approved",
}));
el("reject").addEventListener("click", () => updateReview("decision", {
  review_id: state.detail.review.id, decision: "rejected",
}));
el("apply").addEventListener("click", () => {
  const review = state.detail.review;
  if (review.status !== "approved" || !window.confirm("Add these approved events to the selected Google Calendar?")) return;
  finishJob(`/api/plans/${encodeURIComponent(state.active)}/apply`, { review_id: review.id },
    state.active, "Approved additions verified in Google Calendar.");
});

async function init() {
  [state.settings, state.plans] = await Promise.all([api("/api/settings"), api("/api/plans")]);
  el("new-plan").elements.namedItem("day").value = state.settings.today;
  el("preview-form").elements.namedItem("calendar").value = state.settings.calendar_id;
  el("config-warning").hidden = state.settings.google_configured;
  renderPlans();
  if (state.plans.length) await selectPlan(state.plans[0]);
  else openNew();
}
init().catch((error) => showStatus(error.message, true));
