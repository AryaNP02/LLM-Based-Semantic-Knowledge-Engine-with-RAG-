"""
API Client for LMA Server
Handles all communication with server.py API endpoints
"""

import httpx
from typing import Dict, List, Optional, Any
from loguru import logger
import asyncio
import json


class LMAAPIClient:
    """Client for communicating with LMA Server API."""
    
    def __init__(self, base_url: str = "http://localhost:8000"):
        """
        Initialize API client.
        
        Args:
            base_url: Base URL of the LMA API server
        """
        self.base_url = base_url.rstrip('/')
        self.timeout = httpx.Timeout(300.0, connect=10.0)  # 5 min for generation tasks
        logger.info(f"LMAAPIClient initialized (base_url={self.base_url})")
    
    async def health_check(self) -> Dict[str, Any]:
        """Check API server health."""
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.get(f"{self.base_url}/health")
            response.raise_for_status()
            return response.json()
    
    async def chat(
        self,
        query: str,
        k: int = 5,
        temperature: float = 0.7,
        max_tokens: int = 2048,
        persona_context: Optional[str] = None,
        conversation_history: Optional[List[Dict[str, str]]] = None
    ) -> Dict[str, Any]:
        """
        RAG-based chat query.
        
        Args:
            query: User query
            k: Number of documents to retrieve
            temperature: LLM temperature
            max_tokens: Maximum tokens to generate
            persona_context: Optional persona context for personalization
            conversation_history: Previous conversation messages for context
            
        Returns:
            Dict with 'answer', 'sources', 'retrieval_stats'
        """
        payload = {
            "query": query,
            "k": k,
            "temperature": temperature,
            "max_tokens": max_tokens
        }
        
        if persona_context:
            payload["persona_context"] = persona_context
        
        if conversation_history:
            payload["conversation_history"] = conversation_history
        
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.post(
                f"{self.base_url}/api/chat",
                json=payload
            )
            response.raise_for_status()
            return response.json()
    
    async def generate_learning_objectives(
        self,
        topic: str,
        temperature: float = 0.7,
        use_vector_db: bool = True,
        retrieval_k: int = 10
    ) -> Dict[str, Any]:
        """
        Generate learning objectives for a topic.
        
        Args:
            topic: Topic name
            temperature: LLM temperature
            use_vector_db: Use vector database for context
            retrieval_k: Number of documents to retrieve
            
        Returns:
            Dict with 'job_id', 'status', 'message'
        """
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.post(
                f"{self.base_url}/api/lo-gen",
                json={
                    "topic": topic,
                    "temperature": temperature,
                    "use_vector_db": use_vector_db,
                    "retrieval_k": retrieval_k
                }
            )
            response.raise_for_status()
            return response.json()
    
    async def generate_module(
        self,
        objectives_json: Dict[str, Any],
        sections: Optional[List[int]] = None,
        use_kli: bool = False,
        retrieval_k: int = 8,
        temperature: float = 0.7,
        include_sub_objectives: bool = True,
        export_pdf: bool = False
    ) -> Dict[str, Any]:
        """
        Generate module content from learning objectives.
        
        Args:
            objectives_json: Learning objectives JSON
            sections: Specific section IDs to generate
            use_kli: Use KLI framework
            retrieval_k: Number of documents to retrieve
            temperature: LLM temperature
            include_sub_objectives: Include sub-objectives
            export_pdf: Export to PDF after generation
            
        Returns:
            Dict with 'job_id', 'status', 'message'
        """
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.post(
                f"{self.base_url}/api/module-gen",
                json={
                    "objectives_json": objectives_json,
                    "sections": sections,
                    "use_kli": use_kli,
                    "retrieval_k": retrieval_k,
                    "temperature": temperature,
                    "include_sub_objectives": include_sub_objectives,
                    "export_pdf": export_pdf
                }
            )
            response.raise_for_status()
            return response.json()
    
    async def generate_quiz(
        self,
        objectives_json: Dict[str, Any],
        sections: Optional[List[int]] = None,
        questions_per_topic: Optional[int] = None,
        retrieval_k: int = 8,
        temperature: float = 0.8,
        include_sub_objectives: bool = True,
        export_pdf: bool = False
    ) -> Dict[str, Any]:
        """
        Generate quiz from learning objectives.
        
        Args:
            objectives_json: Learning objectives JSON
            sections: Specific section IDs
            questions_per_topic: Number of questions per topic
            retrieval_k: Number of documents to retrieve
            temperature: LLM temperature
            include_sub_objectives: Include sub-objectives
            export_pdf: Export quiz to PDF
            
        Returns:
            Dict with 'job_id', 'status', 'message'
        """
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.post(
                f"{self.base_url}/api/quiz-gen",
                json={
                    "objectives_json": objectives_json,
                    "sections": sections,
                    "questions_per_topic": questions_per_topic,
                    "retrieval_k": retrieval_k,
                    "temperature": temperature,
                    "include_sub_objectives": include_sub_objectives,
                    "export_pdf": export_pdf
                }
            )
            response.raise_for_status()
            return response.json()
    
    async def get_job_status(self, job_id: str) -> Dict[str, Any]:
        """
        Get status of a generation job.
        
        Args:
            job_id: Job ID
            
        Returns:
            Dict with 'job_id', 'status', 'progress', 'result', 'error'
        """
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.get(f"{self.base_url}/api/job/{job_id}")
            response.raise_for_status()
            return response.json()
    
    async def wait_for_job(
        self,
        job_id: str,
        poll_interval: float = 2.0,
        max_wait: float = 300.0
    ) -> Dict[str, Any]:
        """
        Wait for a job to complete and return result.
        
        Args:
            job_id: Job ID
            poll_interval: Seconds between status checks
            max_wait: Maximum seconds to wait
            
        Returns:
            Job result dict
            
        Raises:
            TimeoutError: If job doesn't complete within max_wait
            Exception: If job fails
        """
        elapsed = 0.0
        
        while elapsed < max_wait:
            status = await self.get_job_status(job_id)
            
            if status['status'] == 'completed':
                logger.info(f"✅ Job {job_id} completed")
                return status['result']
            
            elif status['status'] == 'failed':
                error = status.get('error', 'Unknown error')
                logger.error(f"❌ Job {job_id} failed: {error}")
                raise Exception(f"Job failed: {error}")
            
            # Still running, wait and poll again
            logger.debug(f"Job {job_id} status: {status['status']} - {status.get('progress', 'N/A')}")
            await asyncio.sleep(poll_interval)
            elapsed += poll_interval
        
        raise TimeoutError(f"Job {job_id} did not complete within {max_wait}s")
    
    async def generate_lo_and_wait(
        self,
        topic: str,
        temperature: float = 0.7,
        use_vector_db: bool = True,
        retrieval_k: int = 10,
        max_wait: float = 120.0
    ) -> Dict[str, Any]:
        """
        Generate learning objectives and wait for result.
        
        Args:
            topic: Topic name
            temperature: LLM temperature
            use_vector_db: Use vector database
            retrieval_k: Number of documents
            max_wait: Maximum wait time
            
        Returns:
            Learning objectives result
        """
        response = await self.generate_learning_objectives(
            topic=topic,
            temperature=temperature,
            use_vector_db=use_vector_db,
            retrieval_k=retrieval_k
        )
        
        job_id = response['job_id']
        logger.info(f"Started LO generation job: {job_id}")
        
        return await self.wait_for_job(job_id, max_wait=max_wait)
    
    async def generate_module_and_wait(
        self,
        objectives_json: Dict[str, Any],
        sections: Optional[List[int]] = None,
        use_kli: bool = False,
        retrieval_k: int = 8,
        temperature: float = 0.7,
        include_sub_objectives: bool = True,
        export_pdf: bool = False,
        max_wait: float = 600.0
    ) -> Dict[str, Any]:
        """
        Generate module and wait for result.
        
        Args:
            objectives_json: Learning objectives JSON
            sections: Specific sections
            use_kli: Use KLI framework
            retrieval_k: Number of documents
            temperature: LLM temperature
            include_sub_objectives: Include sub-objectives
            export_pdf: Export to PDF
            max_wait: Maximum wait time
            
        Returns:
            Module generation result
        """
        response = await self.generate_module(
            objectives_json=objectives_json,
            sections=sections,
            use_kli=use_kli,
            retrieval_k=retrieval_k,
            temperature=temperature,
            include_sub_objectives=include_sub_objectives,
            export_pdf=export_pdf
        )
        
        job_id = response['job_id']
        logger.info(f"Started module generation job: {job_id}")
        
        return await self.wait_for_job(job_id, max_wait=max_wait)
    
    async def generate_quiz_and_wait(
        self,
        objectives_json: Dict[str, Any],
        sections: Optional[List[int]] = None,
        questions_per_topic: Optional[int] = None,
        retrieval_k: int = 8,
        temperature: float = 0.8,
        include_sub_objectives: bool = True,
        export_pdf: bool = False,
        max_wait: float = 180.0
    ) -> Dict[str, Any]:
        """
        Generate quiz and wait for result.
        
        Args:
            objectives_json: Learning objectives JSON
            sections: Specific sections
            questions_per_topic: Questions per topic
            retrieval_k: Number of documents
            temperature: LLM temperature
            include_sub_objectives: Include sub-objectives
            export_pdf: Export quiz to PDF
            max_wait: Maximum wait time
            
        Returns:
            Quiz generation result
        """
        response = await self.generate_quiz(
            objectives_json=objectives_json,
            sections=sections,
            questions_per_topic=questions_per_topic,
            retrieval_k=retrieval_k,
            temperature=temperature,
            include_sub_objectives=include_sub_objectives,
            export_pdf=export_pdf
        )
        
        job_id = response['job_id']
        logger.info(f"Started quiz generation job: {job_id}")
        
        return await self.wait_for_job(job_id, max_wait=max_wait)
