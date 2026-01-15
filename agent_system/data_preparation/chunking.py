"""
Multi-granularity chunking system for hierarchical retrieval.

This module implements chunking at multiple granularities (2048, 512, 128 tokens)
with context-aware overlap strategies and parent-child relationships.
"""

import os
import re
import tiktoken
from typing import List, Dict, Any, Optional, Tuple, Union
from datetime import datetime
from dataclasses import dataclass

from langchain.schema import Document
from langchain.text_splitter import RecursiveCharacterTextSplitter, TokenTextSplitter
from langchain_experimental.text_splitter import SemanticChunker

try:
    from transformers import AutoTokenizer
    TRANSFORMERS_AVAILABLE = True
except ImportError:
    TRANSFORMERS_AVAILABLE = False

try:
    import tiktoken
    TIKTOKEN_AVAILABLE = True
except ImportError:
    TIKTOKEN_AVAILABLE = False


@dataclass
class ChunkingConfig:
    """Configuration for multi-granularity chunking."""
    # Token counts for different granularities
    large_chunk_tokens: int = 2048
    medium_chunk_tokens: int = 512
    small_chunk_tokens: int = 128
    
    # Overlap percentages (0.0 to 1.0)
    large_overlap_pct: float = 0.15  # 15% overlap
    medium_overlap_pct: float = 0.20  # 20% overlap
    small_overlap_pct: float = 0.25   # 25% overlap
    
    # Tokenizer settings
    tokenizer_model: str = "gpt-3.5-turbo"  # For tiktoken
    hf_tokenizer_model: str = "sentence-transformers/all-MiniLM-L6-v2"
    
    # Chunking strategy preferences
    use_semantic_chunking: bool = True
    use_context_aware_overlap: bool = True
    preserve_sentence_boundaries: bool = True
    
    # Quality thresholds
    min_chunk_tokens: int = 20
    max_chunk_tokens: int = 4096


class TokenCounter:
    """Unified token counting interface supporting multiple tokenizers."""
    
    def __init__(self, model_name: str = "gpt-3.5-turbo", fallback_method: str = "whitespace"):
        """
        Initialize token counter.
        
        Args:
            model_name: Tokenizer model name
            fallback_method: Fallback method ("whitespace" or "character")
        """
        self.model_name = model_name
        self.fallback_method = fallback_method
        self.tokenizer = None
        self.tokenizer_type = None
        
        # Try to initialize tiktoken first
        if TIKTOKEN_AVAILABLE:
            try:
                self.tokenizer = tiktoken.encoding_for_model(model_name)
                self.tokenizer_type = "tiktoken"
            except:
                try:
                    self.tokenizer = tiktoken.get_encoding("cl100k_base")
                    self.tokenizer_type = "tiktoken"
                except:
                    pass
        
        # Fall back to HuggingFace tokenizer
        if self.tokenizer is None and TRANSFORMERS_AVAILABLE:
            try:
                self.tokenizer = AutoTokenizer.from_pretrained(
                    "sentence-transformers/all-MiniLM-L6-v2",
                    trust_remote_code=True
                )
                self.tokenizer_type = "transformers"
            except:
                pass
        
        if self.tokenizer is None:
            self.tokenizer_type = "fallback"
    
    def count_tokens(self, text: str) -> int:
        """Count tokens in text using available tokenizer."""
        if not text:
            return 0
        
        if self.tokenizer_type == "tiktoken":
            return len(self.tokenizer.encode(text))
        elif self.tokenizer_type == "transformers":
            return len(self.tokenizer.encode(text, add_special_tokens=False))
        else:
            # Fallback methods
            if self.fallback_method == "whitespace":
                return len(text.split())
            else:  # character-based approximation
                return len(text) // 4  # Rough approximation: 4 chars ≈ 1 token
    
    def truncate_to_tokens(self, text: str, max_tokens: int) -> str:
        """Truncate text to maximum token count."""
        if self.count_tokens(text) <= max_tokens:
            return text
        
        if self.tokenizer_type == "tiktoken":
            tokens = self.tokenizer.encode(text)
            truncated_tokens = tokens[:max_tokens]
            return self.tokenizer.decode(truncated_tokens)
        elif self.tokenizer_type == "transformers":
            tokens = self.tokenizer.encode(text, add_special_tokens=False)
            truncated_tokens = tokens[:max_tokens]
            return self.tokenizer.decode(truncated_tokens, skip_special_tokens=True)
        else:
            # Fallback: split by words or characters
            if self.fallback_method == "whitespace":
                words = text.split()
                return " ".join(words[:max_tokens])
            else:
                chars_per_token = 4
                return text[:max_tokens * chars_per_token]


class ContextAwareOverlapStrategy:
    """Implements context-aware overlap between chunks."""
    
    def __init__(self, token_counter: TokenCounter):
        self.token_counter = token_counter
    
    def find_semantic_boundaries(self, text: str, target_position: int, 
                                window: int = 100) -> int:
        """
        Find the best semantic boundary near target position.
        
        Args:
            text: Full text
            target_position: Target character position
            window: Search window around target position
            
        Returns:
            Best boundary position
        """
        start = max(0, target_position - window)
        end = min(len(text), target_position + window)
        search_area = text[start:end]
        
        # Priority order for boundaries
        boundaries = [
            (r'\n\n', 2),  # Paragraph breaks
            (r'\n', 1),    # Line breaks
            (r'[.!?]\s+', 0),  # Sentence endings
            (r'[,;:]\s+', 0),  # Clause boundaries
            (r'\s+', 0),   # Word boundaries
        ]
        
        best_pos = target_position
        best_score = -1
        
        for pattern, score_boost in boundaries:
            matches = list(re.finditer(pattern, search_area))
            for match in matches:
                # Calculate distance from target
                abs_pos = start + match.end()
                distance = abs(abs_pos - target_position)
                score = score_boost - (distance / window)
                
                if score > best_score:
                    best_score = score
                    best_pos = abs_pos
        
        return best_pos
    
    def create_overlap(self, prev_chunk: str, next_chunk: str, 
                      overlap_tokens: int) -> Tuple[str, str]:
        """
        Create context-aware overlap between two chunks.
        
        Args:
            prev_chunk: Previous chunk text
            next_chunk: Next chunk text
            overlap_tokens: Target overlap in tokens
            
        Returns:
            Tuple of (overlap_from_prev, overlap_from_next)
        """
        if overlap_tokens <= 0:
            return "", ""
        
        # Calculate character approximations
        overlap_chars = overlap_tokens * 4  # Rough approximation
        
        # Get overlap from end of previous chunk
        prev_start = max(0, len(prev_chunk) - overlap_chars)
        prev_overlap_candidate = prev_chunk[prev_start:]
        
        # Find semantic boundary
        if prev_overlap_candidate:
            boundary_pos = self.find_semantic_boundaries(
                prev_chunk, len(prev_chunk) - overlap_chars // 2
            )
            prev_overlap = prev_chunk[boundary_pos:]
        else:
            prev_overlap = ""
        
        # Get overlap from start of next chunk
        next_end = min(len(next_chunk), overlap_chars)
        next_overlap_candidate = next_chunk[:next_end]
        
        if next_overlap_candidate:
            boundary_pos = self.find_semantic_boundaries(
                next_chunk, overlap_chars // 2
            )
            next_overlap = next_chunk[:boundary_pos]
        else:
            next_overlap = ""
        
        # Ensure token limits
        prev_overlap = self.token_counter.truncate_to_tokens(prev_overlap, overlap_tokens)
        next_overlap = self.token_counter.truncate_to_tokens(next_overlap, overlap_tokens)
        
        return prev_overlap, next_overlap


class MultiGranularityChunker:
    """Multi-granularity document chunker with hierarchical relationships."""
    
    def __init__(self, config: ChunkingConfig, embeddings=None):
        """
        Initialize the chunker.
        
        Args:
            config: Chunking configuration
            embeddings: Embeddings model for semantic chunking (optional)
        """
        self.config = config
        self.embeddings = embeddings
        self.token_counter = TokenCounter(config.tokenizer_model)
        self.overlap_strategy = ContextAwareOverlapStrategy(self.token_counter)
        
        # Initialize splitters
        self._setup_splitters()
    
    def _setup_splitters(self):
        """Setup text splitters for different granularities."""
        # Large chunks (2048 tokens)
        large_overlap = int(self.config.large_chunk_tokens * self.config.large_overlap_pct)
        self.large_splitter = RecursiveCharacterTextSplitter(
            chunk_size=self.config.large_chunk_tokens * 4,  # Approximate char count
            chunk_overlap=large_overlap * 4,
            length_function=self.token_counter.count_tokens,
            separators=["\n\n", "\n", ". ", "? ", "! ", " ", ""]
        )
        
        # Medium chunks (512 tokens)
        medium_overlap = int(self.config.medium_chunk_tokens * self.config.medium_overlap_pct)
        self.medium_splitter = RecursiveCharacterTextSplitter(
            chunk_size=self.config.medium_chunk_tokens * 4,
            chunk_overlap=medium_overlap * 4,
            length_function=self.token_counter.count_tokens,
            separators=["\n\n", "\n", ". ", "? ", "! ", " ", ""]
        )
        
        # Small chunks (128 tokens)
        small_overlap = int(self.config.small_chunk_tokens * self.config.small_overlap_pct)
        self.small_splitter = RecursiveCharacterTextSplitter(
            chunk_size=self.config.small_chunk_tokens * 4,
            chunk_overlap=small_overlap * 4,
            length_function=self.token_counter.count_tokens,
            separators=["\n", ". ", "? ", "! ", " ", ""]
        )
        
        # Semantic splitter if available
        if self.embeddings and self.config.use_semantic_chunking:
            try:
                self.semantic_splitter = SemanticChunker(
                    self.embeddings,
                    breakpoint_threshold_type="percentile",
                    breakpoint_threshold_amount=80
                )
            except:
                self.semantic_splitter = None
        else:
            self.semantic_splitter = None
    
    def _create_chunk_metadata(self, chunk_text: str, doc_metadata: Dict, 
                              granularity: str, chunk_index: int, 
                              parent_chunk_id: Optional[str] = None,
                              sibling_chunks: Optional[List[str]] = None) -> Dict[str, Any]:
        """Create comprehensive metadata for a chunk."""
        token_count = self.token_counter.count_tokens(chunk_text)
        char_count = len(chunk_text)
        
        metadata = {
            **doc_metadata,
            'chunk_id': f"{doc_metadata.get('doc_id', 'unknown')}_{granularity}_{chunk_index}",
            'granularity': granularity,
            'chunk_index': chunk_index,
            'parent_chunk_id': parent_chunk_id,
            'sibling_chunks': sibling_chunks or [],
            'token_count': token_count,
            'char_count': char_count,
            'chunked_at': datetime.now().isoformat(),
            'chunking_method': 'multi_granularity',
            'tokenizer_used': self.token_counter.tokenizer_type,
        }
        
        return metadata
    
    def chunk_document_at_granularity(self, document: Document, 
                                    granularity: str) -> List[Document]:
        """
        Chunk document at a specific granularity level.
        
        Args:
            document: Input document
            granularity: One of 'large', 'medium', 'small'
            
        Returns:
            List of chunked documents
        """
        # Select appropriate splitter
        if granularity == 'large':
            splitter = self.large_splitter
            target_tokens = self.config.large_chunk_tokens
        elif granularity == 'medium':
            splitter = self.medium_splitter
            target_tokens = self.config.medium_chunk_tokens
        elif granularity == 'small':
            splitter = self.small_splitter
            target_tokens = self.config.small_chunk_tokens
        else:
            raise ValueError(f"Unknown granularity: {granularity}")
        
        # Split document
        try:
            if (self.semantic_splitter and granularity == 'large' and 
                self.config.use_semantic_chunking):
                # Use semantic chunking for large chunks
                chunks = self.semantic_splitter.split_documents([document])
            else:
                chunks = splitter.split_documents([document])
        except Exception as e:
            # Fallback to basic splitting
            chunks = splitter.split_documents([document])
        
        # Filter by token count and add metadata
        valid_chunks = []
        for i, chunk in enumerate(chunks):
            token_count = self.token_counter.count_tokens(chunk.page_content)
            
            # Skip chunks that are too small or too large
            if (token_count < self.config.min_chunk_tokens or 
                token_count > self.config.max_chunk_tokens):
                continue
            
            # Create enhanced metadata
            chunk.metadata = self._create_chunk_metadata(
                chunk.page_content, 
                document.metadata, 
                granularity, 
                i
            )
            
            valid_chunks.append(chunk)
        
        return valid_chunks
    
    def create_hierarchical_chunks(self, document: Document) -> Dict[str, List[Document]]:
        """
        Create chunks at all granularities with hierarchical relationships.
        
        Args:
            document: Input document
            
        Returns:
            Dictionary with granularity levels as keys and chunk lists as values
        """
        result = {}
        
        # Create chunks at each granularity
        large_chunks = self.chunk_document_at_granularity(document, 'large')
        medium_chunks = self.chunk_document_at_granularity(document, 'medium')
        small_chunks = self.chunk_document_at_granularity(document, 'small')
        
        result['large'] = large_chunks
        result['medium'] = medium_chunks
        result['small'] = small_chunks
        
        # Establish parent-child relationships
        self._establish_relationships(result)
        
        return result
    
    def _establish_relationships(self, chunk_hierarchy: Dict[str, List[Document]]):
        """Establish parent-child relationships between chunks of different granularities."""
        large_chunks = chunk_hierarchy.get('large', [])
        medium_chunks = chunk_hierarchy.get('medium', [])
        small_chunks = chunk_hierarchy.get('small', [])
        
        # Map medium chunks to large chunks
        for medium_chunk in medium_chunks:
            best_parent = self._find_best_parent(medium_chunk, large_chunks)
            if best_parent:
                medium_chunk.metadata['parent_chunk_id'] = best_parent.metadata['chunk_id']
        
        # Map small chunks to medium chunks
        for small_chunk in small_chunks:
            best_parent = self._find_best_parent(small_chunk, medium_chunks)
            if best_parent:
                small_chunk.metadata['parent_chunk_id'] = best_parent.metadata['chunk_id']
            else:
                # Fallback to large chunks
                best_parent = self._find_best_parent(small_chunk, large_chunks)
                if best_parent:
                    small_chunk.metadata['parent_chunk_id'] = best_parent.metadata['chunk_id']
    
    def _find_best_parent(self, child_chunk: Document, 
                         potential_parents: List[Document]) -> Optional[Document]:
        """Find the best parent chunk based on content overlap."""
        if not potential_parents:
            return None
        
        child_text = child_chunk.page_content.lower()
        best_parent = None
        best_overlap = 0
        
        for parent in potential_parents:
            parent_text = parent.page_content.lower()
            
            # Simple overlap calculation based on common words
            child_words = set(child_text.split())
            parent_words = set(parent_text.split())
            
            if not child_words:
                continue
            
            overlap = len(child_words.intersection(parent_words)) / len(child_words)
            
            if overlap > best_overlap:
                best_overlap = overlap
                best_parent = parent
        
        # Only assign parent if significant overlap (>50%)
        return best_parent if best_overlap > 0.5 else None
    
    def chunk_documents(self, documents: List[Document], 
                       granularities: Optional[List[str]] = None) -> Dict[str, List[Document]]:
        """
        Chunk multiple documents at specified granularities.
        
        Args:
            documents: List of input documents
            granularities: List of granularities to use (default: all)
            
        Returns:
            Dictionary with granularity levels as keys and all chunks as values
        """
        if granularities is None:
            granularities = ['large', 'medium', 'small']
        
        all_chunks = {granularity: [] for granularity in granularities}
        
        for doc_idx, document in enumerate(documents):
            if doc_idx % 50 == 0:
                print(f"Processing document {doc_idx + 1}/{len(documents)}")
            
            for granularity in granularities:
                chunks = self.chunk_document_at_granularity(document, granularity)
                all_chunks[granularity].extend(chunks)
        
        return all_chunks


def create_multi_granularity_chunks(documents: List[Document], 
                                  embeddings=None,
                                  config: Optional[ChunkingConfig] = None) -> Dict[str, List[Document]]:
    """
    Convenience function to create multi-granularity chunks.
    
    Args:
        documents: List of input documents
        embeddings: Embeddings model for semantic chunking
        config: Chunking configuration (uses default if None)
        
    Returns:
        Dictionary with granularity levels and chunks
    """
    if config is None:
        config = ChunkingConfig()
    
    chunker = MultiGranularityChunker(config, embeddings)
    return chunker.chunk_documents(documents)


def validate_chunk_quality(chunk: Document, min_words: int = 20, 
                          min_sentences: int = 1,
                          min_alpha_ratio: float = 0.6) -> Tuple[bool, str]:
    """
    Validate chunk quality based on content metrics.
    
    Args:
        chunk: Document chunk to validate
        min_words: Minimum word count
        min_sentences: Minimum sentence count
        min_alpha_ratio: Minimum ratio of alphabetic characters
        
    Returns:
        Tuple of (is_valid, reason)
    """
    content = chunk.page_content.strip()
    
    if not content:
        return False, "Empty chunk"
    
    # Check word count
    words = content.split()
    word_count = len([w for w in words if any(c.isalnum() for c in w)])
    if word_count < min_words:
        return False, f"Too few words ({word_count} < {min_words})"
    
    # Check sentence count
    sentence_endings = content.count('.') + content.count('!') + content.count('?')
    if sentence_endings < min_sentences:
        return False, f"Too few sentences ({sentence_endings} < {min_sentences})"
    
    # Check alphabetic ratio
    if len(content) > 0:
        alpha_count = sum(1 for c in content if c.isalpha())
        alpha_ratio = alpha_count / len(content)
        if alpha_ratio < min_alpha_ratio:
            return False, f"Low alphabetic ratio ({alpha_ratio:.2f} < {min_alpha_ratio})"
    
    # Check for code-like patterns
    code_indicators = ['def ', 'class ', 'function(', 'import ', '};', '::']
    code_count = sum(1 for indicator in code_indicators if indicator in content)
    if code_count >= 2:  # Multiple code indicators
        return False, "Contains code-like patterns"
    
    # Check for excessive symbols
    symbol_chars = sum(1 for c in content if not c.isalnum() and not c.isspace())
    if len(content) > 0 and symbol_chars / len(content) > 0.3:  # More than 30% symbols
        return False, f"Too many symbols ({symbol_chars / len(content):.2%})"
    
    return True, "Valid"


def filter_low_quality_chunks(chunks: List[Document], **validation_kwargs) -> Tuple[List[Document], Dict[str, int]]:
    """
    Filter out low-quality chunks from a list.
    
    Args:
        chunks: List of chunks to filter
        **validation_kwargs: Arguments to pass to validate_chunk_quality
        
    Returns:
        Tuple of (filtered_chunks, stats_dict)
    """
    valid_chunks = []
    stats = {
        'total': len(chunks),
        'valid': 0,
        'invalid': 0,
        'reasons': {}
    }
    
    for chunk in chunks:
        is_valid, reason = validate_chunk_quality(chunk, **validation_kwargs)
        if is_valid:
            valid_chunks.append(chunk)
            stats['valid'] += 1
        else:
            stats['invalid'] += 1
            stats['reasons'][reason] = stats['reasons'].get(reason, 0) + 1
    
    return valid_chunks, stats
