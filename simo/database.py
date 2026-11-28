import asyncpg


class Database:
    def __init__(self, dsn: str):
        self.dsn = dsn
        self.pool = None

    async def connect(self):
        self.pool = await asyncpg.create_pool(self.dsn, min_size=1, max_size=5)
        async with self.pool.acquire() as con:
            await con.execute("""
                CREATE TABLE IF NOT EXISTS students (
                    telegram_id BIGINT PRIMARY KEY,
                    first_name TEXT NOT NULL DEFAULT '',
                    username TEXT NOT NULL DEFAULT '',
                    preferred_language TEXT,
                    conversation_state TEXT NOT NULL DEFAULT 'idle',
                    memory_summary TEXT NOT NULL DEFAULT '',
                    last_summarized_message_id BIGINT NOT NULL DEFAULT 0,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                );
                ALTER TABLE students
                ADD COLUMN IF NOT EXISTS last_summarized_message_id BIGINT NOT NULL DEFAULT 0;

                CREATE TABLE IF NOT EXISTS messages (
                    id BIGSERIAL PRIMARY KEY,
                    telegram_id BIGINT NOT NULL REFERENCES students(telegram_id) ON DELETE CASCADE,
                    role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
                    content TEXT NOT NULL,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
                );
                CREATE INDEX IF NOT EXISTS idx_messages_user_created
                ON messages(telegram_id, created_at DESC);
            """)

    async def close(self):
        if self.pool:
            await self.pool.close()

    async def ensure_student(self, telegram_id, first_name, username):
        async with self.pool.acquire() as con:
            await con.execute("""
                INSERT INTO students (telegram_id, first_name, username)
                VALUES ($1, $2, $3)
                ON CONFLICT (telegram_id) DO UPDATE SET
                    first_name = EXCLUDED.first_name,
                    username = EXCLUDED.username,
                    updated_at = NOW()
            """, telegram_id, first_name, username)

    async def get_student(self, telegram_id):
        async with self.pool.acquire() as con:
            row = await con.fetchrow("SELECT * FROM students WHERE telegram_id=$1", telegram_id)
            return dict(row)

    async def set_state(self, telegram_id, state):
        async with self.pool.acquire() as con:
            await con.execute(
                "UPDATE students SET conversation_state=$2, updated_at=NOW() WHERE telegram_id=$1",
                telegram_id, state
            )

    async def set_language(self, telegram_id, language):
        async with self.pool.acquire() as con:
            await con.execute(
                "UPDATE students SET preferred_language=$2, conversation_state='asking_question', updated_at=NOW() WHERE telegram_id=$1",
                telegram_id, language
            )

    async def add_message(self, telegram_id, role, content):
        async with self.pool.acquire() as con:
            await con.execute(
                "INSERT INTO messages (telegram_id, role, content) VALUES ($1, $2, $3)",
                telegram_id, role, content[:12000]
            )

    async def get_recent_messages(self, telegram_id, limit=14):
        async with self.pool.acquire() as con:
            rows = await con.fetch("""
                SELECT role, content FROM (
                    SELECT role, content, created_at, id
                    FROM messages WHERE telegram_id=$1
                    ORDER BY created_at DESC, id DESC LIMIT $2
                ) recent ORDER BY created_at ASC, id ASC
            """, telegram_id, limit)
            return [{"role": r["role"], "content": r["content"]} for r in rows]

    async def messages_after_memory_checkpoint(self, telegram_id):
        async with self.pool.acquire() as con:
            return await con.fetchval("""
                SELECT COUNT(*) FROM messages
                WHERE telegram_id=$1
                AND id > COALESCE(
                    (SELECT last_summarized_message_id FROM students WHERE telegram_id=$1), 0
                )
            """, telegram_id)

    async def update_memory(self, telegram_id, summary):
        async with self.pool.acquire() as con:
            async with con.transaction():
                last_id = await con.fetchval(
                    "SELECT COALESCE(MAX(id), 0) FROM messages WHERE telegram_id=$1",
                    telegram_id
                )
                await con.execute("""
                    UPDATE students
                    SET memory_summary=$2,
                        last_summarized_message_id=$3,
                        updated_at=NOW()
                    WHERE telegram_id=$1
                """, telegram_id, summary[:8000], last_id)

    async def delete_student(self, telegram_id):
        async with self.pool.acquire() as con:
            await con.execute("DELETE FROM students WHERE telegram_id=$1", telegram_id)
