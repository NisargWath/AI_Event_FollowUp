const dashboardElements = {
  events: document.getElementById("total-events"),
  notes: document.getElementById("total-notes"),
  reviews: document.getElementById("pending-reviews"),
  followups: document.getElementById("followups"),
  recentEvents: document.getElementById("recent-events"),
};

async function fetchJSON(url) {
  const response = await fetch(url);

  if (!response.ok) {
    throw new Error(`Request failed: ${response.status}`);
  }

  return response.json();
}

// Format event date
function formatEventDate(value) {
  if (!value) {
    return {
      day: "—",
      month: "DATE",
    };
  }

  const date = new Date(`${value}T00:00:00`);

  if (Number.isNaN(date.getTime())) {
    return {
      day: "—",
      month: "DATE",
    };
  }

  return {
    day: new Intl.DateTimeFormat("en", {
      day: "2-digit",
    }).format(date),

    month: new Intl.DateTimeFormat("en", {
      month: "short",
    })
      .format(date)
      .toUpperCase(),
  };
}

// Create individual event card
function createEventCard(event, index) {
  const date = formatEventDate(event.event_date);

  const card = document.createElement("a");
  card.className = "recent-event-card";
  card.href = `/events/${encodeURIComponent(event.id)}`;

  const top = document.createElement("div");
  top.className = "recent-event-card-top";

  const dateBadge = document.createElement("div");
  dateBadge.className = "recent-event-date";

  const day = document.createElement("strong");
  day.textContent = date.day;

  const month = document.createElement("span");
  month.textContent = date.month;

  dateBadge.append(day, month);

  const marker = document.createElement("span");
  marker.className = "recent-event-marker";
  marker.textContent = index === 0 ? "RECENT" : "EVENT";

  top.append(dateBadge, marker);

  const name = document.createElement("h3");
  name.className = "recent-event-name";
  name.textContent = event.name || "Untitled event";

  const location = document.createElement("p");
  location.className = "recent-event-location";

  const locationIcon = document.createElement("span");
  locationIcon.textContent = "⌖";

  const locationText = document.createElement("span");
  locationText.textContent = event.location || "Location not specified";

  location.append(locationIcon, locationText);

  const footer = document.createElement("div");
  footer.className = "recent-event-footer";

  const notes = document.createElement("span");
  notes.className = "recent-event-notes";

  const noteCount = Number(event.note_count) || 0;

  notes.textContent = `${noteCount} ${noteCount === 1 ? "note" : "notes"}`;

  const open = document.createElement("span");
  open.className = "recent-event-open";
  open.textContent = "Open event ↗";

  footer.append(notes, open);

  card.append(top, name, location, footer);

  return card;
}

// Render recent events
function renderEvents(events) {
  if (!events.length) {
    const empty = document.createElement("div");
    empty.className = "recent-events-empty";

    const title = document.createElement("h3");
    title.textContent = "No events yet";

    const description = document.createElement("p");
    description.textContent =
      "Create your first event to start organizing customer conversations and follow-ups.";

    const link = document.createElement("a");
    link.href = "/events";
    link.className = "recent-events-create";
    link.textContent = "Create an event →";

    empty.append(title, description, link);

    dashboardElements.recentEvents.replaceChildren(empty);
    return;
  }

  const grid = document.createElement("div");
  grid.className = "recent-events-grid";

  events
    .slice(-3)
    .reverse()
    .forEach((event, index) => {
      grid.appendChild(createEventCard(event, index));
    });

  dashboardElements.recentEvents.replaceChildren(grid);
}

// Load dashboard data
async function loadDashboard() {
  try {
    const data = await fetchJSON("/api/events");
    const events = data.events || [];

    let totalNotes = 0;
    let pendingReviews = 0;
    let followups = 0;

    const eventDetails = await Promise.all(
      events.map(async (event) => {
        const [notesData, conversationsData] = await Promise.all([
          fetchJSON(`/api/events/${event.id}/notes`),
          fetchJSON(`/api/events/${event.id}/conversations`),
        ]);

        return {
          notes: notesData.notes || [],
          conversations: conversationsData.conversations || [],
        };
      }),
    );

    eventDetails.forEach((details) => {
      totalNotes += details.notes.length;

      details.conversations.forEach((conversation) => {
        if (conversation.needs_human_review) {
          pendingReviews++;
        }

        if (conversation.followup_required) {
          followups++;
        }
      });
    });

    dashboardElements.events.textContent = events.length;
    dashboardElements.notes.textContent = totalNotes;
    dashboardElements.reviews.textContent = pendingReviews;
    dashboardElements.followups.textContent = followups;

    renderEvents(events);
  } catch (error) {
    console.error("Dashboard loading error:", error);

    dashboardElements.recentEvents.textContent =
      "Unable to load dashboard data. Please refresh the page.";
  }
}

document.addEventListener("DOMContentLoaded", loadDashboard);
