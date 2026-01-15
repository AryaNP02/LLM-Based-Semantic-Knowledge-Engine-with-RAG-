"""
Tool Router - Route Tasks to LMA API Server

Simplified router that delegates all work to server.py API endpoints.
No local LLM calls, no vector store loading - everything via API.
"""

import sys
import os
from pathlib import Path
from typing import Dict, List, Optional, Any, Callable
import asyncio
from loguru import logger

# Add parent directories to path for imports
AGENT_DIR = Path(__file__).resolve().parent.parent
SME_DIR = AGENT_DIR.parent
ROOT_DIR = SME_DIR.parent

sys.path.insert(0, str(SME_DIR))
sys.path.insert(0, str(ROOT_DIR))

try:
    from .task_planner import Task, TaskType
    from .api_client import LMAAPIClient
    from ..utils.email_sender import EmailSender
except ImportError:
    from task_planner import Task, TaskType
    from api_client import LMAAPIClient
    # Try relative import from utils
    try:
        from sme.agent.utils.email_sender import EmailSender
    except ImportError:
        EmailSender = None
        logger.warning("EmailSender not available - email functionality will be disabled")


class ToolRouter:
    """Routes tasks to LMA API server endpoints."""
    
    def __init__(
        self,
        course_id: Optional[str] = None,
        persona_manager=None,
        user_id: Optional[str] = None,
        api_base_url: str = "http://localhost:8000"
    ):
        """
        Initialize ToolRouter with API client.
        
        Args:
            course_id: Default course ID for operations
            persona_manager: PersonaManager for user context
            user_id: User ID for persona retrieval
            api_base_url: Base URL for LMA API server
        """
        self.course_id = course_id
        self.persona_manager = persona_manager
        self.user_id = user_id
        self.api_client = LMAAPIClient(base_url=api_base_url)
        self.service_handlers: Dict[TaskType, Callable] = {}
        
        # Initialize email sender if available
        self.email_sender = EmailSender() if EmailSender else None
        if self.email_sender:
            logger.info("Email sender initialized")
        else:
            logger.warning("Email sender not available")
        
        # Register service handlers
        self._register_handlers()
        
        logger.info(f"ToolRouter initialized (API={api_base_url}, persona={persona_manager is not None})")
    
    def _register_handlers(self):
        """Register task type handlers."""
        self.service_handlers = {
            TaskType.RAG_QUERY: self._handle_rag_query,
            TaskType.GENERATE_LO: self._handle_generate_lo,
            TaskType.GENERATE_MODULE: self._handle_generate_module,
            TaskType.GENERATE_QUIZ: self._handle_generate_quiz,
            TaskType.UPDATE_KNOWLEDGE: self._handle_update_knowledge,
            TaskType.CREATE_DOCUMENT: self._handle_create_document,
            TaskType.SEND_EMAIL: self._handle_send_email,
        }
    
    async def execute_task(
        self,
        task: Task,
        context: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """
        Execute a single task via API.
        
        Args:
            task: Task to execute
            context: Optional context from previous tasks
        
        Returns:
            Dictionary with task results
        """
        logger.info(f"Executing task: {task.task_id} [{task.task_type.value}]")
        
        # Get handler for task type
        handler = self.service_handlers.get(task.task_type)
        
        if not handler:
            logger.error(f"No handler registered for task type: {task.task_type.value}")
            return {
                "task_id": task.task_id,
                "status": "error",
                "error": f"No handler for task type: {task.task_type.value}"
            }
        
        try:
            # Execute handler
            result = await handler(task, context or {})
            
            return {
                "task_id": task.task_id,
                "task_type": task.task_type.value,
                "status": "success",
                "result": result
            }
        
        except Exception as e:
            logger.error(f"Error executing task {task.task_id}: {e}")
            return {
                "task_id": task.task_id,
                "task_type": task.task_type.value,
                "status": "error",
                "error": str(e)
            }
    
    # ==================== Task Handlers (API Calls) ====================
    
    async def _handle_rag_query(self, task: Task, context: Dict[str, Any]) -> Dict[str, Any]:
        """Handle RAG query via API."""
        query = task.parameters.get("query", "")
        top_k = task.parameters.get("top_k", 5)
        temperature = task.parameters.get("temperature", 0.7)
        max_tokens = task.parameters.get("max_tokens", 2048)
        persona_context = task.parameters.get("persona_context")  # Get persona from task params
        
        # Get conversation history from context if available
        conversation_history = context.get('conversation_history', [])
        
        # Convert conversation context to API format
        # conversation_history is already a list of dicts with 'role' and 'content' keys
        api_history = conversation_history if conversation_history else []
        
        logger.debug(f"RAG Query via API: {query[:50]}... (history: {len(api_history)} msgs)")
        
        try:
            response = await self.api_client.chat(
                query=query,
                k=top_k,
                temperature=temperature,
                max_tokens=max_tokens,
                persona_context=persona_context,
                conversation_history=api_history if api_history else None
            )
            
            return {
                "answer": response.get("answer", ""),
                "sources": response.get("sources", []),
                "stats": response.get("retrieval_stats", {})
            }
            
        except Exception as e:
            logger.error(f"RAG query failed: {e}")
            return {
                "answer": f"Error performing RAG query: {str(e)}",
                "sources": [],
                "stats": {}
            }
    
    async def _handle_generate_lo(self, task: Task, context: Dict[str, Any]) -> Dict[str, Any]:
        """Handle learning objective generation via API."""
        topic = task.parameters.get("topic", "")
        temperature = task.parameters.get("temperature", 0.7)
        use_vector_db = task.parameters.get("use_vector_db", True)
        retrieval_k = task.parameters.get("retrieval_k", 10)
        
        logger.info(f"Generating LOs for topic: {topic}")
        
        try:
            result = await self.api_client.generate_lo_and_wait(
                topic=topic,
                temperature=temperature,
                use_vector_db=use_vector_db,
                retrieval_k=retrieval_k,
                max_wait=120.0
            )
            
            logger.info(f"  ✅ Generated {len(result.get('objectives', []))} learning objectives")
            return result
            
        except Exception as e:
            logger.error(f"LO generation failed: {e}")
            raise
    
    async def _handle_generate_module(self, task: Task, context: Dict[str, Any]) -> Dict[str, Any]:
        """Handle module generation via API."""
        topic = task.parameters.get("topic", "")
        export_pdf = task.parameters.get("export_pdf", False)
        retrieval_k = task.parameters.get("retrieval_k", 8)
        temperature = task.parameters.get("temperature", 0.7)
        send_email = task.parameters.get("send_email", False)
        email_address = task.parameters.get("email_address")
        
        logger.info(f"Generating module for topic: {topic} (PDF: {export_pdf}, Email: {send_email})")
        
        # Get LO from previous task if available
        objectives_json = task.parameters.get("objectives_json")
        
        if not objectives_json:
            # Look for LO in context from previous task
            for task_id, task_result in context.items():
                # Skip non-dict items (like conversation_history list)
                if not isinstance(task_result, dict):
                    continue
                    
                # Check if this task result contains objectives
                if "objectives" in task_result:
                    objectives_json = task_result
                    logger.info(f"  Using objectives from previous task: {task_id}")
                    break
                elif task_result.get("result") and "objectives" in task_result.get("result", {}):
                    objectives_json = task_result["result"]
                    logger.info(f"  Using objectives from previous task result: {task_id}")
                    break
        
        if not objectives_json:
            # Generate LO first
            logger.info(f"  No objectives provided, generating first...")
            lo_result = await self.api_client.generate_lo_and_wait(
                topic=topic,
                temperature=temperature,
                max_wait=120.0
            )
            objectives_json = lo_result
        
        # Now generate module
        try:
            result = await self.api_client.generate_module_and_wait(
                objectives_json=objectives_json,
                sections=task.parameters.get("sections"),
                use_kli=task.parameters.get("use_kli", False),
                retrieval_k=retrieval_k,
                temperature=temperature,
                include_sub_objectives=task.parameters.get("include_sub_objectives", True),
                export_pdf=export_pdf,
                max_wait=600.0
            )
            
            content = result.get("content", "")
            md_file = result.get("markdown_file")
            pdf_file = result.get("pdf_file")
            
            logger.info(f"  ✅ Generated module ({len(content)} chars)")
            if md_file:
                logger.info(f"  📝 Markdown saved: {md_file}")
            if pdf_file:
                logger.info(f"  📄 PDF saved: {pdf_file}")
            
            # Send email if requested
            if send_email and email_address and self.email_sender:
                logger.info(f"  📧 Sending module to {email_address}...")
                try:
                    email_result = self.email_sender.send_module_results(
                        recipient_email=email_address,
                        topic=topic,
                        module_content=content,
                        markdown_path=md_file,
                        pdf_path=pdf_file
                    )
                    if email_result.get("success"):
                        logger.info(f"  ✅ Email sent successfully!")
                        result["email_sent"] = True
                        result["email_status"] = "sent"
                    else:
                        logger.warning(f"  ⚠️ Email failed: {email_result.get('error')}")
                        result["email_sent"] = False
                        result["email_error"] = email_result.get("error")
                except Exception as e:
                    logger.error(f"  ❌ Email sending failed: {e}")
                    result["email_sent"] = False
                    result["email_error"] = str(e)
            elif send_email and not email_address:
                logger.warning("  ⚠️ Email requested but no email address provided")
                result["email_sent"] = False
                result["email_error"] = "No email address provided"
            elif send_email and not self.email_sender:
                logger.warning("  ⚠️ Email requested but email sender not available")
                result["email_sent"] = False
                result["email_error"] = "Email sender not configured"
            
            return {
                "topic": topic,
                "content": content,
                "length": len(content),
                "objectives": objectives_json,
                "markdown_file": md_file,
                "pdf_file": pdf_file,
                "email_sent": result.get("email_sent", False),
                "email_status": result.get("email_status"),
                "email_error": result.get("email_error")
            }
            
        except Exception as e:
            logger.error(f"Module generation failed: {e}")
            raise
    
    async def _handle_generate_quiz(self, task: Task, context: Dict[str, Any]) -> Dict[str, Any]:
        """Handle quiz generation via API."""
        topic = task.parameters.get("topic", "")
        num_questions = task.parameters.get("num_questions")
        questions_per_topic = task.parameters.get("questions_per_topic")
        retrieval_k = task.parameters.get("retrieval_k", 8)
        temperature = task.parameters.get("temperature", 0.8)
        export_pdf = task.parameters.get("export_pdf", False)
        send_email = task.parameters.get("send_email", False)
        email_address = task.parameters.get("email_address")
        
        logger.info(f"Generating quiz for topic: {topic} (export_pdf={export_pdf}, email={send_email})")
        logger.debug(f"Quiz task parameters: {task.parameters}")
        
        # Get LO from previous task if available
        objectives_json = task.parameters.get("objectives_json")
        
        if not objectives_json:
            # Look for LO in context
            for task_id, task_result in context.items():
                # Skip non-dict items (like conversation_history list)
                if not isinstance(task_result, dict):
                    continue
                    
                # Check if this task result contains objectives
                if "objectives" in task_result:
                    objectives_json = task_result
                    logger.info(f"  Using objectives from previous task: {task_id}")
                    break
                elif task_result.get("result") and "objectives" in task_result.get("result", {}):
                    objectives_json = task_result["result"]
                    logger.info(f"  Using objectives from previous task result: {task_id}")
                    break
        
        if not objectives_json:
            # Generate LO first
            logger.info(f"  No objectives provided, generating first...")
            lo_result = await self.api_client.generate_lo_and_wait(
                topic=topic,
                temperature=0.7,
                max_wait=120.0
            )
            objectives_json = lo_result
        
        # Determine questions_per_topic
        if num_questions and not questions_per_topic:
            num_objectives = len(objectives_json.get("objectives", []))
            if num_objectives > 0:
                questions_per_topic = max(1, num_questions // num_objectives)
        
        # Now generate quiz
        try:
            result = await self.api_client.generate_quiz_and_wait(
                objectives_json=objectives_json,
                sections=task.parameters.get("sections"),
                questions_per_topic=questions_per_topic,
                retrieval_k=retrieval_k,
                temperature=temperature,
                include_sub_objectives=task.parameters.get("include_sub_objectives", True),
                export_pdf=export_pdf,
                max_wait=180.0
            )
            
            total_questions = result.get("total_questions", 0)
            logger.info(f"  ✅ Generated {total_questions} quiz questions")
            
            # Log file paths if files were saved
            json_file = result.get("json_file")
            md_file = result.get("markdown_file")
            pdf_file = result.get("pdf_file")
            
            if json_file:
                logger.info(f"  📄 Quiz JSON: {json_file}")
            if md_file:
                logger.info(f"  📄 Markdown: {md_file}")
            if pdf_file:
                logger.info(f"  📄 PDF: {pdf_file}")
            
            # Send email if requested
            if send_email and email_address and self.email_sender:
                logger.info(f"  📧 Sending quiz to {email_address}...")
                try:
                    email_result = self.email_sender.send_quiz_results(
                        recipient_email=email_address,
                        topic=topic,
                        quiz_data=result.get("quiz", {}),
                        json_path=json_file,
                        markdown_path=md_file,
                        pdf_path=pdf_file
                    )
                    if email_result.get("success"):
                        logger.info(f"  ✅ Email sent successfully!")
                        result["email_sent"] = True
                        result["email_status"] = "sent"
                    else:
                        logger.warning(f"  ⚠️ Email failed: {email_result.get('error')}")
                        result["email_sent"] = False
                        result["email_error"] = email_result.get("error")
                except Exception as e:
                    logger.error(f"  ❌ Email sending failed: {e}")
                    result["email_sent"] = False
                    result["email_error"] = str(e)
            elif send_email and not email_address:
                logger.warning("  ⚠️ Email requested but no email address provided")
                result["email_sent"] = False
                result["email_error"] = "No email address provided"
            elif send_email and not self.email_sender:
                logger.warning("  ⚠️ Email requested but email sender not available")
                result["email_sent"] = False
                result["email_error"] = "Email sender not configured"
            
            result["email_sent"] = result.get("email_sent", False)
            result["email_status"] = result.get("email_status")
            result["email_error"] = result.get("email_error")
            
            return result
            
        except Exception as e:
            logger.error(f"Quiz generation failed: {e}")
            raise
    
    async def _handle_update_knowledge(self, task: Task, context: Dict[str, Any]) -> Dict[str, Any]:
        """Handle knowledge base update."""
        logger.info("Knowledge update requested (not implemented via API)")
        return {"status": "not_implemented", "message": "Knowledge update not available via API"}
    
    async def _handle_create_document(self, task: Task, context: Dict[str, Any]) -> Dict[str, Any]:
        """Handle document creation."""
        logger.info("Document creation requested (not implemented)")
        return {"status": "not_implemented", "message": "Document creation not available"}
    
    async def _handle_send_email(self, task: Task, context: Dict[str, Any]) -> Dict[str, Any]:
        """Handle email sending."""
        if not self.email_sender:
            logger.error("Email sender not available")
            return {
                "status": "error",
                "message": "Email sender not configured. Please set SENDGRID_API_KEY and FROM_EMAIL environment variables."
            }
        
        recipient = task.parameters.get("recipient")
        subject = task.parameters.get("subject", "LMA Agent Result")
        body = task.parameters.get("body", "")
        attachments = task.parameters.get("attachments", [])
        
        if not recipient:
            logger.error("No recipient email address provided")
            return {
                "status": "error",
                "message": "No recipient email address provided"
            }
        
        logger.info(f"Sending email to {recipient} (attachments: {len(attachments)})")
        
        try:
            result = self.email_sender.send_email(
                recipient_email=recipient,
                subject=subject,
                body_html=body,
                attachment_paths=attachments
            )
            
            if result.get("success"):
                logger.info("✅ Email sent successfully")
                return {
                    "status": "success",
                    "message": "Email sent successfully",
                    "recipient": recipient
                }
            else:
                logger.error(f"Email sending failed: {result.get('error')}")
                return {
                    "status": "error",
                    "message": f"Email sending failed: {result.get('error')}",
                    "recipient": recipient
                }
        
        except Exception as e:
            logger.error(f"Email sending exception: {e}")
            return {
                "status": "error",
                "message": f"Email sending exception: {str(e)}",
                "recipient": recipient
            }
