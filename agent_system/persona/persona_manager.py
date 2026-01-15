#!/usr/bin/env python3
"""
Persona Manager

Orchestrates the entire persona pipeline:
1. Extract persona from user messages
2. Store with confidence rules
3. Retrieve and summarize for context
4. Inject into system prompts
5. Handle deletions and resets
6. Audit logging
"""

import json
from pathlib import Path
from datetime import datetime
from typing import List, Dict, Any, Optional
from loguru import logger

from .persona_store import PersonaStore
from .persona_extractor import PersonaExtractor
from .persona_retriever import PersonaRetriever


class PersonaManager:
    """
    Central manager for persona system.
    Coordinates extraction, storage, retrieval, and prompt injection.
    """
    
    def __init__(
        self,
        config: Dict[str, Any],
        vllm_client=None
    ):
        """
        Initialize persona manager.
        
        Args:
            config: Configuration dict with persona settings
            vllm_client: vLLM client for LLM operations
        """
        self.config = config
        self.vllm_client = vllm_client
        
        # Initialize components
        persona_config = config.get("persona", {})
        
        self.store = PersonaStore(
            store_dir=persona_config.get("store_dir", "data/persona_stores"),
            embedding_model=persona_config.get("embedding_model", "sentence-transformers/all-mpnet-base-v2"),
            device=persona_config.get("device", None)
        )
        
        self.extractor = PersonaExtractor(vllm_client=vllm_client)
        self.retriever = PersonaRetriever(persona_store=self.store, vllm_client=vllm_client)
        
        # Confidence threshold for auto-storage
        self.auto_store_threshold = persona_config.get("auto_store_threshold", 0.9)
        
        # Retrieval settings
        self.retrieval_k = persona_config.get("retrieval_k", 10)
        
        # Audit log
        self.audit_log_dir = Path(persona_config.get("audit_log_dir", "data/persona_logs"))
        self.audit_log_dir.mkdir(parents=True, exist_ok=True)
        
        logger.info(f"PersonaManager initialized (auto_store_threshold={self.auto_store_threshold})")
    
    def process_user_message(
        self,
        user_id: str,
        message: str,
        conversation_history: List[Dict[str, str]] = None,
        interactive: bool = True
    ) -> Dict[str, Any]:
        """
        Process user message for persona extraction and storage.
        
        Args:
            user_id: User identifier
            message: User's message
            conversation_history: Recent conversation context
            interactive: Whether to prompt user for confirmation (terminal mode)
            
        Returns:
            Dict with:
                - extracted_facts: List of extracted facts
                - stored_facts: List of facts that were stored
                - pending_facts: List of facts awaiting confirmation
        """
        # Extract persona facts
        extracted_facts = self.extractor.extract_from_message(
            message=message,
            conversation_history=conversation_history
        )
        
        if not extracted_facts:
            logger.debug(f"No persona facts extracted from message")
            return {
                "extracted_facts": [],
                "stored_facts": [],
                "pending_facts": []
            }
        
        stored_facts = []
        pending_facts = []
        
        for fact in extracted_facts:
            # Validate fact
            if not self.extractor.validate_persona_fact(fact):
                logger.warning(f"Rejected invalid persona fact: {fact.get('text', '')[:50]}")
                continue
            
            # Apply confidence rule
            if fact["confidence"] >= self.auto_store_threshold:
                # High confidence - store directly
                self._store_persona_fact(user_id, fact, source="inferred")
                stored_facts.append(fact)
                logger.info(f"Auto-stored high-confidence fact (conf={fact['confidence']:.2f}): {fact['text'][:50]}")
            else:
                # Low confidence - ask user if interactive
                if interactive:
                    should_store = self._ask_user_confirmation(fact)
                    if should_store:
                        self._store_persona_fact(user_id, fact, source="ui")
                        stored_facts.append(fact)
                        logger.info(f"User-confirmed fact stored: {fact['text'][:50]}")
                    else:
                        logger.info(f"User rejected fact: {fact['text'][:50]}")
                else:
                    # Non-interactive mode - collect for later
                    pending_facts.append(fact)
        
        return {
            "extracted_facts": extracted_facts,
            "stored_facts": stored_facts,
            "pending_facts": pending_facts
        }
    
    def _ask_user_confirmation(self, fact: Dict[str, Any]) -> bool:
        """
        Ask user in terminal if they want to store a persona fact.
        
        Args:
            fact: Persona fact dict
            
        Returns:
            True if user confirms, False otherwise
        """
        try:
            print(f"\n{'='*60}")
            print(f"📝 Persona Update Suggestion")
            print(f"{'='*60}")
            print(f"Category: {fact['category'].upper()}")
            print(f"Fact: {fact['text']}")
            print(f"Confidence: {fact['confidence']:.0%}")
            if fact.get("reasoning"):
                print(f"Reasoning: {fact['reasoning']}")
            print(f"{'='*60}")
            
            while True:
                response = input("Should I remember this? (yes/no): ").strip().lower()
                if response in ['yes', 'y']:
                    return True
                elif response in ['no', 'n']:
                    return False
                else:
                    print("Please answer 'yes' or 'no'")
        except (EOFError, KeyboardInterrupt):
            print("\nSkipping confirmation...")
            return False
    
    def _store_persona_fact(
        self,
        user_id: str,
        fact: Dict[str, Any],
        source: str = "inferred"
    ):
        """
        Store a persona fact in the vector DB.
        
        Args:
            user_id: User identifier
            fact: Persona fact dict
            source: "ui" (user-confirmed) or "inferred" (auto-stored)
        """
        # Chunk the fact
        chunks = self.extractor.chunk_persona_fact(fact["text"])
        
        # Prepare chunks for storage
        chunk_dicts = []
        for chunk_text in chunks:
            chunk_dicts.append({
                "text": chunk_text,
                "category": fact["category"],
                "source": source,
                "confidence": fact["confidence"],
                "original_text": fact["text"],  # Keep original for reference
                "reasoning": fact.get("reasoning", "")
            })
        
        # Store in vector DB
        self.store.add_persona_chunks(user_id, chunk_dicts)
        
        # Audit log
        self._log_persona_update(
            user_id=user_id,
            action="add",
            facts=chunk_dicts
        )
    
    def get_persona_context(
        self,
        user_id: str,
        query: str = None,
        include_raw: bool = False
    ) -> Dict[str, Any]:
        """
        Retrieve and summarize persona for context injection.
        
        Args:
            user_id: User identifier
            query: Optional query for semantic retrieval
            include_raw: Include raw chunks in result
            
        Returns:
            Dict with summary, bullet_points, constraints, raw_chunks
        """
        return self.retriever.retrieve_and_summarize(
            user_id=user_id,
            query=query,
            k=self.retrieval_k,
            include_raw_chunks=include_raw
        )
    
    def inject_persona_into_prompt(
        self,
        user_id: str,
        base_prompt: str,
        query: str = None
    ) -> str:
        """
        Inject persona context into a system prompt.
        
        Args:
            user_id: User identifier
            base_prompt: Base system prompt
            query: Optional query for semantic persona retrieval
            
        Returns:
            Enhanced prompt with persona context
        """
        # Retrieve persona
        persona = self.get_persona_context(user_id, query)
        
        if not persona["summary"]:
            # No persona - return base prompt
            return base_prompt
        
        # Build persona section
        persona_section = "\n" + "="*60 + "\n"
        persona_section += "👤 USER PERSONA\n"
        persona_section += "="*60 + "\n\n"
        
        # Summary
        persona_section += f"Summary: {persona['summary']}\n\n"
        
        # Bullet points
        if persona["bullet_points"]:
            persona_section += "Key Facts:\n"
            for bullet in persona["bullet_points"][:8]:  # Top 8
                persona_section += f"  • {bullet}\n"
            persona_section += "\n"
        
        # Constraints
        if persona["constraints"]:
            persona_section += "⚠️  CONSTRAINTS - DO NOT:\n"
            for constraint in persona["constraints"]:
                persona_section += f"  ✗ {constraint}\n"
            persona_section += "\n"
        
        persona_section += "="*60 + "\n"
        persona_section += "Adapt your responses based on this persona.\n"
        persona_section += "="*60 + "\n\n"
        
        # Inject after system role declaration
        if "<|im_start|>system" in base_prompt:
            parts = base_prompt.split("<|im_start|>system", 1)
            enhanced = parts[0] + "<|im_start|>system" + persona_section + parts[1]
        else:
            # Prepend if no clear system marker
            enhanced = persona_section + base_prompt
        
        return enhanced
    
    def delete_persona_facts(
        self,
        user_id: str,
        category: Optional[str] = None,
        filter_dict: Optional[Dict[str, Any]] = None
    ):
        """
        Delete specific persona facts.
        
        Args:
            user_id: User identifier
            category: Optional category filter
            filter_dict: Optional metadata filters
        """
        if category:
            filter_dict = filter_dict or {}
            filter_dict["category"] = category
        
        self.store.delete_persona_chunks(user_id, filter_dict)
        
        # Audit log
        self._log_persona_update(
            user_id=user_id,
            action="delete",
            details={"filter": filter_dict}
        )
    
    def reset_persona(self, user_id: str):
        """
        Reset all persona data for a user.
        
        Args:
            user_id: User identifier
        """
        self.store.reset_persona(user_id)
        
        # Audit log
        self._log_persona_update(
            user_id=user_id,
            action="reset",
            details={}
        )
        
        logger.info(f"Reset persona for user {user_id}")
    
    def get_persona_stats(self, user_id: str) -> Dict[str, Any]:
        """Get persona statistics for a user."""
        return self.store.get_persona_stats(user_id)
    
    def get_full_persona(self, user_id: str) -> Dict[str, Any]:
        """Get complete persona dump for a user."""
        return self.retriever.get_full_persona_dump(user_id)
    
    def _log_persona_update(
        self,
        user_id: str,
        action: str,
        facts: List[Dict[str, Any]] = None,
        details: Dict[str, Any] = None
    ):
        """
        Log persona update to audit trail.
        
        Args:
            user_id: User identifier
            action: "add", "delete", or "reset"
            facts: List of persona facts (for add)
            details: Additional details (for delete/reset)
        """
        log_entry = {
            "timestamp": datetime.now().isoformat(),
            "user_id": user_id,
            "action": action,
            "version": self.store.get_user_version(user_id)
        }
        
        if facts:
            log_entry["facts"] = [
                {
                    "text": fact["text"],
                    "category": fact["category"],
                    "source": fact["source"],
                    "confidence": fact["confidence"]
                }
                for fact in facts
            ]
        
        if details:
            log_entry["details"] = details
        
        # Write to daily log file
        log_file = self.audit_log_dir / f"persona_audit_{datetime.now().strftime('%Y%m%d')}.jsonl"
        with open(log_file, 'a') as f:
            f.write(json.dumps(log_entry) + "\n")
        
        logger.debug(f"Logged persona {action} for user {user_id}")
    
    def handle_command(self, user_id: str, command: str) -> str:
        """
        Handle persona management commands from terminal.
        
        Args:
            user_id: User identifier
            command: Command string (e.g., "reset persona", "delete preference")
            
        Returns:
            Response message
        """
        command_lower = command.lower().strip()
        
        # Reset persona
        if command_lower == "reset persona":
            self.reset_persona(user_id)
            return "✓ Persona reset complete. All persona data deleted."
        
        # Delete by category
        delete_patterns = {
            "delete preference": "preference",
            "delete preferences": "preference",
            "delete bio": "bio",
            "delete skills": "skill",
            "delete skill": "skill",
            "delete tone": "tone",
            "delete constraints": "do_not_say"
        }
        
        for pattern, category in delete_patterns.items():
            if command_lower.startswith(pattern):
                self.delete_persona_facts(user_id, category=category)
                return f"✓ Deleted all {category} persona facts."
        
        # Show persona
        if command_lower in ["show persona", "view persona", "my persona"]:
            stats = self.get_persona_stats(user_id)
            if not stats["exists"]:
                return "No persona data stored yet."
            
            persona = self.get_persona_context(user_id)
            response = f"\n{'='*60}\n"
            response += f"👤 YOUR PERSONA (v{stats['version']})\n"
            response += f"{'='*60}\n\n"
            response += f"{persona['summary']}\n\n"
            
            if persona["bullet_points"]:
                response += "Key Facts:\n"
                for bullet in persona["bullet_points"]:
                    response += f"  • {bullet}\n"
            
            response += f"\nTotal chunks: {stats['total_chunks']}\n"
            response += f"Categories: {stats['categories']}\n"
            response += f"Last updated: {stats.get('last_updated', 'N/A')}\n"
            response += f"{'='*60}\n"
            
            return response
        
        return "Unknown command. Try: 'reset persona', 'delete preference', 'show persona'"
