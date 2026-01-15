"""
Agent API Server - FastAPI Endpoints for Intelligent Agent

This module provides REST API endpoints:
1. POST /agent/chat - Send message to agent
2. POST /agent/update-knowledge - Trigger knowledge base update
3. GET /agent/status - Get agent and crawler status
4. GET /agent/history/{session_id} - Get conversation history
5. POST /agent/session/create - Create new session
6. DELETE /agent/session/{session_id} - Close session
"""

import sys
import os
from pathlib import Path
from typing import Dict, List, Optional, Any

# Add parent directories to path
AGENT_DIR = Path(__file__).resolve().parent
SME_DIR = AGENT_DIR.parent
ROOT_DIR = SME_DIR.parent

sys.path.insert(0, str(AGENT_DIR))
sys.path.insert(0, str(SME_DIR))
sys.path.insert(0, str(ROOT_DIR))

from fastapi import FastAPI, HTTPException, Request, BackgroundTasks
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from loguru import logger
import yaml
import asyncio
import json
from datetime import datetime

from core.orchestrator import AgentOrchestrator
from utils.crawler_integration import CrawlerIntegration


# Pydantic models for API
class ChatRequest(BaseModel):
    """Request model for chat endpoint."""
    message: str = Field(..., description="User message", min_length=1, max_length=10000)
    session_id: Optional[str] = Field(None, description="Session ID (creates new if not provided)")
    course_id: Optional[str] = Field(None, description="Course ID override")
    user_id: Optional[str] = Field(None, description="User ID")
    metadata: Optional[Dict[str, Any]] = Field(None, description="Additional metadata")


class ChatResponse(BaseModel):
    """Response model for chat endpoint."""
    status: str
    intent: Optional[str] = None
    confidence: Optional[float] = None
    message: str
    session_id: Optional[str] = None
    tasks_executed: Optional[int] = None
    processing_time_seconds: Optional[float] = None
    timestamp: str


class AsyncChatRequest(BaseModel):
    """Request model for async chat endpoint."""
    message: str = Field(..., description="User message", min_length=1, max_length=10000)
    session_id: Optional[str] = Field(None, description="Session ID")
    course_id: Optional[str] = Field(None, description="Course ID override")
    user_id: Optional[str] = Field(None, description="User ID")
    metadata: Optional[Dict[str, Any]] = Field(None, description="Additional metadata")


class AsyncChatResponse(BaseModel):
    """Response model for async chat endpoint."""
    status: str
    job_id: str
    message: str
    session_id: Optional[str] = None
    timestamp: str


class UpdateKnowledgeRequest(BaseModel):
    """Request model for knowledge update endpoint."""
    mode: str = Field("once", description="Update mode: 'once', 'start', 'start-fast', 'start-test'")
    wait: bool = Field(False, description="Wait for update to complete")


class UpdateKnowledgeResponse(BaseModel):
    """Response model for knowledge update endpoint."""
    status: str
    message: str
    started_at: Optional[str] = None


class SessionCreateRequest(BaseModel):
    """Request model for session creation."""
    user_id: str = Field(..., description="User ID")
    course_id: Optional[str] = Field(None, description="Course ID")
    metadata: Optional[Dict[str, Any]] = Field(None, description="Session metadata")


class SessionCreateResponse(BaseModel):
    """Response model for session creation."""
    session_id: str
    user_id: str
    course_id: Optional[str] = None
    created_at: str


# Load configuration early for CORS setup
config_path = AGENT_DIR / "conf" / "agent_config.yaml"
with open(config_path, 'r') as f:
    GLOBAL_CONFIG = yaml.safe_load(f)

# Initialize FastAPI app
app = FastAPI(
    title="Intelligent Agent API",
    description="REST API for educational AI agent with guardrails, memory, and tool orchestration",
    version="1.0.0"
)

# Add CORS middleware (must be done before startup)
api_config = GLOBAL_CONFIG.get("api", {})
cors_origins = api_config.get("cors_origins", ["http://localhost:3000"])

app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

logger.info(f"CORS enabled for: {cors_origins}")

# Global agent instance
agent: Optional[AgentOrchestrator] = None

# Job store for async tasks
async_jobs: Dict[str, Dict[str, Any]] = {}
job_lock = asyncio.Lock()


@app.on_event("startup")
async def startup_event():
    """Initialize agent on startup."""
    global agent
    
    # Use global configuration
    config = GLOBAL_CONFIG
    
    try:
        agent_config = config.get("agent", {})
        intent_config = config.get("intent_classification", {})
        llm_config = intent_config.get("llm_classification", {})
        persona_config = intent_config.get("persona", {})
        
        # Initialize VLLM client if LLM classification enabled
        vllm_client = None
        use_llm_classifier = llm_config.get("enabled", False)
        
        if use_llm_classifier:
            try:
                # Import VLLM wrapper
                sys.path.insert(0, str(AGENT_DIR))
                from vllm_wrapper import create_vllm_client
                
                vllm_client = create_vllm_client(
                    model_type="4b",
                    temperature=llm_config.get("temperature", 0.2),
                    max_tokens=llm_config.get("max_tokens", 300)
                )
                
                if vllm_client:
                    logger.info("VLLM client initialized successfully")
                else:
                    logger.warning("VLLM client not available, falling back to rule-based classifier")
                    use_llm_classifier = False
                    
            except Exception as e:
                logger.warning(f"Failed to initialize VLLM client: {e}, using rule-based classifier")
                vllm_client = None
                use_llm_classifier = False
        
        # Initialize persona manager if enabled
        persona_manager = None
        use_persona = persona_config.get("enabled", False) and llm_config.get("use_persona", False)
        
        if use_persona and vllm_client:
            try:
                sys.path.insert(0, str(SME_DIR))
                from persona.persona_manager import PersonaManager
                
                persona_manager = PersonaManager(
                    config={"persona": persona_config},
                    vllm_client=vllm_client
                )
                logger.info("Persona manager initialized successfully")
                
            except Exception as e:
                logger.warning(f"Failed to initialize persona manager: {e}")
                persona_manager = None
        
        # Initialize agent
        agent = AgentOrchestrator(
            course_id=agent_config.get("default_course_id"),
            user_id=agent_config.get("default_user_id", "anonymous"),
            enable_guardrails=agent_config.get("enable_guardrails", True),
            enable_memory=agent_config.get("enable_memory", True),
            enable_crawler=agent_config.get("enable_crawler", True),
            strict_mode=agent_config.get("strict_mode", True),
            use_llm_classifier=use_llm_classifier,
            vllm_client=vllm_client,
            persona_manager=persona_manager,
            config=config
        )
        
        logger.info(
            f"Agent initialized successfully "
            f"(llm_classifier={use_llm_classifier}, persona={persona_manager is not None})"
        )
    
    except Exception as e:
        logger.error(f"Failed to initialize agent: {e}")
        raise


@app.get("/")
async def root():
    """Root endpoint - API info."""
    return {
        "name": "Intelligent Agent API",
        "version": "1.0.0",
        "status": "running",
        "features": [
            "Input/Output Guardrails",
            "Conversation Memory",
            "Multi-tool Orchestration",
            "Knowledge Base Integration",
            "Intent Classification",
            "Task Planning"
        ],
        "endpoints": [
            "/agent/chat",
            "/agent/status",
            "/agent/update-knowledge",
            "/agent/history/{session_id}",
            "/agent/session/create",
            "/agent/session/{session_id}",
            "/health",
            "/docs"
        ]
    }


@app.get("/health")
async def health_check():
    """Health check endpoint."""
    return {
        "status": "healthy",
        "service": "agent",
        "version": "1.0.0",
        "agent_initialized": agent is not None
    }


@app.post("/agent/chat", response_model=ChatResponse)
async def chat(request: ChatRequest):
    """
    Send a message to the agent (synchronous).
    
    The agent will:
    1. Validate input (guardrails)
    2. Classify intent
    3. Plan workflow
    4. Execute tasks
    5. Return response
    
    Note: For long-running tasks, use /agent/chat/async instead.
    """
    if not agent:
        raise HTTPException(status_code=503, detail="Agent not initialized")
    
    try:
        result = await agent.process_message(
            user_input=request.message,
            session_id=request.session_id,
            course_id=request.course_id,
            metadata=request.metadata
        )
        
        return ChatResponse(**result)
    
    except Exception as e:
        logger.error(f"Error processing chat: {e}")
        raise HTTPException(status_code=500, detail=f"Error processing message: {str(e)}")


async def process_message_background(job_id: str, request: AsyncChatRequest):
    """Process message in background and store result."""
    global async_jobs
    
    try:
        # Update job status
        async with job_lock:
            async_jobs[job_id]["status"] = "processing"
            async_jobs[job_id]["progress"] = "Validating input and classifying intent..."
        
        # Process the message
        result = await agent.process_message(
            user_input=request.message,
            session_id=request.session_id,
            course_id=request.course_id,
            metadata=request.metadata
        )
        
        # Store result
        async with job_lock:
            async_jobs[job_id]["status"] = "completed"
            async_jobs[job_id]["result"] = result
            async_jobs[job_id]["completed_at"] = datetime.utcnow().isoformat()
            async_jobs[job_id]["progress"] = "Completed!"
        
        logger.info(f"Background job {job_id} completed successfully")
        
    except Exception as e:
        logger.error(f"Background job {job_id} failed: {e}")
        async with job_lock:
            async_jobs[job_id]["status"] = "failed"
            async_jobs[job_id]["error"] = str(e)
            async_jobs[job_id]["completed_at"] = datetime.utcnow().isoformat()


@app.post("/agent/chat/async", response_model=AsyncChatResponse)
async def chat_async(request: AsyncChatRequest, background_tasks: BackgroundTasks):
    """
    Send a message to the agent (asynchronous).
    
    Returns immediately with a job_id. Use /agent/job/{job_id} to check status.
    Use /agent/job/{job_id}/stream for real-time progress updates.
    
    Perfect for long-running tasks like:
    - EXPLAIN workflows (LO + module generation)
    - QUIZ generation
    - Complex multi-step operations
    """
    if not agent:
        raise HTTPException(status_code=503, detail="Agent not initialized")
    
    try:
        # Generate job ID
        import uuid
        job_id = str(uuid.uuid4())
        
        # Store job metadata
        async with job_lock:
            async_jobs[job_id] = {
                "job_id": job_id,
                "status": "queued",
                "progress": "Job queued for processing...",
                "created_at": datetime.utcnow().isoformat(),
                "request": request.dict(),
            }
        
        # Schedule background processing
        background_tasks.add_task(process_message_background, job_id, request)
        
        logger.info(f"Created async job {job_id} for message: {request.message[:50]}...")
        
        return AsyncChatResponse(
            status="accepted",
            job_id=job_id,
            message="Job accepted and processing started. Use /agent/job/{job_id} to check status.",
            session_id=request.session_id,
            timestamp=datetime.utcnow().isoformat()
        )
    
    except Exception as e:
        logger.error(f"Error creating async chat job: {e}")
        raise HTTPException(status_code=500, detail=f"Error creating job: {str(e)}")


@app.get("/agent/job/{job_id}")
async def get_job_status(job_id: str):
    """
    Get status of an async job.
    
    Returns:
    - status: queued, processing, completed, failed
    - progress: Current progress message
    - result: Result data (if completed)
    - error: Error message (if failed)
    """
    async with job_lock:
        if job_id not in async_jobs:
            raise HTTPException(status_code=404, detail=f"Job {job_id} not found")
        
        job_data = async_jobs[job_id].copy()
    
    return job_data


async def job_progress_generator(job_id: str):
    """Generate Server-Sent Events for job progress."""
    if job_id not in async_jobs:
        yield f"data: {json.dumps({'error': 'Job not found'})}\n\n"
        return
    
    last_status = None
    last_progress = None
    
    # Stream updates until job completes or fails
    while True:
        async with job_lock:
            if job_id not in async_jobs:
                yield f"data: {json.dumps({'error': 'Job not found'})}\n\n"
                return
            
            job_data = async_jobs[job_id].copy()
        
        status = job_data.get("status")
        progress = job_data.get("progress", "")
        
        # Send update if status or progress changed
        if status != last_status or progress != last_progress:
            event_data = {
                "job_id": job_id,
                "status": status,
                "progress": progress,
                "timestamp": datetime.utcnow().isoformat()
            }
            
            if status == "completed":
                event_data["result"] = job_data.get("result")
            elif status == "failed":
                event_data["error"] = job_data.get("error")
            
            yield f"data: {json.dumps(event_data)}\n\n"
            
            last_status = status
            last_progress = progress
        
        # Exit if job is done
        if status in ["completed", "failed"]:
            break
        
        # Wait before next check
        await asyncio.sleep(1)


@app.get("/agent/job/{job_id}/stream")
async def stream_job_progress(job_id: str):
    """
    Stream real-time progress updates for a job using Server-Sent Events (SSE).
    
    Example usage:
    ```javascript
    const eventSource = new EventSource('/agent/job/{job_id}/stream');
    eventSource.onmessage = (event) => {
        const data = JSON.parse(event.data);
        console.log('Progress:', data.progress);
        if (data.status === 'completed') {
            console.log('Result:', data.result);
            eventSource.close();
        }
    };
    ```
    """
    return StreamingResponse(
        job_progress_generator(job_id),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
        }
    )


@app.get("/agent/status")
async def get_status():
    """
    Get comprehensive agent status.
    
    Returns information about:
    - Agent components
    - Current session
    - Crawler status
    - Vector store status
    """
    if not agent:
        raise HTTPException(status_code=503, detail="Agent not initialized")
    
    try:
        status = agent.get_agent_status()
        return status
    
    except Exception as e:
        logger.error(f"Error getting status: {e}")
        raise HTTPException(status_code=500, detail=f"Error getting status: {str(e)}")


@app.post("/agent/update-knowledge", response_model=UpdateKnowledgeResponse)
async def update_knowledge(request: UpdateKnowledgeRequest):
    """
    Trigger knowledge base update.
    
    Modes:
    - 'once': Run pipeline once
    - 'start': Start daemon (60 min interval)
    - 'start-fast': Start daemon (30 min interval)
    - 'start-test': Start daemon (2 min interval)
    """
    if not agent or not agent.crawler_integration:
        raise HTTPException(status_code=503, detail="Crawler integration not available")
    
    try:
        result = agent.crawler_integration.trigger_update(
            mode=request.mode,
            wait=request.wait
        )
        
        if result["status"] == "error":
            raise HTTPException(status_code=500, detail=result.get("message", "Update failed"))
        
        return UpdateKnowledgeResponse(
            status=result["status"],
            message=result.get("message", ""),
            started_at=result.get("started_at")
        )
    
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error updating knowledge: {e}")
        raise HTTPException(status_code=500, detail=f"Error updating knowledge: {str(e)}")


@app.get("/agent/history/{session_id}")
async def get_history(session_id: str, max_messages: int = 20):
    """
    Get conversation history for a session.
    
    Args:
        session_id: Session ID
        max_messages: Maximum number of messages to return
    """
    if not agent or not agent.conversation_manager:
        raise HTTPException(status_code=503, detail="Conversation memory not available")
    
    try:
        history = agent.get_conversation_history(session_id, max_messages)
        
        if not history:
            # Check if session exists
            session = agent.conversation_manager.get_session(session_id)
            if not session:
                raise HTTPException(status_code=404, detail=f"Session not found: {session_id}")
        
        return {
            "session_id": session_id,
            "messages": history,
            "count": len(history)
        }
    
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting history: {e}")
        raise HTTPException(status_code=500, detail=f"Error getting history: {str(e)}")


@app.post("/agent/session/create", response_model=SessionCreateResponse)
async def create_session(request: SessionCreateRequest):
    """
    Create a new conversation session.
    
    Sessions track conversation history and context.
    """
    if not agent or not agent.conversation_manager:
        raise HTTPException(status_code=503, detail="Conversation memory not available")
    
    try:
        session_id = agent.conversation_manager.create_session(
            user_id=request.user_id,
            course_id=request.course_id,
            metadata=request.metadata
        )
        
        session = agent.conversation_manager.get_session(session_id)
        
        return SessionCreateResponse(
            session_id=session_id,
            user_id=session.user_id,
            course_id=session.course_id,
            created_at=session.created_at
        )
    
    except Exception as e:
        logger.error(f"Error creating session: {e}")
        raise HTTPException(status_code=500, detail=f"Error creating session: {str(e)}")


@app.delete("/agent/session/{session_id}")
async def close_session(session_id: str):
    """
    Close a conversation session.
    
    Closed sessions are marked as inactive but history is preserved.
    """
    if not agent or not agent.conversation_manager:
        raise HTTPException(status_code=503, detail="Conversation memory not available")
    
    try:
        # Check if session exists
        session = agent.conversation_manager.get_session(session_id)
        if not session:
            raise HTTPException(status_code=404, detail=f"Session not found: {session_id}")
        
        agent.conversation_manager.close_session(session_id)
        
        return {
            "status": "success",
            "message": f"Session {session_id} closed",
            "session_id": session_id
        }
    
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error closing session: {e}")
        raise HTTPException(status_code=500, detail=f"Error closing session: {str(e)}")


@app.get("/agent/crawler/status")
async def get_crawler_status():
    """
    Get detailed crawler status.
    
    Returns:
    - Crawler running status
    - Vector store age
    - Knowledge freshness
    """
    if not agent or not agent.crawler_integration:
        raise HTTPException(status_code=503, detail="Crawler integration not available")
    
    try:
        status = agent.crawler_integration.get_crawler_status()
        return status
    
    except Exception as e:
        logger.error(f"Error getting crawler status: {e}")
        raise HTTPException(status_code=500, detail=f"Error getting crawler status: {str(e)}")


@app.post("/agent/crawler/start")
async def start_crawler(interval_minutes: int = 60):
    """
    Start crawler in daemon mode.
    
    Args:
        interval_minutes: Crawl interval in minutes (default: 60)
    """
    if not agent or not agent.crawler_integration:
        raise HTTPException(status_code=503, detail="Crawler integration not available")
    
    try:
        result = agent.crawler_integration.start_daemon_crawler(interval_minutes)
        
        if result["status"] == "error":
            raise HTTPException(status_code=500, detail=result.get("message"))
        
        return result
    
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error starting crawler: {e}")
        raise HTTPException(status_code=500, detail=f"Error starting crawler: {str(e)}")


@app.post("/agent/crawler/stop")
async def stop_crawler():
    """Stop crawler daemon."""
    if not agent or not agent.crawler_integration:
        raise HTTPException(status_code=503, detail="Crawler integration not available")
    
    try:
        result = agent.crawler_integration.stop_daemon_crawler()
        
        if result["status"] == "error":
            raise HTTPException(status_code=500, detail=result.get("message"))
        
        return result
    
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error stopping crawler: {e}")
        raise HTTPException(status_code=500, detail=f"Error stopping crawler: {str(e)}")


if __name__ == "__main__":
    import uvicorn
    
    # Load config for port
    config_path = AGENT_DIR / "conf" / "agent_config.yaml"
    
    try:
        with open(config_path, 'r') as f:
            config = yaml.safe_load(f)
        
        api_config = config.get("api", {})
        host = api_config.get("host", "0.0.0.0")
        port = api_config.get("port", 8001)
        reload = api_config.get("reload", True)
        
        logger.info(f"Starting Agent API server on {host}:{port}")
        uvicorn.run("api:app", host=host, port=port, reload=reload)
    
    except Exception as e:
        logger.error(f"Failed to start server: {e}")
        # Fallback defaults
        uvicorn.run("api:app", host="0.0.0.0", port=8001, reload=True)
