#!/usr/bin/env python3
"""
Persona Vector Store

Manages a separate FAISS vector collection for persona chunks.
Handles metadata, versioning, and CRUD operations for persona facts.
"""

import json
import os
from pathlib import Path
from typing import List, Dict, Any, Optional
from datetime import datetime
from loguru import logger

from langchain_community.vectorstores import FAISS
from langchain_huggingface import HuggingFaceEmbeddings
from langchain.schema import Document


class PersonaStore:
    """
    Separate vector store for persona chunks.
    Each chunk has metadata: user_id, type, category, source, confidence, created_at, version.
    """
    
    def __init__(
        self,
        store_dir: str = "data/persona_stores",
        embedding_model: str = "sentence-transformers/all-mpnet-base-v2",
        device: str = None
    ):
        """
        Initialize persona store.
        
        Args:
            store_dir: Directory to store persona vector DBs
            embedding_model: Model for embedding persona chunks
            device: Device for embeddings (cuda/cpu)
        """
        self.store_dir = Path(store_dir)
        self.store_dir.mkdir(parents=True, exist_ok=True)
        
        self.embedding_model = embedding_model
        self.device = device or ("cuda" if self._is_cuda_available() else "cpu")
        
        # Initialize embeddings
        self.embeddings = HuggingFaceEmbeddings(
            model_name=embedding_model,
            model_kwargs={"device": self.device}
        )
        
        # Version tracking file
        self.version_file = self.store_dir / "persona_versions.json"
        self.versions = self._load_versions()
        
        # User-specific vector stores (lazy-loaded)
        self.user_stores: Dict[str, FAISS] = {}
        
        logger.info(f"PersonaStore initialized (device={self.device}, store_dir={store_dir})")
    
    def _is_cuda_available(self) -> bool:
        """Check if CUDA is available."""
        try:
            import torch
            return torch.cuda.is_available()
        except ImportError:
            return False
    
    def _load_versions(self) -> Dict[str, Any]:
        """Load version tracking data."""
        if self.version_file.exists():
            with open(self.version_file, 'r') as f:
                return json.load(f)
        return {}
    
    def _save_versions(self):
        """Save version tracking data."""
        with open(self.version_file, 'w') as f:
            json.dump(self.versions, f, indent=2)
    
    def _get_user_store_path(self, user_id: str) -> Path:
        """Get path for user's persona store."""
        return self.store_dir / f"persona_{user_id}"
    
    def _load_user_store(self, user_id: str) -> Optional[FAISS]:
        """Load user's persona vector store."""
        store_path = self._get_user_store_path(user_id)
        
        if store_path.exists():
            try:
                store = FAISS.load_local(
                    str(store_path),
                    self.embeddings,
                    allow_dangerous_deserialization=True
                )
                logger.debug(f"Loaded persona store for user {user_id}")
                return store
            except Exception as e:
                logger.error(f"Failed to load persona store for {user_id}: {e}")
                return None
        return None
    
    def _save_user_store(self, user_id: str, store: FAISS):
        """Save user's persona vector store."""
        store_path = self._get_user_store_path(user_id)
        store.save_local(str(store_path))
        logger.debug(f"Saved persona store for user {user_id}")
    
    def get_user_version(self, user_id: str) -> int:
        """Get current persona version for user."""
        if user_id not in self.versions:
            self.versions[user_id] = {
                "version": 0,
                "last_updated": None
            }
        return self.versions[user_id]["version"]
    
    def increment_version(self, user_id: str):
        """Increment user's persona version."""
        current = self.get_user_version(user_id)
        self.versions[user_id] = {
            "version": current + 1,
            "last_updated": datetime.now().isoformat()
        }
        self._save_versions()
        logger.info(f"User {user_id} persona version: {current} -> {current + 1}")
    
    def add_persona_chunks(
        self,
        user_id: str,
        chunks: List[Dict[str, Any]]
    ):
        """
        Add persona chunks to user's store.
        
        Args:
            user_id: User identifier
            chunks: List of dicts with:
                - text: chunk content
                - category: preference|bio|skill|do_not_say|tone
                - source: ui|inferred
                - confidence: 0-1
        """
        if not chunks:
            return
        
        # Get or create user store
        if user_id not in self.user_stores:
            self.user_stores[user_id] = self._load_user_store(user_id)
        
        # Create documents with metadata
        documents = []
        current_version = self.get_user_version(user_id)
        new_version = current_version + 1
        
        for chunk in chunks:
            metadata = {
                "user_id": user_id,
                "type": "persona",
                "category": chunk["category"],
                "source": chunk["source"],
                "confidence": chunk["confidence"],
                "created_at": datetime.now().isoformat(),
                "version": new_version
            }
            # Add any additional metadata from chunk
            metadata.update({k: v for k, v in chunk.items() if k not in ["text", "category", "source", "confidence"]})
            
            documents.append(Document(
                page_content=chunk["text"],
                metadata=metadata
            ))
        
        # Add to vector store
        if self.user_stores[user_id] is None:
            # Create new store
            self.user_stores[user_id] = FAISS.from_documents(documents, self.embeddings)
            logger.info(f"Created new persona store for user {user_id} with {len(documents)} chunks")
        else:
            # Add to existing store
            self.user_stores[user_id].add_documents(documents)
            logger.info(f"Added {len(documents)} chunks to persona store for user {user_id}")
        
        # Save store and increment version
        self._save_user_store(user_id, self.user_stores[user_id])
        self.increment_version(user_id)
    
    def retrieve_persona_chunks(
        self,
        user_id: str,
        query: str = None,
        k: int = 10,
        filter_dict: Optional[Dict[str, Any]] = None
    ) -> List[Dict[str, Any]]:
        """
        Retrieve persona chunks for a user.
        
        Args:
            user_id: User identifier
            query: Optional query for semantic search
            k: Number of chunks to retrieve
            filter_dict: Optional metadata filters
            
        Returns:
            List of persona chunks with content and metadata
        """
        # Load user store if not cached
        if user_id not in self.user_stores:
            self.user_stores[user_id] = self._load_user_store(user_id)
        
        if self.user_stores[user_id] is None:
            logger.debug(f"No persona store found for user {user_id}")
            return []
        
        try:
            # Build filter
            filters = {"user_id": user_id, "type": "persona"}
            if filter_dict:
                filters.update(filter_dict)
            
            # Retrieve documents
            if query:
                # Semantic search
                docs = self.user_stores[user_id].similarity_search(
                    query,
                    k=k,
                    filter=filters
                )
            else:
                # Get all matching filter (for full persona dump)
                # FAISS doesn't support filter-only queries well, so we retrieve many and filter
                docs = self.user_stores[user_id].similarity_search(
                    "user preferences skills background",  # generic query
                    k=min(k * 3, 100),
                    filter=filters
                )[:k]
            
            # Convert to dict format
            results = []
            for doc in docs:
                results.append({
                    "content": doc.page_content,
                    "metadata": doc.metadata
                })
            
            logger.debug(f"Retrieved {len(results)} persona chunks for user {user_id}")
            return results
            
        except Exception as e:
            logger.error(f"Failed to retrieve persona for user {user_id}: {e}")
            return []
    
    def delete_persona_chunks(
        self,
        user_id: str,
        filter_dict: Optional[Dict[str, Any]] = None
    ):
        """
        Delete specific persona chunks matching filters.
        
        Note: FAISS doesn't support deletion easily. We reconstruct without matching docs.
        
        Args:
            user_id: User identifier
            filter_dict: Metadata filters for deletion (e.g., category="preference")
        """
        if user_id not in self.user_stores:
            self.user_stores[user_id] = self._load_user_store(user_id)
        
        if self.user_stores[user_id] is None:
            logger.debug(f"No persona store to delete from for user {user_id}")
            return
        
        try:
            # Get all documents
            all_docs = self.user_stores[user_id].similarity_search(
                "user preferences skills background",
                k=1000  # Get many docs
            )
            
            # Filter out matching docs
            def matches_filter(doc_metadata: Dict[str, Any]) -> bool:
                if not filter_dict:
                    return True
                return all(doc_metadata.get(k) == v for k, v in filter_dict.items())
            
            kept_docs = [doc for doc in all_docs if not matches_filter(doc.metadata)]
            deleted_count = len(all_docs) - len(kept_docs)
            
            if deleted_count > 0:
                # Recreate store with remaining docs
                if kept_docs:
                    self.user_stores[user_id] = FAISS.from_documents(kept_docs, self.embeddings)
                    self._save_user_store(user_id, self.user_stores[user_id])
                else:
                    # Delete entire store if empty
                    self.user_stores[user_id] = None
                    store_path = self._get_user_store_path(user_id)
                    if store_path.exists():
                        import shutil
                        shutil.rmtree(store_path)
                
                self.increment_version(user_id)
                logger.info(f"Deleted {deleted_count} persona chunks for user {user_id}")
            else:
                logger.debug(f"No matching persona chunks to delete for user {user_id}")
                
        except Exception as e:
            logger.error(f"Failed to delete persona chunks for user {user_id}: {e}")
    
    def reset_persona(self, user_id: str):
        """
        Delete all persona data for a user.
        
        Args:
            user_id: User identifier
        """
        try:
            # Remove from cache
            if user_id in self.user_stores:
                del self.user_stores[user_id]
            
            # Delete store directory
            store_path = self._get_user_store_path(user_id)
            if store_path.exists():
                import shutil
                shutil.rmtree(store_path)
            
            # Reset version
            if user_id in self.versions:
                del self.versions[user_id]
                self._save_versions()
            
            logger.info(f"Reset all persona data for user {user_id}")
            
        except Exception as e:
            logger.error(f"Failed to reset persona for user {user_id}: {e}")
    
    def get_persona_stats(self, user_id: str) -> Dict[str, Any]:
        """
        Get statistics about user's persona.
        
        Args:
            user_id: User identifier
            
        Returns:
            Dict with stats (version, count, categories, etc.)
        """
        if user_id not in self.user_stores:
            self.user_stores[user_id] = self._load_user_store(user_id)
        
        if self.user_stores[user_id] is None:
            return {
                "exists": False,
                "version": 0,
                "total_chunks": 0
            }
        
        try:
            # Get all chunks
            chunks = self.retrieve_persona_chunks(user_id, k=1000)
            
            # Aggregate stats
            categories = {}
            sources = {}
            avg_confidence = 0.0
            
            for chunk in chunks:
                meta = chunk["metadata"]
                cat = meta.get("category", "unknown")
                src = meta.get("source", "unknown")
                conf = meta.get("confidence", 0.0)
                
                categories[cat] = categories.get(cat, 0) + 1
                sources[src] = sources.get(src, 0) + 1
                avg_confidence += conf
            
            if chunks:
                avg_confidence /= len(chunks)
            
            version_info = self.versions.get(user_id, {})
            
            return {
                "exists": True,
                "version": version_info.get("version", 0),
                "last_updated": version_info.get("last_updated"),
                "total_chunks": len(chunks),
                "categories": categories,
                "sources": sources,
                "avg_confidence": avg_confidence
            }
            
        except Exception as e:
            logger.error(f"Failed to get persona stats for user {user_id}: {e}")
            return {"exists": False, "error": str(e)}
