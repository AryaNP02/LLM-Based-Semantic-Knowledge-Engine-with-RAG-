"""
Enhanced preprocessing module for document preparation.

This module implements comprehensive preprocessing including:
- Deduplication using content hashing and similarity detection
- Advanced tokenization and normalization
- Language detection and filtering
- Content quality assessment
- Metadata extraction and enhancement
"""

import os
import re
import json
import hashlib
import unicodedata
from typing import List, Dict, Any, Set, Tuple, Optional
from datetime import datetime
from collections import Counter
import string

from langchain.schema import Document
from loguru import logger

# Optional imports for enhanced functionality
try:
    import nltk
    from nltk.tokenize import sent_tokenize, word_tokenize
    from nltk.corpus import stopwords
    from nltk.stem import PorterStemmer
    NLTK_AVAILABLE = True
except ImportError:
    NLTK_AVAILABLE = False
    logger.warning("NLTK not available. Using basic tokenization.")

try:
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.metrics.pairwise import cosine_similarity
    import numpy as np
    SKLEARN_AVAILABLE = True
except ImportError:
    SKLEARN_AVAILABLE = False
    logger.warning("scikit-learn not available. Using basic similarity detection.")

try:
    import torch
    import torch.nn.functional as F
    TORCH_AVAILABLE = True
    # Check CUDA availability
    CUDA_AVAILABLE = torch.cuda.is_available()
    if CUDA_AVAILABLE:
        logger.info(f"GPU detected: {torch.cuda.get_device_name(0)}")
except ImportError:
    TORCH_AVAILABLE = False
    CUDA_AVAILABLE = False
    logger.warning("PyTorch not available. GPU acceleration disabled.")

try:
    import langdetect
    LANGDETECT_AVAILABLE = True
except ImportError:
    LANGDETECT_AVAILABLE = False
    logger.warning("langdetect not available. Skipping language detection.")


class DocumentPreprocessor:
    """Enhanced document preprocessor with comprehensive cleaning and quality assessment."""
    
    def __init__(self, 
                 min_content_length: int = 100,
                 max_duplicate_similarity: float = 0.85,
                 min_language_confidence: float = 0.8,
                 target_language: str = 'en',
                 use_gpu: bool = True,
                 batch_size: int = 32):
        """
        Initialize the preprocessor with quality thresholds.
        
        Args:
            min_content_length: Minimum character length for valid documents
            max_duplicate_similarity: Maximum similarity threshold for duplicates
            min_language_confidence: Minimum confidence for language detection
            target_language: Target language code (e.g., 'en' for English)
            use_gpu: Use GPU acceleration if available
            batch_size: Batch size for GPU processing
        """
        self.min_content_length = min_content_length
        self.max_duplicate_similarity = max_duplicate_similarity
        self.min_language_confidence = min_language_confidence
        self.target_language = target_language
        self.use_gpu = use_gpu and CUDA_AVAILABLE
        self.batch_size = batch_size
        
        if self.use_gpu:
            self.device = torch.device('cuda')
            logger.info(f"GPU acceleration enabled on {torch.cuda.get_device_name(0)}")
        else:
            self.device = torch.device('cpu')
            logger.info("Using CPU for preprocessing")
        
        # Initialize NLTK components if available
        if NLTK_AVAILABLE:
            try:
                # Download required NLTK data
                nltk.download('punkt', quiet=True)
                nltk.download('stopwords', quiet=True)
                self.stemmer = PorterStemmer()
                self.stop_words = set(stopwords.words('english'))
            except Exception as e:
                logger.warning(f"Failed to initialize NLTK components: {e}")
                self.stemmer = None
                self.stop_words = set()
        else:
            self.stemmer = None
            self.stop_words = set()
        
        # Content hashes for duplicate detection
        self.content_hashes: Set[str] = set()
        self.content_vectors: List[np.ndarray] = [] if SKLEARN_AVAILABLE else []
        self.processed_docs: List[Document] = []
        
        # GPU-specific: Store TF-IDF matrix on GPU
        self.tfidf_matrix_gpu = None
        self.vectorizer = None
        
        # Statistics tracking
        self.stats = {
            'total_processed': 0,
            'duplicates_removed': 0,
            'language_filtered': 0,
            'quality_filtered': 0,
            'successful_processed': 0
        }
    
    def normalize_text(self, text: str) -> str:
        """
        Comprehensive text normalization.
        
        Args:
            text: Raw text content
            
        Returns:
            Normalized text
        """
        if not text or not isinstance(text, str):
            return ""
        
        # Unicode normalization
        text = unicodedata.normalize('NFKD', text)
        
        # Remove excessive whitespace while preserving structure
        text = re.sub(r'[ \t]+', ' ', text)  # Multiple spaces/tabs to single space
        text = re.sub(r'\n{3,}', '\n\n', text)  # Multiple newlines to double newline
        text = re.sub(r'\r\n', '\n', text)  # Windows line endings
        
        # Remove non-printable characters except common whitespace
        text = ''.join(char for char in text if char.isprintable() or char in '\n\t')
        
        # Fix common encoding issues
        replacements = {
            ''': "'", ''': "'", '"': '"', '"': '"',
            '–': '-', '—': '-', '…': '...',
            '\xa0': ' ',  # Non-breaking space
            '\u2028': '\n',  # Line separator
            '\u2029': '\n\n'  # Paragraph separator
        }
        for old, new in replacements.items():
            text = text.replace(old, new)
        
        return text.strip()
    
    def remove_non_informative_content(self, text: str) -> str:
        """
        Remove non-informative content patterns including HTML/XML, code, and technical markup.
        
        Args:
            text: Input text
            
        Returns:
            Cleaned text
        """
        if not text:
            return ""
        
        # First pass: Remove HTML/XML and code patterns
        html_code_patterns = [
            # HTML/XML tags
            r'<[^>]+>',  # Any HTML/XML tag
            r'</[^>]+>',  # Closing tags
            
            # Code-like patterns
            r'\bid\s*=\s*["\']?[^"\'\s]+["\']?',  # id attributes
            r'\bclass\s*=\s*["\']?[^"\'\s]+["\']?',  # class attributes
            r'<[A-Z]{3}>',  # Special tokens like <SOI>, <EOI>
            r'\b[A-Z]{2,}\s*=\s*\d+\b',  # Variable assignments
            
            # Code identifiers and technical markers
            r'\{[^}]*\}',  # Curly braces content
            r'\[[^\]]*\](?=\s|$)',  # Isolated brackets (not citations mid-sentence)
            r'\(\s*\d+\s*\)',  # Isolated numbers in parens
            
            # LaTeX/Math markup
            r'\$[^$]+\$',  # Inline math
            r'\\[a-zA-Z]+\{[^}]*\}',  # LaTeX commands
        ]
        
        for pattern in html_code_patterns:
            text = re.sub(pattern, ' ', text)
        
        # Second pass: Remove common document artifacts
        artifact_patterns = [
            # Page numbers and headers/footers
            r'^\s*page\s+\d+\s*$',
            r'^\s*\d+\s*$',  # Lines with only numbers
            r'^\s*\d+\s+[^\n]{0,50}$',  # Line numbers with short text
            
            # Common boilerplate
            r'(?i)copyright\s+©?\s*\d{4}.*',
            r'(?i)all\s+rights?\s+reserved\.?',
            r'(?i)table\s+of\s+contents?',
            r'(?i)index\s*$',
            r'(?i)references?\s*$',
            r'(?i)bibliography\s*$',
            r'(?i)appendix\s+[A-Z]\s*$',
            
            # URLs and email
            r'https?://[^\s]+',
            r'www\.[^\s]+',
            r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b',
            
            # Excessive punctuation and special characters
            r'[.]{4,}',
            r'[-]{4,}',
            r'[_]{4,}',
            r'[=]{4,}',
            r'[*]{3,}',
            r'[\\/]{3,}',
            
            # Figure/table references
            r'(?i)figure\s+\d+\.?\d*:?',
            r'(?i)table\s+\d+\.?\d*:?',
            r'(?i)see\s+(figure|table|section)\s+\d+',
            r'(?i)\(fig\.?\s*\d+\)',
            r'(?i)\(tab\.?\s*\d+\)',
            
            # Citation patterns
            r'\[\d+\](?!\w)',  # Numeric citations not followed by word
            r'\[\d+[,\-]\d+\]',  # Citation ranges
            
            # File paths and technical strings
            r'[A-Za-z]:\\[^\s]+',  # Windows paths
            r'/[a-z0-9_/]+\.[a-z]{2,4}',  # Unix paths with extensions
            r'[a-z0-9_]+\.[a-z]{2,4}(?=\s|$)',  # Filenames
        ]
        
        for pattern in artifact_patterns:
            text = re.sub(pattern, '', text, flags=re.MULTILINE)
        
        # Third pass: Clean up lines
        lines = text.split('\n')
        cleaned_lines = []
        
        for line in lines:
            stripped = line.strip()
            
            # Skip empty or too short lines
            if not stripped or len(stripped) < 3:
                continue
            
            # Skip lines with no alphabetic characters
            if not any(c.isalpha() for c in stripped):
                continue
            
            # Skip lines that are mostly numbers or punctuation
            alpha_count = sum(1 for c in stripped if c.isalpha())
            total_chars = len(stripped)
            if alpha_count / total_chars < 0.4:  # Less than 40% alphabetic
                continue
            
            # Skip lines with excessive uppercase (likely headers/titles extracted badly)
            upper_count = sum(1 for c in stripped if c.isupper())
            if upper_count > len(stripped) * 0.7 and len(stripped) > 10:  # More than 70% uppercase
                continue
            
            # Skip lines that look like code or technical output
            code_indicators = ['def ', 'class ', 'import ', 'return ', 'if __name__',
                             'function(', '){', '};', '::']
            if any(indicator in stripped for indicator in code_indicators):
                continue
            
            cleaned_lines.append(line)
        
        # Rejoin and clean up whitespace
        text = '\n'.join(cleaned_lines)
        
        # Final cleanup: normalize spacing
        text = re.sub(r' +', ' ', text)  # Multiple spaces to single
        text = re.sub(r'\n{3,}', '\n\n', text)  # Multiple newlines to double
        
        return text.strip()
    
    def detect_language(self, text: str) -> Tuple[str, float]:
        """
        Detect document language with confidence score.
        
        Args:
            text: Text content
            
        Returns:
            Tuple of (language_code, confidence)
        """
        if not LANGDETECT_AVAILABLE or not text or len(text.strip()) < 50:
            return self.target_language, 1.0
        
        try:
            # Use first 1000 characters for detection (faster and usually sufficient)
            sample_text = text[:1000].strip()
            if not sample_text:
                return self.target_language, 0.0
            
            # langdetect returns language code
            detected_lang = langdetect.detect(sample_text)
            
            # Get confidence by detecting multiple times (langdetect is non-deterministic)
            detections = []
            for _ in range(3):
                try:
                    detections.append(langdetect.detect(sample_text))
                except:
                    pass
            
            if detections:
                # Calculate confidence based on consistency
                lang_counts = Counter(detections)
                most_common_lang, count = lang_counts.most_common(1)[0]
                confidence = count / len(detections)
                return most_common_lang, confidence
            else:
                return detected_lang, 0.5
                
        except Exception as e:
            logger.debug(f"Language detection failed: {e}")
            return self.target_language, 0.0
    
    def calculate_content_hash(self, text: str) -> str:
        """
        Calculate content hash for duplicate detection.
        
        Args:
            text: Text content
            
        Returns:
            SHA-256 hash of normalized content
        """
        # Normalize for hashing (remove all whitespace variations)
        normalized = re.sub(r'\s+', ' ', text.lower().strip())
        return hashlib.sha256(normalized.encode('utf-8')).hexdigest()
    
    def calculate_similarity(self, text: str) -> float:
        """
        Calculate maximum similarity with existing documents using GPU if available.
        
        Args:
            text: Text content
            
        Returns:
            Maximum similarity score (0-1)
        """
        if not SKLEARN_AVAILABLE or not self.processed_docs:
            return 0.0
        
        try:
            # Use GPU-accelerated version if available
            if self.use_gpu and TORCH_AVAILABLE:
                return self._calculate_similarity_gpu(text)
            else:
                return self._calculate_similarity_cpu(text)
            
        except Exception as e:
            logger.debug(f"Similarity calculation failed: {e}")
            return 0.0
    
    def _calculate_similarity_cpu(self, text: str) -> float:
        """CPU-based similarity calculation using scikit-learn."""
        # Create TF-IDF vectorizer
        vectorizer = TfidfVectorizer(
            max_features=1000,
            stop_words='english',
            ngram_range=(1, 2),
            min_df=1
        )
        
        # Prepare texts
        all_texts = [doc.page_content for doc in self.processed_docs] + [text]
        
        if len(all_texts) < 2:
            return 0.0
        
        # Vectorize
        tfidf_matrix = vectorizer.fit_transform(all_texts)
        
        # Calculate similarities with existing documents
        new_vector = tfidf_matrix[-1]
        existing_vectors = tfidf_matrix[:-1]
        
        if existing_vectors.shape[0] == 0:
            return 0.0
        
        similarities = cosine_similarity(new_vector, existing_vectors).flatten()
        return float(np.max(similarities)) if len(similarities) > 0 else 0.0
    
    def _calculate_similarity_gpu(self, text: str) -> float:
        """GPU-accelerated similarity calculation using PyTorch."""
        # Reuse vectorizer if exists, otherwise create new one
        if self.vectorizer is None:
            self.vectorizer = TfidfVectorizer(
                max_features=1000,
                stop_words='english',
                ngram_range=(1, 2),
                min_df=1
            )
            # Fit on existing documents
            existing_texts = [doc.page_content for doc in self.processed_docs]
            if not existing_texts:
                return 0.0
            self.vectorizer.fit(existing_texts)
        
        # Transform all documents
        all_texts = [doc.page_content for doc in self.processed_docs] + [text]
        tfidf_matrix = self.vectorizer.transform(all_texts)
        
        # Convert sparse matrix to dense and move to GPU
        tfidf_dense = torch.tensor(
            tfidf_matrix.toarray(), 
            dtype=torch.float32, 
            device=self.device
        )
        
        # Split into existing and new vectors
        existing_vectors = tfidf_dense[:-1]
        new_vector = tfidf_dense[-1:]
        
        if existing_vectors.shape[0] == 0:
            return 0.0
        
        # Compute cosine similarity on GPU
        # Normalize vectors
        existing_norm = F.normalize(existing_vectors, p=2, dim=1)
        new_norm = F.normalize(new_vector, p=2, dim=1)
        
        # Compute similarities (batch matrix multiplication)
        similarities = torch.mm(new_norm, existing_norm.t()).squeeze()
        
        # Get maximum similarity and move back to CPU
        max_sim = similarities.max().item() if similarities.numel() > 0 else 0.0
        
        # Clear GPU memory
        del tfidf_dense, existing_vectors, new_vector, existing_norm, new_norm, similarities
        if self.use_gpu:
            torch.cuda.empty_cache()
        
        return float(max_sim)
    
    def assess_content_quality(self, text: str) -> Dict[str, Any]:
        """
        Assess content quality metrics.
        
        Args:
            text: Text content
            
        Returns:
            Quality metrics dictionary
        """
        if not text:
            return {
                'length': 0,
                'word_count': 0,
                'sentence_count': 0,
                'avg_word_length': 0,
                'avg_sentence_length': 0,
                'alpha_ratio': 0,
                'digit_ratio': 0,
                'punct_ratio': 0,
                'quality_score': 0
            }
        
        # Basic metrics
        length = len(text)
        words = text.split()
        word_count = len(words)
        
        # Character type ratios
        alpha_count = sum(1 for c in text if c.isalpha())
        digit_count = sum(1 for c in text if c.isdigit())
        punct_count = sum(1 for c in text if c in string.punctuation)
        
        alpha_ratio = alpha_count / length if length > 0 else 0
        digit_ratio = digit_count / length if length > 0 else 0
        punct_ratio = punct_count / length if length > 0 else 0
        
        # Sentence analysis
        if NLTK_AVAILABLE:
            try:
                sentences = sent_tokenize(text)
                sentence_count = len(sentences)
            except:
                sentence_count = text.count('.') + text.count('!') + text.count('?')
        else:
            sentence_count = text.count('.') + text.count('!') + text.count('?')
        
        # Average lengths
        avg_word_length = sum(len(word) for word in words) / word_count if word_count > 0 else 0
        avg_sentence_length = word_count / sentence_count if sentence_count > 0 else 0
        
        # Quality score (0-1)
        quality_score = 0
        if length >= self.min_content_length:
            quality_score += 0.3
        if alpha_ratio > 0.7:  # Mostly alphabetic
            quality_score += 0.3
        if 3 <= avg_word_length <= 8:  # Reasonable word length
            quality_score += 0.2
        if 5 <= avg_sentence_length <= 30:  # Reasonable sentence length
            quality_score += 0.2
        
        return {
            'length': length,
            'word_count': word_count,
            'sentence_count': sentence_count,
            'avg_word_length': avg_word_length,
            'avg_sentence_length': avg_sentence_length,
            'alpha_ratio': alpha_ratio,
            'digit_ratio': digit_ratio,
            'punct_ratio': punct_ratio,
            'quality_score': quality_score
        }
    
    def preprocess_document(self, document: Document) -> Optional[Document]:
        """
        Preprocess a single document with comprehensive cleaning and quality checks.
        
        Implements:
        - Deduplication (hash + similarity-based)
        - Tokenization (word-level with NLTK)
        - Lowercasing (for consistency, original preserved in metadata)
        - Non-informative content removal
        - Language detection
        - Quality assessment
        
        Args:
            document: Input document
            
        Returns:
            Processed document or None if filtered out
        """
        self.stats['total_processed'] += 1
        
        # Preserve original content
        original_content = document.page_content
        
        # Step 1: Normalize text
        normalized_content = self.normalize_text(document.page_content)
        
        if not normalized_content:
            self.stats['quality_filtered'] += 1
            return None
        
        # Step 2: Remove non-informative content
        cleaned_content = self.remove_non_informative_content(normalized_content)
        
        if not cleaned_content or len(cleaned_content) < self.min_content_length:
            self.stats['quality_filtered'] += 1
            return None
        
        # Step 3: Tokenization (for analysis and quality checking)
        if NLTK_AVAILABLE:
            try:
                # Word tokenization
                tokens = word_tokenize(cleaned_content)
                # Filter out pure punctuation tokens
                word_tokens = [t for t in tokens if any(c.isalnum() for c in t)]
                
                # Sentence tokenization (for quality metrics)
                sentences = sent_tokenize(cleaned_content)
            except Exception as e:
                logger.debug(f"NLTK tokenization failed: {e}")
                # Fallback tokenization
                word_tokens = cleaned_content.split()
                sentences = [s.strip() for s in re.split(r'[.!?]+', cleaned_content) if s.strip()]
        else:
            # Fallback tokenization
            word_tokens = cleaned_content.split()
            sentences = [s.strip() for s in re.split(r'[.!?]+', cleaned_content) if s.strip()]
        
        # Check minimum token count
        if len(word_tokens) < 20:  # Minimum 20 meaningful words
            self.stats['quality_filtered'] += 1
            logger.debug(f"Filtered document with only {len(word_tokens)} tokens")
            return None
        
        # Check minimum sentence count
        if len(sentences) < 2:  # Minimum 2 sentences for coherent text
            self.stats['quality_filtered'] += 1
            logger.debug(f"Filtered document with only {len(sentences)} sentences")
            return None
        
        # Step 4: Create lowercased version (for embeddings/search)
        lowercased_content = cleaned_content.lower()
        
        # Step 5: Language detection
        if LANGDETECT_AVAILABLE:
            detected_lang, lang_confidence = self.detect_language(cleaned_content)
            if (detected_lang != self.target_language or 
                lang_confidence < self.min_language_confidence):
                self.stats['language_filtered'] += 1
                logger.debug(f"Filtered document due to language: {detected_lang} (confidence: {lang_confidence:.2f})")
                return None
        else:
            detected_lang, lang_confidence = self.target_language, 1.0
        
        # Step 6: Duplicate detection (using lowercased version for consistency)
        content_hash = self.calculate_content_hash(lowercased_content)
        if content_hash in self.content_hashes:
            self.stats['duplicates_removed'] += 1
            logger.debug("Filtered duplicate document based on content hash")
            return None
        
        # Step 7: Similarity-based duplicate detection
        max_similarity = self.calculate_similarity(lowercased_content)
        if max_similarity > self.max_duplicate_similarity:
            self.stats['duplicates_removed'] += 1
            logger.debug(f"Filtered similar document (similarity: {max_similarity:.3f})")
            return None
        
        # Step 8: Quality assessment
        quality_metrics = self.assess_content_quality(cleaned_content)
        if quality_metrics['quality_score'] < 0.5:  # Minimum quality threshold
            self.stats['quality_filtered'] += 1
            logger.debug(f"Filtered low-quality document (score: {quality_metrics['quality_score']:.2f})")
            return None
        
        # Create processed document with LOWERCASED content for consistency
        processed_doc = Document(
            page_content=lowercased_content,  # Use lowercased version for embeddings and search
            metadata={
                **document.metadata,
                'preprocessed_at': datetime.now().isoformat(),
                'content_hash': content_hash,
                'detected_language': detected_lang,
                'language_confidence': lang_confidence,
                'quality_metrics': quality_metrics,
                'original_length': len(original_content),
                'processed_length': len(cleaned_content),
                'token_count': len(word_tokens),
                'sentence_count': len(sentences),
                # Store original cleaned version for display if needed
                'original_content': original_content[:500] + '...' if len(original_content) > 500 else original_content,
                'display_content': cleaned_content,  # Original casing for display
                'preprocessing_applied': [
                    'normalization',
                    'non_informative_removal',
                    'tokenization',
                    'lowercasing',
                    'deduplication',
                    'language_detection',
                    'quality_assessment'
                ]
            }
        )
        
        # Update tracking
        self.content_hashes.add(content_hash)
        self.processed_docs.append(processed_doc)
        self.stats['successful_processed'] += 1
        
        return processed_doc
    
    def preprocess_documents(self, documents: List[Document]) -> List[Document]:
        """
        Preprocess a list of documents with optional GPU batch processing.
        
        Args:
            documents: List of input documents
            
        Returns:
            List of processed documents
        """
        logger.info(f"Starting preprocessing of {len(documents)} documents")
        logger.info(f"Mode: {'GPU' if self.use_gpu else 'CPU'} | Batch size: {self.batch_size}")
        
        processed_docs = []
        for i, doc in enumerate(documents):
            if i % 100 == 0 and i > 0:
                logger.info(f"Processed {i}/{len(documents)} documents | "
                          f"Successful: {self.stats['successful_processed']} | "
                          f"Filtered: {self.stats['duplicates_removed'] + self.stats['language_filtered'] + self.stats['quality_filtered']}")
                
                # Clear GPU cache periodically
                if self.use_gpu and TORCH_AVAILABLE:
                    torch.cuda.empty_cache()
            
            processed_doc = self.preprocess_document(doc)
            if processed_doc:
                processed_docs.append(processed_doc)
        
        # Final GPU cleanup
        if self.use_gpu and TORCH_AVAILABLE:
            torch.cuda.empty_cache()
            logger.info(f"GPU Memory: {torch.cuda.memory_allocated() / 1e9:.2f} GB allocated, "
                       f"{torch.cuda.memory_reserved() / 1e9:.2f} GB reserved")
        
        # Log final statistics
        logger.info("Preprocessing completed:")
        logger.info(f"  Total processed: {self.stats['total_processed']}")
        logger.info(f"  Successfully processed: {self.stats['successful_processed']}")
        logger.info(f"  Duplicates removed: {self.stats['duplicates_removed']}")
        logger.info(f"  Language filtered: {self.stats['language_filtered']}")
        logger.info(f"  Quality filtered: {self.stats['quality_filtered']}")
        
        return processed_docs
    
    def get_preprocessing_stats(self) -> Dict[str, Any]:
        """Get preprocessing statistics."""
        return {
            **self.stats,
            'duplicate_rate': self.stats['duplicates_removed'] / max(self.stats['total_processed'], 1),
            'language_filter_rate': self.stats['language_filtered'] / max(self.stats['total_processed'], 1),
            'quality_filter_rate': self.stats['quality_filtered'] / max(self.stats['total_processed'], 1),
            'success_rate': self.stats['successful_processed'] / max(self.stats['total_processed'], 1)
        }


def preprocess_documents_with_stats(documents: List[Document], 
                                   min_content_length: int = 100,
                                   max_duplicate_similarity: float = 0.85,
                                   min_language_confidence: float = 0.8,
                                   target_language: str = 'en') -> Tuple[List[Document], Dict[str, Any]]:
    """
    Convenience function to preprocess documents and return statistics.
    
    Args:
        documents: List of input documents
        min_content_length: Minimum character length for valid documents
        max_duplicate_similarity: Maximum similarity threshold for duplicates
        min_language_confidence: Minimum confidence for language detection
        target_language: Target language code
        
    Returns:
        Tuple of (processed_documents, preprocessing_statistics)
    """
    preprocessor = DocumentPreprocessor(
        min_content_length=min_content_length,
        max_duplicate_similarity=max_duplicate_similarity,
        min_language_confidence=min_language_confidence,
        target_language=target_language
    )
    
    processed_docs = preprocessor.preprocess_documents(documents)
    stats = preprocessor.get_preprocessing_stats()
    
    return processed_docs, stats