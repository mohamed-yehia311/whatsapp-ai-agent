# 0007 — Knowledge base: chunking, embeddings, pgvector HNSW

## Context
The agent must answer only from the business's own documents (PDF, DOCX, text, web pages),
mostly Arabic, on the Gemini free tier.

## Decision
- **One database**: chunks + embeddings live in Postgres (`kb_chunks.embedding vector(768)`),
  next to the business data. No separate vector DB to run, back up or keep in sync.
- **Chunking** (`app/rag/chunking.py`): split by headings → paragraphs → sentences
  (`. ! ? ؟ ۔`), pack to ~600 characters with ~100 characters of overlap. The section heading
  is repeated at the top of every chunk ("الخدمات والأسعار\n…"), so a chunk keeps its topic.
  Characters, not tokens: no tokenizer dependency, behaves the same for Arabic and English.
  For embedding only, the document title is prepended; stored text stays exactly the source.
- **Embeddings**: `gemini-embedding-2` with `outputDimensionality=768` (task types
  RETRIEVAL_DOCUMENT / RETRIEVAL_QUERY). 768 instead of 3072: 4× less storage and index
  memory, and pgvector's HNSW index supports at most 2000 dimensions.
- **Index**: HNSW with `vector_cosine_ops`; query `ORDER BY embedding <=> :q LIMIT k` filtered
  by `business_id` (denormalized onto chunks to avoid a join in the hot path).
- **Embedding cache** table keyed by `sha256(provider:model:dim:task:text)`: re-ingesting a
  document or repeated customer questions cost zero API calls (free-tier quota).
- Re-ingesting the same `source` replaces the old document (delete + insert in one transaction).
- `KB_MIN_SCORE=0` by default: the top-k passages always go to the model, which is told to
  answer only from them and to say "I don't have that information" otherwise.

## Trade-offs
- HNSW vs IVFFlat: HNSW has better recall without training/`lists` tuning and works on an
  empty table; it uses more memory and slower inserts (irrelevant at KB sizes).
- Filtering after an approximate index scan can return fewer than k rows when one business
  has a tiny share of a huge table; for many tenants use pgvector ≥0.8
  `hnsw.iterative_scan` or a partial index per business.
- Changing `EMBEDDING_DIM` or the embedding model needs a migration and re-ingest
  (the cache key includes the model, so old cache entries are simply not reused).
- Tests use deterministic hashed bag-of-words embeddings: they check plumbing and ranking on
  shared words, not semantic quality. Semantic quality was checked live (Phase 3 entry).
