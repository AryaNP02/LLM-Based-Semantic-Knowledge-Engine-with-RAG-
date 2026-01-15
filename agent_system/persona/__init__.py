"""
Persona System for Adaptive User Modeling

This module implements a complete persona system that:
- Extracts user preferences, skills, and traits from conversations
- Stores persona facts in a separate vector database
- Retrieves and summarizes persona for context injection
- Adapts agent behavior based on learned user characteristics
"""

from .persona_store import PersonaStore
from .persona_extractor import PersonaExtractor
from .persona_retriever import PersonaRetriever
from .persona_manager import PersonaManager

__all__ = [
    "PersonaStore",
    "PersonaExtractor", 
    "PersonaRetriever",
    "PersonaManager"
]
