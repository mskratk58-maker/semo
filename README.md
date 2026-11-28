# SIMO | Pharma AI — Telegram Business Edition

This release uses the official Telegram Bot API Business connection. It does **not** sign in to your personal Telegram account and does not need a user-account session string. The bot receives `business_message` updates and sends replies with `business_connection_id`, so replies appear on behalf of the connected Business account.

## Project structure

```text
.
├── main.py
├── requirements.txt
├── Procfile
├── .python-version
├── .env.example
└── simo/
    ├── __init__.py
    ├── ai.py
    ├── database.py
    └── keyboards.py
```

## Railway variables

Set these on the `worker` service:

- `TELEGRAM_BOT_TOKEN`: token of `@SIMO2006bot` from BotFather.
- `OPENAI_API_KEY`: your OpenAI API key.
- `OPENAI_MODEL`: defaults to `gpt-4.1-mini`.
- `DATABASE_URL`: use the Railway variable reference `${{Postgres.DATABASE_URL}}` (the database service shown in your project is named `Postgres`).
- `MISE_PYTHON_GITHUB_ATTESTATIONS`: keep `false` if Railway's Python build requires the workaround already used in this project.
- `LOG_LEVEL`: optional; defaults to `INFO`.

Never put real secrets in GitHub, source files, screenshots, or chat messages. Add them only in Railway Variables.

## Telegram setup checklist

1. In BotFather, enable the bot's Business/Secretary mode.
2. In the Telegram Business account, connect `@SIMO2006bot`.
3. Keep message-management/reply permission enabled (`can_reply`). Do not grant unrelated profile, gift, or story permissions unless you intentionally need them.
4. Configure the recipient scope in Telegram Business. If the bot is set to all private chats, exclude your personal/family chats that should not receive automatic answers. For a safer first test, use a limited set of test chats, then widen the scope.
5. The Bot API only allows business replies in eligible private chats and within Telegram's business reply window (currently chats active in the last 24 hours). Telegram enforces the permission and window.

## Deploy

1. Upload the contents of this folder to the root of a separate GitHub repository or replace the old repository contents after keeping a backup.
2. Connect the repository to the Railway `worker` service.
3. Confirm the PostgreSQL service is online and the `DATABASE_URL` reference resolves.
4. Add/verify the variables listed above, then deploy.
5. Open Railway Deploy Logs. A healthy start logs `Starting SIMO Business AI` and `Polling only Telegram Business updates`.
6. Test from a second Telegram account that is included in the Business recipient scope. Send a simple greeting and then a basic study question.

## Supported in this first release

- Incoming private text messages delivered as Telegram Business updates.
- Replies sent on behalf of the connected Business account.
- Arabic and English responses; the student can choose a preferred language.
- Pharmacy-learning explanations with reasoning and uncertainty disclosure.
- Study motivation and study-obstacle coaching.
- Basic practice-question flow.
- Per-student PostgreSQL profile, conversation history, memory summary, and `/forget_me` deletion.
- Duplicate incoming-message protection.

## Not included yet

- Reading image contents, PDFs, Word files, lecture indexing/RAG, audio transcription, and full quiz scoring.
- Group-chat auto-replies. This release intentionally handles private Business chats only.
- A web admin dashboard.

The AI must not claim to have read course files until a document-ingestion feature is added and those files are actually indexed.

## Student commands

- `/start` or `/help`: show SIMO's welcome/help message in the Business chat.
- `/forget_me`: delete that student's stored profile, memory, and messages from this bot database.

## Privacy and educational limits

Student conversations are stored in your Railway PostgreSQL database to support continuity. Tell students that an AI assistant is handling messages and that conversation history is stored. `/forget_me` deletes the student's bot-side record. Do not use the bot for urgent medical decisions, diagnosis, or personal treatment/medication instructions; it is an educational assistant only.
