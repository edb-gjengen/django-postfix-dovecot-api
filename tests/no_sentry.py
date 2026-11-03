"""Loaded with `-p` so it runs before pytest-django imports the settings."""

import os

# Never report test runs to the production Sentry project.
os.environ["SENTRY_DSN"] = ""
