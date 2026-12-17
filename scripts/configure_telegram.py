#!/usr/bin/env python
"""
One-Time Interactive Telegram Configuration Script (Read-Only Telethon User Session).
Stores TELEGRAM_API_ID / TELEGRAM_API_HASH / TELEGRAM_GROUPS in .env (gitignored),
creates a local Telethon session under storage/credentials/, and lists joined channels.
"""

from __future__ import annotations

import asyncio
import getpass
import os
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR / "src"))

from dotenv import dotenv_values
from telethon import TelegramClient


ENV_PATH = ROOT_DIR / ".env"
DEFAULT_SESSION_PATH = ROOT_DIR / "storage" / "credentials" / "telegram_user.session"


def _upsert_env(updates: dict[str, str]) -> None:
    lines = ENV_PATH.read_text(encoding="utf-8").splitlines() if ENV_PATH.exists() else []
    remaining = dict(updates)
    new_lines: list[str] = []

    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in line:
            new_lines.append(line)
            continue
        key = line.split("=", 1)[0].strip()
        if key in remaining:
            val = remaining.pop(key)
            new_lines.append(f'{key}="{val}"')
        else:
            new_lines.append(line)

    if remaining:
        if new_lines and new_lines[-1].strip():
            new_lines.append("")
        new_lines.append("# Telegram Job Ingestion (Read-Only User Session)")
        for key, val in remaining.items():
            new_lines.append(f'{key}="{val}"')

    ENV_PATH.write_text("\n".join(new_lines) + "\n", encoding="utf-8")


def _prompt_phone() -> str:
    raw = input("Phone number with country code (e.g. +918555866173): ").strip()
    digits = raw.replace(" ", "").replace("-", "")
    if digits and not digits.startswith("+"):
        if len(digits) == 10 and digits.isdigit():
            digits = f"+91{digits}"
            print(f"Assuming India country code: {digits}")
        else:
            digits = f"+{digits}"
    return digits


async def _login_and_pick_groups(api_id: int, api_hash: str, session_path: Path, existing_groups: str) -> str:
    session_path.parent.mkdir(parents=True, exist_ok=True)
    client = TelegramClient(str(session_path), api_id, api_hash)
    await client.start(
        phone=_prompt_phone,
        password=lambda: getpass.getpass("Telegram 2FA password (hidden): "),
    )

    try:
        me = await client.get_me()
        print(f"\nSigned in as: {me.first_name or ''} (@{me.username or 'no_username'})")
        print("\nJoined Channels / Groups (read-only selection):")

        choices: list[tuple[str, str]] = []
        async for dialog in client.iter_dialogs():
            if dialog.is_channel or dialog.is_group:
                username = getattr(dialog.entity, "username", None)
                identifier = f"@{username}" if username else str(dialog.id)
                idx = len(choices) + 1
                choices.append((identifier, dialog.name))
                print(f"  [{idx:3d}] {dialog.name} ({identifier})")

        if not choices:
            print("  (No groups or channels found.)")
            return existing_groups

        print("\nEnter comma-separated numbers, @usernames, or IDs of job groups to monitor")
        prompt = f"(press Enter to keep [{existing_groups or 'none'}]): "
        raw = input(prompt).strip()
        if not raw:
            return existing_groups

        selected: list[str] = []
        for token in [t.strip() for t in raw.split(",") if t.strip()]:
            if token.isdigit() and 1 <= int(token) <= len(choices):
                selected.append(choices[int(token) - 1][0])
            else:
                selected.append(token)
        return ",".join(dict.fromkeys(selected))
    finally:
        await client.disconnect()


def main() -> None:
    print("=" * 64)
    print("Telegram Read-Only Job Listener Configuration")
    print("=" * 64)
    existing = dotenv_values(ENV_PATH) if ENV_PATH.exists() else {}

    existing_id = str(existing.get("TELEGRAM_API_ID") or "").strip()
    existing_hash = str(existing.get("TELEGRAM_API_HASH") or "").strip()
    existing_groups = str(existing.get("TELEGRAM_GROUPS") or "").strip()

    raw_id = input(f"Telegram API ID [{existing_id or 'required'}]: ").strip() or existing_id
    if not raw_id.isdigit():
        print("Error: TELEGRAM_API_ID must be a numeric ID from my.telegram.org.")
        sys.exit(1)
    api_id = int(raw_id)

    prompt_hash = "Telegram API Hash [hidden, Enter to keep existing]: " if existing_hash else "Telegram API Hash (hidden): "
    api_hash = getpass.getpass(prompt_hash).strip() or existing_hash
    if not api_hash:
        print("Error: TELEGRAM_API_HASH cannot be empty.")
        sys.exit(1)

    _upsert_env({
        "TELEGRAM_API_ID": str(api_id),
        "TELEGRAM_API_HASH": api_hash,
        "TELEGRAM_SESSION_PATH": "./storage/credentials/telegram_user.session",
    })
    print("\nSaved API credentials into .env (gitignored). Connecting to Telegram...")

    groups_csv = asyncio.run(_login_and_pick_groups(api_id, api_hash, DEFAULT_SESSION_PATH, existing_groups))
    if groups_csv:
        _upsert_env({"TELEGRAM_GROUPS": groups_csv})
        print(f"\nConfigured TELEGRAM_GROUPS = {groups_csv}")

    print("\nDone! Telegram session stored cleanly at storage/credentials/telegram_user.session.")


if __name__ == "__main__":
    main()
