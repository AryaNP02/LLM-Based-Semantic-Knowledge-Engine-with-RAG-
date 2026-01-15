"""
VLLM Client Wrapper for Agent Intent Classification

Adapts the vllm_client.py functions to provide a unified interface
for the LLM intent classifier.
"""

from typing import Optional, Dict, Any
from loguru import logger
import vllm_client


class VLLMClient:
    """
    Wrapper class for VLLM client that provides a unified interface
    for the LLM intent classifier.
    
    This adapter allows the intent classifier to use the vllm_client
    functions (infer_4b, infer_1_7b) with a consistent API.
    """
    
    def __init__(
        self,
        model_type: str = "4b",
        api_key: Optional[str] = None,
        default_temperature: float = 0.2,
        default_max_tokens: int = 300
    ):
        """
        Initialize VLLM client wrapper.
        
        Args:
            model_type: Which model to use ("4b" or "1.7b")
            api_key: Optional API key for authentication
            default_temperature: Default temperature for generation
            default_max_tokens: Default max tokens for generation
        """
        self.model_type = model_type
        self.api_key = api_key
        self.default_temperature = default_temperature
        self.default_max_tokens = default_max_tokens
        
        logger.info(
            f"VLLMClient initialized (model={model_type}, "
            f"temp={default_temperature}, max_tokens={default_max_tokens})"
        )
    
    def generate(
        self,
        prompt: str,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        stop: Optional[list] = None,
        **kwargs
    ) -> str:
        """
        Generate text using VLLM model.
        
        Args:
            prompt: Input text prompt
            temperature: Sampling temperature (uses default if None)
            max_tokens: Maximum tokens to generate (uses default if None)
            stop: Stop sequences (not used in current implementation)
            **kwargs: Additional arguments (ignored)
            
        Returns:
            Generated text string
            
        Raises:
            Exception: If VLLM call fails
        """
        temp = temperature if temperature is not None else self.default_temperature
        max_tok = max_tokens if max_tokens is not None else self.default_max_tokens
        
        logger.debug(
            f"Generating with VLLM (model={self.model_type}, "
            f"temp={temp}, max_tokens={max_tok})"
        )
        
        try:
            # Call appropriate model based on type
            if self.model_type == "4b":
                result = vllm_client.infer_4b(
                    prompt=prompt,
                    max_tokens=max_tok,
                    temperature=temp,
                    api_key=self.api_key,
                    enable_thinking=False  # Disable thinking mode for classification
                )
            elif self.model_type == "1.7b":
                result = vllm_client.infer_1_7b(
                    prompt=prompt,
                    max_tokens=max_tok,
                    temperature=temp,
                    api_key=self.api_key
                )
            else:
                raise ValueError(f"Unknown model type: {self.model_type}")
            
            # Check if call was successful
            if not result.get('ok', False):
                error_msg = f"VLLM call failed: {result.get('error', 'Unknown error')}"
                logger.error(error_msg)
                raise Exception(error_msg)
            
            # Extract and return text
            text = result.get('text', '').strip()
            
            logger.debug(f"Generated {len(text)} characters")
            
            return text
            
        except Exception as e:
            logger.error(f"VLLM generation failed: {e}")
            raise
    
    def check_health(self) -> Dict[str, Any]:
        """
        Check if VLLM model endpoint is healthy.
        
        Returns:
            Dict with health status information
        """
        try:
            health = vllm_client.check_model_health(self.model_type)
            return health
        except Exception as e:
            logger.error(f"Health check failed: {e}")
            return {
                'healthy': False,
                'model': self.model_type,
                'error': str(e)
            }
    
    def is_available(self) -> bool:
        """
        Quick check if VLLM is available.
        
        Returns:
            True if VLLM endpoint is reachable, False otherwise
        """
        health = self.check_health()
        return health.get('healthy', False)


def create_vllm_client(
    model_type: str = "4b",
    api_key: Optional[str] = None,
    temperature: float = 0.2,
    max_tokens: int = 300
) -> Optional[VLLMClient]:
    """
    Factory function to create and validate VLLM client.
    
    Args:
        model_type: Which model to use ("4b" or "1.7b")
        api_key: Optional API key
        temperature: Default temperature
        max_tokens: Default max tokens
        
    Returns:
        VLLMClient instance if available, None otherwise
    """
    try:
        client = VLLMClient(
            model_type=model_type,
            api_key=api_key,
            default_temperature=temperature,
            default_max_tokens=max_tokens
        )
        
        # Test connection
        if client.is_available():
            logger.info(f"VLLM client ready (model={model_type})")
            return client
        else:
            logger.warning(f"VLLM model {model_type} not available")
            return None
            
    except Exception as e:
        logger.error(f"Failed to create VLLM client: {e}")
        return None
