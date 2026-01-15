import hydra
from omegaconf import DictConfig, OmegaConf
from loguru import logger
import os
import sys
import asyncio

# Add parent directory to path to import embedding module
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '../..')))

from embedding import DocumentEmbedder
from rag import format_sources

# Import persona system
from sme.persona import PersonaManager
from langchain_core.prompts import ChatPromptTemplate
from langchain.chains.combine_documents import create_stuff_documents_chain
from langchain.chains import create_retrieval_chain
import vllm_client

os.environ.setdefault('TOKENIZERS_PARALLELISM', 'false')


def create_vector_store(cfg: DictConfig):
    """
    Load the semantic-optimized vector store created by embedding.py.
    
    Args:
        cfg: Configuration object containing RAG settings
        
    Returns:
        DocumentEmbedder: Initialized embedder with loaded vector stores
    """
    logger.info("Loading semantic-optimized vector stores")
    
    # Get vector store path from config
    vs_dir = cfg.rag.get('vector_store_path', 'data/vector_stores')
    
    # Initialize DocumentEmbedder (loads config.yaml automatically)
    embedder = DocumentEmbedder(device='cuda' if cfg.rag.get('use_gpu', True) else 'cpu')
    
    # Load existing vector stores
    try:
        from langchain_community.vectorstores import FAISS
        from langchain_huggingface import HuggingFaceEmbeddings
        
        logger.info(f"Loading vector stores from {vs_dir}")
        
        # Load primary vector store
        embedder.primary_vs = FAISS.load_local(
            f"{vs_dir}/primary_vs",
            HuggingFaceEmbeddings(
                model_name=embedder.config['embeddings']['primary_model'],
                model_kwargs={"device": embedder.device}
            ),
            allow_dangerous_deserialization=True
        )
        
        # Load domain vector store
        embedder.domain_vs = FAISS.load_local(
            f"{vs_dir}/domain_vs",
            HuggingFaceEmbeddings(
                model_name=embedder.config['embeddings']['domain_model'],
                model_kwargs={"device": embedder.device}
            ),
            allow_dangerous_deserialization=True
        )
        
        logger.info("✅ Semantic-optimized vector stores loaded successfully")
        logger.info(f"   - Primary model: {embedder.config['embeddings']['primary_model']}")
        logger.info(f"   - Domain model: {embedder.config['embeddings']['domain_model']}")
        logger.info(f"   - Rerank weight: {embedder.config['retrieval']['rerank_weight']} (semantic-first)")
        logger.info(f"   - Device: {embedder.device}")
        
    except Exception as e:
        logger.error(f"Failed to load vector stores: {e}")
        raise ValueError(f"Vector stores not found at {vs_dir}. Please run embedding.py first.")
    
    return embedder


def chat(cfg: DictConfig, embedder: DocumentEmbedder, persona_manager: PersonaManager = None):
    """
    Start an interactive chat session using the semantic-optimized vector stores.
    
    Args:
        cfg: Configuration object containing prompt template
        embedder: DocumentEmbedder with loaded vector stores
        persona_manager: PersonaManager instance for personalization
    """
    logger.info("Initializing chat components with semantic-optimized retrieval")
    
    # Get user ID (default to "default_user" for single-user system)
    user_id = cfg.persona.get('default_user_id', 'default_user') if persona_manager else None
    
    # Create custom retriever using embedder's hybrid_search
    from langchain_core.retrievers import BaseRetriever
    from langchain_core.callbacks import CallbackManagerForRetrieverRun
    from langchain.schema import Document
    from typing import List
    
    class SemanticRetriever(BaseRetriever):
        """Custom retriever wrapper for DocumentEmbedder's hybrid_search."""
        
        embedder: DocumentEmbedder
        k: int = 5
        
        class Config:
            arbitrary_types_allowed = True
        
        def _get_relevant_documents(
            self, query: str, *, run_manager: CallbackManagerForRetrieverRun = None
        ) -> List[Document]:
            """Retrieve documents using semantic-optimized search."""
            # Use hybrid_search from embedder
            results = self.embedder.hybrid_search(
                query=query,
                k=self.k,
                rerank=True  # Always use reranking for best results
            )
            
            # Convert results to LangChain Document format
            docs = []
            for result in results:
                doc = Document(
                    page_content=result['content'],
                    metadata={
                        **result['metadata'],
                        'score': result.get('final_score', result['score']),
                        'rerank_score': result.get('rerank_score'),
                    }
                )
                docs.append(doc)
            return docs
    
    # Create semantic retriever
    k = cfg.rag.get('return_top_k', 5)
    retriever = SemanticRetriever(embedder=embedder, k=k)
    logger.info(f"✅ Semantic retriever created (k={k})")

    # Setup prompt template
    base_prompt = cfg.prompt
    prompt = ChatPromptTemplate.from_template(base_prompt)
    
    # Track conversation history for persona extraction
    conversation_history = []
    
    # Define LLM functions for streaming
    def llm_func(prompt_text):
        """Wrapper function to call async streaming LLM."""
        return asyncio.run(llm_func_stream(prompt_text))

    async def llm_func_stream(prompt_text):
        """Stream LLM responses asynchronously."""
        # Extract content from message objects if needed
        if isinstance(prompt_text, list) and len(prompt_text) > 0 and hasattr(prompt_text[0], 'content'):
            prompt_str = "\n".join([msg.content for msg in prompt_text])
        else:
            prompt_str = str(prompt_text)
        
        # Inject persona if available
        if persona_manager and user_id:
            # Get current query from prompt (last user message in history)
            query = conversation_history[-1]["content"] if conversation_history else None
            prompt_str = persona_manager.inject_persona_into_prompt(user_id, prompt_str, query)
        
        chunks = []
        async for chunk in vllm_client.infer_4b_stream_no_think(prompt_str, max_tokens=4096):
            print(chunk, end='', flush=True)  # Print each chunk as it arrives
            chunks.append(chunk)
        print()  # Newline after streaming
        return ''.join(chunks)

    # Create retrieval chain
    document_chain = create_stuff_documents_chain(llm_func, prompt)
    retrieval_chain = create_retrieval_chain(retriever, document_chain)

    # Start interactive chat loop
    logger.info("Starting chat session")
    print("="*80)
    print("🚀 Semantic-Optimized RAG Chatbot")
    print("="*80)
    print("Features:")
    print("  ✅ 98% semantic understanding (rerank_weight=0.98)")
    print("  ✅ Large candidate pool (20x over-retrieval)")
    print("  ✅ Multi-granularity chunks (large/medium/small)")
    print("  ✅ GPU-accelerated embeddings and reranking")
    if persona_manager:
        print("  ✅ Adaptive persona system (learns your preferences)")
    print("\nType your question and press Enter.")
    print("Commands: 'exit', 'reset persona', 'show persona', 'delete [category]'")
    print("="*80)
    
    while True:
        user_input = input("\n🧑 You: ").strip()
        
        if user_input.lower() in {"exit", "quit"}:
            print("👋 Goodbye!")
            break
        
        if not user_input:
            continue
        
        # Check for persona commands
        if persona_manager and user_id:
            command_lower = user_input.lower()
            if any(cmd in command_lower for cmd in ["reset persona", "delete", "show persona", "my persona", "view persona"]):
                response = persona_manager.handle_command(user_id, user_input)
                print(f"\n{response}")
                continue
        
        # Process message for persona extraction
        if persona_manager and user_id:
            conversation_history.append({"role": "user", "content": user_input})
            
            # Extract and store persona facts
            persona_result = persona_manager.process_user_message(
                user_id=user_id,
                message=user_input,
                conversation_history=conversation_history,
                interactive=True
            )
            
            # Keep conversation history manageable
            if len(conversation_history) > 10:
                conversation_history = conversation_history[-10:]
        
        print("\n🤖 Bot: ", end='', flush=True)
        
        # Get response from retrieval chain
        try:
            response = retrieval_chain.invoke({"input": user_input})
            answer = response.get("answer", "[No answer returned]")
            
            # Track bot response in conversation history
            if persona_manager and user_id:
                conversation_history.append({"role": "assistant", "content": answer})
            
            # Add source information
            retrieved_docs = response.get('context', [])
            sources = format_sources(retrieved_docs)
            
            # Display sources
            print(sources)
            
            # Show retrieval stats
            if retrieved_docs:
                scores = [doc.metadata.get('score', 0) for doc in retrieved_docs if 'score' in doc.metadata]
                if scores:
                    print(f"\n📊 Retrieval Stats:")
                    print(f"   Avg score: {sum(scores)/len(scores):.4f}")
                    print(f"   Top score: {max(scores):.4f}")
                    print(f"   Docs retrieved: {len(retrieved_docs)}")
                    
                    # Show granularity distribution
                    granularities = {}
                    for doc in retrieved_docs:
                        gran = doc.metadata.get('granularity', 'unknown')
                        granularities[gran] = granularities.get(gran, 0) + 1
                    if granularities:
                        print(f"   Granularities: {dict(granularities)}")
        
        except Exception as e:
            logger.error(f"Error during retrieval: {e}")
            print(f"\n❌ Error: {e}")
            continue


@hydra.main(config_path="../conf", config_name="config", version_base=None)
def main(cfg: DictConfig) -> None:
    """Main entry point for the RAG chatbot application."""
    logger.info("Initializing Semantic-Optimized RAG chatbot")
    
    # Step 1: Load semantic-optimized vector stores
    embedder = create_vector_store(cfg)
    
    # Step 2: Initialize persona manager if enabled
    persona_manager = None
    if cfg.get('persona', {}).get('enabled', False):
        logger.info("Initializing persona system")
        try:
            # Convert OmegaConf to dict
            config_dict = OmegaConf.to_container(cfg, resolve=True)
            
            # Import vLLM client
            persona_manager = PersonaManager(
                config=config_dict,
                vllm_client=vllm_client
            )
            logger.info("✅ Persona system initialized")
        except Exception as e:
            logger.error(f"Failed to initialize persona system: {e}")
            logger.warning("Continuing without persona features")
    
    # Step 3: Start chat session
    chat(cfg, embedder, persona_manager)

if __name__ == "__main__":
    main()