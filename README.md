# django-postfix-dovecot-api

REST API for managing the virtual domains, users and aliases that Postfix and Dovecot read from the database.
Used by [mailadmin](https://git.neuf.no/edb/mailadmin).

## Development

```sh
mise install
uv sync
prek install
uv run python manage.py migrate
uv run python manage.py runserver
uv run pytest
```

API docs are served at `/api/docs`. Override settings (database, secret key, Sentry) in
`dpdapisite/local_settings.py`.

Every change through the API or the admin is written to an audit log (`dpdapi/audit.py`), readable in the admin. A
client acting for a person names them in the `X-Acting-User` header; it is kept only from API users with the
`dpdapi.claim_actor` permission.

## Deployment

CI builds an image for each push to `main` and deploys it to lynx while the repository variable `DEPLOY_LYNX` is
`true`. The image reads its settings from the environment (`dpdapisite/settings_prod.py`).
