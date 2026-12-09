from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import tempfile
from pathlib import Path
from typing import Any


_LABEL_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}\Z")
_DIGEST_PATTERN = re.compile(r"[0-9a-f]{64}\Z")


class TokenStoreError(Exception):
    pass


def default_token_path() -> Path:
    configured_path = os.environ.get("BEAUTYLENS_TOKEN_FILE")
    if configured_path:
        return Path(configured_path).expanduser()
    return Path.home() / ".config" / "beautylens" / "access_tokens.json"


class AccessTokenStore:
    def __init__(self, path: Path | None = None):
        self.path = path or default_token_path()

    def _read(self) -> list[dict[str, str]]:
        if not self.path.exists():
            return []
        try:
            data: Any = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise TokenStoreError("The token file cannot be read.") from error
        if not isinstance(data, list) or any(
            not isinstance(item, dict)
            or not isinstance(item.get("label"), str)
            or not _LABEL_PATTERN.fullmatch(item["label"])
            or not isinstance(item.get("sha256"), str)
            or not _DIGEST_PATTERN.fullmatch(item["sha256"])
            for item in data
        ):
            raise TokenStoreError("The token file has an invalid format.")
        return data

    def _write(self, records: list[dict[str, str]]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary_path: str | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=self.path.parent,
                delete=False,
            ) as temporary_file:
                temporary_path = temporary_file.name
                json.dump(records, temporary_file, indent=2)
                temporary_file.write("\n")
                temporary_file.flush()
                os.fsync(temporary_file.fileno())
            os.replace(temporary_path, self.path)
            if os.name != "nt":
                self.path.chmod(0o600)
        except OSError as error:
            raise TokenStoreError("The token file cannot be written.") from error
        finally:
            if temporary_path and os.path.exists(temporary_path):
                os.unlink(temporary_path)

    def has_tokens(self) -> bool:
        return bool(self._read())

    def add(self, label: str) -> str:
        if not _LABEL_PATTERN.fullmatch(label):
            raise ValueError(
                "Label must be 1-64 letters, digits, dots, underscores, or hyphens."
            )
        records = self._read()
        if any(record["label"] == label for record in records):
            raise ValueError(f"A token with label {label!r} already exists.")

        token = secrets.token_urlsafe(32)
        digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
        records.append({"label": label, "sha256": digest})
        self._write(records)
        return token

    def revoke(self, label: str) -> bool:
        records = self._read()
        remaining = [record for record in records if record["label"] != label]
        if len(remaining) == len(records):
            return False
        self._write(remaining)
        return True

    def labels(self) -> list[str]:
        return [record["label"] for record in self._read()]

    def authenticate(self, token: str) -> str | None:
        digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
        matched = False
        for record in self._read():
            matched = hmac.compare_digest(record["sha256"], digest) or matched
        return digest if matched else None
