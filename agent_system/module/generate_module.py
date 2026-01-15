"""
Module Generator - Build comprehensive chapters from learning objectives

Given a JSON file with learning objectives, this script:
1. Loads the objectives hierarchy
2. For each section, retrieves relevant content from vector database
3. Uses LLM to synthesize educational content
4. Optionally structures with KLI framework (Knowledge-Learning-Information)
5. Generates chapter section-by-section to handle context limits

Usage:
    python generate_module.py --input neural_networks.json
    python generate_module.py --input neural_networks.json --use-kli
    python generate_module.py --input neural_networks.json --sections 1,2,3
"""

import argparse
import json
import sys
import os
from typing import List, Dict, Any, Optional
from pathlib import Path
from datetime import datetime

# Add parent directory to path
current_dir = os.path.dirname(os.path.abspath(__file__))
parent_dir = os.path.abspath(os.path.join(current_dir, '../..'))
sys.path.insert(0, parent_dir)
sys.path.insert(0, current_dir)  # Add current directory for vllm_client

try:
    from . import vllm_client
except ImportError:
    import vllm_client

from embedding import DocumentEmbedder


def load_objectives(json_path: str) -> Dict[str, Any]:
    """Load learning objectives from JSON file."""
    with open(json_path, 'r', encoding='utf-8') as f:
        return json.load(f)


def load_vector_stores(vs_dir: str = "../../data/vector_stores") -> DocumentEmbedder:
    """Load vector stores for content retrieval."""
    print(f"📚 Loading vector stores from {vs_dir}")
    
    from langchain_community.vectorstores import FAISS
    from langchain_huggingface import HuggingFaceEmbeddings
    
    embedder = DocumentEmbedder(device='cuda')
    
    embedder.primary_vs = FAISS.load_local(
        f"{vs_dir}/primary_vs",
        HuggingFaceEmbeddings(
            model_name=embedder.config['embeddings']['primary_model'],
            model_kwargs={"device": embedder.device}
        ),
        allow_dangerous_deserialization=True
    )
    
    embedder.domain_vs = FAISS.load_local(
        f"{vs_dir}/domain_vs",
        HuggingFaceEmbeddings(
            model_name=embedder.config['embeddings']['domain_model'],
            model_kwargs={"device": embedder.device}
        ),
        allow_dangerous_deserialization=True
    )
    
    print("   ✅ Vector stores loaded")
    return embedder


def retrieve_content_for_objective(
    objective: Dict[str, Any],
    embedder: DocumentEmbedder,
    k: int = 8
) -> List[Dict[str, Any]]:
    """
    Retrieve relevant content from vector database for an objective.
    
    Args:
        objective: Objective dict with keywords and title
        embedder: DocumentEmbedder instance
        k: Number of chunks to retrieve
    
    Returns:
        List of retrieved chunks with metadata
    """
    # Build query from objective
    title = objective.get('title', '')
    keywords = objective.get('keywords', [])
    teaching_goal = objective.get('teaching_goal', '')
    
    # Combine into search query
    query_parts = [title]
    if teaching_goal:
        query_parts.append(teaching_goal)
    query_parts.extend(keywords[:5])  # Top 5 keywords
    
    query = ' '.join(query_parts)
    
    # Retrieve from vector DB
    results = embedder.hybrid_search(query=query, k=k)
    
    return results


def format_retrieved_context(results: List[Dict[str, Any]], max_chunks: int = 5) -> str:
    """Format retrieved chunks as context for LLM."""
    if not results:
        return "[No relevant content found in knowledge base]"
    
    context_parts = []
    for i, result in enumerate(results[:max_chunks], 1):
        text = result.get('text', '').strip()
        source = result.get('metadata', {}).get('source', 'unknown')
        granularity = result.get('metadata', {}).get('granularity', 'unknown')
        score = result.get('score', 0)
        
        context_parts.append(
            f"[Source {i} - {granularity} chunk from {source} (relevance: {score:.3f})]\n{text}\n"
        )
    
    return "\n---\n".join(context_parts)


def create_kli_structure_prompt(objective: Dict[str, Any], context: str) -> str:
    """Create prompt for KLI-structured content generation."""
    
    title = objective.get('title', '')
    teaching_goal = objective.get('teaching_goal', '')
    content_to_cover = objective.get('content_to_cover', '')
    
    prompt = f"""You are an expert educator structuring educational content using the KLI framework:
- **Knowledge (K)**: Core concepts, definitions, facts
- **Learning (L)**: Examples, demonstrations, step-by-step explanations
- **Information (I)**: Additional context, applications, related topics

Topic: {title}

Teaching Goal: {teaching_goal}

Content to Cover: {content_to_cover}

Source Materials:
{context}

Task: Create a well-structured section following the KLI framework. Include:

1. KNOWLEDGE Section:
   - Clear definitions
   - Core concepts
   - Fundamental principles
   
2. LEARNING Section:
   - Concrete examples
   - Step-by-step explanations
   - Visual descriptions (diagrams, flowcharts)
   - Practical demonstrations
   
3. INFORMATION Section:
   - Real-world applications
   - Related concepts
   - Further reading suggestions
   - Common misconceptions

Write in clear, educational prose. Use markdown formatting. Be comprehensive but concise.

Generate the KLI-structured content:"""
    
    return prompt


def create_standard_content_prompt(objective: Dict[str, Any], context: str) -> str:
    """Create prompt for standard educational content generation."""
    
    title = objective.get('title', '')
    teaching_goal = objective.get('teaching_goal', '')
    content_to_cover = objective.get('content_to_cover', '')
    
    # Include sub-objectives if present
    sub_obj_text = ""
    if 'sub_objectives' in objective:
        sub_items = []
        for sub in objective['sub_objectives']:
            what = sub.get('what_to_teach', '')
            how = sub.get('how_to_teach', '')
            sub_items.append(f"  - {sub.get('title')}: {what} ({how})")
        if sub_items:
            sub_obj_text = "\n\nSub-topics to cover:\n" + "\n".join(sub_items)
    
    prompt = f"""You are an expert educator writing a comprehensive textbook chapter section.

Section Title: {title}

Teaching Goal: {teaching_goal}

Content to Cover: {content_to_cover}
{sub_obj_text}

Source Materials from Knowledge Base:
{context}

Task: Write a comprehensive, well-structured educational section that:
1. Introduces concepts clearly with definitions
2. Provides detailed explanations with examples
3. Uses analogies and real-world connections
4. Includes step-by-step demonstrations where appropriate
5. Addresses common misconceptions
6. Suggests practical applications

Use markdown formatting:
- Headers (##, ###) for structure
- **Bold** for key terms
- *Italics* for emphasis
- Code blocks for technical content
- Lists for enumeration
- Blockquotes for important notes

Write in clear, engaging, educational prose. Be thorough but accessible.

Generate the educational content:"""
    
    return prompt


def generate_section_content(
    objective: Dict[str, Any],
    context: str,
    use_kli: bool = False,
    temperature: float = 0.7,
    max_tokens: int = 2048
) -> str:
    """Generate content for a single section using LLM."""
    
    # Create prompt
    if use_kli:
        prompt = create_kli_structure_prompt(objective, context)
    else:
        prompt = create_standard_content_prompt(objective, context)
    
    # Call LLM
    print(f"   🤖 Generating content with LLM...")
    result = vllm_client.infer_4b(
        prompt=prompt,
        max_tokens=max_tokens,
        temperature=temperature
    )
    
    if not result.get('ok'):
        return f"[Error generating content: {result.get('text', 'Unknown error')}]"
    
    return result.get('text', '').strip()


def process_sub_objective(
    sub_obj: Dict[str, Any],
    embedder: DocumentEmbedder,
    use_kli: bool = False,
    retrieval_k: int = 5
) -> str:
    """Process a single sub-objective and generate content."""
    
    title = sub_obj.get('title', 'Untitled')
    print(f"      📝 Processing sub-objective: {title}")
    
    # Retrieve content
    print(f"         🔍 Retrieving relevant content...")
    results = retrieve_content_for_objective(sub_obj, embedder, k=retrieval_k)
    context = format_retrieved_context(results, max_chunks=3)
    
    print(f"         ✅ Retrieved {len(results)} chunks")
    
    # Generate content
    content = generate_section_content(
        sub_obj,
        context,
        use_kli=use_kli,
        max_tokens=1536  # Smaller for sub-objectives
    )
    
    return f"### {title}\n\n{content}\n\n"


def process_main_objective(
    objective: Dict[str, Any],
    embedder: DocumentEmbedder,
    use_kli: bool = False,
    retrieval_k: int = 8,
    include_sub_objectives: bool = True
) -> str:
    """Process a main objective and all its sub-objectives."""
    
    obj_id = objective.get('id', '?')
    title = objective.get('title', 'Untitled')
    level = objective.get('level', 'unknown')
    
    print(f"\n{'='*60}")
    print(f"📚 Processing Objective {obj_id}: {title}")
    print(f"   Level: {level.upper()}")
    print('='*60)
    
    # Start with main objective header
    chapter_parts = []
    chapter_parts.append(f"## {obj_id}. {title}\n")
    
    # Add metadata
    teaching_goal = objective.get('teaching_goal', '')
    if teaching_goal:
        chapter_parts.append(f"**Teaching Goal:** {teaching_goal}\n")
    
    # Retrieve content for main objective
    print(f"   🔍 Retrieving content for main objective...")
    results = retrieve_content_for_objective(objective, embedder, k=retrieval_k)
    context = format_retrieved_context(results, max_chunks=5)
    print(f"   ✅ Retrieved {len(results)} chunks")
    
    # Generate main content
    print(f"   🤖 Generating main content...")
    main_content = generate_section_content(
        objective,
        context,
        use_kli=use_kli,
        max_tokens=2048
    )
    
    chapter_parts.append(main_content)
    chapter_parts.append("\n")
    
    # Process sub-objectives if requested
    if include_sub_objectives and 'sub_objectives' in objective:
        sub_objs = objective['sub_objectives']
        print(f"\n   📋 Processing {len(sub_objs)} sub-objectives...")
        
        for sub_obj in sub_objs:
            sub_content = process_sub_objective(
                sub_obj,
                embedder,
                use_kli=use_kli,
                retrieval_k=5
            )
            chapter_parts.append(sub_content)
    
    print(f"\n   ✅ Completed objective {obj_id}")
    
    return "\n".join(chapter_parts)


def generate_chapter_header(objectives_data: Dict[str, Any]) -> str:
    """Generate chapter introduction and metadata."""
    
    topic = objectives_data.get('topic', 'Unknown Topic')
    teaching_approach = objectives_data.get('teaching_approach', '')
    total_objectives = objectives_data.get('total_objectives', 0)
    
    header = f"""# {topic}

**Generated:** {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}
**Teaching Approach:** {teaching_approach}
**Total Sections:** {total_objectives}

---

"""
    return header


def save_chapter(content: str, output_path: str):
    """Save generated chapter to file."""
    output_file = Path(output_path)
    output_file.parent.mkdir(parents=True, exist_ok=True)
    
    with open(output_file, 'w', encoding='utf-8') as f:
        f.write(content)
    
    print(f"\n💾 Chapter saved to: {output_path}")


def main():
    parser = argparse.ArgumentParser(
        description="Generate comprehensive chapter from learning objectives JSON"
    )
    
    parser.add_argument(
        '--input',
        type=str,
        required=True,
        help='Input JSON file with learning objectives (e.g., neural_networks.json)'
    )
    
    parser.add_argument(
        '--output',
        type=str,
        default=None,
        help='Output markdown file (default: chapters/<topic>.md)'
    )
    
    parser.add_argument(
        '--sections',
        type=str,
        default=None,
        help='Comma-separated section IDs to generate (e.g., "1,2,3" or "1-3")'
    )
    
    parser.add_argument(
        '--use-kli',
        action='store_true',
        help='Use KLI framework (Knowledge-Learning-Information) for structuring'
    )
    
    parser.add_argument(
        '--vector-store-path',
        type=str,
        default='../../data/vector_stores',
        help='Path to vector stores directory'
    )
    
    parser.add_argument(
        '--retrieval-k',
        type=int,
        default=8,
        help='Number of chunks to retrieve per section (default: 8)'
    )
    
    parser.add_argument(
        '--no-sub-objectives',
        action='store_true',
        help='Skip sub-objectives, generate only main sections'
    )
    
    parser.add_argument(
        '--temperature',
        type=float,
        default=0.7,
        help='LLM temperature for content generation (default: 0.7)'
    )
    
    args = parser.parse_args()
    
    print("="*70)
    print("📖 MODULE GENERATOR - Chapter Creation from Learning Objectives")
    print("="*70)
    print()
    
    # Load objectives
    print(f"📄 Loading objectives from: {args.input}")
    objectives_data = load_objectives(args.input)
    topic = objectives_data.get('topic', 'Unknown')
    all_objectives = objectives_data.get('objectives', [])
    
    print(f"   Topic: {topic}")
    print(f"   Total Objectives: {len(all_objectives)}")
    print(f"   Using KLI Framework: {args.use_kli}")
    print()
    
    # Load vector stores
    embedder = load_vector_stores(args.vector_store_path)
    print()
    
    # Parse section selection
    selected_sections = None
    if args.sections:
        if '-' in args.sections:
            # Range: "1-3"
            start, end = args.sections.split('-')
            selected_sections = list(range(int(start), int(end) + 1))
        else:
            # List: "1,2,3"
            selected_sections = [int(x.strip()) for x in args.sections.split(',')]
        
        print(f"📑 Generating selected sections: {selected_sections}")
        print()
    
    # Generate chapter
    chapter_parts = []
    
    # Add header
    chapter_parts.append(generate_chapter_header(objectives_data))
    
    # Process objectives
    for objective in all_objectives:
        obj_id = int(objective.get('id', 0))
        
        # Skip if not in selected sections
        if selected_sections and obj_id not in selected_sections:
            continue
        
        section_content = process_main_objective(
            objective,
            embedder,
            use_kli=args.use_kli,
            retrieval_k=args.retrieval_k,
            include_sub_objectives=not args.no_sub_objectives
        )
        
        chapter_parts.append(section_content)
        chapter_parts.append("\n---\n\n")
    
    # Combine all parts
    full_chapter = "\n".join(chapter_parts)
    
    # Determine output path
    if args.output:
        output_path = args.output
    else:
        safe_topic = topic.replace(' ', '_').lower()
        section_suffix = ""
        if selected_sections:
            section_suffix = f"_sections_{'_'.join(map(str, selected_sections))}"
        output_path = f"chapters/{safe_topic}{section_suffix}.md"
    
    # Save chapter
    save_chapter(full_chapter, output_path)
    
    # Summary
    print()
    print("="*70)
    print("✅ CHAPTER GENERATION COMPLETE!")
    print("="*70)
    print(f"📖 Topic: {topic}")
    print(f"📝 Total Content Length: {len(full_chapter)} characters")
    print(f"💾 Saved to: {output_path}")
    print()
    print("Next steps:")
    print("  1. Review the generated chapter")
    print("  2. Edit/refine as needed")
    print("  3. Generate remaining sections if you used --sections")
    print()
    
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\n\n⚠️  Generation interrupted by user")
        sys.exit(1)
    except Exception as e:
        print(f"\n❌ Error: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)
