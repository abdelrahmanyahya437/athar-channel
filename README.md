# Athar channel posts

Posts for the Telegram channel @abdelrahman_yahya_11, sent by @myathar_bot.

- `posts.yaml`: the posts. A post goes out only with `approved: true`.
- `publish.py`: renders the cards and sends the post.
- `.github/workflows/publish.yml`: the daily run (19:00 Moscow) and manual runs
  (check, preview, dm, publish).

The bot token lives only in the repository secret `TELEGRAM_BOT_TOKEN`.
