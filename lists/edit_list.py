"""Edit channel message 1125 once: compact list, owner picked preview 1 with two removals.

First checks that the live post still reads the same as what was published
(by forwarding it silently to the owner and deleting that copy). Sends no new
channel post.
"""
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import publish  # noqa: E402
from send_list import counts, rich as published  # noqa: E402

MESSAGE_ID = 1125


def words(node):
    """All visible text of a rich message tree, without spaces."""
    if isinstance(node, str):
        return re.sub(r"\s+", "", node)
    if isinstance(node, list):
        return "".join(words(x) for x in node)
    if isinstance(node, dict):
        return "".join(words(node.get(k)) for k in ("summary", "text", "blocks") if k in node)
    return ""


def main():
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        sys.exit("TELEGRAM_BOT_TOKEN is not set")
    config = publish.load_config()
    if publish.api(token, "getMe").get("username") != config["bot_username"]:
        sys.exit("Wrong bot")
    new = json.loads((Path(__file__).resolve().parent / "russian-houses-v2.json").read_text(encoding="utf-8"))
    owner = publish.channel_owner_id(token, config["chat_id"])
    copy = publish.api(token, "forwardMessage", {"chat_id": owner, "from_chat_id": config["chat_id"],
                                                 "message_id": MESSAGE_ID, "disable_notification": True})
    publish.api(token, "deleteMessage", {"chat_id": owner, "message_id": copy["message_id"]})
    live, sent = words(copy.get("rich_message")), words(published)
    result = {"edited": False, "live_matches_published": live == sent}
    if live == sent:
        msg = publish.api(token, "editMessageText", {"chat_id": config["chat_id"], "message_id": MESSAGE_ID,
                                                     "rich_message": new})
        result.update(edited=True, want=counts(new), got=counts(msg.get("rich_message")),
                      new_text_matches=words(msg.get("rich_message")) == words(new))
    else:
        at = next((i for i, (a, b) in enumerate(zip(live, sent)) if a != b), min(len(live), len(sent)))
        result.update(live_length=len(live), published_length=len(sent), differs_at=at,
                      live_sample=live[at:at + 80], published_sample=sent[at:at + 80])
    Path("lists-out").mkdir(exist_ok=True)
    (Path("lists-out") / "result.json").write_text(json.dumps(result, indent=1, ensure_ascii=False) + "\n",
                                                   encoding="utf-8")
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
        (Path("lists-out") / "result.json").write_text(json.dumps({"edited": False, "error": reason[:300]}) + "\n")
        sys.exit(reason[:300])
