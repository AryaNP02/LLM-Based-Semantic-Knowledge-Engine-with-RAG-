"""
Quiz Generator - Create MCQ questions from learning objectives

Given a JSON file with learning objectives, this script:
1. Loads the objectives hierarchy
2. For each objective/sub-objective, retrieves relevant content from vector database
3. Uses LLM to generate MCQ questions with explanations
4. Determines number of questions based on objective complexity
5. Generates quiz in JSON format with answers and explanations

Usage:
    python generate_quiz.py --input neural_networks.json
    python generate_quiz.py --input neural_networks.json --questions-per-topic 5
    python generate_quiz.py --input neural_networks.json --sections 1,2,3
"""

import argparse
import json
import sys
import os
from typing import List, Dict, Any, Optional
from pathlib import Path
from datetime import datetime
import re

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
    what_to_teach = objective.get('what_to_teach', '')
    
    # Combine into search query
    query_parts = [title]
    if teaching_goal:
        query_parts.append(teaching_goal)
    if what_to_teach:
        query_parts.append(what_to_teach)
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
        
        context_parts.append(f"[Source {i} from {source}]\n{text}")
    
    return "\n\n---\n\n".join(context_parts)


def determine_question_count(objective: Dict[str, Any], default: int = 3) -> int:
    """
    Determine number of questions to generate based on objective complexity.
    
    Factors:
    - Level (beginner=2, intermediate=3, advanced=4)
    - Has sub-objectives (+1)
    - Number of keywords (>5 = +1)
    """
    level = objective.get('level', 'intermediate')
    has_sub_objectives = 'sub_objectives' in objective and len(objective['sub_objectives']) > 0
    num_keywords = len(objective.get('keywords', []))
    
    # Base count by level
    base_count = {
        'beginner': 2,
        'intermediate': 3,
        'advanced': 4
    }.get(level, default)
    
    # Adjustments
    if has_sub_objectives:
        base_count += 1
    if num_keywords > 5:
        base_count += 1
    
    # Cap at reasonable maximum
    return min(base_count, 6)


def create_quiz_prompt(
    objective: Dict[str, Any],
    context: str,
    num_questions: int = 3
) -> str:
    """Create prompt for MCQ question generation."""
    
    title = objective.get('title', '')
    teaching_goal = objective.get('teaching_goal', '')
    what_to_teach = objective.get('what_to_teach', '')
    level = objective.get('level', 'intermediate')
    
    prompt = f"""You are an expert educator creating multiple-choice questions (MCQs) for assessment.

Topic: {title}
Level: {level.upper()}
Teaching Goal: {teaching_goal or what_to_teach}

Source Materials:
{context}

Task: Generate exactly {num_questions} multiple-choice questions that:
1. Test understanding of key concepts from the topic
2. Are appropriate for {level} level students
3. Have 4 options (A, B, C, D) with exactly one correct answer
4. Include clear explanations for why the correct answer is right
5. Cover different aspects of the topic (don't repeat similar questions)
6. Are specific and factual (avoid vague or subjective questions)

Format each question EXACTLY as follows:

Q1: [Question text]
A) [Option A]
B) [Option B]
C) [Option C]
D) [Option D]
Correct Answer: [A/B/C/D]
Explanation: [Why this is correct and why others are wrong]

Q2: [Question text]
...

Generate {num_questions} high-quality MCQ questions now:"""
    
    return prompt


def parse_questions(text: str, objective_id: str, objective_title: str) -> List[Dict[str, Any]]:
    """
    Parse generated questions from LLM output into structured format.
    
    Returns list of question dictionaries.
    """
    questions = []
    
    # Split by question markers (Q1:, Q2:, etc.)
    pattern = r'Q\d+:\s*'
    parts = re.split(pattern, text)
    
    # Remove empty first part
    parts = [p.strip() for p in parts if p.strip()]
    
    for idx, part in enumerate(parts, 1):
        try:
            # Extract question text (everything before first option)
            option_pattern = r'^([A-D]\))'
            lines = part.split('\n')
            
            # Find where options start
            question_lines = []
            option_start_idx = 0
            for i, line in enumerate(lines):
                if re.match(option_pattern, line.strip()):
                    option_start_idx = i
                    break
                question_lines.append(line)
            
            question_text = ' '.join(question_lines).strip()
            
            # Extract options
            options = {}
            correct_answer = None
            explanation = ""
            
            # Parse options and metadata
            current_key = None
            for line in lines[option_start_idx:]:
                line = line.strip()
                
                # Match option line (A), B), C), D))
                option_match = re.match(r'^([A-D])\)\s*(.+)$', line)
                if option_match:
                    current_key = option_match.group(1)
                    options[current_key] = option_match.group(2).strip()
                    continue
                
                # Match correct answer
                if line.startswith('Correct Answer:'):
                    answer_text = line.replace('Correct Answer:', '').strip()
                    # Extract just the letter (A, B, C, or D)
                    answer_match = re.search(r'[A-D]', answer_text)
                    if answer_match:
                        correct_answer = answer_match.group(0)
                    continue
                
                # Match explanation
                if line.startswith('Explanation:'):
                    explanation = line.replace('Explanation:', '').strip()
                    continue
                
                # Continue explanation if we're in it
                if explanation and line and not line.startswith('Q'):
                    explanation += ' ' + line
            
            # Validate we have all components
            if question_text and len(options) == 4 and correct_answer:
                questions.append({
                    'id': f"{objective_id}_Q{idx}",
                    'objective_id': objective_id,
                    'objective_title': objective_title,
                    'question': question_text,
                    'options': options,
                    'correct_answer': correct_answer,
                    'explanation': explanation.strip()
                })
            else:
                print(f"      ⚠️  Skipping malformed question {idx}")
                
        except Exception as e:
            print(f"      ⚠️  Error parsing question {idx}: {e}")
            continue
    
    return questions


def generate_questions_for_objective(
    objective: Dict[str, Any],
    embedder: DocumentEmbedder,
    questions_per_topic: Optional[int] = None,
    num_questions: Optional[int] = None,  # Added for compatibility with agent calls
    retrieval_k: int = 8,
    temperature: float = 0.8
) -> List[Dict[str, Any]]:
    """Generate quiz questions for a single objective."""
    
    obj_id = objective.get('id', '?')
    title = objective.get('title', 'Untitled')
    
    print(f"\n   📝 Generating questions for: {title}")
    
    # Determine number of questions (prefer num_questions, then questions_per_topic)
    if num_questions:
        target_questions = num_questions
    elif questions_per_topic:
        target_questions = questions_per_topic
    else:
        target_questions = determine_question_count(objective)
    
    print(f"      Target: {target_questions} questions")
    
    # Retrieve content
    print(f"      🔍 Retrieving relevant content...")
    results = retrieve_content_for_objective(objective, embedder, k=retrieval_k)
    context = format_retrieved_context(results, max_chunks=5)
    print(f"      ✅ Retrieved {len(results)} chunks")
    
    # Generate questions
    prompt = create_quiz_prompt(objective, context, target_questions)
    
    print(f"      🤖 Generating questions with LLM...")
    result = vllm_client.infer_4b(
        prompt=prompt,
        max_tokens=2048,
        temperature=temperature,
        enable_thinking=False  # Disable thinking for faster generation
    )
    
    if not result.get('ok'):
        print(f"      ❌ Error: {result.get('text', 'Unknown error')}")
        return []
    
    generated_text = result.get('text', '').strip()
    
    # Parse questions
    questions = parse_questions(generated_text, obj_id, title)
    
    print(f"      ✅ Generated {len(questions)} questions")
    
    return questions


def process_main_objective(
    objective: Dict[str, Any],
    embedder: DocumentEmbedder,
    questions_per_topic: Optional[int] = None,
    include_sub_objectives: bool = True
) -> List[Dict[str, Any]]:
    """Process main objective and all sub-objectives."""
    
    obj_id = objective.get('id', '?')
    title = objective.get('title', 'Untitled')
    level = objective.get('level', 'unknown')
    
    print(f"\n{'='*60}")
    print(f"📚 Processing Objective {obj_id}: {title}")
    print(f"   Level: {level.upper()}")
    print('='*60)
    
    all_questions = []
    
    # Generate questions for main objective
    main_questions = generate_questions_for_objective(
        objective,
        embedder,
        questions_per_topic=questions_per_topic
    )
    all_questions.extend(main_questions)
    
    # Process sub-objectives if requested
    if include_sub_objectives and 'sub_objectives' in objective:
        sub_objs = objective['sub_objectives']
        print(f"\n   📋 Processing {len(sub_objs)} sub-objectives...")
        
        for sub_obj in sub_objs:
            sub_id = sub_obj.get('id', '?')
            sub_title = sub_obj.get('title', 'Untitled')
            
            # Generate fewer questions for sub-objectives
            sub_questions_count = questions_per_topic if questions_per_topic else 2
            
            sub_questions = generate_questions_for_objective(
                sub_obj,
                embedder,
                questions_per_topic=sub_questions_count,
                retrieval_k=5
            )
            all_questions.extend(sub_questions)
    
    print(f"\n   ✅ Total questions for objective {obj_id}: {len(all_questions)}")
    
    return all_questions


def save_quiz(questions: List[Dict[str, Any]], metadata: Dict[str, Any], output_path: str):
    """Save generated quiz to JSON file."""
    
    quiz_data = {
        'metadata': metadata,
        'total_questions': len(questions),
        'questions': questions
    }
    
    output_file = Path(output_path)
    output_file.parent.mkdir(parents=True, exist_ok=True)
    
    with open(output_file, 'w', encoding='utf-8') as f:
        json.dump(quiz_data, f, indent=2, ensure_ascii=False)
    
    print(f"\n💾 Quiz saved to: {output_path}")


def main():
    parser = argparse.ArgumentParser(
        description="Generate MCQ quiz from learning objectives JSON"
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
        help='Output JSON file (default: quizzes/<topic>_quiz.json)'
    )
    
    parser.add_argument(
        '--sections',
        type=str,
        default=None,
        help='Comma-separated section IDs to generate quiz for (e.g., "1,2,3")'
    )
    
    parser.add_argument(
        '--questions-per-topic',
        type=int,
        default=None,
        help='Fixed number of questions per topic (default: auto-determine based on complexity)'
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
        help='Number of chunks to retrieve per topic (default: 8)'
    )
    
    parser.add_argument(
        '--no-sub-objectives',
        action='store_true',
        help='Skip sub-objectives, generate questions only for main topics'
    )
    
    parser.add_argument(
        '--temperature',
        type=float,
        default=0.8,
        help='LLM temperature for question generation (default: 0.8)'
    )
    
    args = parser.parse_args()
    
    print("="*70)
    print("📝 QUIZ GENERATOR - MCQ Creation from Learning Objectives")
    print("="*70)
    print()
    
    # Load objectives
    print(f"📄 Loading objectives from: {args.input}")
    objectives_data = load_objectives(args.input)
    topic = objectives_data.get('topic', 'Unknown')
    all_objectives = objectives_data.get('objectives', [])
    
    print(f"   Topic: {topic}")
    print(f"   Total Objectives: {len(all_objectives)}")
    if args.questions_per_topic:
        print(f"   Questions per topic: {args.questions_per_topic}")
    else:
        print(f"   Questions per topic: Auto-determine based on complexity")
    print()
    
    # Load vector stores
    embedder = load_vector_stores(args.vector_store_path)
    print()
    
    # Parse section selection
    selected_sections = None
    if args.sections:
        selected_sections = [int(x.strip()) for x in args.sections.split(',')]
        print(f"📑 Generating quiz for selected sections: {selected_sections}")
        print()
    
    # Generate quiz questions
    all_questions = []
    
    for objective in all_objectives:
        obj_id = int(objective.get('id', 0))
        
        # Skip if not in selected sections
        if selected_sections and obj_id not in selected_sections:
            continue
        
        questions = process_main_objective(
            objective,
            embedder,
            questions_per_topic=args.questions_per_topic,
            include_sub_objectives=not args.no_sub_objectives
        )
        
        all_questions.extend(questions)
    
    # Prepare metadata
    metadata = {
        'topic': topic,
        'generated_at': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
        'teaching_approach': objectives_data.get('teaching_approach', ''),
        'sections_covered': selected_sections if selected_sections else 'all',
        'total_objectives': len(all_objectives) if not selected_sections else len(selected_sections),
        'questions_per_topic': args.questions_per_topic or 'auto'
    }
    
    # Determine output path
    if args.output:
        output_path = args.output
    else:
        safe_topic = topic.replace(' ', '_').lower()
        section_suffix = ""
        if selected_sections:
            section_suffix = f"_sections_{'_'.join(map(str, selected_sections))}"
        output_path = f"quizzes/{safe_topic}{section_suffix}_quiz.json"
    
    # Save quiz
    save_quiz(all_questions, metadata, output_path)
    
    # Summary statistics
    print()
    print("="*70)
    print("✅ QUIZ GENERATION COMPLETE!")
    print("="*70)
    print(f"📖 Topic: {topic}")
    print(f"📝 Total Questions: {len(all_questions)}")
    
    # Breakdown by objective
    obj_counts = {}
    for q in all_questions:
        obj_id = q.get('objective_id', '?')
        obj_counts[obj_id] = obj_counts.get(obj_id, 0) + 1
    
    print(f"\n📊 Questions per objective:")
    for obj_id, count in sorted(obj_counts.items()):
        obj_title = next((q['objective_title'] for q in all_questions if q['objective_id'] == obj_id), '?')
        print(f"   {obj_id}. {obj_title}: {count} questions")
    
    print(f"\n💾 Saved to: {output_path}")
    print()
    print("Next steps:")
    print("  1. Review the generated questions")
    print("  2. Validate answers and explanations")
    print("  3. Use for student assessment")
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
