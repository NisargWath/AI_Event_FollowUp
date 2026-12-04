const eventsElements = {
  form: document.getElementById("create-event-form"),
  name: document.getElementById("event-name"),
  date: document.getElementById("event-date"),
  location: document.getElementById("event-location"),
  message: document.getElementById("event-form-message"),
  list: document.getElementById("events-list"),
  description: document.getElementById("event-list-description"),
};

async function requestJSON(url, options = {}) {
  const response = await fetch(url, options);
  const data = await response.json().catch(() => ({}));

  if (!response.ok) {
    throw new Error(data.error || data.message || "Something went wrong.");
  }

  return data;
}

function renderEvents(events) {
  eventsElements.description.textContent = `${events.length} event${events.length === 1 ? "" : "s"} in your workspace`;

  if (!events.length) {
    const empty = document.createElement("div");
    empty.className = "events-empty";

    const title = document.createElement("h3");
    title.textContent = "No events yet";

    const description = document.createElement("p");
    description.textContent =
      "Create your first event to start organizing customer conversations.";

    empty.append(title, description);
    eventsElements.list.replaceChildren(empty);
    return;
  }

  const container = document.createElement("div");
  container.className = "events-card-grid";

  [...events].reverse().forEach((event, index) => {
    const card = document.createElement("a");
    card.className = "event-management-card";
    card.href = `/events/${encodeURIComponent(event.id)}`;

    // Card header
    const top = document.createElement("div");
    top.className = "event-management-top";

    const dateBadge = document.createElement("div");
    dateBadge.className = "event-management-date";

    const eventDate = event.event_date
      ? new Date(`${event.event_date}T00:00:00`)
      : null;

    const day = document.createElement("strong");
    const month = document.createElement("span");

    if (eventDate && !Number.isNaN(eventDate.getTime())) {
      day.textContent = new Intl.DateTimeFormat("en", {
        day: "2-digit",
      }).format(eventDate);

      month.textContent = new Intl.DateTimeFormat("en", {
        month: "short",
      })
        .format(eventDate)
        .toUpperCase();
    } else {
      day.textContent = "—";
      month.textContent = "DATE";
    }

    dateBadge.append(day, month);

    const tag = document.createElement("span");
    tag.className = "event-management-tag";
    tag.textContent = index === 0 ? "RECENT" : "EVENT";

    top.append(dateBadge, tag);

    // Event name
    const name = document.createElement("h3");
    name.className = "event-management-name";
    name.textContent = event.name || "Untitled event";

    // Location
    const location = document.createElement("p");
    location.className = "event-management-location";

    const locationIcon = document.createElement("span");
    locationIcon.textContent = "⌖";

    const locationText = document.createElement("span");
    locationText.textContent = event.location || "Location not specified";

    location.append(locationIcon, locationText);

    // Footer
    const footer = document.createElement("div");
    footer.className = "event-management-footer";

    const notes = document.createElement("span");
    notes.className = "event-management-notes";

    const noteCount = Number(event.note_count) || 0;

    notes.textContent = `${noteCount} ${noteCount === 1 ? "note" : "notes"}`;

    const open = document.createElement("span");
    open.className = "event-management-open";
    open.textContent = "View event ↗";

    footer.append(notes, open);

    card.append(top, name, location, footer);

    container.appendChild(card);
  });

  eventsElements.list.replaceChildren(container);
}

async function loadEvents() {
  eventsElements.list.textContent = "Loading events...";

  try {
    const data = await requestJSON("/api/events");
    renderEvents(data.events || []);
  } catch (error) {
    console.error("Events loading error:", error);
    eventsElements.list.textContent = error.message;
    eventsElements.description.textContent = "Unable to load events";
  }
}

eventsElements.form.addEventListener("submit", async (event) => {
  event.preventDefault();

  eventsElements.message.textContent = "";

  const submitButton = eventsElements.form.querySelector(
    'button[type="submit"]',
  );
  submitButton.disabled = true;
  submitButton.textContent = "Creating...";

  const payload = {
    name: eventsElements.name.value.trim(),
    event_date: eventsElements.date.value || null,
    location: eventsElements.location.value.trim() || null,
  };

  try {
    await requestJSON("/api/events", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });

    eventsElements.form.reset();
    eventsElements.message.textContent = "Event created successfully.";
    eventsElements.message.className = "form-message success";

    await loadEvents();
  } catch (error) {
    eventsElements.message.textContent = error.message;
    eventsElements.message.className = "form-message error";
  } finally {
    submitButton.disabled = false;
    submitButton.textContent = "+ Create Event";
  }
});

document.addEventListener("DOMContentLoaded", loadEvents);
