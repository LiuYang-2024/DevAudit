"""Pure stdlib offline Code RAG retrieval engine (BM25 + AST symbol boost + optional RRF)."""

import math
import re
from collections import Counter

AUTH_KEYWORDS = frozenset(
    {
        "admin",
        "role",
        "scope",
        "auth",
        "guard",
        "policy",
        "permission",
        "depends",
        "security",
        "logged",
        "require",
        "enforce",
        "forbidden",
        "403",
        "401",
    }
)
MIN_SCORE = 0.15
BM25_K1 = 1.2
BM25_B = 0.75
RRF_K = 60


def normalize_path(path):
    if not path:
        return ""
    return re.sub(r"\{[^}]+\}", "{}", path.strip()).rstrip("/") or "/"


def tokenize(text):
    """Deterministic English identifier + CJK 2-gram tokenizer (zero external deps)."""
    if not text:
        return []
    tokens = []
    # Split camelCase before lowercasing
    expanded = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", str(text))
    for part in re.findall(r"[A-Za-z0-9]+|[\u4e00-\u9fff]+", expanded):
        if part.isascii():
            low = part.lower()
            if len(low) >= 2 or low.isdigit():
                tokens.append(low)
        else:
            if len(part) == 1:
                tokens.append(part)
            else:
                if len(part) <= 4:
                    tokens.append(part)
                for i in range(len(part) - 1):
                    tokens.append(part[i : i + 2])
    return tokens


def build_query(req_id, req):
    operation = (req.get("operation") or "").strip()
    method, _, path = operation.partition(" ")
    role = (req.get("role") or "").strip()
    summary = (req.get("summary") or "").strip()
    raw = " ".join(filter(None, [req_id or "", operation, role, summary]))
    tokens = tokenize(raw)
    return {
        "req_id": req_id,
        "operation": f"{method.upper()} {path.strip()}" if path.strip() else operation,
        "method": method.upper() if path.strip() else "",
        "path": normalize_path(path) if path.strip() else "",
        "role": role,
        "summary": summary,
        "tokens": tokens,
        "token_set": set(tokens),
    }


def cosine_similarity(vec_a, vec_b):
    if (
        not isinstance(vec_a, list)
        or not isinstance(vec_b, list)
        or not vec_a
        or len(vec_a) != len(vec_b)
    ):
        return 0.0
    dot = 0.0
    norm_a = 0.0
    norm_b = 0.0
    for a, b in zip(vec_a, vec_b):
        if not isinstance(a, (int, float)) or not isinstance(b, (int, float)):
            return 0.0
        fa = float(a)
        fb = float(b)
        if not (math.isfinite(fa) and math.isfinite(fb)):
            return 0.0
        dot += fa * fb
        norm_a += fa * fa
        norm_b += fb * fb
    if norm_a <= 0.0 or norm_b <= 0.0:
        return 0.0
    return dot / (math.sqrt(norm_a) * math.sqrt(norm_b))


def _chunk_tokens(chunk):
    toks = chunk.get("tokens")
    if isinstance(toks, list) and toks:
        return toks
    toks = chunk.get("tokens_json")
    if isinstance(toks, list) and toks:
        return toks
    return tokenize(
        " ".join(
            [
                chunk.get("file_path", ""),
                chunk.get("symbol_name", ""),
                chunk.get("summary_text", ""),
                " ".join(chunk.get("calls") or chunk.get("calls_json") or []),
            ]
        )
    )


def _symbol_boost(query_spec, chunk):
    boost = 0.0
    q_path = query_spec.get("path", "")
    q_method = query_spec.get("method", "")
    q_tokens = query_spec.get("token_set", set())
    q_role = (query_spec.get("role") or "").lower()

    # 1) Normalized route path match (+0.50)
    c_path = normalize_path(chunk.get("route_path", ""))
    c_method = (chunk.get("route_method") or "").upper()
    if q_path and c_path and q_path == c_path and (not q_method or not c_method or q_method == c_method):
        boost += 0.50

    # 2) Depends / role / auth keyword match (+0.30)
    calls = chunk.get("calls") or chunk.get("calls_json") or []
    sym_text = " ".join([chunk.get("symbol_name", ""), *calls, chunk.get("summary_text", "")])
    sym_tokens = set(tokenize(sym_text))
    query_wants_auth = (
        (q_role and q_role != "public") or bool(q_tokens & AUTH_KEYWORDS)
    )
    if query_wants_auth and (
        bool(sym_tokens & AUTH_KEYWORDS)
        or chunk.get("chunk_kind") in ("dependency", "middleware")
    ):
        boost += 0.30

    # 3) Function name / docstring semantic word overlap (+0.20)
    name_tokens = set(tokenize(chunk.get("symbol_name", "") + " " + chunk.get("summary_text", "")))
    if name_tokens & q_tokens:
        boost += 0.20

    return min(1.0, boost)


def rank_chunks(
    query_spec,
    chunks,
    top_k=5,
    *,
    query_embedding=None,
    match_mode="lexical_ast",
):
    if not chunks or top_k <= 0:
        return []
    q_tokens = query_spec.get("tokens") or []
    if not q_tokens and not query_spec.get("path"):
        return []

    doc_tokens = [_chunk_tokens(c) for c in chunks]
    n_docs = len(chunks)
    avgdl = sum(len(t) for t in doc_tokens) / n_docs if n_docs else 1.0
    if avgdl <= 0:
        avgdl = 1.0

    df = Counter()
    for toks in doc_tokens:
        for t in set(toks):
            df[t] += 1

    raw_bm25 = []
    for toks in doc_tokens:
        tf = Counter(toks)
        dl = len(toks)
        score_val = 0.0
        for qt in q_tokens:
            f = tf.get(qt, 0)
            if f <= 0:
                continue
            doc_freq = df.get(qt, 0)
            idf = math.log(1.0 + (n_docs - doc_freq + 0.5) / (doc_freq + 0.5))
            denom = f + BM25_K1 * (1.0 - BM25_B + BM25_B * (dl / avgdl))
            score_val += idf * (f * (BM25_K1 + 1.0)) / denom
        raw_bm25.append(score_val)

    max_bm25 = max(raw_bm25) if raw_bm25 else 0.0
    lex_scores = {}
    for chunk, bm25 in zip(chunks, raw_bm25):
        bm25_norm = (bm25 / max_bm25) if max_bm25 > 0 else 0.0
        boost = _symbol_boost(query_spec, chunk)
        lex_scores[chunk["id"]] = round(0.65 * bm25_norm + 0.35 * boost, 4)

    def tie_key(chunk):
        return (chunk["file_path"], chunk["start_line"], chunk["id"])

    vec_chunks = [
        c
        for c in chunks
        if query_embedding
        and isinstance(c.get("embedding_json") or c.get("embedding"), list)
        and len(c.get("embedding_json") or c.get("embedding")) == len(query_embedding)
    ]

    if query_embedding and vec_chunks:
        lex_ordered = sorted(
            [c for c in chunks if lex_scores[c["id"]] > 0],
            key=lambda c: (-lex_scores[c["id"]], *tie_key(c)),
        )
        lex_rank = {c["id"]: idx + 1 for idx, c in enumerate(lex_ordered)}
        vec_sims = {
            c["id"]: cosine_similarity(
                query_embedding, c.get("embedding_json") or c.get("embedding")
            )
            for c in vec_chunks
        }
        vec_ordered = sorted(
            vec_chunks, key=lambda c: (-vec_sims[c["id"]], *tie_key(c))
        )
        vec_rank = {c["id"]: idx + 1 for idx, c in enumerate(vec_ordered)}

        rrf_raw = {}
        for c in chunks:
            cid = c["id"]
            val = 0.0
            if cid in lex_rank:
                val += 0.5 / (RRF_K + lex_rank[cid])
            if cid in vec_rank:
                val += 0.5 / (RRF_K + vec_rank[cid])
            rrf_raw[cid] = val
        max_rrf = max(rrf_raw.values()) if rrf_raw else 0.0
        final_scores = {
            cid: round(val / max_rrf, 4) if max_rrf > 0 else 0.0
            for cid, val in rrf_raw.items()
        }
        effective_mode = match_mode if match_mode != "lexical_ast" else "hybrid_local"
    else:
        final_scores = lex_scores
        effective_mode = "lexical_ast"

    ranked = [
        (final_scores[c["id"]], c)
        for c in chunks
        if final_scores[c["id"]] >= MIN_SCORE
    ]
    ranked.sort(key=lambda item: (-item[0], *tie_key(item[1])))

    return [
        {
            "chunk_id": c["id"],
            "file_path": c["file_path"],
            "symbol_name": c["symbol_name"],
            "chunk_kind": c["chunk_kind"],
            "start_line": c["start_line"],
            "end_line": c["end_line"],
            "score": sc,
            "match_mode": effective_mode,
            "summary": c["summary_text"],
            "purged": False,
        }
        for sc, c in ranked[:top_k]
    ]
