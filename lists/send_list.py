"""Send a list post ONLY to the channel owner's private chat with the bot.

There is no channel send here: the only chat used is the channel creator's.
Writes lists-out/result.json (no token, no chat id).
"""
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import publish  # noqa: E402  (api, channel_owner_id, load_config)

rich = json.loads((Path(__file__).resolve().parent / "russian-houses.json").read_text(encoding="utf-8"))


def counts(node, out=None):
    """How many links, folding blocks and quote boxes a message tree holds."""
    out = {"links": 0, "regions": 0, "boxes": 0} if out is None else out
    if isinstance(node, dict):
        kind = node.get("type")
        if kind in ("url", "text_link"):
            out["links"] += 1
        elif kind == "details":
            out["regions"] += 1
        elif kind == "blockquote":
            out["boxes"] += 1
        for value in node.values():
            counts(value, out)
    elif isinstance(node, list):
        for value in node:
            counts(value, out)
    return out


def main():
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        sys.exit("TELEGRAM_BOT_TOKEN is not set")
    config = publish.load_config()
    if publish.api(token, "getMe").get("username") != config["bot_username"]:
        sys.exit("Wrong bot")
    owner = publish.channel_owner_id(token, config["chat_id"])
    result = {"sent": True}
    for tag, label in (("a", "معاينة 1: اسم الدولة وتحته اللينك"), ("b", "معاينة 2: اسم الدولة نفسه هو اللينك")):
        body = json.loads((Path(__file__).resolve().parent / f"preview-{tag}.json").read_text(encoding="utf-8"))
        publish.api(token, "sendMessage", {"chat_id": owner, "text": label})
        msg = publish.api(token, "sendRichMessage", {"chat_id": owner, "rich_message": body})
        result[tag] = {"want": counts(body), "got": counts(msg.get("rich_message")),
                       "other_fields": sorted(k for k in (msg.get("rich_message") or {}) if k != "blocks")}
    out = Path("lists-out")
    out.mkdir(exist_ok=True)
    (out / "result.json").write_text(json.dumps(result, indent=1, ensure_ascii=True) + "\n", encoding="utf-8")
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
