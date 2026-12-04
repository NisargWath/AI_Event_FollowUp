const conversationElements = {
  form: document.getElementById("build-conversations-form"),
  eventSelect: document.getElementById("conversation-event"),
  message: document.getElementById("conversation-message"),
  count: document.getElementById("conversation-count"),
  list: document.getElementById("conversations-list"),
  skippedCard: document.getElementById("skipped-notes-card"),
  skippedList: document.getElementById("skipped-notes-list"),
};

async function conversationRequest(url, options = {}) {
  const response = await fetch(url, options);
  const data = await response.json().catch(() => ({}));

  if (!response.ok) {
    const errorMessage =
      typeof data.error === "string"
        ? data.error
        : data.error?.message || data.message || "Request failed.";

    throw new Error(errorMessage);
  }

  return data;
}

function showConversationMessage(message, type = "") {
  let displayMessage = message;

  if (message && typeof message === "object") {
    displayMessage =
      message.message ||
      message.error ||
      message.detail ||
      "An unexpected response was received.";
  }

  conversationElements.message.textContent =
    typeof displayMessage === "string"
      ? displayMessage
      : String(displayMessage ?? "");

  conversationElements.message.className =
    `form-message conversation-feedback ${type}`.trim();
}

async function loadEventOptions() {
  try {
    const data = await conversationRequest("/api/events");
    const events = data.events || [];

    conversationElements.eventSelect.replaceChildren();

    const placeholder = document.createElement("option");
    placeholder.value = "";
    placeholder.textContent = "Choose an event";
    conversationElements.eventSelect.appendChild(placeholder);

    events.forEach((event) => {
      const option = document.createElement("option");
      option.value = event.id;
      option.textContent = event.name;
      conversationElements.eventSelect.appendChild(option);
    });

    if (!events.length) {
      conversationElements.eventSelect.disabled = true;
      conversationElements.list.textContent =
        "No events found. Create an event first.";
    }
  } catch (error) {
    conversationElements.eventSelect.disabled = true;
    conversationElements.eventSelect.replaceChildren();
    conversationElements.list.textContent = error.message;
  }
}

function addFlag(container, label, type = "") {
  const flag = document.createElement("span");
  flag.className = `conversation-flag ${type}`.trim();
  flag.textContent = label;
  container.appendChild(flag);
}

function renderConversations(conversations) {
  conversationElements.count.textContent = `${conversations.length} conversation${conversations.length === 1 ? "" : "s"} found`;

  if (!conversations.length) {
    conversationElements.list.textContent =
      "No conversations found for this event. Run the build action after extraction and CRM matching.";
    return;
  }

  const container = document.createElement("div");
  container.className = "conversation-card-grid";

  conversations.forEach((conversation, index) => {
    const card = document.createElement("article");
    card.className = "conversation-card";

    // Card header
    const header = document.createElement("div");
    header.className = "conversation-card-header";

    const identity = document.createElement("div");

    const number = document.createElement("span");
    number.className = "conversation-number";
    number.textContent = `CONVERSATION ${String(index + 1).padStart(2, "0")}`;

    const heading = document.createElement("h3");
    heading.textContent =
      conversation.contact_name || `Unmatched contact ${index + 1}`;

    identity.append(number, heading);

    header.append(identity);

    // Company
    const account = document.createElement("p");
    account.className = "conversation-company";
    account.textContent = conversation.account_name || "Account not linked";

    // Topic
    const topicSection = document.createElement("div");
    topicSection.className = "conversation-topic-section";

    const topicLabel = document.createElement("span");
    topicLabel.className = "conversation-topic-label";
    topicLabel.textContent = "DISCUSSION TOPIC";

    const topic = document.createElement("p");
    topic.className = "conversation-topic";
    topic.textContent = conversation.topic || "No topic specified";

    topicSection.append(topicLabel, topic);

    // Status flags
    const flags = document.createElement("div");
    flags.className = "conversation-flags";

    if (conversation.followup_required) {
      addFlag(flags, "Follow-up required");
    } else {
      addFlag(flags, "No follow-up", "neutral");
    }

    if (conversation.needs_human_review) {
      addFlag(flags, "Human review required", "warning");
    }

    if (conversation.has_conflict) {
      addFlag(flags, "Conflict detected", "danger");
    }

    card.append(header, account, topicSection, flags);
    container.appendChild(card);
  });

  conversationElements.list.replaceChildren(container);
}

function renderSkippedNotes(notes) {
  conversationElements.skippedCard.hidden = !notes.length;
  conversationElements.skippedList.replaceChildren();

  notes.forEach((note) => {
    const item = document.createElement("div");
    item.className = "skipped-note";

    const heading = document.createElement("strong");
    heading.textContent = `Note #${note.note_id}`;

    const reason = document.createElement("p");
    reason.textContent = note.reason;

    item.append(heading, reason);
    conversationElements.skippedList.appendChild(item);
  });
}

async function loadConversations(eventId) {
  conversationElements.list.textContent = "Loading conversations...";
  conversationElements.skippedCard.hidden = true;

  try {
    const data = await conversationRequest(
      `/api/events/${eventId}/conversations`,
    );

    renderConversations(data.conversations || []);
    renderSkippedNotes([]);
  } catch (error) {
    conversationElements.list.textContent = error.message;
    conversationElements.count.textContent = "Unable to load conversations";
  }
}

conversationElements.eventSelect.addEventListener("change", async () => {
  const eventId = conversationElements.eventSelect.value;

  showConversationMessage("");
  conversationElements.skippedCard.hidden = true;

  if (!eventId) {
    conversationElements.count.textContent =
      "Select an event to view conversations.";
    conversationElements.list.textContent =
      "Select an event above to get started.";
    return;
  }

  await loadConversations(eventId);
});

conversationElements.form.addEventListener("submit", async (event) => {
  event.preventDefault();

  const eventId = conversationElements.eventSelect.value;

  if (!eventId) {
    showConversationMessage("Please select an event.", "error");
    return;
  }

  const button = conversationElements.form.querySelector(
    'button[type="submit"]',
  );
  button.disabled = true;
  button.textContent = "Building...";

  showConversationMessage(
    "Building conversations from extracted and matched notes...",
  );

  try {
    const data = await conversationRequest(
      `/api/events/${eventId}/conversations/build`,
      { method: "POST" },
    );

    renderConversations(data.conversations || []);
    renderSkippedNotes(data.skipped_notes || []);

    showConversationMessage(
      `Successfully built ${data.count} conversation(s).`,
      "success",
    );
  } catch (error) {
    showConversationMessage(error.message, "error");
  } finally {
    button.disabled = false;
    button.textContent = "Build Conversations";
  }
});

function showConversationMessage(message, type = "") {
  conversationElements.message.textContent = message;
}

document.addEventListener("DOMContentLoaded", async () => {
  await loadEventOptions();

  if (conversationElements.eventSelect.value) {
    await loadConversations(conversationElements.eventSelect.value);
  }
});
