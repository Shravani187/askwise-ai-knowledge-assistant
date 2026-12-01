"""Retrieval eval: does the right source document appear in the top-k for each golden question?
Run: python -m evals.retrieval_eval   (uses the real fastembed model, no LLM needed)"""
import json, os, sys, tempfile
os.environ.setdefault("QDRANT_PATH", ":memory:")
os.environ.setdefault("DATABASE_URL", f"sqlite:///{tempfile.mkdtemp()}/eval.db")
from pathlib import Path
from app import vectors
from app.ingest import chunk

seed = Path(__file__).parent.parent / "seed" / "bloom-dental"
vectors.ensure_collection()
for i, f in enumerate(sorted(seed.glob("*.md"))):
    vectors.upsert(1, i, chunk(f.name, f.read_bytes()))
gold = [json.loads(l) for l in open(Path(__file__).parent / "golden.jsonl", encoding="utf-8")]
for k in (1, 3):
    hits = sum(any(h["source"] == g["source"] for h in vectors.search(1, g["q"], k=k)) for g in gold)
    print(f"hit@{k}: {hits}/{len(gold)} = {hits/len(gold):.0%}")
sys.exit(0 if hits == len(gold) else 1)
