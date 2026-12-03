const eventSelect = document.getElementById("draft-event");
const modeSelect = document.getElementById("draft-mode");
const generateButton = document.getElementById("generate-drafts");
const messageBox = document.getElementById("draft-message");
const draftList = document.getElementById("draft-list");
const editor = document.getElementById("draft-editor");
const exportButton = document.getElementById("export-drafts");

let currentDrafts = [];
let selectedConversationId = null;

async function api(url, options = {}) {
  const response = await fetch(url, {
    headers: {
      "Content-Type": "application/json",
      ...options.headers,
    },
    ...options,
  });

  const data = await response.json().catch(() => ({}));

  if (!response.ok) {
    const message =
      (typeof data.error === "object" && data.error !== null
        ? data.error.message
        : data.error) ||
      data.message ||
      `Request failed (${response.status})`;

    throw new Error(message);
  }

  return data;
}

function el(tag, className, value) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (value !== undefined && value !== null) node.textContent = value;
  return node;
}

function showMessage(message, error = false) {
  messageBox.textContent = message;
  messageBox.classList.toggle("error", error);
}

function statusLabel(status) {
  return (status || "unknown").replaceAll("_", " ");
}

function updateStats(drafts) {
  document.getElementById("draft-total").textContent = drafts.length;
  document.getElementById("draft-pending").textContent = drafts.filter(
    (d) => d.status === "draft",
  ).length;
  document.getElementById("draft-approved").textContent = drafts.filter(
    (d) => d.status === "approved",
  ).length;
  document.getElementById("draft-sent").textContent = drafts.filter(
    (d) => d.status === "sent",
  ).length;
  document.getElementById("draft-count").textContent =
    `${drafts.length} draft${drafts.length === 1 ? "" : "s"}`;
}

async function loadEvents() {
  const data = await api("/api/events");
  const events = data.events || [];

  eventSelect.replaceChildren();

  if (!events.length) {
    eventSelect.append(new Option("No events available", ""));
    draftList.replaceChildren(el("p", "draft-empty", "Create an event first."));
    return;
  }

  events.forEach((event) => {
    eventSelect.append(new Option(event.name, event.id));
  });

  await loadDrafts();
}

async function loadDrafts() {
  const eventId = eventSelect.value;
  if (!eventId) return;

  showMessage("Loading drafts...");
  draftList.replaceChildren();
  editor.replaceChildren(
    el("p", "draft-empty", "Select a draft to review its email."),
  );
  selectedConversationId = null;
  document.getElementById("editor-status").textContent = "No draft selected";

  try {
    const data = await api(`/api/events/${eventId}/drafts`);
    currentDrafts = data.drafts || [];

    updateStats(currentDrafts);
    renderDraftList();

    showMessage(`Loaded ${currentDrafts.length} drafts.`);
  } catch (error) {
    showMessage(error.message, true);
    draftList.replaceChildren(el("p", "draft-empty", "Could not load drafts."));
  }
}

function renderDraftList() {
  draftList.replaceChildren();

  if (!currentDrafts.length) {
    draftList.append(
      el("p", "draft-empty", "No drafts generated for this event yet."),
    );
    return;
  }

  currentDrafts.forEach((draft) => {
    const item = el("button", "draft-list-item");
    item.type = "button";

    if (draft.conversation_id === selectedConversationId) {
      item.classList.add("selected");
    }

    const subject = el("strong", "", draft.subject || "Untitled draft");
    const status = el(
      "span",
      `draft-status status-${draft.status}`,
      statusLabel(draft.status),
    );
    const meta = el("small", "", `Conversation #${draft.conversation_id}`);

    item.append(subject, status, meta);

    item.addEventListener("click", () => selectDraft(draft.conversation_id));
    draftList.append(item);
  });
}

async function selectDraft(conversationId) {
  selectedConversationId = conversationId;
  renderDraftList();

  try {
    const draft = await api(`/api/conversations/${conversationId}/draft`);
    renderEditor(draft);
  } catch (error) {
    showMessage(error.message, true);
  }
}

function renderEditor(draft) {
  editor.replaceChildren();
  document.getElementById("editor-status").textContent = statusLabel(
    draft.status,
  );

  const grounding = draft.grounding || {};

  const meta = el("div", "draft-grounding");

  const method = grounding.method || "unknown";
  meta.append(el("p", "", `Generation method: ${method}`));

  if (draft.priority_score !== null && draft.priority_score !== undefined) {
    meta.append(el("p", "", `Priority score: ${draft.priority_score}`));
  }

  if (draft.priority_reason) {
    meta.append(el("p", "", `Priority reason: ${draft.priority_reason}`));
  }

  const recipient = grounding.recipient || {};
  meta.append(
    el(
      "p",
      "",
      `Recipient: ${recipient.name || "Unknown"} (${recipient.email || "Email unavailable"})`,
    ),
  );

  if (grounding.warnings?.length) {
    const warningBox = el("div", "draft-warning");
    warningBox.append(el("strong", "", "Warnings"));
    grounding.warnings.forEach((warning) =>
      warningBox.append(el("p", "", warning)),
    );
    meta.append(warningBox);
  }

  if (grounding.gate_reasons?.length) {
    const gateBox = el("div", "draft-warning");
    gateBox.append(el("strong", "", "Human review notes"));
    grounding.gate_reasons.forEach((reason) =>
      gateBox.append(el("p", "", reason)),
    );
    meta.append(gateBox);
  }

  editor.append(meta);

  const form = el("form", "draft-edit-form");

  const subjectLabel = el("label", "draft-field");
  subjectLabel.append(el("span", "", "Email subject"));

  const subject = el("input", "draft-input");
  subject.type = "text";
  subject.value = draft.subject || "";
  subject.required = true;
  subjectLabel.append(subject);

  const bodyLabel = el("label", "draft-field");
  bodyLabel.append(el("span", "", "Email body"));

  const body = el("textarea", "draft-body");
  body.value = draft.body || "";
  body.rows = 16;
  body.required = true;
  bodyLabel.append(body);

  form.append(subjectLabel, bodyLabel);

  if (draft.status === "draft") {
    const reviewNote = el("textarea", "draft-review-note");
    reviewNote.rows = 2;
    reviewNote.placeholder = "Required: explain your edits or review decision";

    const noteLabel = el("label", "draft-field");
    noteLabel.append(el("span", "", "Review note"));
    noteLabel.append(reviewNote);

    const actions = el("div", "draft-actions");

    const save = el("button", "primary-button", "Save Changes");
    save.type = "submit";

    const approve = el("button", "primary-button", "Approve");
    approve.type = "button";

    const reject = el("button", "secondary-button", "Reject");
    reject.type = "button";

    actions.append(save, approve, reject);
    form.append(noteLabel, actions);

    form.addEventListener("submit", async (event) => {
      event.preventDefault();

      if (!reviewNote.value.trim()) {
        showMessage("A review note is required to save changes.", true);
        return;
      }

      try {
        await api(`/api/conversations/${conversationIdOf(draft)}/draft`, {
          method: "PUT",
          body: JSON.stringify({
            subject: subject.value,
            body: body.value,
            review_note: reviewNote.value.trim(),
          }),
        });

        showMessage("Draft changes saved and audited.");
        await loadDrafts();
        await selectDraft(draft.conversation_id);
      } catch (error) {
        showMessage(error.message, true);
      }
    });

    approve.addEventListener("click", () =>
      transitionDraft(draft.conversation_id, "approve", reviewNote.value),
    );

    reject.addEventListener("click", () =>
      transitionDraft(draft.conversation_id, "reject", reviewNote.value),
    );
  } else {
    subject.disabled = true;
    body.disabled = true;

    if (draft.status === "approved") {
      const note = el("textarea", "draft-review-note");
      note.rows = 2;
      note.placeholder = "Required: note before marking as sent";

      const label = el("label", "draft-field");
      label.append(el("span", "", "Mark-sent review note"), note);

      const sent = el("button", "primary-button", "Mark as Sent");
      sent.type = "button";
      sent.addEventListener("click", () =>
        transitionDraft(draft.conversation_id, "mark-sent", note.value),
      );

      form.append(label, sent);
    }
  }

  editor.append(form);
}

function conversationIdOf(draft) {
  return draft.conversation_id;
}

async function transitionDraft(conversationId, action, note) {
  if (!note || !note.trim()) {
    showMessage("A review note is required.", true);
    return;
  }

  const labels = {
    approve: "approve",
    reject: "reject",
    "mark-sent": "mark as sent",
  };

  if (!confirm(`Are you sure you want to ${labels[action]} this draft?`)) {
    return;
  }

  try {
    await api(`/api/conversations/${conversationId}/draft/${action}`, {
      method: "POST",
      body: JSON.stringify({ review_note: note.trim() }),
    });

    showMessage(`Draft ${labels[action]} action completed.`);
    await loadDrafts();
    await selectDraft(conversationId);
  } catch (error) {
    showMessage(error.message, true);
  }
}

async function generateDrafts() {
  const eventId = eventSelect.value;
  if (!eventId) {
    showMessage("Select an event first.", true);
    return;
  }

  const mode = modeSelect.value;

  const warning =
    mode === "gemini"
      ? "Gemini AI generation may use your API quota. Continue?"
      : "Generate drafts using the offline template method?";

  if (!confirm(warning)) return;

  generateButton.disabled = true;
  generateButton.textContent = "Generating...";
  showMessage("Generating drafts. Please wait...");

  try {
    const result = await api(
      `/api/events/${eventId}/drafts?mode=${encodeURIComponent(mode)}`,
      { method: "POST" },
    );

    showMessage(
      `Generation completed. Created: ${result.created}, ` +
        `reused: ${result.reused}, protected: ${result.skipped_protected}, ` +
        `skipped: ${result.skipped_no_followup}.`,
    );

    await loadDrafts();
  } catch (error) {
    showMessage(error.message, true);
  } finally {
    generateButton.disabled = false;
    generateButton.textContent = "Generate Drafts";
  }
}
async function exportDrafts() {
  const eventId = eventSelect.value;

  if (!eventId) {
    showMessage("Please select an event first.", true);
    return;
  }

  try {
    exportButton.disabled = true;

    const response = await fetch(`/api/events/${eventId}/drafts/export`);

    if (!response.ok) {
      const data = await response.json().catch(() => ({}));
      throw new Error(data.error?.message || "CSV export failed.");
    }

    const blob = await response.blob();
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");

    link.href = url;
    link.download = `event_${eventId}_drafts.csv`;
    document.body.appendChild(link);
    link.click();
    link.remove();

    URL.revokeObjectURL(url);
    showMessage("Drafts exported successfully.");
  } catch (error) {
    showMessage(error.message, true);
  } finally {
    exportButton.disabled = !eventSelect.value;
  }
}

eventSelect.addEventListener("change", () => {
  exportButton.disabled = !eventSelect.value;
  loadDrafts();
});

generateButton.addEventListener("click", generateDrafts);
exportButton.addEventListener("click", exportDrafts);
loadEvents().catch((error) => showMessage(error.message, true));
