"""
Intelligent Agent Module - Part E Implementation

This module provides an intelligent orchestration layer for educational AI:

Components:
-----------
1. Core (core/)
   - IntentClassifier: Classifies user intent from natural language
   - TaskPlanner: Decomposes requests into executable workflows
   - ToolRouter: Routes tasks to appropriate SME services
   - AgentOrchestrator: Main orchestrator tying everything together

2. Guardrails (guardrails/)
   - InputValidator: Prevents prompt injection and malicious inputs
   - OutputModerator: Filters harmful content from LLM outputs

3. Memory (memory/)
   - ConversationManager: Manages multi-turn conversation context

4. Utils (utils/)
   - CrawlerIntegration: Integrates AI news pipeline for knowledge updates

5. API (api.py)
   - FastAPI server with REST endpoints

Usage:
------
# Start the agent API server
python api.py

# Or with custom port
uvicorn api:app --host 0.0.0.0 --port 8001 --reload

# Example request
curl -X POST http://localhost:8001/agent/chat \\
  -H "Content-Type: application/json" \\
  -d '{"message": "What is machine learning?", "course_id": "CS101"}'

Configuration:
--------------
Edit conf/agent_config.yaml to customize:
- Guardrails strictness
- Memory settings
- Crawler integration
- API server settings
"""

from .core import IntentClassifier, TaskPlanner, ToolRouter, AgentOrchestrator
from .guardrails import InputValidator, OutputModerator
from .memory import ConversationManager
from .utils import CrawlerIntegration

__version__ = "1.0.0"

__all__ = [
    'AgentOrchestrator',
    'IntentClassifier',
    'TaskPlanner',
    'ToolRouter',
    'InputValidator',
    'OutputModerator',
    'ConversationManager',
    'CrawlerIntegration'
]
