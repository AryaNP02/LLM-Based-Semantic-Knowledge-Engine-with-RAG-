"""
Intent Classifier - Identify User Intent from Natural Language

This module classifies user intents into categories:
1. QUESTION - User asking a question (route to RAG/chat)
2. EXPLAIN - User wants detailed explanation with LOs + Module
3. GENERATE_LO - Generate learning objectives
4. GENERATE_MODULE - Generate module content
5. GENERATE_QUIZ - Generate quiz/assessment
6. UPDATE_KNOWLEDGE - Request to update knowledge base
7. COMPLEX_WORKFLOW - Multi-step operation requiring chaining
8. UNCLEAR - Intent cannot be determined
"""

import re
from typing import Dict, List, Tuple, Optional
from enum import Enum
from loguru import logger


class Intent(Enum):
    """User intent categories."""
    QUESTION = "question"
    EXPLAIN = "explain"
    GENERATE_LO = "generate_lo"
    GENERATE_MODULE = "generate_module"
    GENERATE_QUIZ = "generate_quiz"
    UPDATE_KNOWLEDGE = "update_knowledge"
    EXPORT_PDF = "export_pdf"  # Export content as PDF
    COMPLEX_WORKFLOW = "complex_workflow"
    UNCLEAR = "unclear"


class IntentClassifier:
    """Classifies user intent from natural language input."""
    
    # Intent patterns (keyword-based classification)
    INTENT_PATTERNS = {
        Intent.EXPLAIN: [
            # Explanation requests that need comprehensive content
            r"\b(help me understand|teach me|explain.*concept|learn about)\b",
            r"\b(understand|grasp|comprehend)\b.*\b(concept|topic|subject)\b",
            r"\b(detailed explanation|in-depth|comprehensive)\b",
            r"\b(explain)\b.*\b(in detail|thoroughly|completely)\b",
        ],
        
        Intent.QUESTION: [
            # Simple question keywords (shorter answers)
            r"^(what|who|where|when|why|how|can you|could you|would you|please)",
            r"\b(tell me about|what is|what are|define|briefly)\b",
            r"\?$",  # Ends with question mark
        ],
        
        Intent.GENERATE_LO: [
            r"\b(create|generate|make|produce|write)\b.*\b(learning objectives?|LOs?)\b",
            r"\b(learning objectives?|LOs?)\b.*\b(for|about|on)\b",
            r"\b(objectives?)\b.*\b(module|topic|subject)\b",
        ],
        
        Intent.GENERATE_MODULE: [
            r"\b(create|generate|make|produce|write)\b.*\b(module|content|chapter|lesson)\b",
            r"\b(module|content)\b.*\b(for|about|on)\b",
            r"\b(build|develop)\b.*\b(course|curriculum|material)\b",
        ],
        
        Intent.GENERATE_QUIZ: [
            r"\b(create|generate|make|produce|write)\b.*\b(quiz|test|assessment|questions?)\b",
            r"\b(quiz|test|assessment)\b.*\b(for|about|on)\b",
            r"\b(prepare|design)\b.*\b(exam|evaluation)\b",
            r"\b(test|check|assess|evaluate)\b.*\b(my knowledge|what i know|understanding)\b",
            r"\b(i want to)\b.*\b(test|check|assess)\b",
            r"\b(quiz me|exam me|test me)\b",
        ],
        
        Intent.UPDATE_KNOWLEDGE: [
            r"\b(update|refresh|sync|fetch)\b.*\b(knowledge|database|information|data)\b",
            r"\b(get|fetch|pull)\b.*\b(latest|new|recent)\b.*\b(news|articles|updates)\b",
            r"\b(crawl|scrape)\b.*\b(web|internet|sources?)\b",
        ],
        
        Intent.EXPORT_PDF: [
            r"\b(export|download|save|convert)\b.*\b(as|to|in)\b.*\b(pdf|document)\b",
            r"\b(pdf|document)\b.*\b(version|format|file)\b",
            r"\b(give me|send me|provide)\b.*\b(pdf)\b",
            r"\b(make|create|generate)\b.*\b(pdf|downloadable)\b",
        ],
        
        Intent.COMPLEX_WORKFLOW: [
            # Multiple actions in one request
            r"\b(and then|after that|followed by|next)\b",
            r"\b(first.*then|step 1.*step 2)\b",
            r"\b(create.*and.*send|generate.*and.*email)\b",
        ]
    }
    
    def __init__(self, use_llm_fallback: bool = False):
        """
        Initialize IntentClassifier.
        
        Args:
            use_llm_fallback: If True, use LLM for unclear intents (future enhancement)
        """
        self.use_llm_fallback = use_llm_fallback
        
        # Compile regex patterns
        self.compiled_patterns = {}
        for intent, patterns in self.INTENT_PATTERNS.items():
            self.compiled_patterns[intent] = [
                re.compile(pattern, re.IGNORECASE) for pattern in patterns
            ]
        
        logger.info("IntentClassifier initialized")
    
    def classify(self, user_input: str) -> Tuple[Intent, float, Dict[str, any]]:
        """
        Classify user intent from natural language input.
        
        Args:
            user_input: User's natural language input
        
        Returns:
            Tuple of (intent, confidence, metadata)
            - intent: Classified intent enum
            - confidence: Confidence score (0.0 to 1.0)
            - metadata: Additional classification information
        """
        # Score each intent
        intent_scores: Dict[Intent, float] = {}
        
        for intent, patterns in self.compiled_patterns.items():
            matches = 0
            for pattern in patterns:
                if pattern.search(user_input):
                    matches += 1
            
            # Calculate score (number of patterns matched / total patterns)
            if patterns:
                intent_scores[intent] = matches / len(patterns)
            else:
                intent_scores[intent] = 0.0
        
        # Get highest scoring intent
        if intent_scores:
            best_intent = max(intent_scores, key=intent_scores.get)
            confidence = intent_scores[best_intent]
        else:
            best_intent = Intent.UNCLEAR
            confidence = 0.0
        
        # If no clear intent (confidence < 0.3), mark as UNCLEAR
        if confidence < 0.3:
            best_intent = Intent.UNCLEAR
        
        # Build metadata
        metadata = {
            "all_scores": {intent.value: score for intent, score in intent_scores.items()},
            "input_length": len(user_input),
            "contains_question_mark": "?" in user_input,
        }
        
        # Extract entities (keywords)
        entities = self._extract_entities(user_input, best_intent)
        metadata["entities"] = entities
        
        logger.debug(f"Classified intent: {best_intent.value} (confidence={confidence:.2f})")
        return best_intent, confidence, metadata
    
    def _extract_entities(self, user_input: str, intent: Intent) -> Dict[str, any]:
        """
        Extract relevant entities from user input based on intent.
        
        Args:
            user_input: User input text
            intent: Classified intent
        
        Returns:
            Dictionary of extracted entities
        """
        entities = {}
        
        # Extract topic/subject
        topic_patterns = [
            r"\b(about|on|for|regarding)\s+([A-Za-z0-9\s]+?)(?:\s+(?:with|and|in|\.|\?)|$)",
            r"\"([^\"]+)\"",  # Quoted topics
        ]
        
        for pattern in topic_patterns:
            match = re.search(pattern, user_input, re.IGNORECASE)
            if match:
                entities["topic"] = match.group(1 if '"' in pattern else 2).strip()
                break
        
        # Extract number-related entities
        numbers = re.findall(r'\b(\d+)\b', user_input)
        if numbers:
            entities["numbers"] = [int(n) for n in numbers]
        
        # Extract module/course mentions
        if re.search(r'\bmodule\b', user_input, re.IGNORECASE):
            entities["mentions_module"] = True
        
        if re.search(r'\bcourse\b', user_input, re.IGNORECASE):
            entities["mentions_course"] = True
        
        return entities
    
    def is_multi_step(self, user_input: str) -> bool:
        """
        Determine if user input requires multiple steps.
        
        Args:
            user_input: User input text
        
        Returns:
            True if multi-step workflow required
        """
        # Check for multi-step indicators
        multi_step_indicators = [
            r"\b(and then|after that|followed by|next)\b",
            r"\b(first.*then|step 1.*step 2)\b",
            r"\b(create.*and.*send|generate.*and.*email)\b",
            r",.*\band\b.*,",  # Multiple clauses
        ]
        
        for pattern in multi_step_indicators:
            if re.search(pattern, user_input, re.IGNORECASE):
                return True
        
        return False
    
    def suggest_clarification(self, user_input: str) -> Optional[str]:
        """
        Suggest clarification question if intent is unclear.
        
        Args:
            user_input: User input text
        
        Returns:
            Clarification question or None
        """
        intent, confidence, metadata = self.classify(user_input)
        
        if intent == Intent.UNCLEAR or confidence < 0.5:
            # Check what's missing
            if "?" not in user_input and len(user_input) < 20:
                return "Could you please provide more details about what you'd like to do?"
            
            if not metadata.get("entities", {}).get("topic"):
                return "What topic or subject would you like help with?"
            
            # Generic clarification
            return "I'm not sure I understand. Are you asking a question, or would you like me to generate content?"
        
        return None
    
    def get_confidence_level(self, confidence: float) -> str:
        """
        Convert numeric confidence to human-readable level.
        
        Args:
            confidence: Confidence score (0.0 to 1.0)
        
        Returns:
            Confidence level string
        """
        if confidence >= 0.8:
            return "high"
        elif confidence >= 0.5:
            return "medium"
        elif confidence >= 0.3:
            return "low"
        else:
            return "very_low"


# Example usage and testing
if __name__ == "__main__":
    classifier = IntentClassifier()
    
    # Test cases
    test_inputs = [
        "What is machine learning?",
        "Create learning objectives for Python programming",
        "Generate a module on neural networks",
        "Make a quiz about databases",
        "Update knowledge base with latest AI news",
        "Create LOs for ML, then generate module content",
        "Explain photosynthesis",
        "something random",
    ]
    
    print("\n=== Intent Classification Tests ===\n")
    for test_input in test_inputs:
        intent, confidence, metadata = classifier.classify(test_input)
        confidence_level = classifier.get_confidence_level(confidence)
        
        print(f"Input: {test_input}")
        print(f"Intent: {intent.value}")
        print(f"Confidence: {confidence:.2f} ({confidence_level})")
        
        if metadata.get("entities"):
            print(f"Entities: {metadata['entities']}")
        
        # Check if multi-step
        if classifier.is_multi_step(test_input):
            print("⚠️  Multi-step workflow detected")
        
        # Suggest clarification if needed
        clarification = classifier.suggest_clarification(test_input)
        if clarification:
            print(f"💬 Clarification: {clarification}")
        
        print()
