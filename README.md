# django-postfix-dovecot-api

## Getting started

```bash
sudo apt install libmysqlclient-dev
poetry install
poetry run bin/run
```

## Deploy

First you need to have your public key in `/home/gitdeploy/.ssh/authorized_keys` on the server and then you can do:

    fab deploy

## Inspiration:
- 
- http://modoboa.readthedocs.org/
- https://github.com/lgunsch/django-vmail
