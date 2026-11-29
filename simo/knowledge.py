"""Lightweight local retrieval over the course notes bundled with SIMO."""
from pathlib import Path
import json
import math
import re
import unicodedata

DATA_PATH = Path(__file__).resolve().parent.parent / "knowledge" / "course_chunks.jsonl"
_CACHE = None
_STOP = set("the a an and or of in on at to for from with by is are was were be been being what which who how why when where explain define compare between about into as it this that these those their its do does did can could should would will i you your me my we our please tell give make".split())
_STOP_AR = set("في من على الى إلى عن ما ماذا كيف لماذا متى اين أين هو هي هم هذا هذه ذلك تلك و او أو ثم مع كان تكون يكون التي الذي وال وده دي اي إيه ازاي ليه امتى فين انا انت انتي هو هي احنا عايز عاوز ممكن لو".split())

def _norm(text):
    text = unicodedata.normalize("NFKC", str(text or "")).lower()
    text = re.sub(r"[\u064B-\u065F\u0670]", "", text)
    text = text.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا").replace("ى", "ي")
    return text

def _tokens(text):
    raw = re.findall(r"[a-z0-9]+|[\u0600-\u06FF]+", _norm(text))
    return [t for t in raw if len(t) > 1 and t not in _STOP and t not in _STOP_AR]

def _load():
    global _CACHE
    if _CACHE is not None:
        return _CACHE
    rows = []
    if DATA_PATH.exists():
        with DATA_PATH.open(encoding="utf-8") as f:
            for line in f:
                try:
                    row = json.loads(line)
                    row["_tokens"] = _tokens(row.get("text", ""))
                    if row["_tokens"]:
                        rows.append(row)
                except Exception:
                    continue
    _CACHE = rows
    return rows

def search_knowledge(query, limit=7):
    terms = list(dict.fromkeys(_tokens(query)))
    if not terms:
        return []
    rows = _load()
    if not rows:
        return []
    n = len(rows)
    df = {term: sum(1 for row in rows if term in set(row["_tokens"])) for term in terms}
    scored = []
    for row in rows:
        toks = row["_tokens"]
        if not toks:
            continue
        counts = {}
        for tok in toks:
            counts[tok] = counts.get(tok, 0) + 1
        score = 0.0
        for term in terms:
            tf = counts.get(term, 0)
            if tf:
                idf = math.log(1 + (n - df[term] + 0.5) / (df[term] + 0.5))
                score += idf * (tf * 2.2) / (tf + 1.2 * (0.25 + 0.75 * len(toks) / 220))
        if score:
            scored.append((score, row))
    scored.sort(key=lambda x: x[0], reverse=True)
    # Avoid returning many chunks from the same page/file unless they are strongly relevant.
    chosen, seen = [], {}
    for score, row in scored:
        key = (row.get("source"), row.get("page"))
        if seen.get(key, 0) >= 2:
            continue
        seen[key] = seen.get(key, 0) + 1
        chosen.append({k: row.get(k) for k in ("subject", "source", "page", "text")})
        if len(chosen) >= limit:
            break
    return chosen

def format_context(chunks):
    if not chunks:
        return ""
    parts = []
    for i, item in enumerate(chunks, 1):
        parts.append(
            f"[مرجع {i} | المادة: {item.get('subject')} | الملف: {item.get('source')} | الصفحة: {item.get('page')}]\n"
            f"{item.get('text', '')}"
        )
    return "\n\n".join(parts)
