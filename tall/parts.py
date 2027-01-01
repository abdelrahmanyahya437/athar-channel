"""Post tall/part-1..3.png as three photo messages (no captions), then delete
message 1134 (the single tall image) only if all three went up. Owner asked.
Writes tall-out/result.json (no token, no chat id)."""
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import publish  # noqa: E402

OLD = 1134
OUT = Path("tall-out")
result = {"posted": [], "old_deleted": False}


def save():
    OUT.mkdir(exist_ok=True)
    (OUT / "result.json").write_text(json.dumps(result) + "\n", encoding="utf-8")


def main():
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        sys.exit("TELEGRAM_BOT_TOKEN is not set")
    config = publish.load_config()
    if publish.api(token, "getMe").get("username") != config["bot_username"]:
        sys.exit("Wrong bot")
    chat = config["chat_id"]
    for i in (1, 2, 3):
        msg = publish.api(token, "sendPhoto", {"chat_id": chat}, files={"photo": HERE / f"part-{i}.png"})
        big = max(msg["photo"], key=lambda p: p["width"] * p["height"])
        result["posted"].append({"part": i, "message_id": msg["message_id"],
                                 "size": [big["width"], big["height"]]})
        save()
    # check the old message is still the tall image before deleting it
    owner = publish.channel_owner_id(token, chat)
    copy = publish.api(token, "forwardMessage", {"chat_id": owner, "from_chat_id": chat,
                                                 "message_id": OLD, "disable_notification": True})
    publish.api(token, "deleteMessage", {"chat_id": owner, "message_id": copy["message_id"]})
    sizes = [(p["width"], p["height"]) for p in copy.get("photo", [])]
    result["old_is_tall_image"] = (199, 2560) in sizes
    if result["old_is_tall_image"]:
        result["old_deleted"] = publish.api(token, "deleteMessage", {"chat_id": chat, "message_id": OLD}) is True
    save()
    print(result)


if __name__ == "__main__":
    try:
        main()
    except BaseException as err:  # short reason, never the token
        token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
        reason = f"{type(err).__name__}: {err}"
        if token:
            reason = reason.replace(token, "***")
        result["error"] = reason[:300]
        save()
        sys.exit(reason[:300])
