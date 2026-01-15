"""
LLM-Enhanced Intent Classifier with Persona Integration

This module provides advanced intent classification using LLM API calls
and integrates user persona context for more accurate understanding.
"""

import re
import json
from typing import Dict, Any, Tuple, Optional, List
from enum import Enum
from dataclasses import dataclass
from loguru import logger
import sys
from pathlib import Path

# Add parent directories to path for imports
current_dir = Path(__file__).parent
agent_dir = current_dir.parent
sme_dir = agent_dir.parent
if str(sme_dir) not in sys.path:
    sys.path.insert(0, str(sme_dir))

try:
    from .intent_classifier import Intent, IntentClassifier as BaseIntentClassifier
except ImportError:
    from intent_classifier import Intent, IntentClassifier as BaseIntentClassifier

try:
    from persona.persona_manager import PersonaManager
except ImportError:
    logger.warning("PersonaManager not available - persona integration disabled")
    PersonaManager = None


@dataclass
class EnhancedClassificationResult:
    """Result from LLM-enhanced intent classification"""
    intent: Intent
    confidence: float
    metadata: Dict[str, Any]
    reasoning: str
    persona_context: Optional[str] = None
    fallback_used: bool = False
    workflow: Optional[List[Dict[str, Any]]] = None  # LLM-generated workflow plan


class LLMIntentClassifier:
    """
    Advanced intent classifier using LLM API calls with persona integration.
    
    Features:
    - LLM-based classification for nuanced understanding
    - Persona-aware classification (adapts to user background/preferences)
    - Fallback to rule-based classifier when LLM unavailable
    - Confidence scoring and reasoning extraction
    - Multi-step workflow detection
    
    Architecture:
    1. Check if persona available → retrieve user context
    2. Build classification prompt with persona
    3. Call LLM API for classification
    4. Parse response and extract intent + reasoning
    5. Fallback to rule-based if LLM fails
    """
    
    def __init__(
        self,
        config: Optional[Dict[str, Any]] = None,
        vllm_client = None,
        persona_manager: Optional[PersonaManager] = None
    ):
        """
        Initialize LLM-enhanced intent classifier.
        
        Args:
            config: Configuration dict with classification settings
            vllm_client: vLLM client for LLM API calls
            persona_manager: PersonaManager instance for user context
        """
        self.config = config or {}
        self.vllm_client = vllm_client
        self.persona_manager = persona_manager
        
        # Fallback to rule-based classifier
        self.fallback_classifier = BaseIntentClassifier(config)
        
        # Classification settings
        self.llm_enabled = self.config.get("llm_classification", {}).get("enabled", True)
        self.temperature = self.config.get("llm_classification", {}).get("temperature", 0.2)
        self.max_tokens = self.config.get("llm_classification", {}).get("max_tokens", 800)  # Increased from 300 for complex workflows
        self.use_persona = self.config.get("llm_classification", {}).get("use_persona", True)
        
        logger.info(
            f"LLMIntentClassifier initialized "
            f"(llm_enabled={self.llm_enabled}, "
            f"persona_enabled={self.use_persona and persona_manager is not None})"
        )
    
    def classify(
        self,
        user_input: str,
        user_id: str = "default_user",
        conversation_history: Optional[List[Dict]] = None
    ):
        """
        Classify user intent with LLM and persona awareness.
        
        Args:
            user_input: User's message
            user_id: User identifier for persona retrieval
            conversation_history: Recent conversation context
            
        Returns:
            EnhancedClassificationResult if LLM succeeds, or Tuple of (Intent, confidence, metadata) for fallback
        """
        # Try LLM-based classification
        if self.llm_enabled and self.vllm_client:
            try:
                result = self._classify_with_llm(user_input, user_id, conversation_history)
                
                logger.debug(
                    f"LLM classified intent: {result.intent.value} "
                    f"(confidence={result.confidence:.2f}, "
                    f"persona_used={result.persona_context is not None}, "
                    f"has_workflow={result.workflow is not None})"
                )
                
                # Return full EnhancedClassificationResult (not tuple) so workflow is preserved
                return result
                
            except Exception as e:
                logger.warning(f"LLM classification failed: {e}, falling back to rule-based")
        
        # Fallback to rule-based classification (returns tuple for backward compatibility)
        intent, confidence, metadata = self.fallback_classifier.classify(user_input)
        
        logger.debug(
            f"Rule-based classified intent: {intent.value} "
            f"(confidence={confidence:.2f})"
        )
        
        return intent, confidence, metadata
    
    def is_multi_step(self, user_input: str) -> bool:
        """
        Determine if user input requires multiple steps.
        
        This method checks if the user's request involves multiple tasks
        or a complex workflow that needs to be broken down.
        
        Args:
            user_input: User's natural language input
            
        Returns:
            True if multi-step workflow detected, False otherwise
        """
        # For LLM classifier, check if intent is COMPLEX_WORKFLOW
        # or use the fallback classifier's logic
        if self.llm_enabled and self.vllm_client:
            # Quick classification to check for complex workflow
            try:
                intent, _, metadata = self.classify(user_input)
                # Check if LLM classified as complex workflow
                if intent == Intent.COMPLEX_WORKFLOW:
                    return True
                # Check metadata for is_multi_step flag from LLM
                if metadata.get("is_multi_step", False):
                    return True
            except:
                pass
        
        # Fallback to rule-based detection
        return self.fallback_classifier.is_multi_step(user_input)
    
    def suggest_clarification(self, user_input: str, classified_intent: Intent) -> str:
        """
        Suggest clarifying questions when intent is unclear.
        
        Args:
            user_input: User's original input
            classified_intent: The classified intent
            
        Returns:
            Clarification question string
        """
        if classified_intent == Intent.UNCLEAR:
            if self.llm_enabled and self.vllm_client:
                # Use LLM to generate clarification
                prompt = f"""The user said: "{user_input}"

This message is unclear. Generate a helpful clarifying question to understand what they want to do.

Options they might want:
- Ask a question about a topic
- Create learning objectives
- Generate a module/course
- Create a quiz
- Update knowledge base

Respond with a single, friendly clarifying question (1-2 sentences):"""
                
                try:
                    clarification = self.vllm_client.generate(
                        prompt=prompt,
                        temperature=0.7,
                        max_tokens=150
                    )
                    return clarification.strip()
                except:
                    pass
            
            # Fallback clarification
            return "I'm not sure what you'd like me to do. Could you please clarify? For example, would you like me to explain a topic, create learning materials, or generate a quiz?"
        
        # For other intents, suggest what was understood
        intent_messages = {
            Intent.QUESTION: "I understand you have a question. Could you provide more details about what you'd like to know?",
            Intent.GENERATE_LO: "I can help create learning objectives. What topic should I focus on?",
            Intent.GENERATE_MODULE: "I can generate a learning module. What subject or topic should it cover?",
            Intent.GENERATE_QUIZ: "I can create a quiz. What topic should the quiz cover, and how many questions would you like?",
            Intent.UPDATE_KNOWLEDGE: "I can update the knowledge base. What specific area or topic should I refresh?",
            Intent.COMPLEX_WORKFLOW: "I understand you want multiple things done. Could you break down what you need in order?"
        }
        
        return intent_messages.get(classified_intent, "Could you provide more details about what you need?")
    
    def _classify_with_llm(
        self,
        user_input: str,
        user_id: str,
        conversation_history: Optional[List[Dict]] = None
    ) -> EnhancedClassificationResult:
        """
        Perform LLM-based intent classification with persona context.
        
        Args:
            user_input: User's message
            user_id: User identifier
            conversation_history: Recent conversation
            
        Returns:
            EnhancedClassificationResult with intent and reasoning
        """
        # Get persona context if available
        persona_context = None
        if self.use_persona and self.persona_manager:
            try:
                persona_data = self.persona_manager.get_persona_context(
                    user_id=user_id,
                    query=user_input
                )
                if persona_data:
                    persona_context = persona_data.get("summary", "")
            except Exception as e:
                logger.warning(f"Failed to retrieve persona: {e}")
        
        # Build classification prompt
        prompt = self._build_classification_prompt(
            user_input,
            persona_context,
            conversation_history
        )
        
        # Call LLM
        response = self._call_llm(prompt)
        
        # Parse response
        result = self._parse_llm_response(response, user_input, persona_context)
        
        return result
    
    def _build_classification_prompt(
        self,
        user_input: str,
        persona_context: Optional[str],
        conversation_history: Optional[List[Dict]]
    ) -> str:
        """
        Build classification prompt with persona and context.
        
        Args:
            user_input: User's message
            persona_context: User persona summary
            conversation_history: Recent messages
            
        Returns:
            Classification prompt string
        """
        prompt = """You are an intent classification system for an AI learning assistant.

Your task is to classify the user's intent into ONE of these categories:

1. QUESTION - User asks a simple question (needs quick answer)
   Examples: "What is machine learning?", "Define API", "Who invented Python?"

2. EXPLAIN - User wants detailed explanation/teaching (needs LOs + Module)
   Examples: "Help me understand transformers", "Teach me about neural networks", "Explain the concept of recursion"

3. GENERATE_LO - User wants to create learning objectives/outcomes
   Examples: "Create LOs for Python", "Generate learning objectives about databases"

4. GENERATE_MODULE - User wants to create a learning module/course content
   Examples: "Create a module on data structures", "Build a lesson about APIs"

5. GENERATE_QUIZ - User wants to create a quiz or assessment (including self-assessment, testing knowledge, exam preparation)
   Examples: "Make a quiz on algorithms", "Generate test questions about ML", "I want to test my knowledge on X", "Create an exam on Y", "Quiz me on Z"

6. UPDATE_KNOWLEDGE - User wants to update/refresh the knowledge base
   Examples: "Update with latest AI news", "Refresh knowledge base", "Add new information"

7. COMPLEX_WORKFLOW - User wants multiple tasks done together
   Examples: "Create module with quiz and LOs for Python", "Generate full course on ML"

8. UNCLEAR - Intent is ambiguous or not related to learning tasks
   Examples: "Hello", "Thanks", unclear requests

"""
        
        # Add persona context if available
        if persona_context:
            prompt += f"""
============================================================
👤 USER PERSONA CONTEXT
============================================================
{persona_context}

Consider the user's background, skills, and preferences when classifying intent.
For example:
- If user is a beginner, simple questions are more likely
- If user is an instructor, LO/module generation is more likely
- If user has specific skill gaps, topic-related questions are more likely
============================================================

"""
        
        # Add conversation context if available
        if conversation_history and len(conversation_history) > 0:
            prompt += """
============================================================
📝 RECENT CONVERSATION CONTEXT
============================================================
"""
            for msg in conversation_history[-3:]:  # Last 3 messages
                role = msg.get("role", "user")
                content = msg.get("content", "")
                # Truncate long messages to focus on key parts
                if len(content) > 200:
                    content = content[:200] + "..."
                prompt += f"{role.upper()}: {content}\n"
            prompt += """
IMPORTANT: When analyzing the current message:
- If the user uses pronouns like "it", "the same", "that", "this", etc., resolve them to the actual topic from conversation history
- Extract the SPECIFIC topic being referenced, not the pronoun itself
- For example: if previous message was about "Recurrent Neural Networks" and current is "quiz me on the same", extract topic as "Recurrent Neural Networks"
============================================================

"""
        
        # Add current message and instructions
        prompt += f"""
CURRENT USER MESSAGE:
"{user_input}"

INSTRUCTIONS:
1. Analyze the user's message considering their persona and conversation history
2. Classify the PRIMARY intent category
3. Provide a confidence score (0.0 to 1.0)
4. Extract key entities (topics, subjects, specific requests)
5. **IMPORTANT**: Create a complete execution plan with tasks if this requires workflow
6. Determine task dependencies and parameters

TASK TYPES AVAILABLE:
- rag_query: Answer a question using knowledge base (use for simple questions)
- generate_lo: Generate learning objectives
- generate_module: Generate module/course content (can include export_pdf in parameters)
- generate_quiz: Create quiz/assessment questions (can include export_pdf in parameters)
- EXPLAIN: Comprehensive explanation (will expand to generate_lo + generate_module)
- export_pdf: Export content as PDF (should follow EXPLAIN, generate_module, or generate_quiz)
- update_knowledge: Update knowledge base

IMPORTANT: If user asks to export/save quiz or module as PDF, set export_pdf=true in the task parameters!

REQUIRED OUTPUT FORMAT (JSON):
{{
    "intent": "QUESTION|EXPLAIN|GENERATE_LO|GENERATE_MODULE|GENERATE_QUIZ|UPDATE_KNOWLEDGE|EXPORT_PDF|COMPLEX_WORKFLOW|UNCLEAR",
    "confidence": 0.95,
    "reasoning": "Brief explanation of why this intent was chosen",
    "entities": {{
        "topics": ["main", "topics"],
        "num_questions": 10,  // For quiz generation
        "export_pdf": false,  // Whether user wants PDF export
        "difficulty": "medium",  // For quiz: easy/medium/hard
        "email": "user@example.com"  // Email address if user wants results emailed
    }},
    "workflow": [
        {{
            "task_type": "generate_lo",
            "parameters": {{
                "topic": "extracted topic",
                "n_los": 5
            }},
            "depends_on": []
        }},
        {{
            "task_type": "generate_module", 
            "parameters": {{
                "topic": "same topic",
                "export_pdf": true  // Only if user asked for it
            }},
            "depends_on": ["task_0001"]
        }}
    ]
}}

EXAMPLES:
User: "Help me understand transformers"
→ intent: EXPLAIN, workflow: [generate_lo, generate_module]

User: "Create a quiz on neural networks with 15 questions"
→ intent: GENERATE_QUIZ, workflow: [generate_quiz], entities: {{num_questions: 15}}

User: "Generate module on Python and export as PDF"
→ intent: GENERATE_MODULE, workflow: [generate_module with export_pdf=true]

User: "Create a quiz on machine learning and export to PDF"
→ intent: GENERATE_QUIZ, workflow: [generate_quiz with export_pdf=true]

User: "Make a quiz on attention mechanisms and save as PDF"
→ intent: GENERATE_QUIZ, workflow: [{{task_type: "generate_quiz", parameters: {{topic: "attention mechanisms", export_pdf: true}}}}]

User: "Create a module on transformers and email it to john@example.com"
→ intent: GENERATE_MODULE, entities: {{email: "john@example.com"}}, workflow: [generate_module with export_pdf=true]

User: "Generate quiz on Python and send to student@university.edu"
→ intent: GENERATE_QUIZ, entities: {{email: "student@university.edu"}}, workflow: [generate_quiz with export_pdf=true]

IMPORTANT: If user provides an email address, extract it to entities.email and automatically enable PDF export!

Respond with ONLY the JSON, no additional text.
"""
        
        return prompt
    
    def _call_llm(self, prompt: str) -> str:
        """
        Call LLM API with classification prompt.
        
        Args:
            prompt: Classification prompt
            
        Returns:
            LLM response text
        """
        if not self.vllm_client:
            raise ValueError("vLLM client not available")
        
        try:
            # Support three types of clients:
            # 1. VLLMClient wrapper (with generate method)
            # 2. Custom vllm_client module (with infer_4b function)
            # 3. OpenAI client (with chat.completions.create)
            
            # Check for VLLMClient wrapper (has generate method)
            if hasattr(self.vllm_client, 'generate') and hasattr(self.vllm_client, 'model_type'):
                # This is VLLMClient wrapper from vllm_wrapper.py
                response = self.vllm_client.generate(
                    prompt=prompt,
                    temperature=self.temperature,
                    max_tokens=self.max_tokens
                )
                return response
            
            # Check if it's a module with infer_4b function
            elif hasattr(self.vllm_client, 'infer_4b'):
                result = self.vllm_client.infer_4b(
                    prompt=prompt,
                    temperature=self.temperature,
                    max_tokens=self.max_tokens,
                    enable_thinking=False
                )
                if result.get('ok'):
                    return result.get('text', '')
                else:
                    raise Exception(f"vLLM call failed: {result.get('error')}")
            
            # Try OpenAI-compatible client
            elif hasattr(self.vllm_client, 'chat'):
                response = self.vllm_client.chat.completions.create(
                    model="Qwen/Qwen2.5-3B-Instruct",
                    messages=[{"role": "user", "content": prompt}],
                    temperature=self.temperature,
                    max_tokens=self.max_tokens,
                    stop=["```", "\n\n\n"]
                )
                return response.choices[0].message.content
            
            # Unknown client type
            else:
                raise ValueError(f"Unknown vllm_client type: {type(self.vllm_client)}, has attributes: {dir(self.vllm_client)}")
            
        except Exception as e:
            logger.error(f"LLM API call failed: {e}")
            raise
    
    def _parse_llm_response(
        self,
        response: str,
        user_input: str,
        persona_context: Optional[str]
    ) -> EnhancedClassificationResult:
        """
        Parse LLM response and extract classification result.
        
        Args:
            response: LLM response text
            user_input: Original user input
            persona_context: User persona summary
            
        Returns:
            EnhancedClassificationResult
        """
        try:
            # Try to extract JSON from response
            json_match = re.search(r'\{.*\}', response, re.DOTALL)
            if json_match:
                data = json.loads(json_match.group(0))
            else:
                # Try parsing entire response as JSON
                data = json.loads(response)
            
            # Extract fields
            intent_str = data.get("intent", "UNCLEAR").upper()
            confidence = float(data.get("confidence", 0.5))
            reasoning = data.get("reasoning", "No reasoning provided")
            entities = data.get("entities", {})
            is_multi_step = data.get("is_multi_step", False)
            workflow = data.get("workflow", None)  # NEW: Extract LLM-generated workflow
            
            # Map string to Intent enum
            try:
                intent = Intent[intent_str]
            except KeyError:
                logger.warning(f"Unknown intent '{intent_str}', defaulting to UNCLEAR")
                intent = Intent.UNCLEAR
                confidence = 0.3
            
            # Log workflow if provided
            if workflow:
                logger.info(f"✅ LLM generated workflow with {len(workflow)} tasks")
                for idx, task in enumerate(workflow):
                    logger.debug(f"  Task {idx+1}: {task.get('task_type')} - {task.get('parameters', {})}")
            else:
                logger.debug("No workflow in LLM response, will use TaskPlanner")
            
            # Build metadata (include all entity fields for flexibility)
            metadata = {
                "topics": entities.get("topics", []),
                "action_verbs": entities.get("action_verbs", []),
                "specific_requests": entities.get("specific_requests", []),
                "num_questions": entities.get("num_questions"),
                "export_pdf": entities.get("export_pdf", False),
                "difficulty": entities.get("difficulty", "medium"),
                "is_multi_step": is_multi_step or (workflow and len(workflow) > 1),
                "has_persona": persona_context is not None,
                "classification_method": "llm",
                "has_workflow": workflow is not None
            }
            
            return EnhancedClassificationResult(
                intent=intent,
                confidence=confidence,
                metadata=metadata,
                reasoning=reasoning,
                persona_context=persona_context,
                fallback_used=False,
                workflow=workflow  # NEW: Include workflow in result
            )
            
        except Exception as e:
            logger.error(f"Failed to parse LLM response: {e}")
            logger.debug(f"Raw response: {response}")
            
            # Fallback to rule-based classification
            intent, confidence, metadata = self.fallback_classifier.classify(user_input)
            
            return EnhancedClassificationResult(
                intent=intent,
                confidence=confidence,
                metadata=metadata,
                reasoning="Failed to parse LLM response, used rule-based fallback",
                persona_context=persona_context,
                fallback_used=True
            )
    
    def classify_with_full_result(
        self,
        user_input: str,
        user_id: str = "default_user",
        conversation_history: Optional[List[Dict]] = None
    ) -> EnhancedClassificationResult:
        """
        Classify and return full enhanced result with reasoning.
        
        Args:
            user_input: User's message
            user_id: User identifier
            conversation_history: Recent conversation
            
        Returns:
            EnhancedClassificationResult with all details
        """
        if self.llm_enabled and self.vllm_client:
            try:
                return self._classify_with_llm(user_input, user_id, conversation_history)
            except Exception as e:
                logger.warning(f"LLM classification failed: {e}")
        
        # Fallback
        intent, confidence, metadata = self.fallback_classifier.classify(user_input)
        
        return EnhancedClassificationResult(
            intent=intent,
            confidence=confidence,
            metadata=metadata,
            reasoning="Rule-based classification used",
            persona_context=None,
            fallback_used=True
        )


# Example usage and testing
if __name__ == "__main__":
    # Test without LLM
    print("Testing LLM Intent Classifier (fallback mode)...\n")
    
    classifier = LLMIntentClassifier()
    
    test_cases = [
        "What is machine learning?",
        "Create learning objectives for Python programming",
        "Generate a module on data structures with quiz",
        "Update knowledge base with latest AI news",
        "Hello there!"
    ]
    
    for test_input in test_cases:
        intent, confidence, metadata = classifier.classify(test_input)
        print(f"Input: {test_input}")
        print(f"Intent: {intent.value} (confidence={confidence:.2f})")
        print(f"Metadata: {metadata}")
        print("-" * 60)
