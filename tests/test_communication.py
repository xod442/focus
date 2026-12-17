from app.models import ActionItem, Invite, Message

from .conftest import configure_mail, login


def test_retired_communication_is_inaccessible_but_preserved(client, db_session, member_user):
    item = ActionItem(requested_by_id=member_user.id, assignee_id=member_user.id,
                      title="Active work", description="")
    db_session.add(item)
    db_session.flush()
    message = Message(sender_id=member_user.id, recipient_id=member_user.id,
                      body="Retained message", related_kind="action_item", related_id=item.id)
    db_session.add(message)
    db_session.commit()
    login(client, member_user)

    for path in ("/", "/work", "/review", "/users/me/executive"):
        page = client.get(path).text
        assert "Retained message" not in page
        assert "My Messages" not in page
        assert "openEmailModal" not in page
        assert "openMessageModal" not in page
        assert "nav-badge" not in page

    for path in (f"/action-items/{item.id}/email", f"/action-items/{item.id}/message",
                 f"/messages/{message.id}/reply", f"/messages/{message.id}/clear"):
        assert client.post(path, data={"to": member_user.email, "body": "Hello"}).status_code == 404

    assert db_session.query(Message).one().body == "Retained message"


def test_invitation_email_still_sends(client, db_session, admin_user, fake_smtp):
    configure_mail(db_session)
    login(client, admin_user)
    email = "invitee@test.local"
    assert client.post("/admin/invite", data={"email": email, "role": "member"}).status_code == 200
    invite = db_session.query(Invite).filter_by(email=email).one()
    response = client.post(f"/admin/invite/{invite.id}/email", follow_redirects=False)
    assert response.status_code == 303
    assert len(fake_smtp.sent) == 1
    assert fake_smtp.sent[0]["To"] == email
    assert invite.token in fake_smtp.sent[0].get_content()
