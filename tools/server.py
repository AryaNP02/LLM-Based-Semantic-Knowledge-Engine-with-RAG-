"""
FastAPI server for LMA System
Provides REST API endpoints for:
- Chat/RAG
- Learning Objective Generation
- Module Generation
- Quiz Generation
"""

from fastapi import FastAPI, HTTPException, BackgroundTasks
from fastapi.responses import StreamingResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from typing import Optional, List, Dict, Any
from datetime import datetime
from contextlib import asynccontextmanager
import json
import sys
import os
import asyncio
import uuid
from concurrent.futures import ThreadPoolExecutor

# Add parent directory to path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from embedding import DocumentEmbedder

# Import vllm_client first so other modules can find it
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '../sme/chat')))
import vllm_client

# Now import other modules (without load_vector_stores - we load once globally)
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '../sme/lo_gen')))
from make_obj import generate_objectives, save_objectives

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '../sme/module')))
from generate_module import (
    process_main_objective,
    load_objectives,
    generate_chapter_header,
    save_chapter
)

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '../sme/quiz')))
from generate_quiz import (
    process_main_objective as process_quiz_objective,
    load_objectives as load_quiz_objectives,
    save_quiz
)

# Global state
embedder: Optional[DocumentEmbedder] = None
vector_stores_loaded = False
generation_jobs: Dict[str, Dict[str, Any]] = {}
executor = ThreadPoolExecutor(max_workers=3)  # Thread pool for CPU-bound tasks

# ==================== Lifespan Management ====================

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Manage application lifespan - startup and shutdown."""
    global embedder, vector_stores_loaded
    
    # Startup
    try:
        print("🚀 Starting LMA API Server...")
        
        # Check CUDA availability
        import torch
        device = 'cuda' if torch.cuda.is_available() else 'cpu'
        print(f"🎮 Using device: {device}")
        if device == 'cpu':
            print("⚠️  WARNING: CUDA not available, using CPU. Performance will be slower.")
        
        print("📚 Loading vector stores (this will take ~30 seconds)...")
        
        from langchain_community.vectorstores import FAISS
        from langchain_huggingface import HuggingFaceEmbeddings
        
        # Create embedder with explicit device
        embedder = DocumentEmbedder(device=device)
        print(f"✓ Embedder initialized on {embedder.device}")
        
        # Use path relative to project root (one level up from api-server)
        project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
        vs_dir = os.path.join(project_root, "data/vector_stores")
        
        print(f"  Loading primary_vs from {vs_dir}/primary_vs...")
        embedder.primary_vs = FAISS.load_local(
            f"{vs_dir}/primary_vs",
            HuggingFaceEmbeddings(
                model_name=embedder.config['embeddings']['primary_model'],
                model_kwargs={"device": embedder.device}
            ),
            allow_dangerous_deserialization=True
        )
        print(f"  ✓ primary_vs loaded")
        
        print(f"  Loading domain_vs from {vs_dir}/domain_vs...")
        embedder.domain_vs = FAISS.load_local(
            f"{vs_dir}/domain_vs",
            HuggingFaceEmbeddings(
                model_name=embedder.config['embeddings']['domain_model'],
                model_kwargs={"device": embedder.device}
            ),
            allow_dangerous_deserialization=True
        )
        print(f"  ✓ domain_vs loaded")
        
        vector_stores_loaded = True
        print("✅ Vector stores loaded successfully - server ready!")
        
    except Exception as e:
        print(f"⚠️  Failed to load vector stores: {e}")
        print(f"   Error details: {type(e).__name__}")
        import traceback
        traceback.print_exc()
        print("   Chat and generation endpoints will require vector stores to be available")
    
    yield
    
    # Shutdown
    executor.shutdown(wait=True)
    print("👋 Shutting down LMA API Server...")

# Initialize FastAPI app with lifespan
app = FastAPI(
    title="LMA System API",
    description="API for Learning Management Automation: Chat, LO Generation, Module Generation, Quiz Generation",
    version="1.0.0",
    lifespan=lifespan
)

# CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ==================== Models ====================

class ChatRequest(BaseModel):
    query: str = Field(..., description="User query for RAG system")
    k: int = Field(5, description="Number of documents to retrieve", ge=1, le=20)
    temperature: float = Field(0.7, description="LLM temperature", ge=0.0, le=2.0)
    max_tokens: int = Field(2048, description="Maximum tokens to generate", ge=100, le=8192)
    persona_context: Optional[str] = Field(None, description="User persona context for personalization")
    conversation_history: Optional[List[Dict[str, str]]] = Field(None, description="Previous conversation messages [{'role': 'user'/'assistant', 'content': '...'}]")

class ChatResponse(BaseModel):
    answer: str
    sources: List[Dict[str, Any]]
    retrieval_stats: Dict[str, Any]

class LOGenRequest(BaseModel):
    topic: str = Field(..., description="Topic name")
    temperature: float = Field(0.7, ge=0.0, le=2.0)
    use_vector_db: bool = Field(True, description="Use vector database for context")
    retrieval_k: int = Field(10, ge=1, le=50)

class LOGenResponse(BaseModel):
    job_id: str
    status: str
    message: str

class ModuleGenRequest(BaseModel):
    objectives_json: Dict[str, Any] = Field(..., description="Learning objectives JSON")
    sections: Optional[List[int]] = Field(None, description="Specific section IDs to generate")
    use_kli: bool = Field(False, description="Use KLI framework")
    retrieval_k: int = Field(8, ge=1, le=20)
    temperature: float = Field(0.7, ge=0.0, le=2.0)
    include_sub_objectives: bool = Field(True, description="Include sub-objectives")
    export_pdf: bool = Field(False, description="Export to PDF after generation")

class ModuleGenResponse(BaseModel):
    job_id: str
    status: str
    message: str

class QuizGenRequest(BaseModel):
    objectives_json: Dict[str, Any] = Field(..., description="Learning objectives JSON")
    sections: Optional[List[int]] = Field(None, description="Specific section IDs")
    questions_per_topic: Optional[int] = Field(None, ge=1, le=10)
    retrieval_k: int = Field(8, ge=1, le=20)
    temperature: float = Field(0.8, ge=0.0, le=2.0)
    include_sub_objectives: bool = Field(True, description="Include sub-objectives")
    export_pdf: bool = Field(False, description="Export quiz to PDF after generation")

class QuizGenResponse(BaseModel):
    job_id: str
    status: str
    message: str

class JobStatusResponse(BaseModel):
    job_id: str
    status: str
    progress: Optional[str]
    result: Optional[Any]
    error: Optional[str]

# ==================== Health Check ====================

@app.get("/")
async def root():
    """Root endpoint - API information."""
    return {
        "name": "LMA System API",
        "version": "1.0.0",
        "endpoints": {
            "chat": "/api/chat",
            "lo_gen": "/api/lo-gen",
            "module_gen": "/api/module-gen",
            "quiz_gen": "/api/quiz-gen",
            "job_status": "/api/job/{job_id}"
        },
        "vector_stores_loaded": vector_stores_loaded
    }

@app.get("/health")
async def health_check():
    """Health check endpoint."""
    return {
        "status": "healthy",
        "timestamp": datetime.now().isoformat(),
        "vector_stores": "loaded" if vector_stores_loaded else "not_loaded"
    }

# ==================== Chat/RAG Endpoints ====================

@app.post("/api/chat", response_model=ChatResponse)
async def chat(request: ChatRequest):
    """
    Chat endpoint using RAG system.
    Retrieves relevant documents and generates response.
    """
    if not vector_stores_loaded or embedder is None:
        raise HTTPException(status_code=503, detail="Vector stores not loaded")
    
    try:
        # Retrieve relevant documents
        results = embedder.hybrid_search(
            query=request.query,
            k=request.k,
            rerank=True
        )
        
        # Format context
        context_parts = []
        for i, result in enumerate(results[:request.k], 1):
            text = result.get('content', '')  # Changed from 'text' to 'content'
            # Get source from metadata - filename should be first priority
            metadata = result.get('metadata', {})
            source = (metadata.get('filename') or  # Try filename first (most common)
                     metadata.get('source') or 
                     metadata.get('file') or 
                     metadata.get('document') or
                     metadata.get('doc_name') or
                     f"chunk_{metadata.get('chunk_id', 'unknown')[:20]}")  # Fallback to chunk_id
            context_parts.append(f"[Source {i} from {source}]\n{text}")
        
        context = "\n\n---\n\n".join(context_parts)
        
        # Create prompt with optional persona context and conversation history
        persona_prefix = ""
        if request.persona_context:
            persona_prefix = f"\n\nUser Context: {request.persona_context}\n(Adjust your response tone and complexity accordingly)\n"
        
        # Add conversation history if provided
        history_context = ""
        if request.conversation_history and len(request.conversation_history) > 0:
            history_context = "\n\nPrevious Conversation:\n"
            for msg in request.conversation_history[-5:]:  # Last 5 messages for context
                role = msg.get('role', 'user')
                content = msg.get('content', '')
                history_context += f"{role.capitalize()}: {content}\n"
            history_context += "\n"
        
        prompt = f"""You are a helpful educational assistant. Use the following context to answer the question.{persona_prefix}{history_context}

Context:
{context}

Question: {request.query}

IMPORTANT: Reference sources inline within your answer (e.g., "According to Source 1..." or "Source 2 explains..."). DO NOT include a "Sources:" section at the end. The sources are already labeled in the context above."""
        
        # Generate response
        result = vllm_client.infer_4b(
            prompt=prompt,
            max_tokens=request.max_tokens,
            temperature=request.temperature,
            enable_thinking=False
        )
        
        if not result.get('ok'):
            raise HTTPException(status_code=500, detail="LLM generation failed")
        
        answer = result.get('text', '')
        
        # Debug: Show last 500 chars of raw LLM output
        print(f"🔍 DEBUG: Raw LLM output (last 500 chars):\n{answer[-500:]}\n{'='*80}")
        
        # Remove any "Sources:" section that the LLM might have added
        import re
        
        # Aggressively remove Sources section - try multiple patterns
        # Pattern 1: **Sources:** with any whitespace before
        answer = re.sub(r'\s*\n+\s*\*\*Sources:\*\*.*$', '', answer, flags=re.DOTALL | re.IGNORECASE)
        # Pattern 2: Sources: with any whitespace before  
        answer = re.sub(r'\s*\n+\s*Sources:.*$', '', answer, flags=re.DOTALL | re.IGNORECASE)
        # Pattern 3: Just in case, remove from middle too
        answer = re.sub(r'\*\*Sources:\*\*.*?(?=\n\n|$)', '', answer, flags=re.DOTALL | re.IGNORECASE)
        answer = answer.strip()
        
        # Debug: Show last 300 chars after regex cleaning
        print(f"🔍 DEBUG: After regex (last 300 chars):\n{answer[-300:]}\n{'='*80}")
        
        # Format sources with proper metadata extraction
        sources = []
        for i, r in enumerate(results):
            metadata = r.get('metadata', {})
            
            # Debug: Print metadata keys for first result
            if i == 0:
                print(f"🔍 DEBUG: First result metadata keys: {list(metadata.keys())}")
            
            # Try filename first (most common in processed chunks)
            filename = (metadata.get('filename') or  # First priority
                       metadata.get('source') or 
                       metadata.get('file') or
                       metadata.get('document') or
                       metadata.get('doc_name') or
                       f"chunk_{metadata.get('chunk_id', 'unknown')[:20]}")  # Fallback
            
            # Debug: Print actual filename value
            if i == 0:
                print(f"🔍 DEBUG: filename value = '{filename}'")
            # Convert numpy types to Python native types for JSON serialization
            score = r.get('final_score', r.get('score', 0))
            score = float(score) if score is not None else 0.0
            sources.append({
                'filename': filename,
                'score': score,
                'granularity': metadata.get('granularity', metadata.get('chunk_type', 'paragraph'))
            })
        
        # Stats - convert numpy types to Python floats
        scores = [float(r.get('final_score', r.get('score', 0))) for r in results]
        stats = {
            'docs_retrieved': len(results),
            'avg_score': float(sum(scores) / len(scores)) if scores else 0.0,
            'top_score': float(max(scores)) if scores else 0.0
        }
        
        return ChatResponse(
            answer=answer,
            sources=sources,
            retrieval_stats=stats
        )
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/chat/stream")
async def chat_stream(request: ChatRequest):
    """
    Streaming chat endpoint using RAG system.
    Returns streaming response with Server-Sent Events.
    """
    if not vector_stores_loaded or embedder is None:
        raise HTTPException(status_code=503, detail="Vector stores not loaded")
    
    async def generate():
        try:
            # Retrieve relevant documents
            results = embedder.hybrid_search(
                query=request.query,
                k=request.k,
                rerank=True
            )
            
            # Format context
            context_parts = []
            for i, result in enumerate(results[:request.k], 1):
                text = result.get('content', '')  # Changed from 'text' to 'content'
                metadata = result.get('metadata', {})
                source = (metadata.get('filename') or  # First priority
                         metadata.get('source') or 
                         metadata.get('file') or 
                         metadata.get('document') or
                         metadata.get('doc_name') or
                         f"chunk_{metadata.get('chunk_id', 'unknown')[:20]}")
                context_parts.append(f"[Source {i} from {source}]\n{text}")
            
            context = "\n\n---\n\n".join(context_parts)
            
            # Create prompt
            prompt = f"""You are a helpful educational assistant. Use the following context to answer the question.

Context:
{context}

Question: {request.query}

IMPORTANT: Reference sources inline within your answer (e.g., "According to Source 1..." or "Source 2 explains..."). DO NOT include a "Sources:" section at the end. The sources are already labeled in the context above."""
            
            # Stream response
            async for chunk in vllm_client.infer_4b_stream_no_think(
                prompt=prompt,
                max_tokens=request.max_tokens,
                temperature=request.temperature
            ):
                yield f"data: {json.dumps({'chunk': chunk})}\n\n"
            
            # Send sources at the end
            sources = []
            for r in results:
                metadata = r.get('metadata', {})
                filename = (metadata.get('filename') or  # First priority
                           metadata.get('source') or 
                           metadata.get('file') or
                           metadata.get('document') or
                           metadata.get('doc_name') or
                           f"chunk_{metadata.get('chunk_id', 'unknown')[:20]}")
                # Convert numpy types to Python native types
                score = r.get('final_score', r.get('score', 0))
                score = float(score) if score is not None else 0.0
                sources.append({
                    'filename': filename,
                    'score': score
                })
            
            yield f"data: {json.dumps({'sources': sources, 'done': True})}\n\n"
            
        except Exception as e:
            yield f"data: {json.dumps({'error': str(e)})}\n\n"
    
    return StreamingResponse(generate(), media_type="text/event-stream")

# ==================== Learning Objective Generation ====================

@app.post("/api/lo-gen", response_model=LOGenResponse)
async def generate_lo(request: LOGenRequest, background_tasks: BackgroundTasks):
    """
    Generate learning objectives for a topic.
    Returns job_id for tracking progress.
    """
    job_id = str(uuid.uuid4())
    
    generation_jobs[job_id] = {
        'status': 'pending',
        'progress': 'Initializing...',
        'result': None,
        'error': None,
        'created_at': datetime.now().isoformat()
    }
    
    def generate_lo_task():
        """Synchronous task running in thread pool."""
        try:
            generation_jobs[job_id]['status'] = 'running'
            generation_jobs[job_id]['progress'] = 'Loading vector stores...'
            
            # Load embedder if needed
            task_embedder = None
            if request.use_vector_db and vector_stores_loaded:
                task_embedder = embedder
            
            generation_jobs[job_id]['progress'] = 'Generating objectives...'
            
            # Generate objectives (synchronous call)
            objectives = generate_objectives(
                topic=request.topic,
                embedder=task_embedder,
                temperature=request.temperature,
                use_vector_db=request.use_vector_db,
                retrieval_k=request.retrieval_k
            )
            
            generation_jobs[job_id]['status'] = 'completed'
            generation_jobs[job_id]['progress'] = 'Complete'
            generation_jobs[job_id]['result'] = objectives
            
        except Exception as e:
            generation_jobs[job_id]['status'] = 'failed'
            generation_jobs[job_id]['error'] = str(e)
    
    # Run in thread pool to avoid blocking
    executor.submit(generate_lo_task)
    
    return LOGenResponse(
        job_id=job_id,
        status='pending',
        message='Learning objective generation started'
    )

# ==================== Module Generation ====================

@app.post("/api/module-gen", response_model=ModuleGenResponse)
async def generate_module(request: ModuleGenRequest, background_tasks: BackgroundTasks):
    """
    Generate module/chapter from learning objectives.
    Returns job_id for tracking progress.
    """
    if not vector_stores_loaded:
        raise HTTPException(status_code=503, detail="Vector stores not loaded")
    
    job_id = str(uuid.uuid4())
    
    generation_jobs[job_id] = {
        'status': 'pending',
        'progress': 'Initializing...',
        'result': None,
        'error': None,
        'created_at': datetime.now().isoformat()
    }
    
    def generate_module_task():
        """Synchronous task running in thread pool."""
        try:
            generation_jobs[job_id]['status'] = 'running'
            generation_jobs[job_id]['progress'] = 'Loading vector stores...'
            
            objectives_data = request.objectives_json
            topic = objectives_data.get('topic', 'Unknown')
            all_objectives = objectives_data.get('objectives', [])
            
            # Generate chapter
            chapter_parts = []
            chapter_parts.append(generate_chapter_header(objectives_data))
            
            selected_sections = request.sections
            total_sections = len(selected_sections) if selected_sections else len(all_objectives)
            current = 0
            
            for objective in all_objectives:
                obj_id = int(objective.get('id', 0))
                
                # Skip if not in selected sections
                if selected_sections and obj_id not in selected_sections:
                    continue
                
                current += 1
                generation_jobs[job_id]['progress'] = f'Processing section {current}/{total_sections}'
                
                section_content = process_main_objective(
                    objective,
                    embedder,
                    use_kli=request.use_kli,
                    retrieval_k=request.retrieval_k,
                    include_sub_objectives=request.include_sub_objectives
                )
                
                chapter_parts.append(section_content)
                chapter_parts.append("\n---\n\n")
            
            full_chapter = "\n".join(chapter_parts)
            
            # Save to file
            output_dir = os.path.join(os.path.dirname(__file__), '../sme/module/output')
            os.makedirs(output_dir, exist_ok=True)
            
            # Save markdown
            md_filename = f"{topic.replace(' ', '_')}_{datetime.now().strftime('%Y%m%d_%H%M%S')}.md"
            md_path = os.path.join(output_dir, md_filename)
            with open(md_path, 'w', encoding='utf-8') as f:
                f.write(full_chapter)
            
            # Convert to PDF if requested
            pdf_path = None
            if request.export_pdf:
                try:
                    # Import PDF conversion utility
                    sys.path.insert(0, os.path.dirname(__file__))
                    from pdf_utils import convert_md_to_pdf
                    
                    pdf_filename = md_filename.replace('.md', '.pdf')
                    pdf_path = os.path.join(output_dir, pdf_filename)
                    
                    print(f"🔄 Converting to PDF: {md_path} -> {pdf_path}")
                    success = convert_md_to_pdf(md_path, pdf_path)
                    
                    if not success:
                        pdf_path = None
                        print(f"⚠️  PDF conversion failed but continuing...")
                        
                except Exception as e:
                    pdf_path = None
                    print(f"⚠️  PDF conversion error: {e}")
                    import traceback
                    traceback.print_exc()
            
            generation_jobs[job_id]['status'] = 'completed'
            generation_jobs[job_id]['progress'] = 'Complete'
            generation_jobs[job_id]['result'] = {
                'topic': topic,
                'content': full_chapter,
                'length': len(full_chapter),
                'markdown_file': md_path,
                'pdf_file': pdf_path if pdf_path else None
            }
            
        except Exception as e:
            generation_jobs[job_id]['status'] = 'failed'
            generation_jobs[job_id]['error'] = str(e)
    
    # Run in thread pool to avoid blocking
    executor.submit(generate_module_task)
    
    return ModuleGenResponse(
        job_id=job_id,
        status='pending',
        message='Module generation started'
    )

# ==================== Quiz Generation ====================

@app.post("/api/quiz-gen", response_model=QuizGenResponse)
async def generate_quiz(request: QuizGenRequest, background_tasks: BackgroundTasks):
    """
    Generate quiz from learning objectives.
    Returns job_id for tracking progress.
    """
    if not vector_stores_loaded:
        raise HTTPException(status_code=503, detail="Vector stores not loaded")
    
    job_id = str(uuid.uuid4())
    
    generation_jobs[job_id] = {
        'status': 'pending',
        'progress': 'Initializing...',
        'result': None,
        'error': None,
        'created_at': datetime.now().isoformat()
    }
    
    def generate_quiz_task():
        """Synchronous task running in thread pool."""
        try:
            generation_jobs[job_id]['status'] = 'running'
            generation_jobs[job_id]['progress'] = 'Loading vector stores...'
            
            objectives_data = request.objectives_json
            topic = objectives_data.get('topic', 'Unknown')
            all_objectives = objectives_data.get('objectives', [])
            
            all_questions = []
            selected_sections = request.sections
            total_sections = len(selected_sections) if selected_sections else len(all_objectives)
            current = 0
            
            for objective in all_objectives:
                obj_id = int(objective.get('id', 0))
                
                # Skip if not in selected sections
                if selected_sections and obj_id not in selected_sections:
                    continue
                
                current += 1
                generation_jobs[job_id]['progress'] = f'Processing section {current}/{total_sections}'
                
                questions = process_quiz_objective(
                    objective,
                    embedder,
                    questions_per_topic=request.questions_per_topic,
                    include_sub_objectives=request.include_sub_objectives
                )
                
                all_questions.extend(questions)
            
            metadata = {
                'topic': topic,
                'generated_at': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
                'sections_covered': selected_sections if selected_sections else 'all',
                'total_objectives': total_sections,
                'questions_per_topic': request.questions_per_topic or 'auto'
            }
            
            quiz_data = {
                'metadata': metadata,
                'total_questions': len(all_questions),
                'questions': all_questions
            }
            
            # Save quiz to files if export_pdf is requested
            result = quiz_data.copy()
            print(f"🔍 DEBUG: request.export_pdf = {request.export_pdf}")
            if request.export_pdf:
                try:
                    generation_jobs[job_id]['progress'] = 'Saving files...'
                    print(f"📄 Starting file export (JSON, MD, PDF)...")
                    
                    # Create output directory
                    output_dir = os.path.join('sme', 'quiz', 'output')
                    os.makedirs(output_dir, exist_ok=True)
                    
                    # Generate filenames with timestamp
                    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
                    safe_topic = topic.lower().replace(' ', '_').replace('/', '_')[:50]
                    
                    md_filename = f"{safe_topic}_quiz_{timestamp}.md"
                    pdf_filename = f"{safe_topic}_quiz_{timestamp}.pdf"
                    json_filename = f"{safe_topic}_quiz_{timestamp}.json"
                    
                    md_path = os.path.join(output_dir, md_filename)
                    pdf_path = os.path.join(output_dir, pdf_filename)
                    json_path = os.path.join(output_dir, json_filename)
                    
                    # Save JSON
                    import json
                    with open(json_path, 'w', encoding='utf-8') as f:
                        json.dump(quiz_data, f, indent=2, ensure_ascii=False)
                    
                    print(f"📄 Quiz JSON saved: {json_path}")
                    
                    # Convert to PDF (also saves markdown)
                    generation_jobs[job_id]['progress'] = 'Converting to PDF...'
                    from pdf_utils import convert_quiz_to_pdf
                    
                    success = convert_quiz_to_pdf(
                        quiz_data=quiz_data,
                        pdf_path=pdf_path,
                        markdown_path=md_path
                    )
                    
                    if success:
                        result['json_file'] = json_path
                        result['markdown_file'] = md_path
                        result['pdf_file'] = pdf_path
                        print(f"✅ Quiz files saved: JSON, MD, PDF")
                    else:
                        print(f"⚠️ PDF conversion failed, but quiz generated successfully")
                        result['json_file'] = json_path
                        
                except Exception as e:
                    print(f"⚠️ Error saving quiz files: {e}")
                    import traceback
                    traceback.print_exc()
            
            # If export_pdf was False, still save JSON for reference
            if not request.export_pdf and 'json_file' not in result:
                try:
                    output_dir = os.path.join('sme', 'quiz', 'output')
                    os.makedirs(output_dir, exist_ok=True)
                    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
                    safe_topic = topic.lower().replace(' ', '_').replace('/', '_')[:50]
                    json_filename = f"{safe_topic}_quiz_{timestamp}.json"
                    json_path = os.path.join(output_dir, json_filename)
                    
                    import json
                    with open(json_path, 'w', encoding='utf-8') as f:
                        json.dump(quiz_data, f, indent=2, ensure_ascii=False)
                    result['json_file'] = json_path
                    print(f"📄 Quiz JSON saved (export_pdf=False): {json_path}")
                except Exception as e:
                    print(f"⚠️ Error saving JSON: {e}")
            
            generation_jobs[job_id]['status'] = 'completed'
            generation_jobs[job_id]['progress'] = 'Complete'
            generation_jobs[job_id]['result'] = result
            
        except Exception as e:
            generation_jobs[job_id]['status'] = 'failed'
            generation_jobs[job_id]['error'] = str(e)
    
    # Run in thread pool to avoid blocking
    executor.submit(generate_quiz_task)
    
    return QuizGenResponse(
        job_id=job_id,
        status='pending',
        message='Quiz generation started'
    )

# ==================== Job Status ====================

@app.get("/api/job/{job_id}", response_model=JobStatusResponse)
async def get_job_status(job_id: str):
    """
    Get status of a generation job.
    """
    if job_id not in generation_jobs:
        raise HTTPException(status_code=404, detail="Job not found")
    
    job = generation_jobs[job_id]
    
    return JobStatusResponse(
        job_id=job_id,
        status=job['status'],
        progress=job.get('progress'),
        result=job.get('result'),
        error=job.get('error')
    )

# ==================== Run Server ====================

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "server:app",
        host="0.0.0.0",
        port=8000,
        reload=True,
        log_level="info"
    )
