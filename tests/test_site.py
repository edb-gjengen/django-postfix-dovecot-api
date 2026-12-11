import pytest

from dpdapi.models import Alias, Domain, User


def test_wsgi_application():
    from dpdapisite.wsgi import application

    assert callable(application)


@pytest.mark.parametrize("model", [Alias, Domain, User])
def test_admin_changelist(client, admin, domain, model):
    client.force_login(admin)
    meta = model._meta
    res = client.get(f"/admin/{meta.app_label}/{meta.model_name}/", {"q": "example"})
    assert res.status_code == 200


def test_sentry_disabled_in_tests():
    import sentry_sdk

    assert not sentry_sdk.get_client().is_active()


@pytest.mark.parametrize(
    ("model", "data"),
    [
        (Alias, {"source": "a@blåbær.no", "destination": "b@example.com", "active": "on"}),
        (Alias, {"source": "a@example.com", "destination": "b@blåbær.no", "active": "on"}),
        (Domain, {"name": "blåbær.no"}),
        (User, {"email": "a@blåbær.no", "password": "p"}),
    ],
)
def test_admin_refuses_non_ascii(client, admin, domain, model, data):
    client.force_login(admin)
    meta = model._meta
    if model is not Domain:
        data["domain"] = domain.pk
    count = model.objects.count()
    res = client.post(f"/admin/{meta.app_label}/{meta.model_name}/add/", data)
    assert res.status_code == 200
    assert "Use ASCII only" in res.content.decode()
    assert model.objects.count() == count


def test_admin_accepts_ascii(client, admin, domain):
    client.force_login(admin)
    data = {"source": "a@example.com", "destination": "b@example.com", "active": "on", "domain": domain.pk}
    res = client.post("/admin/dpdapi/alias/add/", data)
    assert res.status_code == 302
    assert Alias.objects.filter(source="a@example.com").exists()


def test_save_strips_and_lowercases(domain):
    alias = Alias.objects.create(source=" A@Example.com", destination="B@Example.com\n", domain=domain)
    user = User.objects.create(email=" Ola@Example.com ", password="x", domain=domain)
    other = Domain.objects.create(name=" Other.ORG ")
    assert (alias.source, alias.destination) == ("a@example.com", "b@example.com")
    assert user.email == "ola@example.com"
    assert other.name == "other.org"
