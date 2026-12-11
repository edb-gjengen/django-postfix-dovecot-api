import base64
import html

import pytest

from dpdapi.models import Alias, Domain, StalwartMailbox, User

ADD = "/admin/dpdapi/stalwartmailbox/add/"


@pytest.fixture(autouse=True)
def stalwart_domains(settings):
    settings.STALWART_DOMAINS = ["example.com"]


@pytest.fixture
def staff(client, admin):
    client.force_login(admin)
    return client


def test_str_and_save_lowercase(domain):
    mark = StalwartMailbox.objects.create(email=" Ola@Example.com ", domain=domain)
    assert str(mark) == "ola@example.com"


def test_admin_adds_a_mark_with_its_domain(staff, domain):
    res = staff.post(ADD, {"email": "Ola@Example.com"})
    assert res.status_code == 302
    mark = StalwartMailbox.objects.get()
    assert (mark.email, mark.domain) == ("ola@example.com", domain)


@pytest.mark.parametrize(
    ("email", "message"),
    [
        ("ola@other.org", "other.org can't have Stalwart mailboxes. Allowed domains: example.com."),
        ("ola+tag@example.com", "A tagged address follows its untagged one"),
        ("ola@blåbær.no", "Use ASCII only"),
    ],
)
def test_admin_refuses(staff, domain, email, message):
    Domain.objects.create(name="other.org")
    res = staff.post(ADD, {"email": email})
    assert res.status_code == 200
    assert message in html.unescape(res.content.decode())
    assert not StalwartMailbox.objects.exists()


def test_admin_refuses_a_stalwart_domain_missing_here(staff, db, settings):
    settings.STALWART_DOMAINS = ["example.com", "missing.org"]
    res = staff.post(ADD, {"email": "ola@missing.org"})
    assert "missing.org is not a domain here" in html.unescape(res.content.decode())
    assert not StalwartMailbox.objects.exists()


def test_no_stalwart_domains_refuses_every_mark(staff, domain, settings):
    settings.STALWART_DOMAINS = []
    res = staff.post(ADD, {"email": "ola@example.com"})
    assert "Allowed domains: none." in html.unescape(res.content.decode())


def test_admin_moves_a_dovecot_mailbox_only_when_told(staff, domain):
    User.objects.create(email="ola@example.com", password="x", domain=domain)
    res = staff.post(ADD, {"email": "ola@example.com"})
    assert "Setting a Stalwart mailbox routes new mail there" in html.unescape(res.content.decode())
    assert not StalwartMailbox.objects.exists()

    res = staff.post(ADD, {"email": "ola@example.com", "move_from_dovecot": "on"})
    assert res.status_code == 302
    assert StalwartMailbox.objects.filter(email="ola@example.com").exists()


def test_admin_changelist(staff, domain):
    StalwartMailbox.objects.create(email="ola@example.com", domain=domain)
    res = staff.get("/admin/dpdapi/stalwartmailbox/", {"q": "ola"})
    assert res.status_code == 200
    assert "ola@example.com" in html.unescape(res.content.decode())


def test_domain_with_marks_is_not_deleted(api, domain):
    StalwartMailbox.objects.create(email="ola@example.com", domain=domain)
    res = api.delete(f"/api/domains/{domain.pk}/")
    assert res.status_code == 409
    assert "Remove them before deleting the domain" in res.json()["result"]
    assert Domain.objects.filter(pk=domain.pk).exists()


def put(api, email, **body):
    return api.put(f"/api/delivery/{email}/", body, content_type="application/json")


def test_delivery_of_an_unknown_address(api, domain):
    res = api.get("/api/delivery/Ola@Example.com/")
    assert res.status_code == 200
    assert res.json() == {
        "email": "ola@example.com",
        "mailbox": False,
        "forwards": [],
        "inactive_forwards": [],
        "dovecot": False,
    }


def test_delivery_shows_forwards_and_dovecot(api, domain):
    Alias.objects.create(source="ola@example.com", destination="b@gmail.test", domain=domain)
    Alias.objects.create(source="ola@example.com", destination="a@gmail.test", domain=domain, active=False)
    User.objects.create(email="ola@example.com", password="x", domain=domain)
    body = api.get("/api/delivery/ola@example.com/").json()
    assert (body["forwards"], body["inactive_forwards"], body["dovecot"]) == (["b@gmail.test"], ["a@gmail.test"], True)


def test_delivery_refuses_a_bad_address(api, db):
    res = api.get("/api/delivery/not-an-address/")
    assert res.status_code == 400
    assert res.json()["detail"][0]["loc"] == ["path", "email"]


def test_switch_gmail_overlap_mailbox_and_back(api, domain):
    Alias.objects.create(source="ola@example.com", destination="ola@gmail.test", domain=domain)

    body = put(api, "ola@example.com", mailbox=True, forwards=["ola@gmail.test"]).json()
    assert (body["mailbox"], body["forwards"]) == (True, ["ola@gmail.test"])

    body = put(api, "ola@example.com", mailbox=True, forwards=[]).json()
    assert (body["mailbox"], body["forwards"]) == (True, [])
    assert not Alias.objects.filter(source="ola@example.com").exists()

    body = put(api, "ola@example.com", mailbox=False, forwards=["OLA@gmail.test"]).json()
    assert (body["mailbox"], body["forwards"]) == (False, ["ola@gmail.test"])
    assert not StalwartMailbox.objects.exists()
    alias = Alias.objects.get(source="ola@example.com")
    assert (alias.domain, alias.active) == (domain, True)


def test_put_replaces_inactive_and_duplicate_forwards(api, domain):
    Alias.objects.create(source="ola@example.com", destination="a@gmail.test", domain=domain, active=False)
    body = put(api, "ola@example.com", mailbox=False, forwards=["a@gmail.test", "a@gmail.test", "b@gmail.test"]).json()
    assert (body["forwards"], body["inactive_forwards"]) == (["a@gmail.test", "b@gmail.test"], [])


def test_put_keeps_an_existing_mark(api, domain):
    put(api, "ola@example.com", mailbox=True, forwards=[])
    first = StalwartMailbox.objects.get()
    put(api, "ola@example.com", mailbox=True, forwards=["ola@gmail.test"])
    assert StalwartMailbox.objects.get().pk == first.pk


@pytest.mark.parametrize(
    ("email", "body", "message"),
    [
        ("ola@example.com", {"mailbox": True, "forwards": ["ola@example.com"]}, "To keep a copy, set mailbox: true"),
        ("ola@example.com", {"mailbox": False, "forwards": []}, "set remove_address"),
        ("ola@nowhere.org", {"mailbox": False, "forwards": ["a@gmail.test"]}, "nowhere.org is not a domain here"),
        ("ola@other.org", {"mailbox": True, "forwards": []}, "can't have Stalwart mailboxes"),
        ("ola+tag@example.com", {"mailbox": True, "forwards": []}, "A tagged address follows"),
        ("ola@example.com", {"mailbox": True, "forwards": ["ж@gmail.test"]}, "valid email"),
    ],
)
def test_put_refuses(api, domain, email, body, message):
    Domain.objects.create(name="other.org")
    Alias.objects.create(source="ola@example.com", destination="keep@gmail.test", domain=domain)
    res = put(api, email, **body)
    assert res.status_code == 400
    assert message in str(res.json())
    assert list(Alias.objects.values_list("destination", flat=True)) == ["keep@gmail.test"]
    assert not StalwartMailbox.objects.exists()


def test_put_remove_address(api, domain):
    put(api, "ola@example.com", mailbox=True, forwards=["ola@gmail.test"])
    body = put(api, "ola@example.com", mailbox=False, forwards=[], remove_address=True).json()
    assert (body["mailbox"], body["forwards"]) == (False, [])


@pytest.mark.parametrize(
    "body",
    [
        {"mailbox": True, "forwards": []},
        {"mailbox": False, "forwards": ["a@gmail.test"], "move_from_dovecot": True},
    ],
)
def test_put_on_a_dovecot_mailbox_only_moves_it(api, domain, body):
    User.objects.create(email="ola@example.com", password="x", domain=domain)
    res = put(api, "ola@example.com", **body)
    assert res.status_code == 400
    assert "This call can only move it to Stalwart" in str(res.json())


def test_put_moves_a_dovecot_mailbox(api, domain):
    User.objects.create(email="ola@example.com", password="x", domain=domain)
    body = put(api, "ola@example.com", mailbox=True, forwards=[], move_from_dovecot=True).json()
    assert (body["mailbox"], body["dovecot"]) == (True, True)


def test_list_marks(api, domain):
    put(api, "zed@example.com", mailbox=True, forwards=[])
    put(api, "ola@example.com", mailbox=True, forwards=[])
    res = api.get("/api/stalwart-mailboxes/")
    assert [m["email"] for m in res.json()] == ["ola@example.com", "zed@example.com"]
    assert res.json()[0]["domain"] == domain.pk


def test_delivery_needs_a_login(client, domain):
    assert client.get("/api/delivery/ola@example.com/").status_code == 401
    assert client.get("/api/stalwart-mailboxes/").status_code == 401


@pytest.fixture
def galtinn(client, django_user_model):
    """An API user with only the delivery permissions, as Galtinn's."""
    from django.contrib.auth.models import Permission

    user = django_user_model.objects.create_user("galtinn", password="secret")
    for codename in ("view_stalwartmailbox", "change_stalwartmailbox"):
        user.user_permissions.add(Permission.objects.get(codename=codename))
    client.defaults["HTTP_AUTHORIZATION"] = "Basic " + base64.b64encode(b"galtinn:secret").decode()
    return client


@pytest.fixture
def nobody(client, django_user_model):
    """An API user with no permissions."""
    django_user_model.objects.create_user("nobody", password="secret")
    client.defaults["HTTP_AUTHORIZATION"] = "Basic " + base64.b64encode(b"nobody:secret").decode()
    return client


def test_galtinn_user_sets_delivery(galtinn, domain):
    assert put(galtinn, "ola@example.com", mailbox=True, forwards=[]).status_code == 200
    assert galtinn.get("/api/delivery/ola@example.com/").json()["mailbox"] is True
    assert galtinn.get("/api/stalwart-mailboxes/").status_code == 200


def test_user_without_permissions_is_refused(nobody, domain):
    for res in (
        nobody.get("/api/delivery/ola@example.com/"),
        nobody.get("/api/stalwart-mailboxes/"),
        put(nobody, "ola@example.com", mailbox=True, forwards=[]),
    ):
        assert res.status_code == 403
        assert "permission" in res.json()["detail"]
    assert not StalwartMailbox.objects.exists()
