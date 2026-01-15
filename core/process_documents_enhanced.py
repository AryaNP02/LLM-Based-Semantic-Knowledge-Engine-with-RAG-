#!/usr/bin/env python3
"""
Enhanced Document Processing Pipeline with GPU Acceleration

This script provides an automated batch ingestion pipeline for processing
educational documents (PDFs, DOCX, etc.) with the following features:

1. Comprehensive error handling and logging
2. GPU acceleration for embedding generation and similarity computation
3. Multi-granularity chunking (2048, 512, 128 tokens)
4. Content-aware overlap strategy
5. Duplicate detection and quality filtering
6. Detailed processing statistics and reports

Usage:
    python process_documents_enhanced.py --input_dir "LMA dataset/Books" --output_dir "data/processed"
    python process_documents_enhanced.py --input_dir "LMA dataset/papers" --output_dir "data/processed" --continue
"""

import sys
import os
from pathlib import Path
from datetime import datetime
import json
import argparse
import traceback
from typing import List, Dict, Any, Optional
from collections import defaultdict
import time

# Add project to path
sys.path.insert(0, str(Path(__file__).parent))

from langchain.schema import Document
from langchain_community.document_loaders import (
    PyPDFLoader,
    UnstructuredPDFLoader,
    Docx2txtLoader,
    TextLoader,
    UnstructuredMarkdownLoader,
    UnstructuredPowerPointLoader
)
from loguru import logger

# Try importing GPU-accelerated components
try:
    import torch
    GPU_AVAILABLE = torch.cuda.is_available()
    if GPU_AVAILABLE:
        logger.info(f"GPU detected: {torch.cuda.get_device_name(0)}")
        logger.info(f"CUDA version: {torch.version.cuda}")
except ImportError:
    GPU_AVAILABLE = False
    logger.warning("PyTorch not available - GPU acceleration disabled")

try:
    from langchain_huggingface import HuggingFaceEmbeddings
    EMBEDDINGS_AVAILABLE = True
except ImportError:
    EMBEDDINGS_AVAILABLE = False
    logger.warning("HuggingFace embeddings not available")

from sme.data_preparation.preprocessing import DocumentPreprocessor
from sme.data_preparation.chunking import (
    MultiGranularityChunker, 
    ChunkingConfig,
    validate_chunk_quality,
    filter_low_quality_chunks
)


class ErrorLogger:
    """Comprehensive error tracking and logging."""
    
    def __init__(self, log_dir: Path):
        self.log_dir = log_dir
        self.log_dir.mkdir(parents=True, exist_ok=True)
        
        self.error_log_file = log_dir / f"errors_{datetime.now().strftime('%Y%m%d_%H%M%S')}.jsonl"
        self.success_log_file = log_dir / f"success_{datetime.now().strftime('%Y%m%d_%H%M%S')}.jsonl"
        
        self.errors = []
        self.successes = []
    
    def log_error(self, file_path: str, stage: str, error: Exception, context: Dict[str, Any] = None):
        """Log an error with full context."""
        error_record = {
            'timestamp': datetime.now().isoformat(),
            'file_path': str(file_path),
            'stage': stage,
            'error_type': type(error).__name__,
            'error_message': str(error),
            'traceback': traceback.format_exc(),
            'context': context or {}
        }
        
        self.errors.append(error_record)
        
        # Write to file immediately
        with open(self.error_log_file, 'a') as f:
            f.write(json.dumps(error_record) + '\n')
        
        logger.error(f"Error in {stage} for {file_path}: {error}")
    
    def log_success(self, file_path: str, stats: Dict[str, Any]):
        """Log successful processing."""
        success_record = {
            'timestamp': datetime.now().isoformat(),
            'file_path': str(file_path),
            'stats': stats
        }
        
        self.successes.append(success_record)
        
        with open(self.success_log_file, 'a') as f:
            f.write(json.dumps(success_record) + '\n')
    
    def get_summary(self) -> Dict[str, Any]:
        """Get error summary statistics."""
        error_by_stage = defaultdict(int)
        error_by_type = defaultdict(int)
        
        for error in self.errors:
            error_by_stage[error['stage']] += 1
            error_by_type[error['error_type']] += 1
        
        return {
            'total_errors': len(self.errors),
            'total_successes': len(self.successes),
            'errors_by_stage': dict(error_by_stage),
            'errors_by_type': dict(error_by_type),
            'error_log_file': str(self.error_log_file),
            'success_log_file': str(self.success_log_file)
        }


class DocumentLoader:
    """Robust document loader with fallback strategies."""
    
    SUPPORTED_EXTENSIONS = {
        '.pdf': ['pypdf', 'unstructured'],
        '.docx': ['docx2txt'],
        '.txt': ['text'],
        '.md': ['markdown'],
        '.pptx': ['powerpoint']
    }
    
    def __init__(self, error_logger: ErrorLogger):
        self.error_logger = error_logger
    
    def load_document(self, file_path: Path) -> Optional[List[Document]]:
        """
        Load a document with fallback strategies.
        
        Args:
            file_path: Path to the document
            
        Returns:
            List of Document objects or None if all strategies fail
        """
        extension = file_path.suffix.lower()
        
        if extension not in self.SUPPORTED_EXTENSIONS:
            logger.warning(f"Unsupported file type: {extension} for {file_path}")
            return None
        
        strategies = self.SUPPORTED_EXTENSIONS[extension]
        
        for strategy in strategies:
            try:
                documents = self._load_with_strategy(file_path, strategy)
                if documents and len(documents) > 0:
                    logger.debug(f"Successfully loaded {file_path} with {strategy}")
                    return documents
            except Exception as e:
                logger.debug(f"Failed to load {file_path} with {strategy}: {e}")
                continue
        
        # All strategies failed
        self.error_logger.log_error(
            file_path, 
            "document_loading",
            Exception(f"All loading strategies failed for {extension}"),
            {'attempted_strategies': strategies}
        )
        return None
    
    def _load_with_strategy(self, file_path: Path, strategy: str) -> List[Document]:
        """Load document with a specific strategy."""
        if strategy == 'pypdf':
            loader = PyPDFLoader(str(file_path))
            return loader.load()
        elif strategy == 'unstructured':
            loader = UnstructuredPDFLoader(str(file_path), mode="elements")
            return loader.load()
        elif strategy == 'docx2txt':
            loader = Docx2txtLoader(str(file_path))
            return loader.load()
        elif strategy == 'text':
            loader = TextLoader(str(file_path), encoding='utf-8')
            return loader.load()
        elif strategy == 'markdown':
            loader = UnstructuredMarkdownLoader(str(file_path))
            return loader.load()
        elif strategy == 'powerpoint':
            loader = UnstructuredPowerPointLoader(str(file_path))
            return loader.load()
        else:
            raise ValueError(f"Unknown strategy: {strategy}")


class EnhancedDocumentProcessor:
    """
    Enhanced document processing pipeline with GPU acceleration,
    comprehensive error handling, and detailed statistics.
    """
    
    def __init__(self, 
                 output_dir: Path,
                 use_gpu: bool = True,
                 batch_size: int = 32):
        """
        Initialize the processor.
        
        Args:
            output_dir: Output directory for processed files
            use_gpu: Enable GPU acceleration if available
            batch_size: Batch size for GPU operations
        """
        self.output_dir = Path(output_dir)
        self.use_gpu = use_gpu and GPU_AVAILABLE
        self.batch_size = batch_size
        
        # Create output directories
        self.preprocessed_dir = self.output_dir / "preprocessed"
        self.chunks_dir = self.output_dir / "chunks"
        self.logs_dir = self.output_dir / "logs"
        self.stats_dir = self.output_dir / "stats"
        
        for directory in [self.preprocessed_dir, self.chunks_dir, self.logs_dir, self.stats_dir]:
            directory.mkdir(parents=True, exist_ok=True)
        
        # Setup logging
        log_file = self.logs_dir / f"processing_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"
        logger.add(log_file, rotation="100 MB", retention="10 days", level="DEBUG")
        
        self.error_logger = ErrorLogger(self.logs_dir)
        self.document_loader = DocumentLoader(self.error_logger)
        
        # Initialize components
        self._initialize_components()
        
        # Statistics
        self.stats = {
            'total_files': 0,
            'successful_files': 0,
            'failed_files': 0,
            'total_documents': 0,
            'total_preprocessed': 0,
            'total_chunks': {'large': 0, 'medium': 0, 'small': 0},
            'processing_time': 0,
            'files_processed': []
        }
    
    def _initialize_components(self):
        """Initialize preprocessing and chunking components."""
        logger.info("Initializing components...")
        
        # Initialize embeddings for semantic chunking
        self.embeddings = None
        if EMBEDDINGS_AVAILABLE:
            try:
                device = 'cuda' if self.use_gpu else 'cpu'
                logger.info(f"Initializing embeddings model on {device}...")
                
                self.embeddings = HuggingFaceEmbeddings(
                    model_name='sentence-transformers/all-mpnet-base-v2',
                    model_kwargs={'device': device},
                    encode_kwargs={
                        'batch_size': self.batch_size,
                        'show_progress_bar': True,
                        'normalize_embeddings': True
                    }
                )
                logger.info("Embeddings model initialized successfully")
            except Exception as e:
                logger.warning(f"Failed to initialize embeddings: {e}")
                self.embeddings = None
        
        # Initialize preprocessor with GPU support
        self.preprocessor = DocumentPreprocessor(
            min_content_length=50,
            max_duplicate_similarity=1.0,  # Disable similarity-based deduplication (only use content hash for exact duplicates)
            min_language_confidence=0.6,
            target_language='en',
            use_gpu=self.use_gpu,  # Use GPU if enabled
            batch_size=self.batch_size
        )
        
        logger.info(f"Preprocessor initialized: GPU={'enabled' if self.use_gpu else 'disabled'}")
        
        # Initialize chunker
        chunking_config = ChunkingConfig(
            large_chunk_tokens=2048,
            medium_chunk_tokens=512,
            small_chunk_tokens=128,
            use_semantic_chunking=self.embeddings is not None,
            use_context_aware_overlap=True,
            preserve_sentence_boundaries=True
        )
        
        self.chunker = MultiGranularityChunker(chunking_config, self.embeddings)
        
        logger.info("Components initialized successfully")
    
    def find_documents(self, input_dir: Path, recursive: bool = True) -> List[Path]:
        """
        Find all supported documents in a directory.
        
        Args:
            input_dir: Input directory
            recursive: Search recursively
            
        Returns:
            List of document paths
        """
        input_dir = Path(input_dir)
        documents = []
        
        supported_extensions = set()
        for exts in DocumentLoader.SUPPORTED_EXTENSIONS.keys():
            supported_extensions.add(exts)
        
        if recursive:
            for ext in supported_extensions:
                documents.extend(input_dir.rglob(f"*{ext}"))
        else:
            for ext in supported_extensions:
                documents.extend(input_dir.glob(f"*{ext}"))
        
        logger.info(f"Found {len(documents)} documents in {input_dir}")
        return sorted(documents)
    
    def process_file(self, file_path: Path) -> bool:
        """
        Process a single file through the entire pipeline.
        
        Args:
            file_path: Path to the file
            
        Returns:
            True if successful, False otherwise
        """
        start_time = time.time()
        file_stats = {
            'file_path': str(file_path),
            'file_size': file_path.stat().st_size,
            'start_time': datetime.now().isoformat()
        }
        
        try:
            # Stage 1: Load document
            logger.info(f"Loading: {file_path.name}")
            documents = self.document_loader.load_document(file_path)
            
            if not documents:
                file_stats['status'] = 'failed'
                file_stats['stage'] = 'loading'
                return False
            
            file_stats['original_documents'] = len(documents)
            self.stats['total_documents'] += len(documents)
            
            # Add metadata
            for doc in documents:
                doc.metadata['filename'] = file_path.name
                doc.metadata['file_path'] = str(file_path)
                doc.metadata['file_size'] = file_path.stat().st_size
                doc.metadata['doc_id'] = f"{file_path.stem}_{hash(file_path)}"
            
            # Stage 2: Preprocess documents
            logger.info(f"Preprocessing: {file_path.name}")
            preprocessed_docs = []
            for page_num, doc in enumerate(documents):
                try:
                    processed = self.preprocessor.preprocess_document(doc)
                    if processed:
                        # Create unique doc_id for each preprocessed page to avoid chunk ID collisions
                        processed.metadata['doc_id'] = f"{file_path.stem}_{hash(doc.page_content)}_{page_num}"
                        processed.metadata['page_number'] = page_num
                        preprocessed_docs.append(processed)
                except Exception as e:
                    self.error_logger.log_error(file_path, "preprocessing", e, {'doc_index': page_num})
            
            if not preprocessed_docs:
                file_stats['status'] = 'failed'
                file_stats['stage'] = 'preprocessing'
                logger.warning(f"No documents passed preprocessing for {file_path.name}")
                return False
            
            file_stats['preprocessed_documents'] = len(preprocessed_docs)
            self.stats['total_preprocessed'] += len(preprocessed_docs)
            
            # Save preprocessed content
            base_name = file_path.stem
            for i, doc in enumerate(preprocessed_docs):
                preprocessed_file = self.preprocessed_dir / f"{base_name}_page{i}_preprocessed.txt"
                with open(preprocessed_file, 'w', encoding='utf-8') as f:
                    f.write(doc.page_content)
            
            # Stage 3: Chunk documents
            logger.info(f"Chunking: {file_path.name}")
            chunks_created = {'large': 0, 'medium': 0, 'small': 0}
            chunks_filtered = {'large': 0, 'medium': 0, 'small': 0}
            
            for doc in preprocessed_docs:
                try:
                    chunk_hierarchy = self.chunker.create_hierarchical_chunks(doc)
                    
                    # Filter and save chunks with quality validation
                    for granularity, chunks in chunk_hierarchy.items():
                        # Validate chunk quality
                        valid_chunks, filter_stats = filter_low_quality_chunks(
                            chunks,
                            min_words=10 if granularity == 'small' else 20,
                            min_sentences=1,
                            min_alpha_ratio=0.6
                        )
                        
                        chunks_filtered[granularity] += (len(chunks) - len(valid_chunks))
                        
                        for i, chunk in enumerate(valid_chunks):
                            chunk_id = chunk.metadata.get('chunk_id', f"{base_name}_{granularity}_{i}")
                            chunk_file = self.chunks_dir / f"{chunk_id}.txt"
                            
                            with open(chunk_file, 'w', encoding='utf-8') as f:
                                f.write(chunk.page_content)
                            
                            # Save metadata
                            metadata_file = self.chunks_dir / f"{chunk_id}_metadata.json"
                            with open(metadata_file, 'w', encoding='utf-8') as f:
                                json.dump(chunk.metadata, f, indent=2, default=str)
                        
                        chunks_created[granularity] += len(valid_chunks)
                        self.stats['total_chunks'][granularity] += len(valid_chunks)
                
                except Exception as e:
                    self.error_logger.log_error(file_path, "chunking", e, {'doc_index': preprocessed_docs.index(doc)})
            
            file_stats['chunks_created'] = chunks_created
            file_stats['chunks_filtered'] = chunks_filtered
            file_stats['total_chunks'] = sum(chunks_created.values())
            file_stats['total_filtered'] = sum(chunks_filtered.values())
            
            # Success
            processing_time = time.time() - start_time
            file_stats['processing_time'] = processing_time
            file_stats['status'] = 'success'
            file_stats['end_time'] = datetime.now().isoformat()
            
            self.error_logger.log_success(file_path, file_stats)
            self.stats['files_processed'].append(file_stats)
            
            logger.success(
                f"Completed: {file_path.name} in {processing_time:.2f}s - "
                f"{sum(chunks_created.values())} chunks ({sum(chunks_filtered.values())} filtered)"
            )
            return True
        
        except Exception as e:
            self.error_logger.log_error(file_path, "unknown", e)
            file_stats['status'] = 'failed'
            file_stats['stage'] = 'unknown'
            file_stats['error'] = str(e)
            return False
    
    def process_directory(self, input_dir: Path, continue_on_error: bool = True):
        """
        Process all documents in a directory.
        
        Args:
            input_dir: Input directory
            continue_on_error: Continue processing if individual files fail
        """
        logger.info(f"Starting batch processing of {input_dir}")
        start_time = time.time()
        
        # Find all documents
        documents = self.find_documents(input_dir)
        self.stats['total_files'] = len(documents)
        
        if not documents:
            logger.warning(f"No documents found in {input_dir}")
            return
        
        logger.info(f"Processing {len(documents)} documents...")
        
        # Process each document
        for i, doc_path in enumerate(documents, 1):
            logger.info(f"\n{'='*80}")
            logger.info(f"Processing file {i}/{len(documents)}: {doc_path.name}")
            logger.info(f"{'='*80}")
            
            success = self.process_file(doc_path)
            
            if success:
                self.stats['successful_files'] += 1
            else:
                self.stats['failed_files'] += 1
                if not continue_on_error:
                    logger.error("Stopping due to error (continue_on_error=False)")
                    break
            
            # Periodic progress report
            if i % 10 == 0:
                self._print_progress_report()
        
        # Final statistics
        total_time = time.time() - start_time
        self.stats['processing_time'] = total_time
        
        self._save_final_report()
        self._print_final_report()
    
    def _print_progress_report(self):
        """Print progress report."""
        logger.info("\n" + "="*80)
        logger.info("PROGRESS REPORT")
        logger.info("="*80)
        logger.info(f"Files processed: {self.stats['successful_files']}/{self.stats['total_files']}")
        logger.info(f"Failed files: {self.stats['failed_files']}")
        logger.info(f"Total chunks: {sum(self.stats['total_chunks'].values())}")
        logger.info("="*80 + "\n")
    
    def _print_final_report(self):
        """Print final processing report."""
        logger.info("\n" + "="*80)
        logger.info("FINAL PROCESSING REPORT")
        logger.info("="*80)
        logger.info(f"Total files: {self.stats['total_files']}")
        logger.info(f"Successful: {self.stats['successful_files']}")
        logger.info(f"Failed: {self.stats['failed_files']}")
        logger.info(f"Success rate: {self.stats['successful_files']/max(self.stats['total_files'], 1)*100:.1f}%")
        logger.info(f"\nTotal documents: {self.stats['total_documents']}")
        logger.info(f"After preprocessing: {self.stats['total_preprocessed']}")
        logger.info(f"\nChunks created:")
        logger.info(f"  Large (2048 tokens): {self.stats['total_chunks']['large']}")
        logger.info(f"  Medium (512 tokens): {self.stats['total_chunks']['medium']}")
        logger.info(f"  Small (128 tokens): {self.stats['total_chunks']['small']}")
        logger.info(f"  Total: {sum(self.stats['total_chunks'].values())}")
        logger.info(f"\nTotal processing time: {self.stats['processing_time']:.2f}s")
        logger.info(f"Average per file: {self.stats['processing_time']/max(self.stats['successful_files'], 1):.2f}s")
        logger.info("="*80)
        
        # Error summary
        error_summary = self.error_logger.get_summary()
        if error_summary['total_errors'] > 0:
            logger.info("\nERROR SUMMARY:")
            logger.info(f"Total errors: {error_summary['total_errors']}")
            logger.info("Errors by stage:")
            for stage, count in error_summary['errors_by_stage'].items():
                logger.info(f"  {stage}: {count}")
            logger.info(f"\nDetailed error log: {error_summary['error_log_file']}")
        
        logger.info("="*80 + "\n")
    
    def _save_final_report(self):
        """Save final statistics and report."""
        report_file = self.stats_dir / f"report_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
        
        report = {
            'processing_stats': self.stats,
            'preprocessing_stats': self.preprocessor.get_preprocessing_stats(),
            'error_summary': self.error_logger.get_summary(),
            'gpu_used': self.use_gpu,
            'gpu_available': GPU_AVAILABLE,
            'timestamp': datetime.now().isoformat()
        }
        
        with open(report_file, 'w') as f:
            json.dump(report, f, indent=2, default=str)
        
        logger.info(f"Report saved to: {report_file}")


def main():
    """Main entry point."""
    parser = argparse.ArgumentParser(
        description="Enhanced document processing pipeline with GPU acceleration and hierarchical chunking"
    )
    parser.add_argument(
        '--input_dir',
        type=str,
        required=True,
        help='Input directory containing documents'
    )
    parser.add_argument(
        '--output_dir',
        type=str,
        default='data/processed',
        help='Output directory for processed files'
    )
    parser.add_argument(
        '--no_gpu',
        action='store_true',
        help='Disable GPU acceleration'
    )
    parser.add_argument(
        '--continue',
        dest='continue_on_error',
        action='store_true',
        help='Continue processing if individual files fail'
    )
    parser.add_argument(
        '--batch_size',
        type=int,
        default=32,
        help='Batch size for GPU operations'
    )
    parser.add_argument(
        '--hierarchical',
        action='store_true',
        help='Enable hierarchical chunking with parent-child relationships (recommended for better retrieval)'
    )
    parser.add_argument(
        '--create-index',
        action='store_true',
        help='Automatically create vector stores after processing documents'
    )
    parser.add_argument(
        '--index-output-dir',
        type=str,
        default='data/vector_stores',
        help='Output directory for vector stores (only used with --create-index)'
    )
    
    args = parser.parse_args()
    
    # Initialize processor
    processor = EnhancedDocumentProcessor(
        output_dir=Path(args.output_dir),
        use_gpu=not args.no_gpu,
        batch_size=args.batch_size
    )
    
    # Process directory
    processor.process_directory(
        input_dir=Path(args.input_dir),
        continue_on_error=args.continue_on_error
    )
    
    # Optionally create vector stores immediately after processing
    if args.create_index:
        logger.info("\n" + "="*80)
        logger.info("Creating vector stores from processed chunks...")
        logger.info("="*80)
        
        try:
            from embedding import DocumentEmbedder
            import yaml
            
            # Load config if available
            config = None
            config_path = Path('config.yaml')
            if config_path.exists():
                with open(config_path, 'r') as f:
                    config = yaml.safe_load(f)
            
            # Initialize embedder
            embedder = DocumentEmbedder(
                device='cuda' if not args.no_gpu else 'cpu',
                config=config
            )
            
            # Create vector stores
            chunks_dir = Path(args.output_dir) / 'chunks'
            embedder.create_vector_stores(
                str(chunks_dir),
                args.index_output_dir,
                use_hierarchical=args.hierarchical
            )
            
            logger.success("Vector stores created successfully!")
            
        except Exception as e:
            logger.error(f"Failed to create vector stores: {e}")
            logger.error("You can create them later using: python embedding.py --chunks_dir <chunks_dir> --output_dir <output_dir>")


if __name__ == "__main__":
    main()
