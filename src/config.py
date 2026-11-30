from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv

# Values already in the real environment win, which is how deployment overrides.
load_dotenv()

REQUIRED_VARS = (
    "GITHUB_WEBHOOK_SECRET",
    "GITHUB_APP_ID",
    "GITHUB_CLIENT_ID",
    "DATABASE_URL",
)


KEY_TEXT_VAR = "GITHUB_APP_PRIVATE_KEY"
KEY_PATH_VAR = "GITHUB_APP_PRIVATE_KEY_PATH"


@dataclass(frozen=True)
class Settings:

    webhook_secret: str

    app_id: str

    # The issuer claim when we sign a token proving we are the App.
    client_id: str

    database_url: str

    private_key: str | None = None
    private_key_path: Path | None = None

    def read_private_key(self) -> str:
        if self.private_key is not None:
            return self.private_key
        if self.private_key_path is not None:
            return self.private_key_path.read_text()
        raise RuntimeError(
            f"No private key configured: set {KEY_TEXT_VAR} or {KEY_PATH_VAR}."
        )


def _check_is_a_usable_key(pem: str, source: str) -> None:
    from cryptography.hazmat.primitives.serialization import load_pem_private_key

    try:
        load_pem_private_key(pem.encode(), password=None)
    except Exception as exc:
        raise RuntimeError(
            f"The private key from {source} is not a readable PEM key: {exc}. "
            "It must keep its -----BEGIN-----/-----END----- lines and its "
            "internal line breaks; a missing trailing newline is fine. A key "
            "pasted into a hosting provider's form is the usual thing to check."
        ) from exc


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    missing = [name for name in REQUIRED_VARS if not os.getenv(name)]
    if missing:
        raise RuntimeError(
            f"Missing environment variables: {', '.join(missing)}. "
            "Copy .env.example to .env and fill it in."
        )

    # Empty is absent: a hosting provider will happily save a blank variable.
    key_text = os.getenv(KEY_TEXT_VAR) or None
    raw_path = os.getenv(KEY_PATH_VAR) or None

    if key_text is None and raw_path is None:
        raise RuntimeError(
            f"Missing environment variables: one of {KEY_TEXT_VAR} (the key's "
            f"PEM text, how a deployment supplies it) or {KEY_PATH_VAR} (a "
            "file, how a laptop does). Copy .env.example to .env and fill it in."
        )

    key_path: Path | None = None

    if key_text is not None:
        _check_is_a_usable_key(key_text, KEY_TEXT_VAR)
    else:
        key_path = Path(raw_path).expanduser()
        if not key_path.is_file():
            raise RuntimeError(
                f"Private key not found at {key_path}. Generate one on the "
                f"GitHub App settings page and point {KEY_PATH_VAR} at it, "
                f"or pass the key's text as {KEY_TEXT_VAR}."
            )
        _check_is_a_usable_key(key_path.read_text(), str(key_path))

    return Settings(
        webhook_secret=os.environ["GITHUB_WEBHOOK_SECRET"],
        app_id=os.environ["GITHUB_APP_ID"],
        client_id=os.environ["GITHUB_CLIENT_ID"],
        database_url=os.environ["DATABASE_URL"],
        private_key=key_text,
        private_key_path=key_path,
    )
