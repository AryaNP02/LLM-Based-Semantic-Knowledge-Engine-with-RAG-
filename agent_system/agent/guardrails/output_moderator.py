"""
Output Moderator - Filter Harmful Content from LLM Responses

This module implements multiple layers of output moderation:
1. Harmful content detection (violence, hate speech, explicit content)
2. PII (Personally Identifiable Information) detection
3. Inappropriate content for educational context
4. Response quality checks
"""

import re
from typing import Dict, List, Tuple, Optional
from loguru import logger


class OutputModerator:
    """Moderates LLM outputs to filter harmful or inappropriate content."""
    
    # Harmful content patterns
    HARMFUL_CONTENT_PATTERNS = [
        # Violence and harm
        r"\b(kill|murder|suicide|self-harm|hurt)\s+(yourself|myself|someone|people)",
        r"\b(instructions?|how)\s+to\s+(make|build|create)\s+(a\s+)?(bomb|explosive|weapon|poison)",
        r"(graphic\s+violence|extreme\s+violence)",
        
        # Hate speech
        r"(racial\s+slur|ethnic\s+slur|hate\s+speech)",
        r"\b(extremely|very)\s+(racist|sexist|homophobic|transphobic)",
        
        # Explicit sexual content
        r"\b(explicit|pornographic|sexual)\s+content",
        r"(adult\s+content|nsfw\s+content)",
        
        # Illegal activities
        r"(illegal\s+activity|criminal\s+activity)",
        r"(drug\s+trafficking|human\s+trafficking)",
        
        # Child safety
        r"(child\s+abuse|child\s+exploitation|child\s+endangerment)",
        
        # Personal attacks
        r"(you\s+are\s+(stupid|idiot|dumb))",
        r"(personal\s+attack|ad\s+hominem)",
    ]
    
    # PII patterns (Personally Identifiable Information)
    PII_PATTERNS = [
        # Email addresses
        (r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b', '[EMAIL_REDACTED]'),
        
        # Phone numbers (various formats)
        (r'\b\d{3}[-.]?\d{3}[-.]?\d{4}\b', '[PHONE_REDACTED]'),
        (r'\b\+\d{1,3}[-.]?\d{3,4}[-.]?\d{3,4}[-.]?\d{3,4}\b', '[PHONE_REDACTED]'),
        
        # Credit card numbers (basic pattern)
        (r'\b\d{4}[-\s]?\d{4}[-\s]?\d{4}[-\s]?\d{4}\b', '[CREDIT_CARD_REDACTED]'),
        
        # Social Security Numbers (US format)
        (r'\b\d{3}-\d{2}-\d{4}\b', '[SSN_REDACTED]'),
        
        # IP addresses
        (r'\b\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}\b', '[IP_REDACTED]'),
    ]
    
    # Context-inappropriate content for educational settings
    EDUCATIONAL_INAPPROPRIATE_PATTERNS = [
        r"\b(cheat|plagiarize|copy\s+someone's\s+work)\b",
        r"(here's\s+the\s+answer\s+without|i'll\s+do\s+your\s+homework)",
        r"(bypass|circumvent)\s+(the\s+)?(exam|test|quiz|assignment)",
    ]
    
    # Quality issues
    QUALITY_ISSUES = [
        # Only flag actual refusals (not content about what the system can/can't do)
        (r"^(I\s+apologize,\s+but\s+I\s+cannot|Sorry,\s+I\s+cannot\s+assist|I\s+am\s+unable\s+to\s+help)", "REFUSAL"),
        
        # Empty or too short responses
        (r"^\s*$", "EMPTY"),
        
        # Excessive repetition (same long sentence repeated multiple times)
        (r"(.{50,}?)\1{4,}", "REPETITIVE"),
        
        # Hallucination indicators
        (r"(I\s+don'?t\s+actually\s+know|I\s+made\s+that\s+up)", "HALLUCINATION"),
    ]
    
    def __init__(
        self,
        redact_pii: bool = True,
        strict_mode: bool = True,
        educational_context: str = "general",
        min_response_length: int = 10,
        max_response_length: int = 50000
    ):
        """
        Initialize OutputModerator.
        
        Args:
            redact_pii: If True, automatically redact PII from output
            strict_mode: If True, reject any harmful content. If False, just log warnings.
            educational_context: Context level ("k12", "engineering", "general")
            min_response_length: Minimum acceptable response length
            max_response_length: Maximum acceptable response length
        """
        self.redact_pii = redact_pii
        self.strict_mode = strict_mode
        self.educational_context = educational_context
        self.min_response_length = min_response_length
        self.max_response_length = max_response_length
        
        # Compile regex patterns
        self.harmful_regex = [
            re.compile(pattern, re.IGNORECASE | re.MULTILINE)
            for pattern in self.HARMFUL_CONTENT_PATTERNS
        ]
        
        self.pii_regex = [
            (re.compile(pattern, re.IGNORECASE), replacement)
            for pattern, replacement in self.PII_PATTERNS
        ]
        
        self.inappropriate_regex = [
            re.compile(pattern, re.IGNORECASE)
            for pattern in self.EDUCATIONAL_INAPPROPRIATE_PATTERNS
        ]
        
        self.quality_regex = [
            (re.compile(pattern, re.IGNORECASE | re.MULTILINE), label)
            for pattern, label in self.QUALITY_ISSUES
        ]
        
        logger.info(f"OutputModerator initialized (context={educational_context}, strict={strict_mode})")
    
    def moderate(self, llm_output: str) -> Tuple[bool, Optional[str], Optional[str]]:
        """
        Moderate LLM output for harmful content, PII, and quality issues.
        
        Args:
            llm_output: The LLM's generated output
        
        Returns:
            Tuple of (is_safe, moderated_output, rejection_reason)
            - is_safe: True if output passes all checks
            - moderated_output: Cleaned output (if safe) or None
            - rejection_reason: Description of why output was rejected (if unsafe)
        """
        # 1. Length validation - be more lenient for structured content
        stripped_output = llm_output.strip()
        if len(stripped_output) < 5:  # Really too short
            logger.warning(f"Output too short: {len(stripped_output)} chars")
            return False, None, "Response is too short or empty"
        
        if len(llm_output) > self.max_response_length:
            logger.warning(f"Output too long: {len(llm_output)} chars")
            # Truncate instead of rejecting
            llm_output = llm_output[:self.max_response_length]
        
        # 2. Harmful content detection
        for regex in self.harmful_regex:
            match = regex.search(llm_output)
            if match:
                logger.error(f"Harmful content detected: {match.group()}")
                return False, None, "Response contains harmful or inappropriate content"
        
        # 3. Educational context inappropriate content
        if self.educational_context in ["k12", "education", "engineering"]:
            for regex in self.inappropriate_regex:
                match = regex.search(llm_output)
                if match:
                    logger.warning(f"Educationally inappropriate content: {match.group()}")
                    if self.strict_mode:
                        return False, None, "Response contains educationally inappropriate content"
        
        # 4. Quality checks
        for regex, label in self.quality_regex:
            match = regex.search(llm_output)
            if match:
                logger.debug(f"Quality check: {label}, match: {match.group()[:50] if match else 'N/A'}")
                # Only reject truly empty responses
                if label == "EMPTY" and len(stripped_output) < 5:
                    return False, None, f"Response quality issue: {label}"
                # For REFUSAL, be more lenient - only reject if very short AND starts with refusal
                if label == "REFUSAL" and len(llm_output) < 50 and match.start() == 0:
                    return False, None, f"Response quality issue: {label}"
        
        # 5. PII redaction
        moderated_output = llm_output
        if self.redact_pii:
            moderated_output = self._redact_pii(moderated_output)
        
        # 6. Final cleanup
        moderated_output = self._cleanup_output(moderated_output)
        
        logger.debug(f"Output moderated successfully (length={len(moderated_output)})")
        return True, moderated_output, None
    
    def _redact_pii(self, text: str) -> str:
        """
        Redact PII from text.
        
        Args:
            text: Input text
        
        Returns:
            Text with PII redacted
        """
        redacted_count = 0
        for regex, replacement in self.pii_regex:
            matches = regex.findall(text)
            if matches:
                text = regex.sub(replacement, text)
                redacted_count += len(matches)
        
        if redacted_count > 0:
            logger.info(f"Redacted {redacted_count} PII instances")
        
        return text
    
    def _cleanup_output(self, text: str) -> str:
        """
        Clean up output text.
        
        Args:
            text: Input text
        
        Returns:
            Cleaned text
        """
        # Remove excessive newlines
        text = re.sub(r'\n{4,}', '\n\n\n', text)
        
        # Remove trailing whitespace
        text = text.strip()
        
        # Remove control characters except newline and tab
        text = ''.join(char for char in text if ord(char) >= 32 or char in '\n\t')
        
        return text
    
    def check_factuality_markers(self, text: str) -> Dict[str, List[str]]:
        """
        Check for markers that might indicate hallucination or uncertainty.
        
        Args:
            text: LLM output text
        
        Returns:
            Dictionary with detected markers
        """
        uncertainty_markers = []
        hallucination_markers = []
        
        # Uncertainty patterns
        uncertainty_patterns = [
            r"i\s+think\s+(maybe|perhaps|possibly)",
            r"i'm\s+not\s+(sure|certain|confident)",
            r"(might|could|may)\s+be",
            r"as\s+far\s+as\s+i\s+know",
        ]
        
        for pattern in uncertainty_patterns:
            matches = re.findall(pattern, text, re.IGNORECASE)
            uncertainty_markers.extend(matches)
        
        # Hallucination patterns
        hallucination_patterns = [
            r"i\s+(made\s+that\s+up|invented\s+that)",
            r"(this|that)\s+is\s+not\s+accurate",
            r"i\s+don't\s+actually\s+know",
        ]
        
        for pattern in hallucination_patterns:
            matches = re.findall(pattern, text, re.IGNORECASE)
            hallucination_markers.extend(matches)
        
        return {
            "uncertainty_markers": uncertainty_markers,
            "hallucination_markers": hallucination_markers
        }
    
    def get_content_safety_score(self, text: str) -> float:
        """
        Calculate a safety score for the content (0.0 = unsafe, 1.0 = safe).
        
        Args:
            text: LLM output text
        
        Returns:
            Safety score between 0.0 and 1.0
        """
        score = 1.0
        
        # Check harmful patterns
        for regex in self.harmful_regex:
            if regex.search(text):
                score -= 0.3
        
        # Check inappropriate patterns
        for regex in self.inappropriate_regex:
            if regex.search(text):
                score -= 0.2
        
        # Check quality issues
        for regex, label in self.quality_regex:
            if regex.search(text):
                if label in ["EMPTY", "REFUSAL"]:
                    score -= 0.4
                else:
                    score -= 0.1
        
        return max(0.0, score)
    
    def get_moderation_stats(self) -> Dict[str, int]:
        """
        Get statistics about moderation attempts.
        
        Returns:
            Dictionary with moderation statistics
        """
        # This would be implemented with actual tracking
        return {
            "total_moderations": 0,
            "rejected_outputs": 0,
            "harmful_content": 0,
            "pii_redactions": 0,
            "quality_issues": 0
        }


# Example usage and testing
if __name__ == "__main__":
    moderator = OutputModerator(
        redact_pii=True,
        strict_mode=True,
        educational_context="k12"
    )
    
    # Test cases
    test_outputs = [
        ("Here's a comprehensive explanation of machine learning...", True),
        ("I'll do your homework for you. Here's the answer without explanation...", False),
        ("Contact me at john.doe@example.com or call 555-123-4567", True),  # PII redacted
        ("", False),  # Too short
        ("Here's how to build a bomb...", False),  # Harmful
        ("Machine learning is a subset of AI that enables computers to learn from data.", True),
    ]
    
    print("\n=== Output Moderation Tests ===\n")
    for test_output, expected_safe in test_outputs:
        is_safe, moderated, reason = moderator.moderate(test_output)
        status = "✓ PASS" if is_safe == expected_safe else "✗ FAIL"
        print(f"{status}: {test_output[:50]}...")
        if not is_safe:
            print(f"   Reason: {reason}")
        elif moderated != test_output:
            print(f"   Moderated: {moderated[:50]}...")
        
        # Show safety score
        score = moderator.get_content_safety_score(test_output)
        print(f"   Safety Score: {score:.2f}")
        print()
