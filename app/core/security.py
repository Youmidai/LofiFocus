"""Хеширование паролей (Argon2) и выпуск/проверка JWT-токенов."""

from pwdlib import PasswordHash

from app.core.tokens import create_access_token, decode_access_token  # noqa: F401

_password_hash = PasswordHash.recommended()


def hash_password(password: str) -> str:
    return _password_hash.hash(password)


def verify_password(password: str, hashed: str) -> bool:
    return _password_hash.verify(password, hashed)
