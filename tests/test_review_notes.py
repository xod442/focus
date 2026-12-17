from app.models import ActionItem, ActionItemNote, ReviewNote

from .conftest import login


def test_review_latest_update_is_inside_collapsed_title_log(client, db_session, member_user):
    item = ActionItem(requested_by_id=member_user.id, assignee_id=member_user.id,
                      title="Check progress", description="")
    update = "Waiting for feedback"
    item.notes.append(ActionItemNote(author_id=member_user.id, body=update))
    db_session.add(item)
    db_session.commit()
    login(client, member_user)

    review = client.get("/review").text
    log = review.split('<details class="review-log" data-review-log>', 1)[1].split("</details>", 1)[0]
    assert "<summary>Check progress</summary>" in log
    assert update in log
    assert review.count(update) == 1
    assert update in client.get("/work").text


def test_review_notes_persist_per_item_and_are_visible_to_members(
    client, db_session, manager_user, member_user,
):
    items = [
        ActionItem(requested_by_id=manager_user.id, assignee_id=member_user.id,
                   title=f"Item {i}", description="")
        for i in range(2)
    ]
    db_session.add_all(items)
    db_session.commit()
    login(client, manager_user)
    page = client.get("/review").text
    assert page.count(">Add Note</button>") == 2
    edit_link = f'href="/action-items/{items[0].id}/edit"'
    assert edit_link not in page
    assert edit_link in client.get("/work").text
    assert "mark complete" not in page
    assert 'action="/action-items/' not in page
    assert page.count('<details class="review-log" data-review-log>') == 2
    for item in items:
        assert f"<summary>{item.title}</summary>" in page
        assert f'id="review-entries-{item.id}"' in page

    url = f"/review/items/{items[0].id}/notes"
    response = client.post(url, json={"body": ""})
    assert response.status_code == 201
    note = db_session.query(ReviewNote).one()
    timestamp = note.created_at
    assert note.action_item_id == items[0].id
    assert timestamp.isoformat() in response.text

    save_url = f"/review/notes/{note.id}"
    assert client.put(save_url, json={"body": "First draft"}).status_code == 204
    assert client.put(save_url, json={"body": "Monday decision\nFollow up next week"}).status_code == 204
    assert client.post(url, json={"body": "Second entry"}).status_code == 201
    db_session.refresh(note)
    assert note.created_at == timestamp
    assert db_session.query(ReviewNote).count() == 2
    db_session.expire_all()
    assert "Follow up next week" in client.get("/review").text

    client.post("/logout")
    login(client, member_user)
    page = client.get("/review").text
    assert "Add Note" not in page
    assert 'src="/assets/review-notes.js"' in page
    assert page.count("Monday decision\nFollow up next week") == 1
    assert "Second entry" in page
    assert "Monday decision" not in client.get("/").text
    assert client.post(url, json={"body": "Unauthorized"}).status_code == 403
    assert client.put(save_url, json={"body": "Unauthorized"}).status_code == 403


def test_review_notes_reject_updates_from_another_leader(client, db_session, admin_user, manager_user):
    item = ActionItem(requested_by_id=manager_user.id, assignee_id=manager_user.id,
                      title="Commitment", description="")
    db_session.add(item)
    db_session.flush()
    note = ReviewNote(action_item_id=item.id, author_id=manager_user.id, body="Original")
    db_session.add(note)
    db_session.commit()
    login(client, admin_user)

    url = f"/review/notes/{note.id}"
    assert client.put(url, json={"body": "Overwrite"}).status_code == 403
    db_session.refresh(note)
    assert note.body == "Original"
