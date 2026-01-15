"""
Conversation Manager - Track Multi-Turn Context and History

This module implements:
1. Session-based conversation tracking
2. Message history storage
3. Context window management
4. Persistent storage (SQLite + JSON backup)
"""

import json
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, List, Optional, Any
from dataclasses import dataclass, asdict
from uuid import uuid4
from loguru import logger


@dataclass
class Message:
    """Represents a single message in a conversation."""
    role: str  # 'user', 'assistant', 'system'
    content: str
    timestamp: str
    metadata: Optional[Dict[str, Any]] = None
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert message to dictionary."""
        return asdict(self)


@dataclass
class ConversationSession:
    """Represents a conversation session."""
    session_id: str
    user_id: str
    course_id: Optional[str]
    created_at: str
    last_active: str
    messages: List[Message]
    metadata: Optional[Dict[str, Any]] = None
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert session to dictionary."""
        return {
            "session_id": self.session_id,
            "user_id": self.user_id,
            "course_id": self.course_id,
            "created_at": self.created_at,
            "last_active": self.last_active,
            "messages": [msg.to_dict() for msg in self.messages],
            "metadata": self.metadata or {}
        }


class ConversationManager:
    """Manages conversation history and context for multi-turn interactions."""
    
    def __init__(
        self,
        db_path: str = "data/agent/conversations.db",
        backup_dir: str = "data/agent/backups",
        max_context_messages: int = 20,
        max_context_tokens: int = 4000,
        session_timeout_hours: int = 24
    ):
        """
        Initialize ConversationManager.
        
        Args:
            db_path: Path to SQLite database
            backup_dir: Directory for JSON backups
            max_context_messages: Maximum messages to keep in context
            max_context_tokens: Maximum tokens to keep in context (approximate)
            session_timeout_hours: Hours before session expires
        """
        self.db_path = Path(db_path)
        self.backup_dir = Path(backup_dir)
        self.max_context_messages = max_context_messages
        self.max_context_tokens = max_context_tokens
        self.session_timeout_hours = session_timeout_hours
        
        # Create directories
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.backup_dir.mkdir(parents=True, exist_ok=True)
        
        # Initialize database
        self._init_database()
        
        logger.info(f"ConversationManager initialized (db={db_path})")
    
    def _init_database(self):
        """Initialize SQLite database with required tables."""
        try:
            logger.debug(f"Attempting to connect to database at: {self.db_path}")
            logger.debug(f"Database directory: {self.db_path.parent}")
            logger.debug(f"Database directory exists: {self.db_path.parent.exists()}")
            
            conn = sqlite3.connect(str(self.db_path))
            cursor = conn.cursor()
            
            # Create sessions table
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS sessions (
                    session_id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    course_id TEXT,
                    created_at TEXT NOT NULL,
                    last_active TEXT NOT NULL,
                    metadata TEXT,
                    is_active INTEGER DEFAULT 1
                )
            """)
            
            # Create messages table
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS messages (
                    message_id TEXT PRIMARY KEY,
                    session_id TEXT NOT NULL,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    timestamp TEXT NOT NULL,
                    metadata TEXT,
                    FOREIGN KEY (session_id) REFERENCES sessions (session_id)
                )
            """)
            
            # Create indexes
            cursor.execute("""
                CREATE INDEX IF NOT EXISTS idx_session_user 
                ON sessions(user_id, last_active)
            """)
            
            cursor.execute("""
                CREATE INDEX IF NOT EXISTS idx_message_session 
                ON messages(session_id, timestamp)
            """)
            
            conn.commit()
            conn.close()
            
            logger.debug(f"Database initialized successfully at: {self.db_path}")
        except Exception as e:
            logger.error(f"Failed to initialize database at {self.db_path}: {e}")
            logger.error(f"Current working directory: {Path.cwd()}")
            raise
    
    def create_session(
        self,
        user_id: str,
        course_id: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None
    ) -> str:
        """
        Create a new conversation session.
        
        Args:
            user_id: User identifier
            course_id: Optional course identifier
            metadata: Optional session metadata
        
        Returns:
            session_id: Unique session identifier
        """
        session_id = str(uuid4())
        now = datetime.now().isoformat()
        
        conn = sqlite3.connect(str(self.db_path))
        cursor = conn.cursor()
        
        cursor.execute("""
            INSERT INTO sessions (session_id, user_id, course_id, created_at, last_active, metadata)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (session_id, user_id, course_id, now, now, json.dumps(metadata or {})))
        
        conn.commit()
        conn.close()
        
        logger.info(f"Created session: {session_id} for user: {user_id}")
        return session_id
    
    def add_message(
        self,
        session_id: str,
        role: str,
        content: str,
        metadata: Optional[Dict[str, Any]] = None
    ) -> str:
        """
        Add a message to a conversation session.
        
        Args:
            session_id: Session identifier
            role: Message role ('user', 'assistant', 'system')
            content: Message content
            metadata: Optional message metadata
        
        Returns:
            message_id: Unique message identifier
        """
        message_id = str(uuid4())
        timestamp = datetime.now().isoformat()
        
        conn = sqlite3.connect(str(self.db_path))
        cursor = conn.cursor()
        
        # Add message
        cursor.execute("""
            INSERT INTO messages (message_id, session_id, role, content, timestamp, metadata)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (message_id, session_id, role, content, timestamp, json.dumps(metadata or {})))
        
        # Update session last_active
        cursor.execute("""
            UPDATE sessions
            SET last_active = ?
            WHERE session_id = ?
        """, (timestamp, session_id))
        
        conn.commit()
        conn.close()
        
        logger.debug(f"Added {role} message to session: {session_id}")
        return message_id
    
    def get_session(self, session_id: str) -> Optional[ConversationSession]:
        """
        Retrieve a conversation session with all messages.
        
        Args:
            session_id: Session identifier
        
        Returns:
            ConversationSession object or None if not found
        """
        conn = sqlite3.connect(str(self.db_path))
        cursor = conn.cursor()
        
        # Get session
        cursor.execute("""
            SELECT session_id, user_id, course_id, created_at, last_active, metadata
            FROM sessions
            WHERE session_id = ? AND is_active = 1
        """, (session_id,))
        
        session_row = cursor.fetchone()
        if not session_row:
            conn.close()
            return None
        
        # Get messages
        cursor.execute("""
            SELECT role, content, timestamp, metadata
            FROM messages
            WHERE session_id = ?
            ORDER BY timestamp ASC
        """, (session_id,))
        
        message_rows = cursor.fetchall()
        conn.close()
        
        # Build session object
        messages = [
            Message(
                role=row[0],
                content=row[1],
                timestamp=row[2],
                metadata=json.loads(row[3]) if row[3] else None
            )
            for row in message_rows
        ]
        
        session = ConversationSession(
            session_id=session_row[0],
            user_id=session_row[1],
            course_id=session_row[2],
            created_at=session_row[3],
            last_active=session_row[4],
            messages=messages,
            metadata=json.loads(session_row[5]) if session_row[5] else None
        )
        
        return session
    
    def get_context_window(
        self,
        session_id: str,
        max_messages: Optional[int] = None
    ) -> List[Dict[str, str]]:
        """
        Get recent messages for context window (format for LLM).
        
        Args:
            session_id: Session identifier
            max_messages: Maximum messages to retrieve (default: self.max_context_messages)
        
        Returns:
            List of message dicts with 'role' and 'content'
        """
        session = self.get_session(session_id)
        if not session:
            return []
        
        max_msgs = max_messages or self.max_context_messages
        recent_messages = session.messages[-max_msgs:]
        
        # Format for LLM
        context = [
            {"role": msg.role, "content": msg.content}
            for msg in recent_messages
        ]
        
        # Approximate token count check (rough estimate: 1 token ≈ 4 chars)
        total_chars = sum(len(msg["content"]) for msg in context)
        estimated_tokens = total_chars // 4
        
        # If exceeds token limit, trim older messages
        while estimated_tokens > self.max_context_tokens and len(context) > 1:
            context.pop(0)
            total_chars = sum(len(msg["content"]) for msg in context)
            estimated_tokens = total_chars // 4
        
        logger.debug(f"Context window: {len(context)} messages (~{estimated_tokens} tokens)")
        return context
    
    def get_conversation_history(self, session_id: str, limit: Optional[int] = None) -> List[Message]:
        """
        Get conversation history for a session.
        
        Args:
            session_id: Session identifier
            limit: Maximum number of messages to retrieve
        
        Returns:
            List of Message objects
        """
        session = self.get_session(session_id)
        if not session:
            return []
        
        messages = session.messages
        if limit:
            messages = messages[-limit:]
        
        return messages
    
    def get_user_sessions(
        self,
        user_id: str,
        active_only: bool = True,
        limit: int = 10
    ) -> List[ConversationSession]:
        """
        Get all sessions for a user.
        
        Args:
            user_id: User identifier
            active_only: Only return active sessions
            limit: Maximum number of sessions to return
        
        Returns:
            List of ConversationSession objects
        """
        conn = sqlite3.connect(str(self.db_path))
        cursor = conn.cursor()
        
        query = """
            SELECT session_id
            FROM sessions
            WHERE user_id = ?
        """
        params = [user_id]
        
        if active_only:
            query += " AND is_active = 1"
        
        query += " ORDER BY last_active DESC LIMIT ?"
        params.append(limit)
        
        cursor.execute(query, params)
        session_ids = [row[0] for row in cursor.fetchall()]
        conn.close()
        
        # Get full session objects
        sessions = [self.get_session(sid) for sid in session_ids]
        return [s for s in sessions if s is not None]
    
    def close_session(self, session_id: str):
        """
        Mark a session as inactive.
        
        Args:
            session_id: Session identifier
        """
        conn = sqlite3.connect(str(self.db_path))
        cursor = conn.cursor()
        
        cursor.execute("""
            UPDATE sessions
            SET is_active = 0
            WHERE session_id = ?
        """, (session_id,))
        
        conn.commit()
        conn.close()
        
        logger.info(f"Closed session: {session_id}")
    
    def cleanup_old_sessions(self):
        """
        Clean up sessions older than timeout period.
        """
        cutoff = datetime.now() - timedelta(hours=self.session_timeout_hours)
        cutoff_str = cutoff.isoformat()
        
        conn = sqlite3.connect(str(self.db_path))
        cursor = conn.cursor()
        
        # Get sessions to archive
        cursor.execute("""
            SELECT session_id
            FROM sessions
            WHERE last_active < ? AND is_active = 1
        """, (cutoff_str,))
        
        old_sessions = [row[0] for row in cursor.fetchall()]
        
        # Mark as inactive
        cursor.execute("""
            UPDATE sessions
            SET is_active = 0
            WHERE last_active < ?
        """, (cutoff_str,))
        
        conn.commit()
        conn.close()
        
        logger.info(f"Cleaned up {len(old_sessions)} old sessions")
        return len(old_sessions)
    
    def export_session(self, session_id: str) -> Optional[Path]:
        """
        Export session to JSON file for backup.
        
        Args:
            session_id: Session identifier
        
        Returns:
            Path to exported JSON file or None
        """
        session = self.get_session(session_id)
        if not session:
            return None
        
        export_path = self.backup_dir / f"session_{session_id}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
        
        with open(export_path, 'w', encoding='utf-8') as f:
            json.dump(session.to_dict(), f, indent=2, ensure_ascii=False)
        
        logger.info(f"Exported session to: {export_path}")
        return export_path
    
    def get_session_summary(self, session_id: str) -> Optional[Dict[str, Any]]:
        """
        Get summary statistics for a session.
        
        Args:
            session_id: Session identifier
        
        Returns:
            Dictionary with summary stats
        """
        session = self.get_session(session_id)
        if not session:
            return None
        
        user_messages = [msg for msg in session.messages if msg.role == 'user']
        assistant_messages = [msg for msg in session.messages if msg.role == 'assistant']
        
        total_chars = sum(len(msg.content) for msg in session.messages)
        
        # Calculate session duration
        created = datetime.fromisoformat(session.created_at)
        last_active = datetime.fromisoformat(session.last_active)
        duration = (last_active - created).total_seconds()
        
        return {
            "session_id": session_id,
            "user_id": session.user_id,
            "course_id": session.course_id,
            "total_messages": len(session.messages),
            "user_messages": len(user_messages),
            "assistant_messages": len(assistant_messages),
            "total_characters": total_chars,
            "duration_seconds": duration,
            "created_at": session.created_at,
            "last_active": session.last_active
        }


# Example usage and testing
if __name__ == "__main__":
    # Initialize manager
    manager = ConversationManager(
        db_path="test_conversations.db",
        backup_dir="test_backups"
    )
    
    # Create session
    session_id = manager.create_session(
        user_id="student_123",
        course_id="CS101",
        metadata={"device": "web", "ip": "127.0.0.1"}
    )
    
    print(f"Created session: {session_id}\n")
    
    # Add messages
    manager.add_message(session_id, "user", "What is machine learning?")
    manager.add_message(
        session_id,
        "assistant",
        "Machine learning is a subset of AI that enables computers to learn from data..."
    )
    manager.add_message(session_id, "user", "Can you give me an example?")
    manager.add_message(
        session_id,
        "assistant",
        "Sure! A common example is email spam filtering..."
    )
    
    # Get context window
    context = manager.get_context_window(session_id)
    print("=== Context Window ===")
    for msg in context:
        print(f"{msg['role'].upper()}: {msg['content'][:50]}...")
    print()
    
    # Get summary
    summary = manager.get_session_summary(session_id)
    print("=== Session Summary ===")
    for key, value in summary.items():
        print(f"{key}: {value}")
    print()
    
    # Export session
    export_path = manager.export_session(session_id)
    print(f"Exported to: {export_path}")
