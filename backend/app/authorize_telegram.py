"""Interactive local provisioning only. Write protected files outside the checkout."""

import json
import os
from getpass import getpass
from pathlib import Path

from cryptography.fernet import Fernet
from telethon.sessions import StringSession
from telethon.sync import TelegramClient


def main():
    folder = Path.home() / ".config" / "pivotflow"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    api_id = int(getpass("Telegram API ID: "))
    api_hash = getpass("Telegram API hash: ")
    client = TelegramClient(StringSession(), api_id, api_hash)
    try:
        client.start(
            phone=lambda: getpass("Phone with country code: "),
            code_callback=lambda: getpass("Telegram login code: "),
        )
        blob = json.dumps([api_id, api_hash, client.session.save()]).encode()
        key = Fernet.generate_key()
        for filename, value in [
            ("session.key", key),
            ("session.enc", Fernet(key).encrypt(blob)),
        ]:
            with os.fdopen(
                os.open(folder / filename, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600),
                "wb",
            ) as f:
                f.write(value)
    finally:
        client.disconnect()


if __name__ == "__main__":
    main()
