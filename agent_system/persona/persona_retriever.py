#!/usr/bin/env python3
"""
Persona Retriever and Summarizer

Retrieves relevant persona chunks and generates fresh summaries for each run.
No caching - every retrieval produces a new summary.
"""

from typing import List, Dict, Any, Optional
from loguru import logger


class PersonaRetriever:
    """
    Retrieves persona chunks and generates fresh summaries.
    """
    
    def __init__(self, persona_store, vllm_client=None):
        """
        Initialize persona retriever.
        
        Args:
            persona_store: PersonaStore instance
            vllm_client: Client for LLM calls (for summarization)
        """
        self.persona_store = persona_store
        self.vllm_client = vllm_client
        logger.info("PersonaRetriever initialized")
    
    def retrieve_and_summarize(
        self,
        user_id: str,
        query: str = None,
        k: int = 10,
        include_raw_chunks: bool = False
    ) -> Dict[str, Any]:
        """
        Retrieve persona chunks and generate fresh summary.
        
        Args:
            user_id: User identifier
            query: Optional query for semantic retrieval
            k: Number of chunks to retrieve
            include_raw_chunks: Whether to include raw chunks in result
            
        Returns:
            Dict with:
                - summary: Fresh persona summary (2-6 sentences)
                - bullet_points: List of key persona facts
                - constraints: List of do-not-say rules
                - raw_chunks: Optional list of retrieved chunks
        """
        # Retrieve chunks
        chunks = self.persona_store.retrieve_persona_chunks(
            user_id=user_id,
            query=query,
            k=k
        )
        
        if not chunks:
            logger.debug(f"No persona found for user {user_id}")
            return {
                "summary": None,
                "bullet_points": [],
                "constraints": [],
                "raw_chunks": [] if include_raw_chunks else None
            }
        
        # Organize by category
        categorized = self._categorize_chunks(chunks)
        
        # Generate fresh summary
        summary = self._generate_summary(chunks, categorized)
        
        # Extract bullet points
        bullet_points = self._extract_bullet_points(categorized)
        
        # Extract constraints (do-not-say)
        constraints = self._extract_constraints(categorized)
        
        result = {
            "summary": summary,
            "bullet_points": bullet_points,
            "constraints": constraints
        }
        
        if include_raw_chunks:
            result["raw_chunks"] = chunks
        
        logger.info(f"Retrieved and summarized {len(chunks)} persona chunks for user {user_id}")
        return result
    
    def _categorize_chunks(self, chunks: List[Dict[str, Any]]) -> Dict[str, List[str]]:
        """Organize chunks by category."""
        categorized = {
            "preference": [],
            "bio": [],
            "skill": [],
            "do_not_say": [],
            "tone": []
        }
        
        for chunk in chunks:
            category = chunk["metadata"].get("category", "preference")
            if category in categorized:
                categorized[category].append(chunk["content"])
        
        return categorized
    
    def _generate_summary(
        self,
        chunks: List[Dict[str, Any]],
        categorized: Dict[str, List[str]]
    ) -> str:
        """
        Generate a fresh persona summary using LLM or template.
        """
        if not self.vllm_client:
            # Fallback to template-based summary
            return self._template_summary(categorized)
        
        try:
            # Build summarization prompt
            prompt = self._build_summary_prompt(chunks)
            
            # Call LLM
            response = self.vllm_client.generate(
                prompt=prompt,
                max_tokens=300,
                temperature=0.3,
                stop=["</summary>", "<|im_end|>"]
            )
            
            # Clean up response
            summary = response.strip()
            if "<summary>" in summary:
                summary = summary.split("<summary>")[1].split("</summary>")[0].strip()
            
            return summary
            
        except Exception as e:
            logger.error(f"LLM summarization failed: {e}, using template")
            return self._template_summary(categorized)
    
    def _build_summary_prompt(self, chunks: List[Dict[str, Any]]) -> str:
        """Build prompt for persona summarization."""
        
        # Format chunks
        chunk_text = "\n".join([f"- {chunk['content']}" for chunk in chunks])
        
        prompt = f"""<|im_start|>system
You are a persona summarization assistant. Generate a concise user persona summary.

Requirements:
- 2-6 sentences maximum
- Focus on the most important traits
- Mention: background/role, key preferences, communication style
- Be specific and actionable
- Use third person ("The user is...")
<|im_end|>
<|im_start|>user
Persona facts:
{chunk_text}

Generate a concise persona summary:
<|im_end|>
<|im_start|>assistant
<summary>
The user"""
        
        return prompt
    
    def _template_summary(self, categorized: Dict[str, List[str]]) -> str:
        """Generate template-based summary when LLM unavailable."""
        parts = []
        
        # Bio
        if categorized["bio"]:
            bio_text = categorized["bio"][0]  # Take first bio fact
            parts.append(f"The user {bio_text.lower()}")
        
        # Skills
        if categorized["skill"]:
            skills = ", ".join(categorized["skill"][:3])  # Top 3 skills
            parts.append(f"They have experience with: {skills}")
        
        # Preferences
        if categorized["preference"]:
            prefs = categorized["preference"][:2]  # Top 2 preferences
            parts.append(f"Key preferences: {'; '.join(prefs)}")
        
        # Tone
        if categorized["tone"]:
            tone = categorized["tone"][0]
            parts.append(f"Communication style: {tone}")
        
        if not parts:
            return "No persona information available."
        
        return ". ".join(parts) + "."
    
    def _extract_bullet_points(self, categorized: Dict[str, List[str]]) -> List[str]:
        """Extract bullet points for key persona facts."""
        bullets = []
        
        # Add top items from each category
        for category in ["bio", "skill", "preference", "tone"]:
            items = categorized.get(category, [])
            for item in items[:3]:  # Top 3 per category
                bullets.append(f"[{category.upper()}] {item}")
        
        return bullets
    
    def _extract_constraints(self, categorized: Dict[str, List[str]]) -> List[str]:
        """Extract do-not-say constraints."""
        return categorized.get("do_not_say", [])
    
    def retrieve_by_category(
        self,
        user_id: str,
        category: str,
        k: int = 10
    ) -> List[Dict[str, Any]]:
        """
        Retrieve persona chunks filtered by category.
        
        Args:
            user_id: User identifier
            category: Category filter (preference|bio|skill|do_not_say|tone)
            k: Number of chunks to retrieve
            
        Returns:
            List of matching persona chunks
        """
        return self.persona_store.retrieve_persona_chunks(
            user_id=user_id,
            k=k,
            filter_dict={"category": category}
        )
    
    def get_full_persona_dump(self, user_id: str) -> Dict[str, Any]:
        """
        Get all persona chunks organized by category.
        
        Args:
            user_id: User identifier
            
        Returns:
            Dict with categorized chunks and stats
        """
        # Get all chunks
        all_chunks = self.persona_store.retrieve_persona_chunks(
            user_id=user_id,
            k=1000  # Large k to get all
        )
        
        # Organize
        categorized = self._categorize_chunks(all_chunks)
        
        # Get stats
        stats = self.persona_store.get_persona_stats(user_id)
        
        return {
            "stats": stats,
            "categorized_chunks": categorized,
            "total_chunks": len(all_chunks)
        }
