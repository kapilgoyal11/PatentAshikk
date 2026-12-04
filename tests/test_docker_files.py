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


def test_torch_install_falls_back_to_pypi() -> None:
    """If the CPU index has no wheel for this machine, the build still installs PyTorch."""
    install = DOCKERFILE[DOCKERFILE.index('RUN pip install --index-url "${TORCH_INDEX_URL}"') :]
    assert '|| pip install "torch==${TORCH_VERSION}"' in install.split("COPY requirements.txt")[0]


def test_grader_quick_start_matches_the_repository() -> None:
    """The quick start copies a real .env.example, unzips into the mounted folder and uses compose."""
    guide = (ROOT / "docs" / "docker.md").read_text(encoding="utf-8")
    start = guide[guide.index("## Quick start for graders") : guide.index("## What is in the image")]
    assert (ROOT / ".env.example").exists() and "cp .env.example .env" in start
    assert "-d data/" in start and "./data" in COMPOSE
    assert "docker compose up --build" in start and "http://localhost:8501" in start
