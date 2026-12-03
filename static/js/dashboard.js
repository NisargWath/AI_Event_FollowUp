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

function renderEvents(events) {
    if (!events.length) {
        dashboardElements.recentEvents.innerHTML =
            "<p>No events found. Create your first event to get started.</p>";
        return;
    }

    const container = document.createElement("div");
    container.className = "events-list";

    events.slice(-5).reverse().forEach((event) => {
        const card = document.createElement("div");
        card.className = "event-row";

        const details = document.createElement("div");

        const name = document.createElement("h3");
        name.textContent = event.name;

        const metadata = document.createElement("p");
        metadata.textContent = [
            event.event_date || "Date not specified",
            event.location || "Location not specified",
        ].join(" · ");

        details.append(name, metadata);

        const count = document.createElement("span");
        count.className = "event-count";
        count.textContent = `${event.note_count} notes`;

        card.append(details, count);
        container.appendChild(card);
    });

    dashboardElements.recentEvents.replaceChildren(container);
}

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

                const conversations = conversationsData.conversations || [];

                return {
                    notes: notesData.notes || [],
                    conversations,
                };
            })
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
