#!/usr/bin/env python3
"""
Persona Extraction Module

Extracts persona facts from user messages using LLM.
Handles chunking, categorization, and confidence scoring.
"""

import re
from typing import List, Dict, Any
from loguru import logger


class PersonaExtractor:
    """
    Extracts persona facts from user messages.
    
    Uses LLM to identify:
    - Preferences (likes/dislikes)
    - Bio info (role, background, experience)
    - Skills (languages, tools, domains)
    - Do-not-say rules (topics to avoid)
    - Tone preferences (formal/casual, concise/detailed)
    """
    
    def __init__(self, vllm_client=None):
        """
        Initialize persona extractor.
        
        Args:
            vllm_client: Client for LLM calls (from sme.chat.vllm_client)
        """
        self.vllm_client = vllm_client
        logger.info("PersonaExtractor initialized")
    
    def extract_from_message(
        self,
        message: str,
        conversation_history: List[Dict[str, str]] = None
    ) -> List[Dict[str, Any]]:
        """
        Extract persona facts from a user message.
        
        Args:
            message: User's message
            conversation_history: Recent conversation context
            
        Returns:
            List of extracted persona facts with:
                - text: atomic persona fact
                - category: preference|bio|skill|do_not_say|tone
                - confidence: 0-1 score
                - reasoning: why this was extracted
        """
        if not self.vllm_client:
            logger.warning("No vLLM client configured, using rule-based extraction")
            return self._rule_based_extract(message)
        
        try:
            # Build extraction prompt
            prompt = self._build_extraction_prompt(message, conversation_history)
            
            # Call LLM
            response = self.vllm_client.generate(
                prompt=prompt,
                max_tokens=1000,
                temperature=0.1,  # Low temperature for factual extraction
                stop=["</analysis>"]
            )
            
            # Parse response
            facts = self._parse_extraction_response(response)
            
            logger.info(f"Extracted {len(facts)} persona facts from message")
            return facts
            
        except Exception as e:
            logger.error(f"LLM extraction failed: {e}, falling back to rules")
            return self._rule_based_extract(message)
    
    def _build_extraction_prompt(
        self,
        message: str,
        conversation_history: List[Dict[str, str]] = None
    ) -> str:
        """Build prompt for persona extraction."""
        
        context = ""
        if conversation_history:
            context = "Recent conversation:\n"
            for turn in conversation_history[-3:]:  # Last 3 turns
                role = turn.get("role", "user")
                content = turn.get("content", "")
                context += f"{role}: {content}\n"
            context += "\n"
        
        prompt = f"""<|im_start|>system
You are a persona extraction assistant. Your job is to identify facts about the user from their messages.

Extract ONLY information that the user explicitly states or strongly implies about themselves.
Do NOT extract:
- General questions or requests
- Information about topics (extract only user's relation to topics)
- Hallucinated or assumed information

For each fact, provide:
1. The atomic fact (1-2 sentences, key-value style when possible)
2. Category: preference, bio, skill, do_not_say, or tone
3. Confidence: 0.0 to 1.0
4. Brief reasoning

Categories:
- preference: likes, dislikes, preferred approaches
- bio: role, background, experience, identity
- skill: programming languages, tools, domains of expertise
- do_not_say: topics to avoid, things not to mention
- tone: communication style preferences (concise, detailed, formal, casual)

Format your response as:
<fact>
text: [atomic fact]
category: [category]
confidence: [0.0-1.0]
reasoning: [why extracted]
</fact>

If no persona information is present, respond with:
<no_facts/>
<|im_end|>
<|im_start|>user
{context}Current message: {message}

Extract persona facts from the current message:
<|im_end|>
<|im_start|>assistant
<analysis>
"""
        
        return prompt
    
    def _parse_extraction_response(self, response: str) -> List[Dict[str, Any]]:
        """Parse LLM response into structured facts."""
        facts = []
        
        # Check for no facts
        if "<no_facts/>" in response or "<no_facts>" in response:
            return facts
        
        # Extract fact blocks
        fact_pattern = r"<fact>(.*?)</fact>"
        fact_blocks = re.findall(fact_pattern, response, re.DOTALL)
        
        for block in fact_blocks:
            try:
                # Parse fields
                text_match = re.search(r"text:\s*(.+?)(?:\n|$)", block)
                category_match = re.search(r"category:\s*(\w+)", block)
                confidence_match = re.search(r"confidence:\s*([\d.]+)", block)
                reasoning_match = re.search(r"reasoning:\s*(.+?)(?:\n|$)", block)
                
                if text_match and category_match and confidence_match:
                    fact = {
                        "text": text_match.group(1).strip(),
                        "category": category_match.group(1).strip().lower(),
                        "confidence": float(confidence_match.group(1)),
                        "reasoning": reasoning_match.group(1).strip() if reasoning_match else ""
                    }
                    
                    # Validate category
                    valid_categories = ["preference", "bio", "skill", "do_not_say", "tone"]
                    if fact["category"] in valid_categories:
                        # Validate confidence
                        fact["confidence"] = max(0.0, min(1.0, fact["confidence"]))
                        facts.append(fact)
                    else:
                        logger.warning(f"Invalid category: {fact['category']}")
                        
            except Exception as e:
                logger.warning(f"Failed to parse fact block: {e}")
                continue
        
        return facts
    
    def _rule_based_extract(self, message: str) -> List[Dict[str, Any]]:
        """
        Fallback rule-based extraction for when LLM is unavailable.
        Uses simple pattern matching.
        """
        facts = []
        message_lower = message.lower()
        
        # Preference patterns
        preference_patterns = [
            (r"i (like|love|prefer|enjoy) (.+)", 0.7),
            (r"i (don't like|dislike|hate|avoid) (.+)", 0.7),
            (r"my favorite (.+) is (.+)", 0.8),
        ]
        
        for pattern, confidence in preference_patterns:
            matches = re.findall(pattern, message_lower)
            for match in matches:
                text = f"Prefers {match[1] if len(match) > 1 else match[0]}"
                facts.append({
                    "text": text,
                    "category": "preference",
                    "confidence": confidence,
                    "reasoning": "Pattern-based extraction"
                })
        
        # Bio patterns
        bio_patterns = [
            (r"i am (a |an )?(.+?)(student|developer|engineer|researcher|professor)", 0.8),
            (r"i('m| am) studying (.+)", 0.8),
            (r"i work (on|with|in) (.+)", 0.7),
        ]
        
        for pattern, confidence in bio_patterns:
            matches = re.findall(pattern, message_lower)
            for match in matches:
                text = f"Role/Background: {' '.join(match)}"
                facts.append({
                    "text": text,
                    "category": "bio",
                    "confidence": confidence,
                    "reasoning": "Pattern-based extraction"
                })
        
        # Skill patterns
        skill_patterns = [
            (r"i (know|use|work with|program in) (python|java|c\+\+|javascript|rust|go|c#)", 0.8),
            (r"i('m| am) (good at|experienced with|familiar with) (.+)", 0.7),
        ]
        
        for pattern, confidence in skill_patterns:
            matches = re.findall(pattern, message_lower)
            for match in matches:
                text = f"Skill: {match[-1]}"
                facts.append({
                    "text": text,
                    "category": "skill",
                    "confidence": confidence,
                    "reasoning": "Pattern-based extraction"
                })
        
        # Tone patterns
        tone_patterns = [
            (r"(keep it|be|make it) (brief|concise|short)", 0.7, "prefers_concise: true"),
            (r"(explain|tell me|give me) (more detail|everything|in depth)", 0.7, "prefers_detailed: true"),
            (r"(be|stay) (formal|professional)", 0.8, "tone: formal"),
            (r"(be|stay) (casual|informal|friendly)", 0.8, "tone: casual"),
        ]
        
        for pattern, confidence, text in tone_patterns:
            if re.search(pattern, message_lower):
                facts.append({
                    "text": text,
                    "category": "tone",
                    "confidence": confidence,
                    "reasoning": "Pattern-based extraction"
                })
        
        return facts
    
    def chunk_persona_fact(self, fact: str) -> List[str]:
        """
        Convert a persona fact into atomic chunks.
        
        Args:
            fact: Raw persona fact
            
        Returns:
            List of atomic chunks (1-2 sentences or key-value pairs)
        """
        # If already concise (< 100 chars), return as-is
        if len(fact) < 100:
            return [fact.strip()]
        
        # Split by sentences
        sentences = re.split(r'[.!?]+', fact)
        sentences = [s.strip() for s in sentences if s.strip()]
        
        # Group into chunks of max 2 sentences
        chunks = []
        for i in range(0, len(sentences), 2):
            chunk = '. '.join(sentences[i:i+2])
            if chunk:
                chunks.append(chunk + '.')
        
        return chunks if chunks else [fact]
    
    def validate_persona_fact(self, fact: Dict[str, Any]) -> bool:
        """
        Validate a persona fact for safety and quality.
        
        Args:
            fact: Persona fact dict
            
        Returns:
            True if valid, False if should be rejected
        """
        text = fact.get("text", "").lower()
        
        # Check for sensitive info (basic checks)
        sensitive_patterns = [
            r"\b\d{3}-\d{2}-\d{4}\b",  # SSN
            r"\b\d{16}\b",  # Credit card
            r"password",
            r"credit card",
            r"bank account",
        ]
        
        for pattern in sensitive_patterns:
            if re.search(pattern, text):
                logger.warning(f"Rejected persona fact containing sensitive info: {text[:50]}")
                return False
        
        # Check for harmful content (basic checks)
        harmful_keywords = ["hate", "kill", "harm", "illegal", "violence"]
        if any(keyword in text for keyword in harmful_keywords):
            logger.warning(f"Rejected potentially harmful persona fact: {text[:50]}")
            return False
        
        # Check minimum quality
        if len(text.strip()) < 3:
            return False
        
        return True
