"""Tiny local RAG over text files using TF-IDF (no downloads, no API key needed).
Swap for Chroma + embeddings later; keep the same search() signature."""
import re
from functools import lru_cache
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity
from aide.db import POLICY_DIR


def _tokens(text: str):
    """Lowercase word tokens with a very light stemmer (changed/changing/changes -> chang)."""
    from sklearn.feature_extraction.text import ENGLISH_STOP_WORDS as STOP
    out = []
    for w in re.findall(r"[a-z0-9]+", text.lower()):
        if w in STOP:
            continue
        for suf in ("ing", "ed", "es", "s"):
            if w.endswith(suf) and len(w) - len(suf) >= 4:
                w = w[: -len(suf)]
                break
        out.append(w)
    return out


def _category(filename: str) -> str:
    prefix = filename.split("_")[0].upper()
    return prefix if prefix in ("HR", "IT") else "COMPANY"


def _chunks():
    out = []
    for f in sorted(POLICY_DIR.glob("*.txt")):
        text = f.read_text(encoding="utf-8")
        # split on section headings like "1. Something" / "## Something"
        parts = re.split(r"\n(?=\d+\.\s|##\s)", text)
        title = parts[0].strip().splitlines()[0] if parts and parts[0].strip() else f.stem
        for p in parts:
            p = p.strip()
            if len(p) > 40:
                out.append({"source": f.name, "category": _category(f.name),
                            "doc_title": title, "text": p})
    return out


@lru_cache(maxsize=1)
def _index():
    chunks = _chunks()
    vec = TfidfVectorizer(tokenizer=_tokens, lowercase=False, token_pattern=None, ngram_range=(1, 2))
    matrix = vec.fit_transform([c["text"] for c in chunks])
    return chunks, vec, matrix


def search(query: str, category: str | None = None, k: int = 3, min_score: float = 0.08):
    chunks, vec, matrix = _index()
    scores = cosine_similarity(vec.transform([query]), matrix)[0]
    ranked = sorted(range(len(chunks)), key=lambda i: scores[i], reverse=True)
    results = []
    for i in ranked:
        if category and chunks[i]["category"] != category.upper():
            continue
        if scores[i] < min_score:
            break
        results.append({**chunks[i], "score": round(float(scores[i]), 3)})
        if len(results) == k:
            break
    return results
