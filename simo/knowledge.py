"""Bilingual local retrieval over SIMO course chunks (Arabic/English)."""
from pathlib import Path
from collections import Counter
import json
import math
import re
import unicodedata

DATA_PATH = Path(__file__).resolve().parent.parent / "knowledge" / "course_chunks.jsonl"
_CACHE = None
_CACHE_MTIME = None
_STOP = set("the a an and or of in on at to for from with by is are was were be been being what which who how why when where explain define compare between about into as it this that these those their its do does did can could should would will i you your me my we our please tell give make".split())
_STOP_AR = set("في من على الى إلى عن ما ماذا كيف لماذا متى اين أين هو هي هم هذا هذه ذلك تلك و او أو ثم مع كان تكون يكون التي الذي وال وده دي اي إيه ازاي ليه امتى فين انا انت انتي احنا عايز عاوز ممكن لو يعني بقى".split())

# Common Arabic pharmacy/course expressions mapped to the English terminology
# used in the uploaded lecture PDFs. Extend this dictionary as new courses arrive.
_ALIASES = {
    "ضغط الدم": "blood pressure arterial blood pressure",
    "ضغط": "pressure blood",
    "الدم": "blood hematology",
    "كرات الدم الحمراء": "erythrocyte red blood cell",
    "كريات الدم الحمراء": "erythrocyte red blood cell",
    "الهيموجلوبين": "hemoglobin haemoglobin",
    "هيموجلوبين": "hemoglobin haemoglobin",
    "سرعة الترسيب": "erythrocyte sedimentation rate esr",
    "نقطة الانصهار": "melting point",
    "الانصهار": "melting point",
    "الذوبان": "solubility dissolution",
    "الذائبية": "solubility",
    "المستحلب": "emulsion",
    "المستحلبات": "emulsion emulsions",
    "المعلقات": "suspension suspensions",
    "المحاليل": "solution solutions",
    "الميكروبيولوجي": "microbiology",
    "الميكروبيولوجيا": "microbiology",
    "العقاقير": "pharmacognosy crude drugs",
    "فارماكوجنوزي": "pharmacognosy",
    "الفسيولوجي": "physiology",
    "الفسيولوجيا": "physiology",
    "الكيمياء العضوية": "organic chemistry",
    "الكيمياء التحليلية": "analytical chemistry",
    "الكيمياء الحيوية": "biochemistry",
    "الصيدلانيات": "pharmaceutics",
    "الجرام": "gram stain",
    "صبغة جرام": "gram stain",
    "أوساط الزرع": "culture media",
    "بيئات الزرع": "culture media",
    "القلويدات": "alkaloids",
    "الجليكوسيدات": "glycosides",
    "الزيوت الطيارة": "volatile oils",
    "التانينات": "tannins",
    "الراوند": "rhubarb",
    "النعناع": "peppermint mentha",
    "العرقسوس": "liquorice licorice glycyrrhiza",
    "الزنجبيل": "ginger zingiber",
    "اليانسون": "anise aniseed",
    "الفينكا": "vinca",
}


def _norm(text):
    text = unicodedata.normalize("NFKC", str(text or "")).lower()
    text = re.sub(r"[\u064B-\u065F\u0670ـ]", "", text)
    return text.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا").replace("ى", "ي")


def _tokens(text):
    raw = re.findall(r"[a-z0-9]+|[\u0600-\u06FF]+", _norm(text))
    result = []
    for token in raw:
        if len(token) <= 1 or token in _STOP or token in _STOP_AR:
            continue
        # Light Arabic clitic normalization; keep the original token too.
        variants = {token}
        for prefix in ("وال", "بال", "كال", "فال", "لل", "ال", "و", "ب", "ل"):
            if token.startswith(prefix) and len(token) - len(prefix) >= 3:
                variants.add(token[len(prefix):])
        for suffix in ("هما", "هم", "ها", "ه", "ية", "يات", "ات", "ون", "ين", "ان"):
            for variant in tuple(variants):
                if variant.endswith(suffix) and len(variant) - len(suffix) >= 3:
                    variants.add(variant[:-len(suffix)])
        result.extend(v for v in variants if v not in _STOP_AR and len(v) > 1)
    return result


def _expand_query(query):
    normalized = _norm(query)
    expanded = [normalized]
    for arabic, english in _ALIASES.items():
        if _norm(arabic) in normalized:
            expanded.append(english)
    return list(dict.fromkeys(token for part in expanded for token in _tokens(part)))


def _load():
    global _CACHE, _CACHE_MTIME
    try:
        mtime = DATA_PATH.stat().st_mtime_ns
    except OSError:
        _CACHE, _CACHE_MTIME = [], None
        return _CACHE
    if _CACHE is not None and _CACHE_MTIME == mtime:
        return _CACHE

    rows = []
    with DATA_PATH.open("r", encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, 1):
            try:
                row = json.loads(line)
                text = str(row.get("text", ""))
                tokens = _tokens(text)
                if tokens:
                    rows.append({
                        "subject": row.get("subject", ""),
                        "source": row.get("source", ""),
                        "page": row.get("page", ""),
                        "text": text,
                        "_tokens": tokens,
                    })
            except (json.JSONDecodeError, TypeError, ValueError):
                # Ignore a malformed line without losing the rest of the corpus.
                continue
    _CACHE, _CACHE_MTIME = rows, mtime
    return rows


def search_knowledge(query, limit=7, min_coverage=0.30):
    """Return relevant chunks only; empty means no reliable local match."""
    terms = list(dict.fromkeys(_expand_query(query)))
    if not terms:
        return []
    rows = _load()
    if not rows:
        return []

    n = len(rows)
    query_terms = set(terms)
    document_frequency = Counter()
    token_counts = []
    for row in rows:
        counts = Counter(row["_tokens"])
        token_counts.append(counts)
        document_frequency.update(set(counts).intersection(query_terms))

    scored = []
    for row, counts in zip(rows, token_counts):
        matched = [term for term in terms if counts.get(term, 0)]
        if not matched:
            continue
        coverage = len(set(matched)) / max(1, len(query_terms))
        # For short, specific queries one strong term may be enough.
        min_hits = 1 if len(query_terms) <= 2 else 2
        if len(set(matched)) < min_hits or coverage < min_coverage:
            continue

        length = sum(counts.values())
        score = 0.0
        for term in matched:
            tf = counts[term]
            df = document_frequency[term]
            idf = math.log(1 + (n - df + 0.5) / (df + 0.5))
            denominator = tf + 1.2 * (0.25 + 0.75 * length / 220)
            score += idf * (tf * 2.2) / denominator
        # Prefer chunks that cover more of the actual question.
        score *= (0.65 + 0.7 * coverage)
        scored.append((score, coverage, row))

    scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
    chosen, seen = [], {}
    for score, coverage, row in scored:
        key = (row.get("source"), row.get("page"))
        if seen.get(key, 0) >= 2:
            continue
        seen[key] = seen.get(key, 0) + 1
        chosen.append({
            "subject": row.get("subject"),
            "source": row.get("source"),
            "page": row.get("page"),
            "text": row.get("text"),
            "relevance_score": round(score, 4),
            "query_coverage": round(coverage, 3),
        })
        if len(chosen) >= max(1, int(limit)):
            break
    return chosen


def format_context(chunks):
    if not chunks:
        return ""
    parts = []
    for index, item in enumerate(chunks, 1):
        parts.append(
            f"[مرجع {index} | المادة: {item.get('subject') or 'غير محددة'} | "
            f"الملف: {item.get('source') or 'غير محدد'} | الصفحة: {item.get('page') or 'غير محددة'}]\n"
            f"{item.get('text', '')}"
        )
    return "\n\n".join(parts)
