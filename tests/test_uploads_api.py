import io


def make_event(client):
    res = client.post("/api/events", json={"name": "TechExpo"})
    assert res.status_code == 201
    return res.get_json()["id"]


def upload(client, event_id, *files):
    data = {"file": [(io.BytesIO(content), name) for name, content in files]}
    return client.post(
        f"/api/events/{event_id}/uploads", data=data, content_type="multipart/form-data"
    )


def note_count(client, event_id):
    return len(client.get(f"/api/events/{event_id}/notes").get_json()["notes"])


def test_upload_txt_creates_note(client):
    eid = make_event(client)
    res = upload(client, eid, ("notes.txt", b"Met   Rahul Mehta\n"))
    assert res.status_code == 201
    body = res.get_json()
    assert body["count"] == 1
    note = body["notes"][0]
    assert note["source_type"] == "typed"
    assert note["source_filename"] == "notes.txt"
    assert note["raw_text"] == "Met   Rahul Mehta"
    assert note["normalized_text"] == "Met Rahul Mehta"


def test_upload_docx_with_separators_creates_multiple_notes(client, make_docx):
    eid = make_event(client)
    res = upload(client, eid, ("x.docx", make_docx(["Note one", "---", "Note two"])))
    body = res.get_json()
    assert res.status_code == 201
    assert body["count"] == 2
    assert {n["source_type"] for n in body["notes"]} == {"docx"}
    assert {n["source_filename"] for n in body["notes"]} == {"x.docx"}


def test_upload_pdf_sets_source_type(client, make_pdf):
    eid = make_event(client)
    res = upload(client, eid, ("scan.pdf", make_pdf(["Met Rahul Mehta at booth."])))
    note = res.get_json()["notes"][0]
    assert res.status_code == 201
    assert note["source_type"] == "pdf"
    assert "Rahul Mehta" in note["raw_text"]


def test_upload_multiple_files(client, make_docx):
    eid = make_event(client)
    res = upload(
        client, eid, ("a.txt", b"First note"), ("b.docx", make_docx(["Second note"]))
    )
    body = res.get_json()
    assert res.status_code == 201
    assert [n["source_type"] for n in body["notes"]] == ["typed", "docx"]


def test_one_bad_file_rejects_everything(client, make_pdf):
    eid = make_event(client)
    res = upload(client, eid, ("good.txt", b"A fine note"), ("scan.pdf", make_pdf([""])))
    assert res.status_code == 422
    assert note_count(client, eid) == 0


def test_unsupported_type_rejected(client):
    eid = make_event(client)
    res = upload(client, eid, ("virus.exe", b"x"))
    assert res.status_code == 415
    assert res.get_json()["error"]["code"] == 415


def test_no_file_rejected(client):
    eid = make_event(client)
    res = client.post(
        f"/api/events/{eid}/uploads", data={}, content_type="multipart/form-data"
    )
    assert res.status_code == 400


def test_upload_to_unknown_event_returns_404(client):
    assert upload(client, 999, ("a.txt", b"hi")).status_code == 404


def test_too_many_files_rejected(client):
    eid = make_event(client)
    files = [(f"n{i}.txt", b"note") for i in range(11)]
    assert upload(client, eid, *files).status_code == 400
    assert note_count(client, eid) == 0


def test_oversized_extracted_text_rejected(client):
    eid = make_event(client)
    res = upload(client, eid, ("big.txt", b"x" * 20_001))
    assert res.status_code == 400
    assert note_count(client, eid) == 0


def test_file_with_only_separators_rejected(client):
    eid = make_event(client)
    assert upload(client, eid, ("sep.txt", b"---\n---\n")).status_code == 400


def test_uploaded_notes_appear_in_note_list(client):
    eid = make_event(client)
    upload(client, eid, ("notes.txt", b"Met Rahul"))
    notes = client.get(f"/api/events/{eid}/notes").get_json()["notes"]
    assert [n["source_filename"] for n in notes] == ["notes.txt"]


def test_request_over_size_limit_returns_json_413(app, client):
    eid = make_event(client)
    app.config["MAX_CONTENT_LENGTH"] = 200
    res = upload(client, eid, ("big.txt", b"x" * 5000))
    assert res.status_code == 413
    assert res.get_json()["error"]["code"] == 413