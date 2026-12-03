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
    eventsElements.description.textContent =
        `${events.length} event${events.length === 1 ? "" : "s"} in your workspace`;

    if (!events.length) {
        eventsElements.list.textContent =
            "No events yet. Create your first event above.";
        return;
    }

    const container = document.createElement("div");
    container.className = "events-list";

    [...events].reverse().forEach((event) => {
        const row = document.createElement("div");
        row.className = "event-row";

        const link = document.createElement("a");
        link.className = "event-row-link";
        link.href = `/events/${event.id}`;

        const name = document.createElement("h3");
        name.textContent = event.name;

        const metadata = document.createElement("p");
        metadata.textContent = [
            event.event_date || "Date not specified",
            event.location || "Location not specified",
        ].join(" · ");

        link.append(name, metadata);

        const count = document.createElement("span");
        count.className = "event-count";
        const noteCount = event.note_count || 0;
        count.textContent = `${noteCount} ${noteCount === 1 ? "note" : "notes"}`;

        row.append(link, count);
        container.appendChild(row);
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

    const submitButton = eventsElements.form.querySelector('button[type="submit"]');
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
