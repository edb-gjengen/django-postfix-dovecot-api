import base64
import html
import json

import pytest
from django.contrib.auth.models import Permission
from django.db import DatabaseError

from dpdapi import audit
from dpdapi.models import Alias, AuditEvent, Domain, StalwartMailbox, User


@pytest.fixture(autouse=True)
def stalwart_domains(settings):
    settings.STALWART_DOMAINS = ["example.com"]


def api_user(client, django_user_model, name, *codenames):
    user = django_user_model.objects.create_user(name, password="secret")
    for codename in codenames:
        user.user_permissions.add(Permission.objects.get(codename=codename))
    client.defaults["HTTP_AUTHORIZATION"] = "Basic " + base64.b64encode(f"{name}:secret".encode()).decode()
    return client


@pytest.fixture
def galtinn(client, django_user_model):
    """Galtinn's API user: the delivery permissions and the right to name who it acts for."""
    return api_user(
        client, django_user_model, "galtinn", "view_stalwartmailbox", "change_stalwartmailbox", "claim_actor"
    )


@pytest.fixture
def unclaimed(client, django_user_model):
    """An API user that may not name who it acts for."""
    return api_user(client, django_user_model, "plain", "view_stalwartmailbox", "change_stalwartmailbox")


@pytest.fixture
def staff(client, admin):
    client.force_login(admin)
    return client


def events():
    return list(AuditEvent.objects.order_by("id").values_list("event", flat=True))


def last():
    return AuditEvent.objects.order_by("id").last()


def create_alias(client, domain, active=True, **headers):
    body = [{"source": "ola@example.com", "destination": "ola@gmail.test", "domain": domain.pk, "active": active}]
    return client.post("/api/aliases/create_bulk/", body, content_type="application/json", headers=headers)


def put_delivery(client, body, email="ola@example.com", **headers):
    return client.put(f"/api/delivery/{email}/", body, content_type="application/json", headers=headers)


# Who acted


def test_records_the_api_user_and_no_actor_without_the_header(api, domain):
    create_alias(api, domain)
    event = last()
    assert (event.event, event.user, event.actor, event.via) == ("alias.created", "admin", "", "api")
    assert (event.source, event.destination, event.version) == ("ola@example.com", "ola@gmail.test", 1)
    assert event.data == {
        "after": {"source": "ola@example.com", "destination": "ola@gmail.test", "domain": "example.com", "active": True}
    }
    assert str(event) == "alias.created ola@example.com"


def test_keeps_the_claimed_actor_with_the_permission(galtinn, domain):
    res = put_delivery(galtinn, {"mailbox": True, "forwards": []}, **{audit.ACTOR_HEADER: " ola "})
    assert res.status_code == 200
    assert (last().user, last().actor) == ("galtinn", "ola")


def test_ignores_the_claimed_actor_without_the_permission(unclaimed, domain):
    put_delivery(unclaimed, {"mailbox": True, "forwards": []}, **{audit.ACTOR_HEADER: "ola"})
    assert (last().user, last().actor) == ("plain", "")


def test_refuses_a_malformed_actor_and_writes_nothing(galtinn, domain):
    res = put_delivery(galtinn, {"mailbox": True, "forwards": []}, **{audit.ACTOR_HEADER: "ola nordmann"})
    assert res.status_code == 400
    assert audit.ACTOR_HEADER in res.json()["detail"]
    assert not StalwartMailbox.objects.exists()
    assert not AuditEvent.objects.exists()


# Aliases


def test_alias_readded_unchanged_records_nothing_and_a_new_active_records_a_change(api, domain):
    create_alias(api, domain)
    create_alias(api, domain)
    assert events() == ["alias.created"]

    create_alias(api, domain, active=False)
    assert events() == ["alias.created", "alias.changed"]
    assert last().data["before"]["active"] is True
    assert last().data["after"]["active"] is False
    assert not Alias.objects.get().active


def test_alias_deleted(api, domain):
    create_alias(api, domain)
    body = [{"source": "ola@example.com", "destination": "ola@gmail.test", "domain": domain.pk}]
    api.generic("DELETE", "/api/aliases/delete_bulk/", json.dumps(body), content_type="application/json")
    assert events() == ["alias.created", "alias.deleted"]
    assert last().data["before"]["destination"] == "ola@gmail.test"


# Domains


def test_domain_created_renamed_and_unchanged(api, db):
    pk = api.post("/api/domains/", {"name": "Example.com"}, content_type="application/json").json()["id"]
    api.patch(f"/api/domains/{pk}/", {"name": "example.org"}, content_type="application/json")
    api.put(f"/api/domains/{pk}/", {"name": "example.org"}, content_type="application/json")
    assert events() == ["domain.created", "domain.changed"]
    assert last().data == {"before": {"name": "example.com"}, "after": {"name": "example.org"}}
    assert last().source == "example.org"


def test_domain_deleted_with_its_aliases_and_dovecot_users(api, domain):
    Alias.objects.create(source="ola@example.com", destination="ola@gmail.test", domain=domain)
    User.objects.create(email="kari@example.com", password="x", domain=domain)
    api.delete(f"/api/domains/{domain.pk}/")
    assert events() == ["alias.deleted", "dovecot_user.deleted", "domain.deleted"]
    assert AuditEvent.objects.get(event="alias.deleted").data["with_domain"] == "example.com"
    assert not Domain.objects.exists()


# dovecot users


def test_dovecot_user_never_records_the_password(api, domain):
    body = {"email": "ola@example.com", "password": "first", "domain": domain.pk}
    pk = api.post("/api/users/", body, content_type="application/json").json()["id"]
    api.patch(f"/api/users/{pk}/", {"password": "second"}, content_type="application/json")
    api.patch(f"/api/users/{pk}/", {"email": "ola@example.com"}, content_type="application/json")
    api.delete(f"/api/users/{pk}/")
    assert events() == ["dovecot_user.created", "dovecot_user.changed", "dovecot_user.deleted"]
    changed = AuditEvent.objects.get(event="dovecot_user.changed")
    assert changed.data["password_changed"] is True
    assert changed.data["before"] == changed.data["after"] == {"email": "ola@example.com", "domain": "example.com"}
    for event in AuditEvent.objects.all():
        assert "$6$" not in json.dumps(event.data)
        assert audit.HIDDEN not in json.dumps(event.data)


# Delivery


def test_delivery_records_before_and_after(api, domain):
    Alias.objects.create(source="ola@example.com", destination="ola@gmail.test", domain=domain)
    put_delivery(api, {"mailbox": True, "forwards": ["ola@gmail.test"]})
    event = last()
    assert event.event == "delivery.set"
    assert event.data["before"]["mailbox"] is False
    assert event.data["after"]["mailbox"] is True
    assert event.data["after"]["forwards"] == ["ola@gmail.test"]
    assert (event.data["move_from_dovecot"], event.data["remove_address"]) == (False, False)

    put_delivery(api, {"mailbox": True, "forwards": ["ola@gmail.test"]})
    assert events() == ["delivery.set"]


def test_refused_delivery_records_nothing(api, domain):
    res = put_delivery(api, {"mailbox": True, "forwards": ["ola@example.com"]})
    assert res.status_code == 400
    assert not AuditEvent.objects.exists()


def test_delivery_with_the_expected_state_goes_through(api, domain):
    Alias.objects.create(source="ola@example.com", destination="ola@gmail.test", domain=domain)
    Alias.objects.create(source="ola@example.com", destination="old@gmail.test", domain=domain, active=False)
    expect = {"mailbox": False, "forwards": ["ola@gmail.test"], "inactive_forwards": ["old@gmail.test"]}
    res = put_delivery(api, {"mailbox": True, "forwards": [], "expect": expect})
    assert res.status_code == 200
    assert res.json()["mailbox"] is True


def test_delivery_changed_since_it_was_read_is_refused(api, domain):
    Alias.objects.create(source="ola@example.com", destination="ola@gmail.test", domain=domain)
    Alias.objects.create(source="ola@example.com", destination="added@gmail.test", domain=domain)
    res = put_delivery(
        api, {"mailbox": True, "forwards": [], "expect": {"mailbox": False, "forwards": ["ola@gmail.test"]}}
    )
    assert res.status_code == 409
    assert res.json()["delivery"]["forwards"] == ["added@gmail.test", "ola@gmail.test"]
    assert not StalwartMailbox.objects.exists()
    assert Alias.objects.count() == 2
    assert not AuditEvent.objects.exists()


# The admin


def test_admin_records_add_change_and_delete(staff, domain):
    add = {"source": "ola@example.com", "destination": "ola@gmail.test", "domain": domain.pk, "active": "on"}
    assert staff.post("/admin/dpdapi/alias/add/", add).status_code == 302
    alias = Alias.objects.get()
    staff.post(f"/admin/dpdapi/alias/{alias.pk}/change/", {**add, "active": ""})
    staff.post(f"/admin/dpdapi/alias/{alias.pk}/change/", {**add, "active": ""})
    staff.post(f"/admin/dpdapi/alias/{alias.pk}/delete/", {"post": "yes"})
    assert events() == ["alias.created", "alias.changed", "alias.deleted"]
    assert {(e.user, e.actor, e.via) for e in AuditEvent.objects.all()} == {("admin", "", "admin")}


def test_admin_delete_action_records_each_row(staff, domain):
    rows = [Alias.objects.create(source=f"{n}@example.com", destination="x@gmail.test", domain=domain) for n in "ab"]
    res = staff.post(
        "/admin/dpdapi/alias/",
        {"action": "delete_selected", "_selected_action": [a.pk for a in rows], "post": "yes"},
    )
    assert res.status_code == 302
    assert sorted(AuditEvent.objects.values_list("event", "source")) == [
        ("alias.deleted", "a@example.com"),
        ("alias.deleted", "b@example.com"),
    ]
    assert not Alias.objects.exists()


def test_admin_mark_records_a_move_from_dovecot(staff, domain):
    User.objects.create(email="ola@example.com", password="x", domain=domain)
    staff.post("/admin/dpdapi/stalwartmailbox/add/", {"email": "ola@example.com", "move_from_dovecot": "on"})
    assert (last().event, last().data["move_from_dovecot"]) == ("mark.created", True)


def test_audit_log_is_read_only_in_the_admin(staff, domain):
    create = [{"source": "ola@example.com", "destination": "ola@gmail.test", "domain": domain.pk}]
    staff.post("/api/aliases/create_bulk/", create, content_type="application/json")
    event = last()
    res = staff.get("/admin/dpdapi/auditevent/", {"q": "ola@gmail.test"})
    assert res.status_code == 200
    assert "ola@example.com" in html.unescape(res.content.decode())
    assert staff.get(f"/admin/dpdapi/auditevent/{event.pk}/change/").status_code == 200
    assert staff.get("/admin/dpdapi/auditevent/add/").status_code == 403
    assert staff.post(f"/admin/dpdapi/auditevent/{event.pk}/delete/", {"post": "yes"}).status_code == 403
    assert AuditEvent.objects.filter(pk=event.pk).exists()


def test_snapshot_refuses_another_model(db):
    with pytest.raises(TypeError):
        audit.snapshot(AuditEvent())


def test_admin_never_records_a_dovecot_password(staff, domain):
    add = {"email": "ola@example.com", "password": "first-Hemmelig", "domain": domain.pk}
    staff.post("/admin/dpdapi/user/add/", add)
    user = User.objects.get()
    staff.post(f"/admin/dpdapi/user/{user.pk}/change/", {**add, "password": "second-Hemmelig"})
    assert events() == ["dovecot_user.created", "dovecot_user.changed"]
    assert last().data["password_changed"] is True
    for event in AuditEvent.objects.all():
        assert "Hemmelig" not in json.dumps(event.data)


def test_expect_ignores_order_and_duplicates_and_takes_any_destination(api, domain):
    other = Domain.objects.create(name="example.org")
    # The same forward under two domains, and a destination validate_email refuses
    Alias.objects.create(source="ola@example.com", destination="ola@gmail.test", domain=domain)
    Alias.objects.create(source="ola@example.com", destination="ola@gmail.test", domain=other)
    Alias.objects.create(source="ola@example.com", destination="old forward", domain=domain)
    expect = {"mailbox": False, "forwards": ["OLD FORWARD", "ola@gmail.test"]}
    res = put_delivery(api, {"mailbox": True, "forwards": [], "expect": expect})
    assert res.status_code == 200


def fail(*_args, **_kwargs):
    raise DatabaseError("audit write failed")


@pytest.fixture
def failing_audit(monkeypatch):
    """The audit row can't be written: the change it records must roll back with it."""
    monkeypatch.setattr(audit, "record", fail)


def test_api_change_rolls_back_without_its_audit_row(api, domain, failing_audit):
    User.objects.create(email="ola@example.com", password="x", domain=domain)
    with pytest.raises(DatabaseError):
        api.patch(f"/api/domains/{domain.pk}/", {"name": "example.org"}, content_type="application/json")
    with pytest.raises(DatabaseError):
        api.delete(f"/api/users/{User.objects.get().pk}/")
    with pytest.raises(DatabaseError):
        api.delete(f"/api/domains/{domain.pk}/")
    assert Domain.objects.get().name == "example.com"
    assert User.objects.exists()


def test_admin_delete_action_rolls_back_without_its_audit_row(staff, domain, failing_audit):
    alias = Alias.objects.create(source="ola@example.com", destination="ola@gmail.test", domain=domain)
    with pytest.raises(DatabaseError):
        staff.post("/admin/dpdapi/alias/", {"action": "delete_selected", "_selected_action": [alias.pk], "post": "yes"})
    assert Alias.objects.exists()
