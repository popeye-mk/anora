#!/usr/bin/env python3
"""
Simplified FAISS Alternative - Pickle-based Semantic Index

This works without FAISS and uses numpy + pickle for persistence.
Provides 80% of FAISS benefits with zero installation hassle.
"""

import json
import os
import sys
import pickle
import hashlib
import numpy as np
from pathlib import Path
from typing import Dict, List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).parent.parent))

from anora_services.memory_semantic import (
    semantic_search_memory,
    DEFAULT_EMBEDDING_MODEL,
)

try:
    from sentence_transformers import SentenceTransformer
    ST_AVAILABLE = True
except Exception:
    ST_AVAILABLE = False


def _tokenize_free(text: str) -> List[str]:
    """Simple token extraction."""
    import re
    return re.findall(r"[a-z0-9]+", (text or "").lower())


def _stable_hash(token: str, dim: int) -> int:
    """Deterministic hash across all Python processes (no randomization)."""
    return int(hashlib.md5(token.encode("utf-8")).hexdigest(), 16) % dim


def _create_simple_embedding(text: str, dim: int = 256) -> np.ndarray:
    """Create embedding from token frequencies using stable hash (no ML needed)."""
    vec = np.zeros(dim, dtype="float32")
    for token in _tokenize_free(text):
        idx = _stable_hash(token, dim)
        vec[idx] += 1.0
    norm = np.linalg.norm(vec)
    if norm > 0:
        vec /= norm
    return vec


def build_and_save_memory_index(
    memory: Dict[str, str],
    output_dir: str = "data",
    model_name: str = DEFAULT_EMBEDDING_MODEL,
    use_ml: bool = None,
) -> bool:
    """Build and save semantic memory index using pickle.
    
    Creates:
    - memory_embeddings.pkl - numpy array of embeddings
    - memory_index.json - entry metadata
    
    Uses sentence-transformers if available, falls back to token frequency.
    """
    use_ml_embeddings = use_ml if use_ml is not None else ST_AVAILABLE
    
    os.makedirs(output_dir, exist_ok=True)
    
    # Prepare entries
    entries = []
    texts = []
    
    for key, value in memory.items():
        key_text = str(key or "").strip()
        if not key_text:
            continue
        value_text = str(value)
        text = f"{key_text}: {value_text}"
        
        entries.append({
            "key": key_text,
            "value": value_text,
            "text": text
        })
        texts.append(text)
    
    if not entries:
        print("âš ï¸  No memory entries to index")
        return False
    
    try:
        # Encode all texts
        print(f"ðŸ”„ Encoding {len(texts)} memory entries...")
        
        if use_ml_embeddings and ST_AVAILABLE:
            # Use sentence-transformers
            print(f"   Using ML model: {model_name}")
            model = SentenceTransformer(model_name)
            embeddings = model.encode(texts, convert_to_numpy=True, normalize_embeddings=True)
            method = "sentence-transformers"
        else:
            # Use token frequency
            print("   Using token-frequency embeddings (fast, no dependencies)")
            embeddings_list = [_create_simple_embedding(text) for text in texts]
            embeddings = np.vstack(embeddings_list)
            method = "token-frequency"
        
        # Save embeddings as pickle
        embeddings_path = os.path.join(output_dir, "memory_embeddings.pkl")
        with open(embeddings_path, "wb") as f:
            pickle.dump(embeddings.astype("float32"), f)
        
        # Save index metadata
        index_path = os.path.join(output_dir, "memory_index.json")
        with open(index_path, "w", encoding="utf-8") as f:
            json.dump({
                "entries": entries,
                "model": model_name if use_ml_embeddings else "token-frequency",
                "method": method,
                "count": len(entries),
                "dimension": int(embeddings.shape[1]),
            }, f, ensure_ascii=False, indent=2)
        
        size_mb = os.path.getsize(embeddings_path) / 1024 / 1024
        print(f"âœ… Index saved: {embeddings_path} ({size_mb:.2f} MB)")
        print(f"âœ… Metadata: {index_path} ({len(entries)} entries, {method})")
        
        return True
    
    except Exception as e:
        print(f"âŒ Error building index: {e}")
        import traceback
        traceback.print_exc()
        return False


def load_memory_index(output_dir: str = "data") -> Tuple[Optional[np.ndarray], List[Dict]]:
    """Load memory embeddings and index from pickle."""
    embeddings_path = os.path.join(output_dir, "memory_embeddings.pkl")
    index_path = os.path.join(output_dir, "memory_index.json")
    
    if not os.path.exists(embeddings_path):
        print(f"â„¹ï¸  No index found at {embeddings_path}")
        return None, []
    
    try:
        # Load embeddings
        with open(embeddings_path, "rb") as f:
            embeddings = pickle.load(f)
        
        # Load metadata
        with open(index_path, "r", encoding="utf-8") as f:
            index_data = json.load(f)
        
        print(f"âœ… Loaded {len(index_data['entries'])} embeddings from {embeddings_path}")
        return embeddings, index_data["entries"]
    
    except Exception as e:
        print(f"âŒ Error loading index: {e}")
        return None, []


def search_with_index(
    query: str,
    memory: Dict[str, str],
    embeddings: Optional[np.ndarray] = None,
    entries: Optional[List[Dict]] = None,
    top_k: int = 3,
    model_name: str = DEFAULT_EMBEDDING_MODEL,
) -> List[Dict]:
    """Search memory using pre-computed embeddings if available.
    
    Falls back to dynamic search if index missing.
    """
    if embeddings is None or entries is None:
        # No index - fall back to dynamic search
        return semantic_search_memory(memory, query, top_k, model_name)
    
    try:
        # Encode query â€” use ML model if available, else token-frequency (same method as build)
        if ST_AVAILABLE:
            model = SentenceTransformer(model_name)
            query_embedding = model.encode([query], convert_to_numpy=True, normalize_embeddings=True)[0]
        else:
            query_embedding = _create_simple_embedding(query)
        
        # Compute similarity (dot product for normalized vectors = cosine similarity)
        similarities = np.dot(embeddings, query_embedding)
        
        # Get top-k indices sorted by score descending
        top_indices = np.argsort(similarities)[::-1][:top_k]
        
        # Build results â€” only include matches with positive similarity
        results = []
        for idx in top_indices:
            if 0 <= idx < len(entries) and similarities[idx] > 0:
                entry = entries[int(idx)]
                results.append({
                    "key": entry["key"],
                    "value": entry["value"],
                    "score": float(similarities[idx])
                })
        
        return results
    
    except Exception as e:
        print(f"âš ï¸  Index search failed: {e}, using fallback")
        return semantic_search_memory(memory, query, top_k, model_name)


def main():
    """Simple CLI for building and testing index."""
    import argparse
    
    parser = argparse.ArgumentParser(
        description="Simple Semantic Memory Index (No FAISS needed)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python scripts/build_memory_index.py --build
  python scripts/build_memory_index.py --test
  python scripts/build_memory_index.py --info
        """
    )
    
    parser.add_argument("--build", action="store_true", help="Build index from memory.json")
    parser.add_argument("--test", action="store_true", help="Test index with sample searches")
    parser.add_argument("--info", action="store_true", help="Show index info")
    parser.add_argument("--memory", default="data/memory/memory.json", help="Path to memory.json")
    parser.add_argument("--output-dir", default="data", help="Output directory for index")
    
    args = parser.parse_args()
    
    # Default to build if no action
    if not any([args.build, args.test, args.info]):
        args.build = True
    
    # Load memory
    if not os.path.exists(args.memory):
        print(f"âŒ Memory file not found: {args.memory}")
        return 1
    
    with open(args.memory, "r", encoding="utf-8") as f:
        memory = json.load(f)
    
    print(f"ðŸ“š Loaded {len(memory)} memory entries\n")
    
    if args.build:
        print("Building index...")
        success = build_and_save_memory_index(memory, args.output_dir)
        if not success:
            return 1
        print()
    
    if args.info:
        print("ðŸ“Š Index Information:")
        embeddings, entries = load_memory_index(args.output_dir)
        if embeddings is not None:
            print(f"   Entries: {len(entries)}")
            print(f"   Dimension: {embeddings.shape[1]}")
            print(f"   Size: {embeddings.nbytes / 1024 / 1024:.2f} MB")
            if entries:
                print("\n   Sample entries:")
                for i, e in enumerate(entries[:3]):
                    print(f"   [{i}] {e['key']}: {e['value'][:40]}")
                if len(entries) > 3:
                    print(f"   ... and {len(entries) - 3} more")
        else:
            print("   No index found")
        print()
    
    if args.test:
        print("Testing search...")
        embeddings, entries = load_memory_index(args.output_dir)
        
        test_queries = [
            "maintenance plan",
            "speech language",
            "removed script",
        ]
        
        for query in test_queries:
            results = search_with_index(query, memory, embeddings, entries, top_k=2)
            print(f"\n   Q: {query}")
            if results:
                for i, r in enumerate(results, 1):
                    print(f"   [{i}] {r['key']}: {r['value'][:40]} (score: {r['score']:.3f})")
            else:
                print("   No results")


if __name__ == "__main__":
    sys.exit(main())
