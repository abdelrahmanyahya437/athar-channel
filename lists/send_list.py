"""Send a list post ONLY to the channel owner's private chat with the bot.

There is no channel send here: the only chat used is the channel creator's.
Writes lists-out/result.json (no token, no chat id).
"""
import html
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import publish  # noqa: E402  (api, channel_owner_id, load_config)

text = (Path(__file__).resolve().parent / "russian-houses.html").read_text(encoding="utf-8").strip()


def expected_links(t):
    return len(re.findall(r"(?:t\.me/\w+|[a-z-]+\.rs\.gov\.ru)", t))


def main():
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        sys.exit("TELEGRAM_BOT_TOKEN is not set")
    config = publish.load_config()
    if publish.api(token, "getMe").get("username") != config["bot_username"]:
        sys.exit("Wrong bot")
    owner = publish.channel_owner_id(token, config["chat_id"])

    def send(body):
        return publish.api(token, "sendMessage", {"chat_id": owner, "text": body, "parse_mode": "HTML",
                                                  "link_preview_options": {"is_disabled": True}})

    def summary(msg):
        kinds = [e["type"] for e in msg.get("entities", [])]
        return {"links": sum(k in ("url", "text_link") for k in kinds),
                "regions": kinds.count("expandable_blockquote"), "bold": kinds.count("bold")}

    want = {"links": expected_links(text), "regions": text.count("<blockquote expandable>"),
            "bold": text.count("<b>")}
    msg = send(text)
    got, variant = summary(msg), "full"
    if got["links"] < want["links"] or got["regions"] < want["regions"]:
        # Telegram applies a limited number of formatting marks: drop bold on the names.
        publish.api(token, "deleteMessage", {"chat_id": owner, "message_id": msg["message_id"]})
        body = re.sub(r"(?m)^((?!<blockquote)\S+) <b>(.*?)</b>$", r"\1 \2", text)
        want["bold"] = body.count("<b>")
        msg = send(body)
        got, variant = summary(msg), "names not bold"
    result = {"sent": True, "variant": variant, "want": want, "got": got}
    out = Path("lists-out")
    out.mkdir(exist_ok=True)
    (out / "result.json").write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    print(result)


if __name__ == "__main__":
    try:
        main()
    except BaseException as err:  # report a short reason, never the token
        token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
        reason = f"{type(err).__name__}: {err}"
        if token:
            reason = reason.replace(token, "***")
        Path("lists-out").mkdir(exist_ok=True)
        (Path("lists-out") / "result.json").write_text(json.dumps({"sent": False, "error": reason[:300]}) + "\n")
        sys.exit(reason[:300])
