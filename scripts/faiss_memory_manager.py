#!/usr/bin/env python3
"""
FAISS Memory Manager - Persistent Knowledge Index Management

This script helps you manage persistent FAISS indexes for Anora's semantic memory.

Usage:
    python scripts/faiss_memory_manager.py --save       # Save current memory to FAISS
    python scripts/faiss_memory_manager.py --info       # Show index information
    python scripts/faiss_memory_manager.py --rebuild    # Rebuild index from scratch
    python scripts/faiss_memory_manager.py --vacuum     # Optimize index file size
"""

import json
import os
import sys
from pathlib import Path

# Add parent directory to path so we can import anora modules
sys.path.insert(0, str(Path(__file__).parent.parent))

from anora_services.memory_semantic import (
    batch_embed_and_save_memory,
    incremental_update_memory_item,
    load_faiss_index,
    semantic_search_memory_with_persistence,
    DEFAULT_EMBEDDING_MODEL,
)


def load_memory(memory_file: str = "data/memory/memory.json") -> dict:
    """Load memory dictionary from JSON file."""
    if not os.path.exists(memory_file):
        print(f"âŒ Memory file not found: {memory_file}")
        return {}
    
    try:
        with open(memory_file, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:
        print(f"âŒ Failed to load memory: {e}")
        return {}


def show_index_info(index_path: str = "data/memory/memory_index.faiss"):
    """Display information about the current FAISS index."""
    print("\nðŸ“Š FAISS Index Information")
    print("-" * 50)
    
    index, metadata = load_faiss_index(index_path)
    
    if index is None:
        print("â„¹ï¸  No persistent index found")
        return
    
    print(f"âœ… Index exists: {index_path}")
    print(f"   Entries: {len(metadata)}")
    
    if metadata:
        print(f"   Embedding dimension: {index.d}")
        print(f"   Index type: {type(index).__name__}")
        print("\n   Sample entries:")
        for i, entry in enumerate(metadata[:3]):
            print(f"   [{i}] {entry.get('key', 'N/A')}: {entry.get('value', 'N/A')[:50]}")
        if len(metadata) > 3:
            print(f"   ... and {len(metadata) - 3} more entries")
    
    # File size
    meta_file = index_path.replace(".faiss", "_metadata.json")
    index_size = os.path.getsize(index_path) / 1024 / 1024 if os.path.exists(index_path) else 0
    meta_size = os.path.getsize(meta_file) / 1024 / 1024 if os.path.exists(meta_file) else 0
    print(f"\n   Disk usage:")
    print(f"   - Index: {index_size:.2f} MB")
    print(f"   - Metadata: {meta_size:.2f} MB")


def run_health_check(
    index_path: str = "data/memory/memory_index.faiss",
    expected_model: str = DEFAULT_EMBEDDING_MODEL,
) -> bool:
    """Run a quick PASS/FAIL health check for FAISS persistence files."""
    print("\nðŸ©º FAISS Health Check")
    print("-" * 50)

    meta_path = index_path.replace(".faiss", "_metadata.json")
    state_path = index_path.replace(".faiss", "_state.json")

    index_exists = os.path.exists(index_path)
    metadata_exists = os.path.exists(meta_path)
    model_matches = False

    state = {}
    if os.path.exists(state_path):
        try:
            with open(state_path, "r", encoding="utf-8") as f:
                loaded = json.load(f)
                if isinstance(loaded, dict):
                    state = loaded
        except Exception:
            state = {}

    if state.get("embedding_model") == expected_model:
        model_matches = True

    print(f"[{'PASS' if index_exists else 'FAIL'}] index exists: {index_path}")
    print(f"[{'PASS' if metadata_exists else 'FAIL'}] metadata exists: {meta_path}")
    print(
        f"[{'PASS' if model_matches else 'FAIL'}] model name matches: "
        f"expected='{expected_model}' saved='{state.get('embedding_model', 'missing')}'"
    )

    overall = index_exists and metadata_exists and model_matches
    print(f"\nHealth result: {'PASS' if overall else 'FAIL'}")
    return overall


def test_single_query(
    query: str,
    memory_file: str = "data/memory/memory.json",
    index_path: str = "data/memory/memory_index.faiss",
    top_k: int = 1,
) -> bool:
    """Run one semantic query against persistent index and print top hit."""
    print("\nðŸ”Ž Test One Query")
    print("-" * 50)

    memory = load_memory(memory_file)
    if not memory:
        print("âŒ No memory available for query test")
        return False

    results = semantic_search_memory_with_persistence(
        memory,
        query,
        top_k=max(1, int(top_k)),
        index_path=index_path,
        auto_save=False,
    )
    if not results:
        print(f"âŒ No result found for query: {query}")
        return False

    top = results[0]
    print(
        f"âœ… Query: {query}\n"
        f"   Top hit: {top.get('key', 'N/A')} = {top.get('value', 'N/A')} "
        f"(score: {float(top.get('score', 0.0)):.3f})"
    )
    return True


def incremental_add_item(
    key: str,
    value: str,
    memory_file: str = "data/memory/memory.json",
    index_path: str = "data/memory/memory_index.faiss",
) -> bool:
    """Add one memory item and update FAISS index incrementally when safe."""
    print("\nâž• Incremental Memory Update")
    print("-" * 50)

    key_text = str(key or "").strip()
    if not key_text:
        print("âŒ Key cannot be empty")
        return False

    memory = load_memory(memory_file)
    if not memory:
        print("âŒ Could not load memory; aborting incremental update")
        return False

    if key_text in memory:
        print(f"âš ï¸ Key already exists in memory.json: {key_text}")
        print("â„¹ï¸ Use --rebuild after editing existing values")
        return False

    memory[key_text] = str(value)
    ok = incremental_update_memory_item(memory, key_text, value, index_path=index_path)
    if not ok:
        print("âŒ Incremental index update failed")
        return False

    try:
        with open(memory_file, "w", encoding="utf-8") as f:
            json.dump(memory, f, ensure_ascii=False, indent=2)
        print(f"âœ… memory.json updated with key: {key_text}")
    except Exception as e:
        print(f"âŒ Failed to write memory file: {e}")
        return False

    return True


def recovery_one_command(
    memory_file: str = "data/memory/memory.json",
    index_path: str = "data/memory/memory_index.faiss",
    query: str = "what city do i live in",
) -> bool:
    """Run rebuild + verify info + test one query in one command."""
    print("\nðŸ›Ÿ FAISS One-Command Recovery")
    print("=" * 50)

    rebuilt = rebuild_index(memory_file, index_path)
    if not rebuilt:
        print("âŒ Recovery failed at rebuild step")
        return False

    show_index_info(index_path)
    healthy = run_health_check(index_path)
    queried = test_single_query(query, memory_file=memory_file, index_path=index_path, top_k=1)

    success = rebuilt and healthy and queried
    print(f"\nRecovery result: {'PASS' if success else 'FAIL'}")
    return success


def save_memory_to_index(memory_file: str = "data/memory/memory.json", index_path: str = "data/memory/memory_index.faiss"):
    """Save memory to persistent FAISS index."""
    print("\nðŸ’¾ Saving Memory to FAISS Index")
    print("-" * 50)
    
    memory = load_memory(memory_file)
    if not memory:
        print("âŒ No memory to save")
        return False
    
    print(f"Loaded {len(memory)} memory entries from {memory_file}")
    success = batch_embed_and_save_memory(memory, index_path=index_path)
    
    if success:
        show_index_info(index_path)
    
    return success


def rebuild_index(memory_file: str = "data/memory/memory.json", index_path: str = "data/memory/memory_index.faiss"):
    """Rebuild index from scratch (remove old index and recreate)."""
    print("\nðŸ”¨ Rebuilding FAISS Index")
    print("-" * 50)
    
    # Backup old index
    if os.path.exists(index_path):
        backup_path = index_path + ".backup"
        meta_path = index_path.replace(".faiss", "_metadata.json")
        meta_backup = meta_path + ".backup"
        
        try:
            import shutil
            if os.path.exists(index_path):
                shutil.copy(index_path, backup_path)
                print(f"âœ… Backed up old index to: {backup_path}")
            
            if os.path.exists(meta_path):
                shutil.copy(meta_path, meta_backup)
                print(f"âœ… Backed up metadata to: {meta_backup}")
        except Exception as e:
            print(f"âš ï¸  Warning: Failed to backup files: {e}")
        
        # Remove old files
        try:
            os.remove(index_path)
            os.remove(meta_path)
            print(f"âœ… Removed old index files")
        except Exception as e:
            print(f"âš ï¸  Warning: {e}")
    
    # Rebuild from scratch
    return save_memory_to_index(memory_file, index_path)


def vacuum_index(memory_file: str = "data/memory/memory.json", index_path: str = "data/memory/memory_index.faiss"):
    """Safely optimize index storage by rebuilding from real memory embeddings only."""
    print("\nðŸ§¹ Vacuuming FAISS Index")
    print("-" * 50)

    memory = load_memory(memory_file)
    if not memory:
        print(f"âŒ No memory data available to rebuild index: {memory_file}")
        return False

    if not os.path.exists(index_path):
        print(f"â„¹ï¸ No existing index found at {index_path}. Building a fresh index instead.")

    backup_path = index_path + ".backup"
    meta_path = index_path.replace(".faiss", "_metadata.json")
    meta_backup = meta_path + ".backup"
    had_existing_index = os.path.exists(index_path)
    had_existing_meta = os.path.exists(meta_path)

    try:
        import shutil
        if had_existing_index:
            shutil.copy(index_path, backup_path)
            print(f"âœ… Backed up index to: {backup_path}")
        if had_existing_meta:
            shutil.copy(meta_path, meta_backup)
            print(f"âœ… Backed up metadata to: {meta_backup}")
    except Exception as e:
        print(f"âš ï¸ Warning: Failed to create backup before vacuum: {e}")

    print(f"Rebuilding index from {len(memory)} memory entries...")
    success = batch_embed_and_save_memory(memory, index_path=index_path)
    if success:
        print("âœ… Index vacuumed safely (rebuilt from real embeddings)")
        show_index_info(index_path)
        return True

    print("âŒ Vacuum failed: rebuild did not succeed")

    if had_existing_index and os.path.exists(backup_path):
        try:
            import shutil
            shutil.copy(backup_path, index_path)
            if had_existing_meta and os.path.exists(meta_backup):
                shutil.copy(meta_backup, meta_path)
            print("â†©ï¸ Restored previous index from backup")
        except Exception as e:
            print(f"âš ï¸ Warning: Failed to restore backup: {e}")

    return False


def main():
    """Main entry point."""
    import argparse

    parser = argparse.ArgumentParser(
        description="FAISS Memory Manager for Anora",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python scripts/faiss_memory_manager.py --save       Save memory to index
  python scripts/faiss_memory_manager.py --info       Show index info
  python scripts/faiss_memory_manager.py --rebuild    Rebuild from scratch
    python scripts/faiss_memory_manager.py --health     Quick PASS/FAIL check
    python scripts/faiss_memory_manager.py --add-item KEY VALUE
    python scripts/faiss_memory_manager.py --recover
  python scripts/faiss_memory_manager.py --vacuum     Rebuild safely from real embeddings
        """
    )

    parser.add_argument("--save", action="store_true", help="Save memory to FAISS index")
    parser.add_argument("--info", action="store_true", help="Show index information")
    parser.add_argument("--rebuild", action="store_true", help="Rebuild index from scratch")
    parser.add_argument("--health", action="store_true", help="Run quick index health check")
    parser.add_argument("--recover", action="store_true", help="Run rebuild + info + one query test")
    parser.add_argument("--vacuum", action="store_true", help="Optimize index file")
    parser.add_argument(
        "--add-item",
        nargs=2,
        metavar=("KEY", "VALUE"),
        help="Add one new memory item and incrementally update index",
    )
    parser.add_argument(
        "--query",
        default="what city do i live in",
        help="Query used by --recover or manual query test",
    )
    parser.add_argument(
        "--memory",
        default="data/memory/memory.json",
        help="Path to memory file (default: data/memory.json)"
    )
    parser.add_argument(
        "--index",
        default="data/memory/memory_index.faiss",
        help="Path to FAISS index (default: data/memory_index.faiss)"
    )

    args = parser.parse_args()

    if not any([args.save, args.info, args.rebuild, args.health, args.recover, args.vacuum, args.add_item]):
        args.info = True

    try:
        if args.save:
            save_memory_to_index(args.memory, args.index)

        if args.info:
            show_index_info(args.index)

        if args.rebuild:
            rebuild_index(args.memory, args.index)

        if args.health:
            run_health_check(args.index)

        if args.add_item:
            key, value = args.add_item
            incremental_add_item(key, value, memory_file=args.memory, index_path=args.index)

        if args.recover:
            recovery_one_command(memory_file=args.memory, index_path=args.index, query=args.query)

        if args.vacuum:
            vacuum_index(args.memory, args.index)

    except KeyboardInterrupt:
        print("\nâš ï¸  Operation cancelled")
        sys.exit(1)
    except Exception as e:
        print(f"\nâŒ Error: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
