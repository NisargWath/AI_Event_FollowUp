const eventSelect = document.getElementById("review-event");
const messageBox = document.getElementById("review-message");
const extractionList = document.getElementById("extraction-review-list");
const crmList = document.getElementById("crm-review-list");
const extractionCount = document.getElementById("extraction-review-count");
const crmCount = document.getElementById("crm-review-count");

async function api(url, options = {}) {
  const response = await fetch(url, {
    headers: {
      ...(options.body instanceof FormData
        ? {}
        : { "Content-Type": "application/json" }),
      ...options.headers,
    },
    ...options,
  });

  const data = await response.json().catch(() => ({}));

  if (!response.ok) {
    throw new Error(
      data.error || data.message || `Request failed (${response.status})`,
    );
  }

  return data;
}

function element(tag, className, value) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (value !== undefined && value !== null) node.textContent = value;
  return node;
}

function showMessage(message, isError = false) {
  messageBox.textContent = message;
  messageBox.classList.toggle("error", isError);
}

function emptyState(container, message) {
  container.replaceChildren(element("p", "review-empty", message));
}

function reviewNoteField() {
  const wrapper = element("label", "review-field");
  wrapper.append(element("span", "", "Review note (required)"));

  const input = element("textarea", "review-note");
  input.rows = 2;
  input.placeholder = "Explain your review decision...";
  input.required = true;

  wrapper.append(input);
  return { wrapper, input };
}

function addField(parent, label, value) {
  const row = element("div", "review-detail-row");
  row.append(element("strong", "", `${label}:`));
  row.append(element("span", "", value || "—"));
  parent.append(row);
}

async function loadEvents() {
  const data = await api("/api/events");
  const events = data.events || [];

  eventSelect.replaceChildren();
  events.forEach((event) => {
    const option = document.createElement("option");
    option.value = event.id;
    option.textContent = event.name;
    eventSelect.append(option);
  });

  if (events.length) {
    await loadReviews();
  } else {
    emptyState(extractionList, "No events available.");
    emptyState(crmList, "No events available.");
  }
}

async function loadReviews() {
  const eventId = eventSelect.value;
  if (!eventId) return;

  showMessage("Loading review items...");
  extractionList.replaceChildren();
  crmList.replaceChildren();

  try {
    const data = await api(`/api/events/${eventId}/notes`);
    const notes = data.notes || [];

    let extractionPending = 0;
    let crmPending = 0;

    for (const note of notes) {
      const noteId = note.id;

      let extraction = null;
      let match = null;

      try {
        const result = await api(`/api/notes/${noteId}/extraction`);
        extraction = result.record || result.extraction_record || result;
      } catch (error) {
        if (!String(error.message).includes("404")) {
          console.warn(`Could not load extraction for note ${noteId}:`, error);
        }
      }

      try {
        const result = await api(`/api/notes/${noteId}/match`);
        match = result.match || result;
      } catch (error) {
        if (!String(error.message).includes("404")) {
          console.warn(`Could not load CRM match for note ${noteId}:`, error);
        }
      }

      if (extraction && extraction.extraction) {
        const extracted = extraction.extraction;
        const reasons = extracted.review_reasons || [];

        if (extracted.needs_human_review || reasons.length) {
          extractionPending++;
          renderExtractionReview(note, extraction);
        }
      }

      if (match && ["needs_review", "no_match"].includes(match.status)) {
        crmPending++;
        renderCrmReview(note, match);
      }
    }

    extractionCount.textContent = extractionPending;
    crmCount.textContent = crmPending;

    if (!extractionPending) {
      emptyState(
        extractionList,
        "No pending extraction reviews for this event.",
      );
    }

    if (!crmPending) {
      emptyState(crmList, "No pending CRM match reviews for this event.");
    }

    showMessage(
      `Loaded ${notes.length} notes. ${extractionPending} extraction reviews and ${crmPending} CRM match reviews pending.`,
    );
  } catch (error) {
    showMessage(error.message, true);
    emptyState(extractionList, "Could not load extraction reviews.");
    emptyState(crmList, "Could not load CRM reviews.");
  }
}

function renderExtractionReview(note, record) {
  const extracted = record.extraction;
  const card = element("article", "review-item");

  card.append(element("h3", "", `Note #${note.id} — Extraction review`));
  addField(card, "Person", extracted.person_name);
  addField(card, "Company", extracted.company_name);
  addField(card, "Topic", extracted.conversation_topic);
  addField(card, "Follow-up", extracted.follow_up);

  const reasons = extracted.review_reasons || [];
  if (reasons.length) {
    const reasonBox = element("div", "review-details");
    reasonBox.append(element("strong", "", "Review reasons"));
    reasons.forEach((reason) => reasonBox.append(element("p", "", reason)));
    card.append(reasonBox);
  }

  const details = element("details", "review-details");
  details.append(element("summary", "", "View original extraction"));
  details.append(element("pre", "", JSON.stringify(extracted, null, 2)));
  card.append(details);

  const form = element("form", "review-form");
  const jsonLabel = element("label", "review-field");
  jsonLabel.append(element("span", "", "Edit extraction JSON"));

  const jsonInput = element("textarea", "review-json");
  jsonInput.rows = 14;
  jsonInput.value = JSON.stringify(extracted, null, 2);
  jsonLabel.append(jsonInput);

  const noteField = reviewNoteField();
  const submit = element("button", "primary-button", "Save extraction review");
  submit.type = "submit";

  form.append(jsonLabel, noteField.wrapper, submit);

  form.addEventListener("submit", async (event) => {
    event.preventDefault();

    let editedExtraction;
    try {
      editedExtraction = JSON.parse(jsonInput.value);
    } catch {
      showMessage(`Note #${note.id}: extraction must be valid JSON.`, true);
      return;
    }

    if (!noteField.input.value.trim()) {
      showMessage("Please provide a review note.", true);
      return;
    }

    try {
      await api(`/api/notes/${note.id}/extraction/edit`, {
        method: "POST",
        body: JSON.stringify({
          record_id: record.id,
          extraction: editedExtraction,
          note: noteField.input.value.trim(),
        }),
      });

      showMessage(
        `Extraction for note #${note.id} saved. Rebuild conversations to apply the changes.`,
      );
      await loadReviews();
    } catch (error) {
      showMessage(error.message, true);
    }
  });

  card.append(form);
  extractionList.append(card);
}

function renderCrmReview(note, match) {
  const card = element("article", "review-item");

  card.append(element("h3", "", `Note #${note.id} — CRM match review`));
  addField(card, "Status", match.status);
  addField(
    card,
    "Confidence",
    `${((match.confidence || 0) * 100).toFixed(1)}%`,
  );
  addField(card, "Reason", match.decision_reason);

  const candidates = match.candidates || [];
  const candidateSelect = document.createElement("select");
  candidateSelect.className = "review-select";

  const placeholder = document.createElement("option");
  placeholder.value = "";
  placeholder.textContent = "Select the correct CRM contact...";
  candidateSelect.append(placeholder);

  candidates.forEach((candidate) => {
    const option = document.createElement("option");
    option.value = candidate.contact_id;
    option.textContent =
      `${candidate.contact_name} — ${candidate.account_name || "No company"} ` +
      `(${(candidate.confidence * 100).toFixed(1)}%)`;
    candidateSelect.append(option);
  });

  const candidateBox = element("div", "review-details");
  candidateBox.append(element("strong", "", "Suggested CRM candidates"));

  candidates.forEach((candidate) => {
    const item = element("div", "review-candidate");
    item.append(element("strong", "", candidate.contact_name));
    item.append(element("span", "", candidate.account_name || "No company"));
    item.append(
      element(
        "span",
        "",
        `Confidence: ${(candidate.confidence * 100).toFixed(1)}%`,
      ),
    );
    (candidate.reasons || []).forEach((reason) => {
      item.append(element("small", "", reason));
    });
    candidateBox.append(item);
  });

  card.append(candidateBox);

  const form = element("form", "review-form");
  const selectLabel = element("label", "review-field");
  selectLabel.append(element("span", "", "Confirm existing CRM contact"));

  // Search all CRM contacts
  const searchInput = document.createElement("input");
  searchInput.type = "search";
  searchInput.placeholder = "Search by contact name, email, or company...";

  const searchButton = element("button", "secondary-button", "Search CRM");
  searchButton.type = "button";

  const searchMessage = element("small", "review-help", "");

  selectLabel.append(searchInput, searchButton, searchMessage, candidateSelect);

  searchButton.addEventListener("click", async () => {
    const query = searchInput.value.trim();

    if (query.length < 2) {
      searchMessage.textContent = "Enter at least 2 characters.";
      return;
    }

    searchButton.disabled = true;
    searchMessage.textContent = "Searching CRM...";

    try {
      const result = await api(
        `/api/crm/contacts?q=${encodeURIComponent(query)}`,
      );

      // Remove previous search results, preserving suggested candidates.
      [...candidateSelect.options]
        .filter((option) => option.dataset.searchResult === "true")
        .forEach((option) => option.remove());

      const contacts = result.contacts || [];

      contacts.forEach((contact) => {
        const option = document.createElement("option");
        option.value = contact.contact_id;
        option.dataset.searchResult = "true";

        option.textContent =
          `${contact.contact_name} — ${contact.account_name || "No company"}` +
          `${contact.email ? ` (${contact.email})` : ""}` +
          `${contact.job_title ? ` | ${contact.job_title}` : ""}`;

        candidateSelect.append(option);
      });

      searchMessage.textContent = contacts.length
        ? `${contacts.length} contact(s) found. Select one below.`
        : "No matching contacts found.";
    } catch (error) {
      searchMessage.textContent = error.message;
    } finally {
      searchButton.disabled = false;
    }
  });

  const noteField = reviewNoteField();
  const submit = element(
    "button",
    "primary-button",
    "Confirm selected contact",
  );
  submit.type = "submit";

  form.append(selectLabel, noteField.wrapper, submit);

  form.addEventListener("submit", async (event) => {
    event.preventDefault();

    if (!candidateSelect.value) {
      showMessage("Select a CRM contact first.", true);
      return;
    }

    if (!noteField.input.value.trim()) {
      showMessage("Please provide a review note.", true);
      return;
    }

    try {
      await api(`/api/notes/${note.id}/match/confirm`, {
        method: "POST",
        body: JSON.stringify({
          contact_id: Number(candidateSelect.value),
          note: noteField.input.value.trim(),
        }),
      });

      showMessage(
        `CRM match for note #${note.id} confirmed. Rebuild conversations to apply the change.`,
      );
      await loadReviews();
    } catch (error) {
      showMessage(error.message, true);
    }
  });

  card.append(form);

  if (["no_match", "needs_review"].includes(match.status)) {
    const newContactForm = buildNewContactForm(note.id);
    card.append(newContactForm);
  }

  crmList.append(card);
}

function buildNewContactForm(noteId) {
  const details = element("details", "review-details");
  details.append(element("summary", "", "Create a new CRM contact instead"));

  const form = element("form", "review-form");
  const name = document.createElement("input");
  name.placeholder = "Contact full name";
  name.required = true;

  const company = document.createElement("input");
  company.placeholder = "Company name";
  company.required = true;

  const email = document.createElement("input");
  email.type = "email";
  email.placeholder = "Email (optional)";

  const noteField = reviewNoteField();
  const submit = element(
    "button",
    "secondary-button",
    "Confirm as new contact",
  );
  submit.type = "submit";

  [name, company, email].forEach((input) => {
    const label = element("label", "review-field");
    label.append(element("span", "", input.placeholder));
    label.append(input);
    form.append(label);
  });

  form.append(noteField.wrapper, submit);

  form.addEventListener("submit", async (event) => {
    event.preventDefault();

    if (!noteField.input.value.trim()) {
      showMessage("Please provide a review note.", true);
      return;
    }

    try {
      await api(`/api/notes/${noteId}/match/confirm`, {
        method: "POST",
        body: JSON.stringify({
          resolution: "not_in_crm",
          new_contact: {
            name: name.value.trim(),
            company: company.value.trim(),
            email: email.value.trim() || null,
          },
          note: noteField.input.value.trim(),
        }),
      });

      showMessage(
        `New contact decision for note #${noteId} confirmed. Rebuild conversations to apply the change.`,
      );
      await loadReviews();
    } catch (error) {
      showMessage(error.message, true);
    }
  });

  details.append(form);
  return details;
}

eventSelect.addEventListener("change", loadReviews);

loadEvents().catch((error) => {
  showMessage(error.message, true);
});
