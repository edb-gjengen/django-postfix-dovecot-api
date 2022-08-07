#!/bin/bash
set -eu

poetry config virtualenvs.in-project true
poetry run pip install -U pip wheel
poetry install