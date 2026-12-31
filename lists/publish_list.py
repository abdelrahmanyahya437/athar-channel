"""Post lists/russian-houses.json to the channel once, after the owner's yes.

Approved by the owner on 31 Dec 2026 for exactly this file (the last private
preview). The workflow skips the run if a result branch already exists.
"""
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import publish  # noqa: E402
from send_list import counts, rich  # noqa: E402


def main():
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        sys.exit("TELEGRAM_BOT_TOKEN is not set")
    config = publish.load_config()
    if publish.api(token, "getMe").get("username") != config["bot_username"]:
        sys.exit("Wrong bot")
    msg = publish.api(token, "sendRichMessage", {"chat_id": config["chat_id"], "rich_message": rich})
    result = {"sent": True, "message_id": msg["message_id"], "want": counts(rich),
              "got": counts(msg.get("rich_message"))}
    Path("lists-out").mkdir(exist_ok=True)
    (Path("lists-out") / "result.json").write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    print(result)


if __name__ == "__main__":
    try:
        main()
    except BaseException as err:  # short reason, never the token
        token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
        reason = f"{type(err).__name__}: {err}"
        if token:
            reason = reason.replace(token, "***")
        Path("lists-out").mkdir(exist_ok=True)
        (Path("lists-out") / "result.json").write_text(json.dumps({"sent": False, "error": reason[:300]}) + "\n")
        sys.exit(reason[:300])
