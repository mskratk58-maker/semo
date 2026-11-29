SIMO fix v2
- Removed the over-strict early rejection when lexical retrieval returns no chunks.
- If lecture excerpts exist, prioritize them and do not invent citations.
- If retrieval misses, answer carefully from general educational knowledge when confident, and disclose that it is not sourced from the uploaded lectures.
- If uncertain, say so rather than guessing.
- Keep knowledge/course_chunks.jsonl unchanged.
- Python syntax compilation passed locally; Railway deployment/runtime was not tested.
