# SIMO Pharma AI — Starter v1

Telegram study assistant for pharmacy students. This starter includes:
- Arabic/English conversation flow
- Friendly SIMO persona
- Per-student PostgreSQL profile and message history
- Rolling memory summary
- Study motivation and study-obstacle flow
- OpenAI Responses API integration

## Important scope of this first version
This is the first runnable foundation, not the finished academic knowledge system.
It currently accepts text messages. PDF, Word, PowerPoint and image-question processing,
course-file search, admin dashboard, and automated quizzes will be added in later stages.
Until course files are uploaded and indexed, SIMO must not claim that an answer came from
the student's lectures.

## Environment variables
Set these in Railway Variables (never commit secrets to GitHub):
- `TELEGRAM_BOT_TOKEN`
- `OPENAI_API_KEY`
- `OPENAI_MODEL` (default: `gpt-5.5`)
- `DATABASE_URL` (Railway PostgreSQL connection string)

## Deploy on Railway
1. Create a new GitHub repository, e.g. `simo-pharma-ai`.
2. Upload the contents of this folder to the repository root.
3. In Railway, create a new project and choose **Deploy from GitHub repo**.
4. Add a PostgreSQL service to the Railway project.
5. In the bot service Variables, add the three secret/model variables above.
6. Set `DATABASE_URL` using the PostgreSQL service's `DATABASE_URL` reference.
7. Railway detects `Procfile` and runs `python main.py`.
8. Check Deployments and Logs. A successful start should show the polling process running.

## Telegram commands
- `/start` — welcome and menu
- `/help` — help
- `/forget_me` — delete this Telegram account's saved profile, memory, and message history from this bot database

## Privacy and safety
- Student records are separated by Telegram user ID.
- `/forget_me` deletes that student's bot-side record and messages.
- Keep Telegram and OpenAI keys only in Railway Variables.
- Do not upload `.env` or secrets to GitHub.
- Do not treat the bot as a source of personal medical diagnosis or treatment advice.

## Local run (optional)
```bash
python -m venv .venv
# Activate the environment, then:
pip install -r requirements.txt
# Set environment variables, then:
python main.py
```
