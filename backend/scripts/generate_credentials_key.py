"""Print a new CREDENTIALS_KEY for .env (D91). Run once per environment and keep it safe:
changing it makes saved broker credentials unreadable."""

from __future__ import annotations

from app.brokers.crypto import generate_key

if __name__ == "__main__":
    print(generate_key())
