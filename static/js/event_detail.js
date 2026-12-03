const eventId = window.EVENT_ID;

const detailElements = {
    title: document.getElementById("event-title"),
    metadata: document.getElementById("event-metadata"),
    notesList: document.getElementById("notes-list"),
    notesCount: document.getElementById("notes-count"),
    notesForm: document.getElementById("add-notes-form"),
    notesText: document.getElementById("notes-text"),
    notesMessage: document.getElementById("notes-message"),
    uploadForm: document.getElementById("upload-notes-form"),
    files: document.getElementById("note-files"),
    uploadMessage: document.getElementById("upload-message"),
};

async function fetchJSON(url, options = {}) {
    const response = await fetch(url);
    const data = await response.json().catch(() => ({}));

    if (!response.ok) {
        throw new Error(data.error || data.message || "Request failed.");
    }

    return data;
}

async function sendJSON(url, options = {}) {
    const response = await fetch(url, options);
    const data = await response.json().catch(() => ({}));

    if (!response.ok) {
        throw new Error(data.error || data.message || "Request failed.");
    }

    return data;
}

async function loadEvent() {
    try {
        const event = await fetchJSON(`/api/events/${eventId}`);

        detailElements.title.textContent = event.name;
        detailElements.metadata.textContent = [
            event.event_date || "Date not specified",
            event.location || "Location not specified",
        ].join(" · ");
    } catch (error) {
        detailElements.title.textContent = "Unable to load event";
        detailElements.metadata.textContent = error.message;
    }
}

function renderNotes(notes) {
    detailElements.notesCount.textContent =
        `${notes.length} note${notes.length === 1 ? "" : "s"} collected`;

    if (!notes.length) {
        detailElements.notesList.textContent =
            "No notes have been added to this event yet.";
        return;
    }

    const container = document.createElement("div");

    notes.forEach((note, index) => {
        const item = document.createElement("article");
        item.className = "note-item";

        const heading = document.createElement("strong");
        heading.textContent = `Note ${index + 1}`;

        const content = document.createElement("p");
        content.textContent = note.raw_text || "";

        const metadata = document.createElement("div");
        metadata.className = "note-meta";

        const source = note.source_filename
            ? `${note.source_type} · ${note.source_filename}`
            : note.source_type || "typed";

        metadata.textContent = source;

        item.append(heading, content, metadata);
        container.appendChild(item);
    });

    detailElements.notesList.replaceChildren(container);
}

async function loadNotes() {
    detailElements.notesList.textContent = "Loading notes...";

    try {
        const data = await fetchJSON(`/api/events/${eventId}/notes`);
        renderNotes(data.notes || []);
    } catch (error) {
        detailElements.notesList.textContent = error.message;
        detailElements.notesCount.textContent = "Unable to load notes";
    }
}

detailElements.notesForm.addEventListener("submit", async (event) => {
    event.preventDefault();

    const text = detailElements.notesText.value.trim();

    if (!text) {
        detailElements.notesMessage.textContent = "Please enter some notes.";
        detailElements.notesMessage.className = "form-message error";
        return;
    }

    const button = detailElements.notesForm.querySelector("button");
    button.disabled = true;
    button.textContent = "Adding...";

    try {
        await sendJSON(`/api/events/${eventId}/notes`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ text }),
        });

        detailElements.notesText.value = "";
        detailElements.notesMessage.textContent = "Notes added successfully.";
        detailElements.notesMessage.className = "form-message success";

        await loadNotes();
    } catch (error) {
        detailElements.notesMessage.textContent = error.message;
        detailElements.notesMessage.className = "form-message error";
    } finally {
        button.disabled = false;
        button.textContent = "+ Add Notes";
    }
});

detailElements.uploadForm.addEventListener("submit", async (event) => {
    event.preventDefault();

    const files = detailElements.files.files;

    if (!files.length) {
        detailElements.uploadMessage.textContent = "Please select at least one file.";
        detailElements.uploadMessage.className = "form-message error";
        return;
    }

    if (files.length > 10) {
        detailElements.uploadMessage.textContent = "You can upload at most 10 files at a time.";
        detailElements.uploadMessage.className = "form-message error";
        return;
    }

    const button = detailElements.uploadForm.querySelector("button");
    button.disabled = true;
    button.textContent = "Uploading...";

    try {
        const formData = new FormData();

        Array.from(files).forEach((file) => {
            formData.append("file", file);
        });

        const response = await fetch(`/api/events/${eventId}/uploads`, {
            method: "POST",
            body: formData,
        });

        const data = await response.json().catch(() => ({}));

        if (!response.ok) {
            throw new Error(data.error || data.message || "Upload failed.");
        }

        detailElements.files.value = "";
        detailElements.uploadMessage.textContent =
            `${data.count} note(s) extracted and added successfully.`;
        detailElements.uploadMessage.className = "form-message success";

        await loadNotes();
    } catch (error) {
        detailElements.uploadMessage.textContent = error.message;
        detailElements.uploadMessage.className = "form-message error";
    } finally {
        button.disabled = false;
        button.textContent = "Upload Files";
    }
});

document.addEventListener("DOMContentLoaded", async () => {
    await loadEvent();
    await loadNotes();
});
