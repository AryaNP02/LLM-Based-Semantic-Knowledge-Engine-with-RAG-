"""
Data preparation package for the RAG system.

Simple document processing:
- Document preprocessing with basic cleaning
- Multi-granularity chunking
"""

from .preprocessing import DocumentPreprocessor
from .chunking import MultiGranularityChunker, ChunkingConfig

__all__ = [
    'DocumentPreprocessor',
    'MultiGranularityChunker',
    'ChunkingConfig',
]

# Version information
__version__ = "1.0.0"