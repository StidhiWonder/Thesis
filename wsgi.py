"""Entry point: ``flask --app wsgi run`` or ``waitress-serve --port 8000 wsgi:app``.

Settings are read from the environment. For local work they can be kept
in a ``.env`` file next to this one (see ``.env.example``); real
environment variables always win over the file.
"""
import os
from pathlib import Path


def load_env_file(path: Path) -> None:
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


load_env_file(Path(__file__).resolve().parent / ".env")

from fakelos import create_app  # noqa: E402  (after the environment is ready)

app = create_app()
