"""Checks on the Docker files: the image matches the project's rules. Offline; no Docker needed."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCKERFILE = (ROOT / "Dockerfile").read_text(encoding="utf-8")
DOCKERIGNORE = (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
COMPOSE = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")


def test_image_uses_python_3_11() -> None:
    """The default base image is Python 3.11, the version the project pins."""
    assert re.search(r"^ARG BASE_IMAGE=python:3\.11-slim$", DOCKERFILE, re.M)


def test_image_starts_the_review_screen_the_way_the_docs_say() -> None:
    """`python -m streamlit` on the real app file, on the exposed port, reachable from the host."""
    command = DOCKERFILE[DOCKERFILE.index("CMD [") :]
    assert '"python", "-m", "streamlit", "run", "patentscout/review/app.py"' in command
    assert (ROOT / "patentscout" / "review" / "app.py").exists()
    assert "--server.address=0.0.0.0" in command
    assert "--server.port=8501" in command and "EXPOSE 8501" in DOCKERFILE
    assert '"8501:8501"' in COMPOSE


def test_secrets_and_data_never_go_into_the_image() -> None:
    """The .env file, patent data, indexes and saved cases are excluded (CLAUDE.md section 9)."""
    for pattern in (".env", "data/", "*.parquet", "*.db", "*.npz", ".git/"):
        assert pattern in DOCKERIGNORE, pattern
    assert "ANTHROPIC_API_KEY" not in DOCKERFILE
    assert "COPY .env" not in DOCKERFILE


def test_data_lives_in_a_mounted_folder() -> None:
    """DATA_DIR is /data in the container, mounted from the host, and the key comes from .env at run time."""
    assert "DATA_DIR=/data" in DOCKERFILE and 'VOLUME ["/data"]' in DOCKERFILE
    assert ":/data" in COMPOSE and "DATA_DIR: /data" in COMPOSE
    assert "env_file: .env" in COMPOSE


def test_container_does_not_run_as_root() -> None:
    """The review screen runs as an ordinary user."""
    assert re.search(r"^USER patentscout$", DOCKERFILE, re.M)
