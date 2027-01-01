"""Send tall/athar-journey.png as a photo. "preview" = owner's private chat only
(and save the copy Telegram keeps); "channel" = post it once, no caption.
Writes tall-out/ (no token, no chat id)."""
import json
import os
import sys
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import publish  # noqa: E402

OUT = Path("tall-out")


def main(mode):
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        sys.exit("TELEGRAM_BOT_TOKEN is not set")
    config = publish.load_config()
    if publish.api(token, "getMe").get("username") != config["bot_username"]:
        sys.exit("Wrong bot")
    OUT.mkdir(exist_ok=True)
    chat = config["chat_id"] if mode == "channel" else publish.channel_owner_id(token, config["chat_id"])
    msg = publish.api(token, "sendPhoto", {"chat_id": chat}, files={"photo": HERE / "athar-journey.png"})
    sizes = [[p["width"], p["height"], p.get("file_size")] for p in msg.get("photo", [])]
    result = {"sent": True, "mode": mode, "sizes": sizes, "is_document": "document" in msg}
    if mode == "channel":
        result["message_id"] = msg["message_id"]
    else:
        best = max(msg["photo"], key=lambda p: p["width"] * p["height"])
        info = publish.api(token, "getFile", {"file_id": best["file_id"]})
        url = f"https://api.telegram.org/file/bot{token}/{info['file_path']}"
        with urllib.request.urlopen(url, timeout=60) as r:
            (OUT / "kept.jpg").write_bytes(r.read())
    (OUT / "result.json").write_text(json.dumps(result) + "\n", encoding="utf-8")
    print(result)


if __name__ == "__main__":
    try:
        main(sys.argv[1])
    except BaseException as err:  # short reason, never the token
        token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
        reason = f"{type(err).__name__}: {err}"
        if token:
            reason = reason.replace(token, "***")
        OUT.mkdir(exist_ok=True)
        (OUT / "result.json").write_text(json.dumps({"sent": False, "error": reason[:300]}) + "\n")
        sys.exit(reason[:300])
