"""
Memory Module - Conversation Context Management

This module provides:
1. Conversation history tracking
2. Multi-turn context management
3. Session persistence (SQLite/JSON backend)
"""

try:
    from .conversation_manager import ConversationManager
except ImportError:
    from conversation_manager import ConversationManager

__all__ = ['ConversationManager']
