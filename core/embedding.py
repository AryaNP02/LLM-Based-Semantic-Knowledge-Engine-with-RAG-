#!/usr/bin/env python3
"""
Embedding and Indexing Script

This script handles:
1. Generating embeddings using multiple models (sentence-transformers)
2. Storing embeddings with parent-child relationships
3. Indexing chunks into vector database
4. [BONUS] Implementing reranking with BGE Reranker
5. Index versioning and metadata tracking
6. Retrieval analytics
"""

import os
import json
import time
import re
from pathlib import Path
from typing import List, Dict, Any, Optional, Set
from datetime import datetime
from tqdm import tqdm
import torch
from loguru import logger
import yaml

# Try to import NLTK for better stopwords
try:
    import nltk
    from nltk.corpus import stopwords
    try:
        ENGLISH_STOPWORDS = set(stopwords.words('english'))
    except LookupError:
        # Download stopwords if not available
        try:
            nltk.download('stopwords', quiet=True)
            ENGLISH_STOPWORDS = set(stopwords.words('english'))
        except:
            ENGLISH_STOPWORDS = None
except ImportError:
    ENGLISH_STOPWORDS = None

# Fallback stopwords if NLTK not available
FALLBACK_STOPWORDS = {
    'i', 'me', 'my', 'myself', 'we', 'our', 'ours', 'ourselves', 'you', 'your', 'yours',
    'yourself', 'yourselves', 'he', 'him', 'his', 'himself', 'she', 'her', 'hers', 'herself',
    'it', 'its', 'itself', 'they', 'them', 'their', 'theirs', 'themselves', 'what', 'which',
    'who', 'whom', 'this', 'that', 'these', 'those', 'am', 'is', 'are', 'was', 'were', 'be',
    'been', 'being', 'have', 'has', 'had', 'having', 'do', 'does', 'did', 'doing', 'a', 'an',
    'the', 'and', 'but', 'if', 'or', 'because', 'as', 'until', 'while', 'of', 'at', 'by',
    'for', 'with', 'about', 'against', 'between', 'into', 'through', 'during', 'before',
    'after', 'above', 'below', 'to', 'from', 'up', 'down', 'in', 'out', 'on', 'off', 'over',
    'under', 'again', 'further', 'then', 'once', 'here', 'there', 'when', 'where', 'why',
    'how', 'all', 'both', 'each', 'few', 'more', 'most', 'other', 'some', 'such', 'no', 'nor',
    'not', 'only', 'own', 'same', 'so', 'than', 'too', 'very', 's', 't', 'can', 'will', 'just',
    'don', 'should', 'now', 'explain', 'describe', 'tell', 'define', 'show'
}

# Use NLTK stopwords if available, otherwise fallback
STOPWORDS = ENGLISH_STOPWORDS if ENGLISH_STOPWORDS is not None else FALLBACK_STOPWORDS

# Import from existing rag.py
from sme.chat.rag import (
    preprocess_document_content,
    enhance_document_metadata,
    load_documents_with_error_handling
)

# Vector store and embeddings
from langchain_community.vectorstores import FAISS
from langchain_huggingface import HuggingFaceEmbeddings

# Sentence transformers for embeddings and reranking
from sentence_transformers import SentenceTransformer
from sentence_transformers.cross_encoder import CrossEncoder
from transformers import AutoModel, AutoTokenizer

class DocumentEmbedder:
    """Handles document embedding with multiple models and parent-child tracking."""
    
    def __init__(
        self,
        primary_model: str = "all-mpnet-base-v2",
        domain_model: str = "allenai/scibert_scivocab_uncased",
        device: str = None,
        reranker_model: str = "BAAI/bge-reranker-base",
        config: Optional[Dict] = None
    ):
        self.device = device or ("cuda" if torch.cuda.is_available() else "cpu")
        logger.info(f"Using device: {self.device}")
        
        # Load configuration
        self.config = config or self._load_default_config()
        
        # Override with provided models
        if primary_model != "all-mpnet-base-v2":
            self.config['embeddings']['primary_model'] = primary_model
        if domain_model != "allenai/scibert_scivocab_uncased":
            self.config['embeddings']['domain_model'] = domain_model
        if reranker_model != "BAAI/bge-reranker-base":
            self.config['embeddings']['reranker_model'] = reranker_model
        
        # Initialize embedding models
        self.primary_embedder = SentenceTransformer(
            self.config['embeddings']['primary_model']
        ).to(self.device)
        
        # Initialize domain embedder (scibert) properly using transformers
        domain_model_name = self.config['embeddings']['domain_model']
        if 'scibert' in domain_model_name.lower() or 'allenai' in domain_model_name.lower():
            logger.info(f"Loading SciBERT model explicitly with Transformer + Pooling: {domain_model_name}")
            try:
                # Load using explicit Transformer + Pooling to avoid "creating by mean pooling" warning
                from sentence_transformers.models import Transformer, Pooling
                
                # Load the transformer model with explicit trust_remote_code
                word_embedding_model = Transformer(domain_model_name, model_args={'trust_remote_code': True})
                
                # Add mean pooling explicitly
                pooling_model = Pooling(
                    word_embedding_model.get_word_embedding_dimension(),
                    pooling_mode_mean_tokens=True,
                    pooling_mode_cls_token=False,
                    pooling_mode_max_tokens=False
                )
                
                # Create SentenceTransformer from modules (this prevents the warning)
                self.domain_embedder = SentenceTransformer(modules=[word_embedding_model, pooling_model])
                self.domain_embedder = self.domain_embedder.to(self.device)
                logger.success(f"Successfully loaded {domain_model_name} with explicit mean pooling (no warnings)")
            except Exception as e:
                logger.warning(f"Failed to load SciBERT with explicit pooling: {e}")
                logger.info("Falling back to default SentenceTransformer loading (may show warning)")
                self.domain_embedder = SentenceTransformer(domain_model_name).to(self.device)
        else:
            # For other models, use standard loading
            self.domain_embedder = SentenceTransformer(domain_model_name).to(self.device)
        
        # Initialize reranker
        self.reranker = CrossEncoder(
            self.config['embeddings']['reranker_model'], 
            max_length=256
        )
        self.batch_size = self.config['embeddings'].get('batch_size', 32)
        
        # Analytics tracking
        self.analytics = {
            'queries': [],
            'retrieval_stats': {
                'total_queries': 0,
                'avg_retrieval_time': 0,
                'avg_rerank_time': 0,
                'granularity_usage': {'large': 0, 'medium': 0, 'small': 0},
                'avg_scores': []
            }
        }
        
        logger.info("Initialized embedding models and reranker")
    
    def _load_default_config(self) -> Dict:
        """Load configuration from config.yaml or use defaults."""
        config_path = Path("config.yaml")
        if config_path.exists():
            with open(config_path, 'r') as f:
                return yaml.safe_load(f)
        else:
            # Return minimal defaults
            return {
                'embeddings': {
                    'primary_model': 'sentence-transformers/all-mpnet-base-v2',
                    'domain_model': 'allenai/scibert_scivocab_uncased',
                    'reranker_model': 'BAAI/bge-reranker-base',
                    'batch_size': 32
                },
                'retrieval': {
                    'alpha': 0.7,
                    'rerank': True,
                    'rerank_weight': 0.5,
                    'enable_analytics': True
                }
            }

    def _load_chunks(self, chunks_dir: str) -> List[Dict[str, Any]]:
        """Load chunks and their metadata from the processed directory."""
        chunks_data = []
        chunk_files = [f for f in os.listdir(chunks_dir) if f.endswith('.txt')]
        
        for chunk_file in tqdm(chunk_files, desc="Loading chunks"):
            base_name = chunk_file[:-4]  # Remove .txt extension
            metadata_file = f"{base_name}_metadata.json"
            
            # Read chunk content
            with open(os.path.join(chunks_dir, chunk_file), 'r', encoding='utf-8') as f:
                content = f.read()
            
            # Read metadata if exists
            metadata = {}
            metadata_path = os.path.join(chunks_dir, metadata_file)
            if os.path.exists(metadata_path):
                with open(metadata_path, 'r', encoding='utf-8') as f:
                    metadata = json.load(f)
            
            chunks_data.append({
                'content': content,
                'metadata': metadata,
                'id': base_name
            })
        
        return chunks_data

    def _create_parent_child_mapping(self, chunks_data: List[Dict[str, Any]]) -> Dict[str, List[str]]:
        """Create parent-child relationship mapping from chunk metadata."""
        parent_child_map = {}
        
        for chunk in chunks_data:
            metadata = chunk['metadata']
            parent_id = metadata.get('parent_id') or metadata.get('source_id')
            chunk_id = chunk['id']
            
            if parent_id:
                if parent_id not in parent_child_map:
                    parent_child_map[parent_id] = []
                parent_child_map[parent_id].append(chunk_id)
        
        return parent_child_map
    
    def _get_embeddings_for_model(self, model_name: str):
        """
        Get HuggingFaceEmbeddings wrapper for a model.
        Uses pre-loaded SentenceTransformer instances to avoid re-initialization warnings.
        """
        # Check if this is the primary model
        if model_name == self.config['embeddings']['primary_model']:
            # Return a wrapper that uses our pre-loaded primary_embedder
            class PreLoadedEmbeddings:
                def __init__(self, embedder):
                    self.embedder = embedder
                    self.client = embedder
                
                def embed_documents(self, texts):
                    return self.embedder.encode(texts, convert_to_numpy=True).tolist()
                
                def embed_query(self, text):
                    return self.embedder.encode(text, convert_to_numpy=True).tolist()
                
                # Make it callable for FAISS compatibility
                def __call__(self, text):
                    return self.embedder.encode(text, convert_to_numpy=True).tolist()
            
            return PreLoadedEmbeddings(self.primary_embedder)
        
        # Check if this is the domain model
        elif model_name == self.config['embeddings']['domain_model']:
            # Return a wrapper that uses our pre-loaded domain_embedder
            class PreLoadedEmbeddings:
                def __init__(self, embedder):
                    self.embedder = embedder
                    self.client = embedder
                
                def embed_documents(self, texts):
                    return self.embedder.encode(texts, convert_to_numpy=True).tolist()
                
                def embed_query(self, text):
                    return self.embedder.encode(text, convert_to_numpy=True).tolist()
                
                # Make it callable for FAISS compatibility
                def __call__(self, text):
                    return self.embedder.encode(text, convert_to_numpy=True).tolist()
            
            return PreLoadedEmbeddings(self.domain_embedder)
        
        # For other models, create new HuggingFaceEmbeddings
        else:
            return HuggingFaceEmbeddings(
                model_name=model_name,
                model_kwargs={"device": self.device}
            )

    def load_existing_vector_stores(self, output_dir: str):
        """Load existing vector stores from disk."""
        logger.info(f"Loading existing vector stores from {output_dir}...")
        
        primary_vs_path = os.path.join(output_dir, 'primary_vs')
        domain_vs_path = os.path.join(output_dir, 'domain_vs')
        
        if not os.path.exists(primary_vs_path) or not os.path.exists(domain_vs_path):
            raise ValueError(f"Vector stores not found in {output_dir}")
        
        # Load primary vector store using pre-loaded embedder
        self.primary_vs = FAISS.load_local(
            primary_vs_path,
            self._get_embeddings_for_model(self.config['embeddings']['primary_model']),
            allow_dangerous_deserialization=True
        )
        
        # Load domain vector store using pre-loaded embedder (avoids SciBERT re-init warning)
        self.domain_vs = FAISS.load_local(
            domain_vs_path,
            self._get_embeddings_for_model(self.config['embeddings']['domain_model']),
            allow_dangerous_deserialization=True
        )
        
        self.output_dir = output_dir
        logger.info("Vector stores loaded successfully")
    
    def add_chunks_to_vector_stores(self, chunks_dir: str, output_dir: str, use_hierarchical: bool = False):
        """
        Add new chunks to existing vector stores incrementally.
        
        Args:
            chunks_dir: Directory containing new chunks to add
            output_dir: Directory containing existing vector stores
            use_hierarchical: Whether to use hierarchical chunking structure
        """
        logger.info(f"Adding new chunks from {chunks_dir} to existing vector stores...")
        
        # Check what vector stores exist
        primary_vs_path = os.path.join(output_dir, 'primary_vs')
        domain_vs_path = os.path.join(output_dir, 'domain_vs')
        primary_checkpoint = os.path.join(output_dir, 'primary_vs_checkpoint')
        domain_checkpoint = os.path.join(output_dir, 'domain_vs_checkpoint')
        
        has_primary = os.path.exists(primary_vs_path)
        has_domain = os.path.exists(domain_vs_path)
        has_primary_checkpoint = os.path.exists(primary_checkpoint)
        has_domain_checkpoint = os.path.exists(domain_checkpoint)
        
        # Use checkpoint if main doesn't exist
        if not has_primary and has_primary_checkpoint:
            logger.info("Using primary_vs_checkpoint as primary_vs")
            import shutil
            shutil.copytree(primary_checkpoint, primary_vs_path)
            has_primary = True
        
        if not has_domain and has_domain_checkpoint:
            logger.info("Using domain_vs_checkpoint as domain_vs")
            import shutil
            shutil.copytree(domain_checkpoint, domain_vs_path)
            has_domain = True
        
        # Load or create vector stores
        if not has_primary and not has_domain:
            logger.warning("No existing vector stores or checkpoints found. Creating new ones.")
            self.create_vector_stores(chunks_dir, output_dir, use_hierarchical=use_hierarchical)
            return
        
        # Load existing vector stores
        if has_primary:
            logger.info("Loading existing primary vector store...")
            self.primary_vs = FAISS.load_local(
                primary_vs_path,
                self._get_embeddings_for_model(self.config['embeddings']['primary_model']),
                allow_dangerous_deserialization=True
            )
            logger.success(f"Loaded primary_vs with {self.primary_vs.index.ntotal} existing vectors")
        else:
            logger.warning("Primary vector store not found - will create from scratch")
            self.primary_vs = None
        
        if has_domain:
            logger.info("Loading existing domain vector store...")
            self.domain_vs = FAISS.load_local(
                domain_vs_path,
                self._get_embeddings_for_model(self.config['embeddings']['domain_model']),
                allow_dangerous_deserialization=True
            )
            logger.success(f"Loaded domain_vs with {self.domain_vs.index.ntotal} existing vectors")
        else:
            logger.warning("Domain vector store not found - will create from scratch")
            self.domain_vs = None
        
        # Load existing parent-child mapping
        mapping_path = os.path.join(output_dir, 'parent_child_mapping.json')
        if os.path.exists(mapping_path):
            with open(mapping_path, 'r') as f:
                existing_parent_child_map = json.load(f)
        else:
            existing_parent_child_map = {}
        
        # Load new chunks
        chunks_data = self._load_chunks(chunks_dir)
        logger.info(f"Loaded {len(chunks_data)} new chunks")
        
        # Update parent-child mapping
        new_parent_child_map = self._create_parent_child_mapping(chunks_data)
        existing_parent_child_map.update(new_parent_child_map)
        
        # Save updated mapping
        with open(mapping_path, 'w') as f:
            json.dump(existing_parent_child_map, f, indent=2)
        
        # Prepare documents
        documents = []
        for chunk in chunks_data:
            enhanced_metadata = chunk['metadata'].copy()
            chunk_id = chunk['id']
            parent_id = enhanced_metadata.get('parent_id') or enhanced_metadata.get('source_id')
            
            if parent_id:
                enhanced_metadata['siblings'] = existing_parent_child_map.get(parent_id, [])
                enhanced_metadata['is_child'] = True
            
            if use_hierarchical:
                enhanced_metadata['hierarchical_structure'] = True
            
            documents.append({
                'content': chunk['content'],
                'metadata': enhanced_metadata
            })
        
        # Add to primary vector store (or create if doesn't exist)
        if self.primary_vs is not None:
            logger.info(f"Adding {len(documents)} chunks to existing primary vector store...")
            self.primary_vs.add_texts(
                texts=[doc['content'] for doc in documents],
                metadatas=[doc['metadata'] for doc in documents]
            )
            logger.success(f"Primary_vs now has {self.primary_vs.index.ntotal} vectors")
        else:
            logger.info(f"Creating new primary vector store with {len(documents)} chunks...")
            self.primary_vs = FAISS.from_texts(
                texts=[doc['content'] for doc in documents],
                embedding=self._get_embeddings_for_model(self.config['embeddings']['primary_model']),
                metadatas=[doc['metadata'] for doc in documents]
            )
            logger.success("Primary vector store created")
        
        # Add to domain vector store (or create if doesn't exist)
        if self.domain_vs is not None:
            logger.info(f"Adding {len(documents)} chunks to existing domain vector store...")
            self.domain_vs.add_texts(
                texts=[doc['content'] for doc in documents],
                metadatas=[doc['metadata'] for doc in documents]
            )
            logger.success(f"Domain_vs now has {self.domain_vs.index.ntotal} vectors")
        else:
            logger.info(f"Creating new domain vector store with {len(documents)} chunks...")
            self.domain_vs = FAISS.from_texts(
                texts=[doc['content'] for doc in documents],
                embedding=self._get_embeddings_for_model(self.config['embeddings']['domain_model']),
                metadatas=[doc['metadata'] for doc in documents]
            )
            logger.success("Domain vector store created")
        
        # Save updated vector stores
        self.primary_vs.save_local(os.path.join(output_dir, 'primary_vs'))
        self.domain_vs.save_local(os.path.join(output_dir, 'domain_vs'))
        
        # Update metadata
        metadata_path = os.path.join(output_dir, 'index_metadata.json')
        if os.path.exists(metadata_path):
            with open(metadata_path, 'r') as f:
                metadata = json.load(f)
            
            metadata['last_updated'] = datetime.now().isoformat()
            metadata['total_chunks'] += len(chunks_data)
            
            # Update chunk stats
            for chunk in chunks_data:
                granularity = chunk['metadata'].get('granularity', 'unknown')
                if 'chunk_stats' not in metadata:
                    metadata['chunk_stats'] = {'large': 0, 'medium': 0, 'small': 0, 'unknown': 0}
                if granularity in metadata['chunk_stats']:
                    metadata['chunk_stats'][granularity] += 1
                else:
                    metadata['chunk_stats']['unknown'] += 1
            
            with open(metadata_path, 'w') as f:
                json.dump(metadata, f, indent=2, default=str)
        
        logger.info(f"Successfully added {len(chunks_data)} chunks to vector stores")

    def create_vector_stores(self, chunks_dir: str, output_dir: str, use_hierarchical: bool = False, 
                             batch_size: int = 1000, checkpoint_interval: int = 10):
        """
        Create vector stores with both embedding models using batched processing.
        
        Args:
            chunks_dir: Directory containing chunks
            output_dir: Output directory for vector stores
            use_hierarchical: Whether to use hierarchical chunking structure
            batch_size: Number of chunks to process at once (default: 1000)
            checkpoint_interval: Save checkpoint every N batches (default: 10)
        """
        logger.info("Starting vector store creation...")
        
        # Create output directory
        os.makedirs(output_dir, exist_ok=True)
        
        # Check disk space before starting
        import shutil
        disk_stat = shutil.disk_usage(output_dir)
        free_gb = disk_stat.free / (1024**3)
        logger.info(f"Available disk space: {free_gb:.2f} GB")
        if free_gb < 5:
            logger.warning(f"Low disk space! Only {free_gb:.2f} GB available. Recommend at least 5 GB.")
        
        # Load chunks
        chunks_data = self._load_chunks(chunks_dir)
        logger.info(f"Loaded {len(chunks_data)} chunks")
        
        # Estimate memory requirements
        avg_chunk_size = sum(len(c['content']) for c in chunks_data[:1000]) / 1000
        estimated_memory_mb = (len(chunks_data) * avg_chunk_size * 2) / (1024**2)  # rough estimate
        logger.info(f"Estimated memory requirement: ~{estimated_memory_mb:.2f} MB")
        
        if len(chunks_data) > 100000:
            logger.warning(f"Large dataset ({len(chunks_data)} chunks) - will use batched processing to avoid memory issues")
        
        # Create parent-child mapping
        parent_child_map = self._create_parent_child_mapping(chunks_data)
        
        # Save parent-child mapping
        with open(os.path.join(output_dir, 'parent_child_mapping.json'), 'w') as f:
            json.dump(parent_child_map, f, indent=2)
        
        # Collect chunk statistics by granularity
        chunk_stats = {'large': 0, 'medium': 0, 'small': 0, 'unknown': 0}
        for chunk in chunks_data:
            granularity = chunk['metadata'].get('granularity', 'unknown')
            if granularity in chunk_stats:
                chunk_stats[granularity] += 1
            else:
                chunk_stats['unknown'] += 1
        
        # Prepare documents for vector store with hierarchical structure
        documents = []
        for chunk in chunks_data:
            # Enhance metadata with parent-child info
            enhanced_metadata = chunk['metadata'].copy()
            chunk_id = chunk['id']
            parent_id = enhanced_metadata.get('parent_id') or enhanced_metadata.get('source_id')
            
            if parent_id:
                enhanced_metadata['siblings'] = parent_child_map.get(parent_id, [])
                enhanced_metadata['is_child'] = True
            
            if use_hierarchical:
                enhanced_metadata['hierarchical_structure'] = True
                # Add hierarchical level information
                granularity = enhanced_metadata.get('granularity', 'unknown')
                if granularity == 'large':
                    enhanced_metadata['hierarchy_level'] = 0  # Top level
                elif granularity == 'medium':
                    enhanced_metadata['hierarchy_level'] = 1  # Mid level
                elif granularity == 'small':
                    enhanced_metadata['hierarchy_level'] = 2  # Bottom level
            
            documents.append({
                'content': chunk['content'],
                'metadata': enhanced_metadata
            })
        
        # Create vector stores with both models using batched processing to avoid memory issues
        total_docs = len(documents)
        
        logger.info(f"Creating primary vector store with {total_docs} documents in batches of {batch_size}...")
        logger.info(f"Checkpoint will be saved every {checkpoint_interval} batches")
        
        # Create primary vector store in batches
        try:
            # Initialize with first batch
            first_batch = documents[:batch_size]
            self.primary_vs = FAISS.from_texts(
                texts=[doc['content'] for doc in first_batch],
                embedding=self._get_embeddings_for_model(self.config['embeddings']['primary_model']),
                metadatas=[doc['metadata'] for doc in first_batch]
            )
            logger.info(f"Primary VS: Processed batch 1/{(total_docs + batch_size - 1) // batch_size} ({len(first_batch)} docs)")
            
            # Add remaining batches
            for i in range(batch_size, total_docs, batch_size):
                batch = documents[i:i + batch_size]
                batch_num = (i // batch_size) + 1
                total_batches = (total_docs + batch_size - 1) // batch_size
                
                self.primary_vs.add_texts(
                    texts=[doc['content'] for doc in batch],
                    metadatas=[doc['metadata'] for doc in batch]
                )
                logger.info(f"Primary VS: Processed batch {batch_num}/{total_batches} ({len(batch)} docs)")
                
                # Periodic save to prevent data loss
                if batch_num % checkpoint_interval == 0:
                    logger.info(f"Checkpoint: Saving primary vector store at batch {batch_num}...")
                    try:
                        self.primary_vs.save_local(os.path.join(output_dir, 'primary_vs_checkpoint'))
                        logger.success(f"Checkpoint saved at batch {batch_num}")
                    except Exception as e:
                        logger.warning(f"Failed to save checkpoint: {e}")
        
        except Exception as e:
            logger.error(f"Failed to create primary vector store: {e}")
            raise
        
        logger.success(f"Primary vector store created successfully with {total_docs} documents")
        
        logger.info(f"Creating domain-specific vector store with {total_docs} documents in batches of {batch_size}...")
        
        # Create domain vector store in batches
        try:
            # Initialize with first batch
            first_batch = documents[:batch_size]
            self.domain_vs = FAISS.from_texts(
                texts=[doc['content'] for doc in first_batch],
                embedding=self._get_embeddings_for_model(self.config['embeddings']['domain_model']),
                metadatas=[doc['metadata'] for doc in first_batch]
            )
            logger.info(f"Domain VS: Processed batch 1/{(total_docs + batch_size - 1) // batch_size} ({len(first_batch)} docs)")
            
            # Add remaining batches
            for i in range(batch_size, total_docs, batch_size):
                batch = documents[i:i + batch_size]
                batch_num = (i // batch_size) + 1
                total_batches = (total_docs + batch_size - 1) // batch_size
                
                self.domain_vs.add_texts(
                    texts=[doc['content'] for doc in batch],
                    metadatas=[doc['metadata'] for doc in batch]
                )
                logger.info(f"Domain VS: Processed batch {batch_num}/{total_batches} ({len(batch)} docs)")
                
                # Periodic save to prevent data loss
                if batch_num % checkpoint_interval == 0:
                    logger.info(f"Checkpoint: Saving domain vector store at batch {batch_num}...")
                    try:
                        self.domain_vs.save_local(os.path.join(output_dir, 'domain_vs_checkpoint'))
                        logger.success(f"Checkpoint saved at batch {batch_num}")
                    except Exception as e:
                        logger.warning(f"Failed to save checkpoint: {e}")
        
        except Exception as e:
            logger.error(f"Failed to create domain vector store: {e}")
            raise
        
        logger.success(f"Domain vector store created successfully with {total_docs} documents")
        
        # Final save of vector stores
        logger.info("Saving vector stores to disk...")
        try:
            self.primary_vs.save_local(os.path.join(output_dir, 'primary_vs'))
            logger.success("Primary vector store saved successfully")
            
            self.domain_vs.save_local(os.path.join(output_dir, 'domain_vs'))
            logger.success("Domain vector store saved successfully")
            
            # Clean up checkpoint files if they exist
            checkpoint_primary = os.path.join(output_dir, 'primary_vs_checkpoint')
            checkpoint_domain = os.path.join(output_dir, 'domain_vs_checkpoint')
            if os.path.exists(checkpoint_primary):
                import shutil
                shutil.rmtree(checkpoint_primary)
                logger.info("Removed primary checkpoint")
            if os.path.exists(checkpoint_domain):
                import shutil
                shutil.rmtree(checkpoint_domain)
                logger.info("Removed domain checkpoint")
                
        except Exception as e:
            logger.error(f"Failed to save vector stores: {e}")
            logger.error("Check disk space and permissions")
            raise
        
        # Create and save index metadata/versioning
        index_metadata = {
            'version': '2.1',
            'created_at': datetime.now().isoformat(),
            'last_updated': datetime.now().isoformat(),
            'models': {
                'primary': self.config['embeddings']['primary_model'],
                'domain': self.config['embeddings']['domain_model'],
                'reranker': self.config['embeddings']['reranker_model']
            },
            'total_chunks': len(chunks_data),
            'chunk_stats': chunk_stats,
            'device_used': str(self.device),
            'config': self.config,
            'chunks_directory': str(chunks_dir),
            'hierarchical_structure_enabled': use_hierarchical,
            'supports_incremental_indexing': True,
            'index_files': {
                'primary_vs': 'primary_vs/',
                'domain_vs': 'domain_vs/',
                'parent_child_mapping': 'parent_child_mapping.json'
            }
        }
        
        with open(os.path.join(output_dir, 'index_metadata.json'), 'w') as f:
            json.dump(index_metadata, f, indent=2, default=str)
        
        # Store output_dir for future use
        self.output_dir = output_dir
        
        logger.info("Vector stores created and saved successfully")
        logger.info(f"Index metadata saved to {output_dir}/index_metadata.json")
        if use_hierarchical:
            logger.info("Hierarchical structure enabled with hierarchy levels")

    def _normalize_scores(self, scores: List[float]) -> List[float]:
        """Min-max normalize scores to [0, 1] range"""
        if not scores:
            return scores
        min_score = min(scores)
        max_score = max(scores)
        if max_score == min_score:
            return [1.0] * len(scores)
        return [(s - min_score) / (max_score - min_score) for s in scores]

    def _batch_rerank(self, query: str, texts: List[str]) -> List[float]:
        """Rerank texts in batches for better efficiency"""
        pairs = [(query, text) for text in texts]
        scores = []
        
        for i in range(0, len(pairs), self.batch_size):
            batch = pairs[i:i + self.batch_size]
            batch_scores = self.reranker.predict(batch)
            scores.extend(batch_scores)
            
        return self._normalize_scores(scores)

    def expand_query(self, query: str, max_expansions: int = 2) -> List[str]:
        """
        Generalized query expansion using multiple strategies:
        1. Query decomposition (break complex queries into sub-queries)
        2. Keyword extraction and enhancement
        3. Phrase variations (hyphenation, spelling variants)
        
        This works for any domain without hardcoded terms.
        """
        expanded = [query]
        query_lower = query.lower()
        
        # Strategy 1: Handle hyphenation variants (feedforward vs feed-forward)
        if '-' in query:
            expanded.append(query.replace('-', ' '))
        elif ' ' in query:
            # Try hyphenated version of multi-word phrases
            words = query.split()
            if len(words) == 2:
                expanded.append('-'.join(words))
        
        # Strategy 2: Extract key noun phrases and create focused sub-queries
        # Remove common question words to get to the core concept
        question_words = ['what', 'how', 'why', 'when', 'where', 'who', 'explain', 'describe', 'define']
        cleaned = query_lower
        for qw in question_words:
            if cleaned.startswith(qw + ' '):
                cleaned = cleaned[len(qw)+1:]
                break
        
        if cleaned != query_lower and cleaned:
            expanded.append(cleaned)
        
        # Strategy 3: For short queries, try adding context words
        # For long queries, extract key terms
        words = query.split()
        if len(words) <= 2:
            # Short query - keep as is, already focused
            pass
        elif len(words) >= 5:
            # Long query - extract key terms (nouns, technical terms)
            # Filter out common words
            stop_words = {'the', 'a', 'an', 'is', 'are', 'and', 'or', 'but', 'in', 'on', 'at', 'to', 'for', 'of', 'with'}
            key_terms = [w for w in words if w.lower() not in stop_words and len(w) > 3]
            if len(key_terms) >= 2:
                # Create a more focused query with key terms
                expanded.append(' '.join(key_terms[:4]))
        
        # Remove duplicates while preserving order
        seen = set()
        unique_expanded = []
        for q in expanded:
            if q.lower() not in seen:
                seen.add(q.lower())
                unique_expanded.append(q)
        
        return unique_expanded[:max_expansions + 1]  # Original + max_expansions
    
    def _get_semantic_neighbors(self, query: str, top_k: int = 3) -> List[str]:
        """
        Find semantically similar text chunks to expand query understanding.
        This uses the existing embeddings to find related concepts.
        """
        if not hasattr(self, 'primary_vs') or self.primary_vs is None:
            return []
        
        try:
            # Get semantically similar chunks
            similar_docs = self.primary_vs.similarity_search(query, k=top_k)
            
            # Extract key phrases from similar documents (first 100 chars)
            neighbors = []
            for doc in similar_docs:
                # Get a short excerpt that might contain key terms
                excerpt = doc.page_content[:150].strip()
                # Extract meaningful phrases (heuristic: sentences or clauses)
                sentences = excerpt.split('.')
                if sentences:
                    neighbors.append(sentences[0].strip())
            
            return neighbors[:2]  # Return top 2 semantic neighbors
        except Exception as e:
            logger.debug(f"Semantic neighbor search failed: {e}")
            return []
    
    def hybrid_search(
        self,
        query: str,
        k: int = 10,
        alpha: float = None,
        rerank: bool = None,
        rerank_weight: float = None,
        use_query_expansion: bool = True
    ) -> List[Dict[str, Any]]:
        """
        Enhanced hybrid search with query expansion, better reranking and analytics.
        
        Args:
            query: Search query
            k: Number of results to retrieve
            alpha: Weight for primary vs domain results (uses config default if None)
            rerank: Whether to apply reranking (uses config default if None)
            rerank_weight: Weight given to reranking score (uses config default if None)
            use_query_expansion: Whether to expand query with synonyms
        """
        start_time = time.time()
        
        # Use config defaults if not specified
        alpha = alpha if alpha is not None else self.config['retrieval'].get('alpha', 0.7)
        rerank = rerank if rerank is not None else self.config['retrieval'].get('rerank', True)
        rerank_weight = rerank_weight if rerank_weight is not None else self.config['retrieval'].get('rerank_weight', 0.5)
        
        if not (self.primary_vs and self.domain_vs):
            raise ValueError("Vector stores not initialized. Run create_vector_stores first.")
        
        # Adaptive initial retrieval pool size based on reranking
        # More candidates = better chance of finding semantically relevant content
        k_initial = k * 100 if rerank else k * 2
        
        # Apply query expansion if enabled
        queries_to_search = [query]
        if use_query_expansion:
            queries_to_search = self.expand_query(query)
            logger.info(f"Expanded query variants: {len(queries_to_search)}")
        
        # Collect results from multiple query variants
        all_results = []
        seen_content = set()
        
        for search_query in queries_to_search:
            # Get results from primary model
            primary_results = self.primary_vs.similarity_search_with_score(
                search_query, 
                k=k_initial // len(queries_to_search)
            )
            
            for doc, score in primary_results:
                content = doc.page_content
                if content not in seen_content:
                    seen_content.add(content)
                    all_results.append({
                        'content': content,
                        'metadata': doc.metadata,
                        'score': float(score),
                        'source': 'primary',
                        'query_variant': search_query
                    })
            
            # Also get results from domain model (with lower weight)
            domain_results = self.domain_vs.similarity_search_with_score(
                search_query,
                k=k_initial // (len(queries_to_search) * 2)
            )
            
            for doc, score in domain_results:
                content = doc.page_content
                if content not in seen_content:
                    seen_content.add(content)
                    all_results.append({
                        'content': content,
                        'metadata': doc.metadata,
                        'score': float(score) * (1 - alpha),  # Lower weight for domain results
                        'source': 'domain',
                        'query_variant': search_query
                    })
        
        retrieval_time = time.time() - start_time
        
        # Sort by initial score
        all_results.sort(key=lambda x: x['score'], reverse=True)
        
        # Keep top candidates for reranking
        unique_results = all_results[:k_initial]
        
        # Apply reranking if enabled
        rerank_time = 0
        if rerank and unique_results:
            rerank_start = time.time()
            
            contents = [r['content'] for r in unique_results]
            rerank_scores = self._batch_rerank(query, contents)
            
            for idx, score in enumerate(rerank_scores):
                unique_results[idx]['rerank_score'] = score
                # Combine initial retrieval score with rerank score
                # Higher rerank_weight = more emphasis on semantic similarity
                unique_results[idx]['final_score'] = (
                    (1 - rerank_weight) * unique_results[idx]['score'] +
                    rerank_weight * score
                )
            
            # Filter out very low reranked results (likely irrelevant)
            min_rerank_threshold = 0.1  # Adaptive threshold
            unique_results = [
                r for r in unique_results 
                if r.get('rerank_score', 0) > min_rerank_threshold
            ]
            
            # Sort by final score
            unique_results.sort(key=lambda x: x.get('final_score', x['score']), reverse=True)
            rerank_time = time.time() - rerank_start
        
        # Apply content-based filtering and boosting
        unique_results = self._filter_and_boost_by_content_type(unique_results, query)
        
        # Return top k results
        final_results = unique_results[:k]
        
        # Update analytics
        if self.config['retrieval'].get('enable_analytics', True):
            self._update_analytics(
                query=query,
                num_results=len(final_results),
                retrieval_time=retrieval_time,
                rerank_time=rerank_time,
                results=final_results
            )
        
        return final_results
    
    def retrieve_with_context(
        self, 
        query: str, 
        k: int = 5,
        parent_child_map: Optional[Dict[str, List[str]]] = None,
        **search_kwargs
    ) -> List[Dict[str, Any]]:
        """
        Retrieve chunks with surrounding context (parent/sibling chunks).
        This provides better context for RAG systems by including related chunks.
        
        Args:
            query: Search query
            k: Number of primary results to retrieve
            parent_child_map: Optional parent-child mapping (will load from disk if None)
            **search_kwargs: Additional arguments for hybrid_search
        
        Returns:
            List of results with added 'context_chunks' field containing sibling IDs
        """
        # Get initial results
        results = self.hybrid_search(query, k=k, **search_kwargs)
        
        # Load parent-child mapping if not provided
        if parent_child_map is None and hasattr(self, 'output_dir'):
            mapping_path = os.path.join(self.output_dir, 'parent_child_mapping.json')
            if os.path.exists(mapping_path):
                with open(mapping_path, 'r') as f:
                    parent_child_map = json.load(f)
        
        if not parent_child_map:
            logger.warning("Parent-child mapping not available. Returning results without context.")
            return results
        
        # Enhance results with context information
        enhanced_results = []
        for result in results:
            # Get parent ID from metadata
            parent_id = result['metadata'].get('parent_id') or result['metadata'].get('source_id')
            
            if parent_id and parent_id in parent_child_map:
                # Get all sibling chunks
                siblings = parent_child_map[parent_id]
                result['context_chunks'] = siblings
                result['has_context'] = True
                result['num_siblings'] = len(siblings)
            else:
                result['context_chunks'] = []
                result['has_context'] = False
                result['num_siblings'] = 0
            
            enhanced_results.append(result)
        
        return enhanced_results
    
    def hierarchical_search(
        self,
        query: str,
        k: int = 5,
        use_parent_child: bool = True,
        **search_kwargs
    ) -> List[Dict[str, Any]]:
        """
        Hierarchical retrieval: First get large chunks, then expand with children.
        This provides better context by retrieving sections AND their detailed content.
        
        Args:
            query: Search query
            k: Number of parent chunks to retrieve
            use_parent_child: Whether to expand with child chunks
            **search_kwargs: Additional arguments for hybrid_search
        
        Returns:
            List of results with hierarchical context
        """
        # Stage 1: Retrieve large chunks (sections)
        logger.info(f"Hierarchical search - Stage 1: Retrieving {k} large-grain chunks")
        
        # Modify search to prefer large chunks
        large_results = self.hybrid_search(
            query=query,
            k=k * 2,  # Get more candidates
            **search_kwargs
        )
        
        # Filter to prioritize larger chunks
        large_chunks = [r for r in large_results if r['metadata'].get('granularity') == 'large']
        medium_chunks = [r for r in large_results if r['metadata'].get('granularity') == 'medium']
        small_chunks = [r for r in large_results if r['metadata'].get('granularity') == 'small']
        
        # Take best from each granularity
        selected_parents = (large_chunks[:max(k//2, 2)] + 
                          medium_chunks[:max(k//3, 1)] + 
                          small_chunks[:max(k//6, 1)])[:k]
        
        if not use_parent_child or not hasattr(self, 'output_dir'):
            return selected_parents
        
        # Stage 2: Expand with child chunks
        logger.info("Hierarchical search - Stage 2: Expanding with child chunks")
        
        # Load parent-child mapping
        mapping_path = os.path.join(self.output_dir, 'parent_child_mapping.json')
        if not os.path.exists(mapping_path):
            logger.warning("Parent-child mapping not found. Returning parent chunks only.")
            return selected_parents
        
        with open(mapping_path, 'r') as f:
            parent_child_map = json.load(f)
        
        # For each parent, find and rank its children
        hierarchical_results = []
        for parent in selected_parents:
            parent_id = parent['metadata'].get('chunk_id')
            
            # Find children of this chunk
            children = []
            if parent_id and parent_id in parent_child_map:
                child_ids = parent_child_map[parent_id]
                
                # Retrieve child chunks and rank them
                for child_id in child_ids:
                    # Try to find child in all_results
                    child_match = [r for r in large_results if r['metadata'].get('chunk_id') == child_id]
                    if child_match:
                        children.append(child_match[0])
            
            # Add parent with its top children
            result_entry = {
                **parent,
                'children': children[:2],  # Top 2 children
                'has_children': len(children) > 0,
                'num_children': len(children)
            }
            hierarchical_results.append(result_entry)
        
        return hierarchical_results
    
    def _detect_section_type(self, content: str, metadata: Dict[str, Any]) -> str:
        """
        Detect section type using robust, domain-agnostic patterns.
        
        Returns: 'front_matter', 'overview', 'technical', 'reference', or 'unknown'
        """
        content_lower = content.lower()
        first_500 = content_lower[:500]
        page = metadata.get('page', 0)
        
        # 1. FRONT MATTER detection (prefaces, acknowledgments, etc.)
        front_matter_patterns = [
            r'\b(?:preface|foreword|acknowledgment|dedication)\b',
            r'\b(?:table of contents|list of (?:figures|tables))\b',
            r'\b(?:about (?:the )?(?:author|editor|book|this (?:book|edition)))\b',
            r'\b(?:who (?:this|should) (?:book|read))\b',
            r'\b(?:target audience|intended (?:audience|readers?))\b',
            r'\b(?:how to (?:use|read) this book)\b',
            r'\b(?:conventions used in this book)\b',
            r'\b(?:copyright|publisher|isbn|edition)\b',
        ]
        if any(re.search(p, first_500) for p in front_matter_patterns):
            return 'front_matter'
        
        # Check page number for front matter (early pages without technical content)
        if isinstance(page, (int, float)) and page < 20:
            if not self._has_technical_content(content):
                # Additional check: roman numerals often used in front matter
                if re.search(r'\b[ivxlcdm]+\b', first_500):
                    return 'front_matter'
                # Check for common front matter language
                if any(phrase in first_500 for phrase in ['you will learn', 'this book covers', 'readers will']):
                    return 'front_matter'
        
        # 2. OVERVIEW/SUMMARY detection
        overview_patterns = [
            r'^\s*(?:chapter |section )?(?:overview|summary|introduction)\s*$',
            r'\b(?:in this (?:chapter|section)(?:,)? (?:we|you) will)\b',
            r'\b(?:this chapter (?:covers|discusses|introduces|explores))\b',
            r'\b(?:key (?:concepts|topics|points|takeaways))\b',
            r'\b(?:what you(?:\'ll| will) learn)\b',
            r'\b(?:objectives?|learning goals?)\b',
        ]
        # Check if these patterns appear near the beginning
        if any(re.search(p, first_500, re.MULTILINE | re.IGNORECASE) for p in overview_patterns):
            return 'overview'
        
        # 3. REFERENCE section detection
        reference_patterns = [
            r'^\s*(?:references?|bibliography|works cited)\s*$',
            r'^\s*(?:index|glossary|appendix)\s*$',
            r'\[\d+\]\s+[A-Z][a-z]+.*\d{4}',  # Citation format [1] Author... 2020
            r'^\s*[A-Z][a-z]+,\s+[A-Z]\.\s+.*\d{4}\.',  # Author, A. ... 2020.
        ]
        if any(re.search(p, content, re.MULTILINE) for p in reference_patterns):
            # Additional confirmation: high density of years and authors
            year_matches = len(re.findall(r'\b(?:19|20)\d{2}\b', content))
            if year_matches > 10:  # Many years mentioned
                return 'reference'
        
        # Check page number for appendix/references (late pages)
        if isinstance(page, (int, float)) and page > 300:
            if re.search(r'\b(?:reference|bibliography|appendix)\b', first_500):
                return 'reference'
        
        # 4. TECHNICAL content detection
        if self._has_technical_content(content):
            return 'technical'
        
        return 'unknown'
    
    def _has_technical_content(self, content: str) -> bool:
        """
        Check if content contains technical/detailed information using robust patterns.
        Domain-agnostic approach based on structural and linguistic features.
        """
        # Sample from beginning and middle of content
        sample_size = min(1500, len(content))
        content_sample = content[:sample_size]
        content_lower = content_sample.lower()
        
        technical_score = 0
        
        # 1. Mathematical/formal notation (domain-agnostic)
        math_patterns = [
            r'\$[^$]+\$',                    # LaTeX inline math
            r'\$\$[^$]+\$\$',                # LaTeX display math
            r'\\[a-z]+\{',                   # LaTeX commands
            r'\b[a-z]\s*=\s*[0-9]',          # Variable assignments
            r'\b(?:equation|formula|theorem|lemma|proof|corollary)\b',
            r'[∀∃∈∉⊂⊆∪∩∧∨¬→↔≡≠≤≥∑∏∫]',  # Mathematical symbols
        ]
        technical_score += sum(1 for p in math_patterns if re.search(p, content_sample))
        
        # 2. Code-like structures (language-agnostic)
        code_patterns = [
            r'```[\s\S]*?```',               # Code blocks
            r'(?:def|class|function|import|return|if|for|while)\s+\w+',
            r'\w+\([^)]*\)\s*{',             # Function definitions
            r'^\s*[a-z_]\w*\s*=\s*',         # Variable assignments at line start
        ]
        technical_score += sum(1 for p in code_patterns if re.search(p, content_sample, re.MULTILINE))
        
        # 3. Structured content indicators
        structure_patterns = [
            r'(?:Figure|Table|Listing|Algorithm|Equation)\s+\d+',  # References to figures/tables
            r'(?:Step|Phase|Stage)\s+\d+',                         # Procedural steps
            r'^\s*\d+\.\s+',                                        # Numbered lists
            r'^\s*[a-z]\)\s+',                                      # Lettered lists
        ]
        technical_score += sum(1 for p in structure_patterns if re.search(p, content_sample, re.MULTILINE))
        
        # 4. Citation patterns (academic/technical)
        citation_patterns = [
            r'\[\d+\]',                      # [1], [23]
            r'\([A-Z][a-z]+\s+et\s+al\.,\s+\d{4}\)',  # (Smith et al., 2020)
            r'\b(?:ibid|op\.\s*cit|cf\.|viz\.)\b',
        ]
        technical_score += sum(1 for p in citation_patterns if re.search(p, content_sample))
        
        # 5. Formal writing markers
        formal_patterns = [
            r'\b(?:furthermore|moreover|consequently|therefore|thus|hence|whereby)\b',
            r'\b(?:denote|define|assume|given|suppose|consider|let)\b',
            r'\b(?:observe|note that|recall that|as shown|as described)\b',
        ]
        formal_count = sum(1 for p in formal_patterns if re.search(p, content_lower))
        technical_score += min(formal_count, 3)  # Cap at 3
        
        # 6. Specialized punctuation density
        specialized_chars = len(re.findall(r'[≈≠≤≥±×÷∂∫∑∏√∞°•→←↔]', content_sample))
        if specialized_chars > 2:
            technical_score += 2
        
        # Technical if score >= 3
        return technical_score >= 3
    
    def _calculate_content_depth(self, content: str, metadata: Dict[str, Any]) -> float:
        """
        Calculate content depth score (0-10) based on information density.
        Uses domain-agnostic linguistic and structural features.
        Higher scores indicate more detailed, substantive content.
        """
        score = 0.0
        content_lower = content.lower()
        
        # 1. Mathematical/formal content (+0 to +3)
        math_score = 0
        if re.search(r'(?:\$[^$]+\$|\\[a-z]+\{)', content[:500]):
            math_score += 1.5
        if re.search(r'(?:equation|formula|theorem|proof|lemma)', content_lower):
            math_score += 1.5
        score += min(math_score, 3)
        
        # 2. Code/algorithmic content (+0 to +3)
        code_score = 0
        if re.search(r'```|(?:def |class |function\()', content[:500]):
            code_score += 1.5
        if re.search(r'(?:algorithm|implementation|pseudocode)', content_lower):
            code_score += 1.5
        score += min(code_score, 3)
        
        # 3. Structured content indicators (+0 to +2)
        if re.search(r'(?:Figure|Table|Listing|Algorithm)\s+\d+', content):
            score += 1
        if re.search(r'(?:Step \d+|Phase \d+|\d+\.|•)', content):
            score += 1
        score = min(score, 8)
        
        # 4. Content organization (+0 to +1)
        paragraphs = content.split('\n\n')
        if len(paragraphs) >= 3:
            score += 1
        
        # 5. Lexical diversity (+0 to +1)
        words = [w.lower() for w in re.findall(r'\b\w+\b', content) if len(w) > 3]
        if words:
            unique_ratio = len(set(words)) / len(words)
            if unique_ratio > 0.5:  # High diversity
                score += 1
        
        # 6. Average sentence length (longer = more complex) (+0 to +1)
        sentences = re.split(r'[.!?]+', content)
        sentences = [s.strip() for s in sentences if s.strip()]
        if sentences:
            avg_length = sum(len(s.split()) for s in sentences) / len(sentences)
            if avg_length > 20:  # Complex sentences
                score += 1
        
        # PENALTIES: Reduce score for low-information content
        
        # Penalize intro/meta markers (-0 to -3)
        intro_patterns = [
            r'\b(?:this (?:book|chapter|paper|section) (?:is|will|discusses))\b',
            r'\b(?:you will learn|we will (?:discuss|explore|examine))\b',
            r'\b(?:introduction to|overview of|brief (?:explanation|description))\b',
            r'\b(?:who this (?:book|chapter) is for|target audience)\b',
            r'\b(?:prerequisites|prior knowledge|what you should know)\b',
        ]
        intro_penalty = sum(1 for p in intro_patterns if re.search(p, content_lower[:400]))
        score -= min(intro_penalty, 3)
        
        # Penalize bullet-list-heavy content (-0 to -2)
        lines = content.split('\n')
        bullet_lines = sum(1 for line in lines 
                          if re.match(r'^\s*[•\-*·◦→]\s+', line))
        if lines and bullet_lines / len(lines) > 0.5:
            score -= 2
        
        # Penalize very short content (-0 to -2)
        word_count = len(content.split())
        if word_count < 50:
            score -= 2
        elif word_count < 100:
            score -= 1
        
        # Penalize low alphabetic ratio (-0 to -1)
        if content:
            alpha_ratio = sum(1 for c in content if c.isalpha()) / len(content)
            if alpha_ratio < 0.5:
                score -= 1
        
        return max(0, min(10, score))
    
    def _check_if_explains(self, query: str, content: str) -> bool:
        """
        Check if content actually explains the query topic vs just mentioning it.
        Uses robust, domain-agnostic linguistic patterns.
        """
        # Extract key terms from query using robust stopwords
        query_lower = query.lower()
        query_words = re.findall(r'\b\w+\b', query_lower)
        key_terms = [word for word in query_words if word not in STOPWORDS and len(word) > 3]
        
        if not key_terms:
            return False
        
        content_lower = content.lower()
        
        # Check if key terms are present
        terms_found = sum(1 for term in key_terms if term in content_lower)
        if terms_found == 0:
            return False
        
        # DON'T count as "explaining" if terms appear mainly in bullet lists
        lines = content.split('\n')
        bullet_lines = [line for line in lines 
                       if re.match(r'^\s*[•\-*·◦→➤▪▸]\s+', line)]
        bullet_text = ' '.join(bullet_lines).lower()
        
        # Calculate what % of mentions are in bullets
        if bullet_text:
            mentions_in_bullets = sum(1 for term in key_terms if term in bullet_text)
            total_mentions = sum(1 for term in key_terms if term in content_lower)
            
            if total_mentions > 0 and mentions_in_bullets / total_mentions > 0.7:
                return False
        
        # Look for robust explanation patterns
        explanation_patterns = [
            # Definitional patterns
            r'\b(?:is|are|means?|represents?|denotes?)\s+(?:a|an|the)?\s*\w+',
            r'\b(?:defined as|refers to|known as|called)\b',
            r'\b(?:consists? of|comprises?|made up of|composed of)\b',
            
            # Functional/operational patterns  
            r'\b(?:works? by|functions? by|operates? by|uses?)\b',
            r'\b(?:allows?|enables?|provides?|performs?)\b',
            
            # Procedural patterns
            r'\b(?:first|second|third|next|then|finally|lastly)\b',
            r'\b(?:step\s+\d+|stage\s+\d+|phase\s+\d+)\b',
            
            # Mathematical/formal patterns
            r'(?:formula|equation|expression):\s*\w+',
            r'\b(?:where|let|given that|assuming)\s+\w+\s+(?:is|be|represents?)\b',
            r'\b(?:calculate|compute|derive|obtain)\b',
            
            # Exemplification patterns
            r'\b(?:for (?:example|instance)|such as|e\.g\.|i\.e\.|namely)\b',
            r'\b(?:consider|suppose|imagine|take)\b',
            
            # Elaboration patterns
            r'\b(?:specifically|in particular|more precisely|that is)\b',
            r'\b(?:in other words|to put it (?:simply|differently))\b',
            
            # Causal/explanatory patterns
            r'\b(?:because|since|due to|owing to|as a result)\b',
            r'\b(?:therefore|thus|hence|consequently|accordingly)\b',
        ]
        
        # Count pattern matches
        pattern_matches = sum(1 for p in explanation_patterns 
                            if re.search(p, content_lower))
        
        # Need at least 2 explanation patterns for substantial explanatory content
        # OR need at least 3 if content is long
        word_count = len(content.split())
        threshold = 3 if word_count > 300 else 2
        
        return pattern_matches >= threshold
    
    def _is_topic_in_heading_context(self, query: str, content: str) -> bool:
        """
        Check if query topic appears in heading/title context.
        Indicates the chunk is from a section DEDICATED to the topic.
        Uses robust extraction of key terms.
        """
        query_lower = query.lower()
        query_words = re.findall(r'\b\w+\b', query_lower)
        key_terms = [word for word in query_words if word not in STOPWORDS and len(word) > 3]
        
        if not key_terms:
            return False
        
        # Extract heading candidates from multiple positions
        heading_candidates = []
        
        # 1. First 200 characters (very likely heading)
        heading_candidates.append(content[:200].lower())
        
        # 2. First paragraph (often contains section title)
        if '\n\n' in content:
            first_para = content.split('\n\n')[0].lower()
            heading_candidates.append(first_para)
        
        # 3. Lines that look like headings (short, capitalized, no punctuation)
        lines = content.split('\n')[:5]  # First 5 lines
        for line in lines:
            line_clean = line.strip()
            # Heuristic: headings are typically short (< 100 chars) and may be all caps or title case
            if len(line_clean) < 100 and len(line_clean) > 5:
                # Check if it's likely a heading (few punctuation marks)
                punct_count = sum(1 for c in line_clean if c in '.,;:')
                if punct_count <= 1:
                    heading_candidates.append(line_clean.lower())
        
        # 4. Text before first period (might be title)
        if '.' in content[:300]:
            before_period = content[:content.find('.')].lower()
            if len(before_period) < 150:
                heading_candidates.append(before_period)
        
        # Check term matches in heading candidates
        best_match_ratio = 0
        for candidate in heading_candidates:
            if not candidate:
                continue
            matches = sum(1 for term in key_terms if term in candidate)
            match_ratio = matches / len(key_terms)
            best_match_ratio = max(best_match_ratio, match_ratio)
        
        # Consider it in heading context if 60%+ of key terms appear in any heading candidate
        return best_match_ratio >= 0.6
    
    def _estimate_document_position(self, metadata: Dict[str, Any]) -> str:
        """
        Estimate if chunk is from intro/main/conclusion based on page number.
        Main content is typically in middle 30-85% of document.
        """
        page = metadata.get('page', 0)
        filename = metadata.get('filename', '')
        
        # For books (typically 200-400 pages)
        if 'pdf' in filename.lower():
            if isinstance(page, (int, float)):
                if page < 25:
                    return 'intro'
                elif page > 350:
                    return 'end'
                else:
                    return 'main'
        
        # For papers (typically 10-30 pages)
        if any(x in filename.lower() for x in ['arxiv', '202', 'v2', 'v3']):
            if isinstance(page, (int, float)):
                if page < 2:
                    return 'intro'
                elif page > 20:
                    return 'end'
                else:
                    return 'main'
        
        return 'unknown'
    
    def _is_dedicated_section(self, query: str, content: str) -> bool:
        """
        Check if this chunk is from a section DEDICATED to the query topic.
        Uses robust term extraction and distribution analysis.
        
        Indicators:
        - Terms appear in multiple paragraphs (not just mentioned once)
        - Terms appear in first paragraph (likely section title/intro)
        - High term density throughout content
        """
        query_lower = query.lower()
        query_words = re.findall(r'\b\w+\b', query_lower)
        key_terms = [word for word in query_words if word not in STOPWORDS and len(word) > 3]
        
        if not key_terms:
            return False
        
        content_lower = content.lower()
        
        # Quick check: do ANY terms appear?
        if not any(term in content_lower for term in key_terms):
            return False
        
        # Split into paragraphs
        paragraphs = [p.strip() for p in content.split('\n\n') if p.strip()]
        
        if len(paragraphs) < 2:
            # For single-paragraph content, check term density
            words = re.findall(r'\b\w+\b', content_lower)
            if not words:
                return False
            term_mentions = sum(content_lower.count(term) for term in key_terms)
            density = term_mentions / len(words)
            return density > 0.02  # At least 2% of words are query terms
        
        # Count paragraphs containing query terms
        paras_with_terms = sum(1 for p in paragraphs 
                              if any(term in p.lower() for term in key_terms))
        
        if paras_with_terms == 0:
            return False
        
        # Calculate coverage (what % of paragraphs mention the terms)
        coverage = paras_with_terms / len(paragraphs)
        
        # Check if terms are in first paragraph (indicates section title/intro)
        in_first_para = any(term in paragraphs[0].lower() for term in key_terms)
        
        # Check term repetition (how many times terms appear overall)
        total_term_mentions = sum(content_lower.count(term) for term in key_terms)
        
        # Dedicated if:
        # - High coverage (40%+ of paragraphs mention terms), OR
        # - In first paragraph AND moderate coverage (25%+), OR  
        # - Many term repetitions (10+ mentions) AND decent coverage (30%+)
        return (coverage > 0.4 or 
                (in_first_para and coverage > 0.25) or
                (total_term_mentions >= 10 and coverage > 0.3))
    
    def _filter_and_boost_by_content_type(self, results: List[Dict[str, Any]], query: str) -> List[Dict[str, Any]]:
        """
        Filter out low-quality content and boost technical content.
        """
        filtered_results = []
        
        for result in results:
            content = result['content']
            metadata = result['metadata']
            
            # Detect section type if not already present
            if 'section_type' not in metadata:
                metadata['section_type'] = self._detect_section_type(content, metadata)
            
            # Calculate content depth if not already present
            if 'content_depth' not in metadata:
                metadata['content_depth'] = self._calculate_content_depth(content, metadata)
            
            # Check if content explains vs just mentions
            explains_topic = self._check_if_explains(query, content)
            metadata['explains_topic'] = explains_topic
            
            # NEW: Check if topic is in heading/title context
            topic_in_heading = self._is_topic_in_heading_context(query, content)
            metadata['topic_in_heading'] = topic_in_heading
            
            # NEW: Estimate document position
            doc_position = self._estimate_document_position(metadata)
            metadata['doc_position'] = doc_position
            
            # NEW: Check if dedicated section
            is_dedicated = self._is_dedicated_section(query, content)
            metadata['is_dedicated_section'] = is_dedicated
            
            # SMART FILTERING:
            # 1. Aggressive filter for front matter that just lists topics
            if (metadata['section_type'] == 'front_matter' and 
                metadata['content_depth'] < 3.0 and 
                not explains_topic and
                not is_dedicated):
                continue
            
            # 2. Filter out reference sections
            if metadata['section_type'] == 'reference':
                continue
            
            # 3. For explanation queries, prefer content that explains (but don't filter too hard)
            # We'll use boosting instead of filtering for this
            
            # Calculate boosted score
            base_score = result.get('final_score', result.get('rerank_score', result['score']))
            boost = 1.0
            
            # MAJOR BOOST: Topic in heading context (this is a dedicated section!)
            if topic_in_heading:
                boost *= 2.5  # 2.5x boost!
            
            # MAJOR BOOST: Dedicated section (terms throughout)
            if is_dedicated:
                boost *= 2.0  # 2x boost!
            
            # MODERATE BOOST: From main content (not intro/conclusion)
            if doc_position == 'main':
                boost *= 1.3
            elif doc_position == 'intro':
                boost *= 0.7  # Penalize intro
            elif doc_position == 'end':
                boost *= 0.8  # Penalize appendix/references
            
            # Boost for technical content
            if metadata['section_type'] == 'technical':
                boost *= 1.3
            
            # Boost for content depth
            depth_score = metadata.get('content_depth', 0)
            boost *= (1 + depth_score / 20)  # Up to 50% boost for depth=10
            
            # Boost if content explains (not just mentions)
            if explains_topic:
                boost *= 1.4
            
            # Penalize overviews (but not as much if they're dedicated sections)
            if metadata['section_type'] == 'overview' and not is_dedicated:
                boost *= 0.7
            
            # Boost by granularity for explanation queries
            if 'explain' in query.lower() or 'how' in query.lower() or 'what' in query.lower():
                if metadata.get('granularity') == 'large':
                    boost *= 1.2
                elif metadata.get('granularity') == 'medium':
                    boost *= 1.1
            
            result['final_score'] = base_score * boost
            result['boost_factor'] = boost
            filtered_results.append(result)
        
        # Sort by boosted score
        filtered_results.sort(key=lambda x: x['final_score'], reverse=True)
        
        return filtered_results
    
    def _update_analytics(
        self,
        query: str,
        num_results: int,
        retrieval_time: float,
        rerank_time: float,
        results: List[Dict[str, Any]]
    ):
        """Update analytics tracking with query results."""
        # Count granularities in results
        granularity_counts = {'large': 0, 'medium': 0, 'small': 0, 'unknown': 0}
        for result in results:
            granularity = result['metadata'].get('granularity', 'unknown')
            if granularity in granularity_counts:
                granularity_counts[granularity] += 1
            else:
                granularity_counts['unknown'] += 1
        
        # Extract scores
        scores = [r.get('final_score', r.get('score', 0)) for r in results]
        
        # Create query record
        query_record = {
            'timestamp': datetime.now().isoformat(),
            'query': query,
            'num_results': num_results,
            'retrieval_time': retrieval_time,
            'rerank_time': rerank_time,
            'total_time': retrieval_time + rerank_time,
            'granularity_distribution': granularity_counts,
            'scores': {
                'min': min(scores) if scores else 0,
                'max': max(scores) if scores else 0,
                'avg': sum(scores) / len(scores) if scores else 0
            },
            'top_sources': [r['metadata'].get('source', 'unknown') for r in results[:3]]
        }
        
        # Update analytics
        self.analytics['queries'].append(query_record)
        self.analytics['retrieval_stats']['total_queries'] += 1
        
        # Update running averages
        n = self.analytics['retrieval_stats']['total_queries']
        old_avg_retrieval = self.analytics['retrieval_stats']['avg_retrieval_time']
        old_avg_rerank = self.analytics['retrieval_stats']['avg_rerank_time']
        
        self.analytics['retrieval_stats']['avg_retrieval_time'] = (
            (old_avg_retrieval * (n - 1) + retrieval_time) / n
        )
        self.analytics['retrieval_stats']['avg_rerank_time'] = (
            (old_avg_rerank * (n - 1) + rerank_time) / n
        )
        
        # Update granularity usage
        for gran, count in granularity_counts.items():
            if gran in self.analytics['retrieval_stats']['granularity_usage']:
                self.analytics['retrieval_stats']['granularity_usage'][gran] += count
        
        # Track scores
        if scores:
            self.analytics['retrieval_stats']['avg_scores'].append(sum(scores) / len(scores))
    
    def _track_query_analytics(self, query: str, results: List[Dict], 
                               retrieval_time: float, rerank_time: float,
                               total_time: float, k: int, alpha: float, reranked: bool):
        """Track query analytics for performance analysis."""
        # Count granularities in results
        granularity_counts = {'large': 0, 'medium': 0, 'small': 0, 'unknown': 0}
        for result in results:
            granularity = result['metadata'].get('granularity', 'unknown')
            if granularity in granularity_counts:
                granularity_counts[granularity] += 1
        
        # Extract scores
        scores = [r.get('final_score', r.get('score', 0)) for r in results]
        
        # Create query record
        query_record = {
            'timestamp': datetime.now().isoformat(),
            'query': query,
            'k': k,
            'num_results': len(results),
            'alpha': alpha,
            'reranked': reranked,
            'retrieval_time': retrieval_time,
            'rerank_time': rerank_time,
            'total_time': total_time,
            'granularity_distribution': granularity_counts,
            'scores': {
                'min': min(scores) if scores else 0,
                'max': max(scores) if scores else 0,
                'avg': sum(scores) / len(scores) if scores else 0
            },
            'top_sources': [r['metadata'].get('filename', 'unknown') for r in results[:3]]
        }
        
        # Update analytics
        self.analytics['queries'].append(query_record)
        self.analytics['retrieval_stats']['total_queries'] += 1
        
        # Update running averages
        n = self.analytics['retrieval_stats']['total_queries']
        old_avg_retrieval = self.analytics['retrieval_stats']['avg_retrieval_time']
        old_avg_rerank = self.analytics['retrieval_stats']['avg_rerank_time']
        
        self.analytics['retrieval_stats']['avg_retrieval_time'] = (
            (old_avg_retrieval * (n - 1) + retrieval_time) / n
        )
        self.analytics['retrieval_stats']['avg_rerank_time'] = (
            (old_avg_rerank * (n - 1) + rerank_time) / n
        )
        
        # Update granularity usage
        for gran, count in granularity_counts.items():
            if gran in self.analytics['retrieval_stats']['granularity_usage']:
                self.analytics['retrieval_stats']['granularity_usage'][gran] += count
        
        # Track scores
        if scores:
            self.analytics['retrieval_stats']['avg_scores'].append(sum(scores) / len(scores))
    
    def save_analytics(self, output_path: str):
        """Save analytics to JSON file."""
        os.makedirs(os.path.dirname(output_path), exist_ok=True)
        with open(output_path, 'w') as f:
            json.dump(self.analytics, f, indent=2, default=str)
        logger.info(f"Analytics saved to {output_path}")
    
    def print_analytics_summary(self):
        """Print a summary of analytics."""
        stats = self.analytics['retrieval_stats']
        print("\n" + "="*60)
        print("RETRIEVAL ANALYTICS SUMMARY")
        print("="*60)
        print(f"Total queries: {stats['total_queries']}")
        print(f"Avg retrieval time: {stats['avg_retrieval_time']:.4f}s")
        print(f"Avg rerank time: {stats['avg_rerank_time']:.4f}s")
        print(f"\nGranularity usage:")
        for gran, count in stats['granularity_usage'].items():
            print(f"  {gran}: {count}")
        if stats['avg_scores']:
            print(f"\nAverage score across queries: {sum(stats['avg_scores'])/len(stats['avg_scores']):.4f}")
        print("="*60 + "\n")


def main():
    """Main function to demonstrate usage."""
    import argparse
    
    parser = argparse.ArgumentParser(description="Document embedding and indexing script with incremental indexing support")
    parser.add_argument(
        '--chunks_dir',
        type=str,
        default='data/processed/chunks',
        help='Directory containing processed chunks'
    )
    parser.add_argument(
        '--output_dir',
        type=str,
        default='data/vector_stores',
        help='Output directory for vector stores'
    )
    parser.add_argument(
        '--device',
        type=str,
        choices=['cuda', 'cpu'],
        default=None,
        help='Device to use for embeddings'
    )
    parser.add_argument(
        '--config',
        type=str,
        default='config.yaml',
        help='Path to configuration file'
    )
    parser.add_argument(
        '--alpha',
        type=float,
        default=None,
        help='Weight for primary vs domain search (overrides config)'
    )
    parser.add_argument(
        '--no-rerank',
        action='store_true',
        help='Disable reranking'
    )
    parser.add_argument(
        '--hierarchical',
        action='store_true',
        help='Enable hierarchical chunking structure with hierarchy levels'
    )
    parser.add_argument(
        '--incremental',
        action='store_true',
        help='Add chunks incrementally to existing vector stores instead of creating new ones'
    )
    parser.add_argument(
        '--test-search',
        action='store_true',
        help='Run a test search after creating/updating vector stores'
    )
    parser.add_argument(
        '--batch-size',
        type=int,
        default=1000,
        help='Batch size for processing chunks (default: 1000, reduce if memory issues)'
    )
    parser.add_argument(
        '--checkpoint-interval',
        type=int,
        default=10,
        help='Save checkpoint every N batches (default: 10)'
    )
    parser.add_argument(
        '--resume-from-checkpoint',
        action='store_true',
        help='Resume indexing from checkpoint (use if previous run crashed)'
    )
    
    args = parser.parse_args()
    
    # Load config
    config = None
    if os.path.exists(args.config):
        with open(args.config, 'r') as f:
            config = yaml.safe_load(f)
        logger.info(f"Loaded configuration from {args.config}")
    
    # Initialize embedder
    embedder = DocumentEmbedder(device=args.device, config=config)
    
    # Create or update vector stores
    if args.incremental:
        logger.info("Incremental indexing mode enabled")
        embedder.add_chunks_to_vector_stores(args.chunks_dir, args.output_dir, use_hierarchical=args.hierarchical)
    else:
        logger.info("Creating new vector stores")
        embedder.create_vector_stores(
            args.chunks_dir, 
            args.output_dir, 
            use_hierarchical=args.hierarchical,
            batch_size=args.batch_size,
            checkpoint_interval=args.checkpoint_interval
        )
    
    # Example search (if vector stores were created and test search requested)
    if args.test_search:
        try:
            logger.info("\nRunning example search to test the system...")
            
            # Test query
            alpha = args.alpha if args.alpha is not None else None
            rerank = not args.no_rerank
            
            results = embedder.hybrid_search(
                "What are the key challenges in mobile UI interaction?",
                k=5,
                alpha=alpha,
                rerank=rerank
            )
            
            print("\nSearch Results:")
            for idx, result in enumerate(results, 1):
                print(f"\n{idx}. Score: {result.get('final_score', result['score']):.4f}")
                print(f"Content: {result['content'][:200]}...")
                print(f"Source: {result['metadata'].get('source', result['metadata'].get('filename', 'Unknown'))}")
                if 'granularity' in result['metadata']:
                    print(f"Granularity: {result['metadata']['granularity']}")
                if 'hierarchy_level' in result['metadata']:
                    print(f"Hierarchy Level: {result['metadata']['hierarchy_level']}")
            
            # Print analytics summary
            embedder.print_analytics_summary()
            
            # Save analytics
            analytics_dir = config.get('paths', {}).get('analytics', 'data/analytics') if config else 'data/analytics'
            analytics_path = os.path.join(analytics_dir, f'analytics_{datetime.now().strftime("%Y%m%d_%H%M%S")}.json')
            embedder.save_analytics(analytics_path)
        
        except ValueError as e:
            print(f"Search failed: {e}")
    else:
        logger.info("Skipping test search. Use --test-search flag to run a test query.")

if __name__ == "__main__":
    main()
