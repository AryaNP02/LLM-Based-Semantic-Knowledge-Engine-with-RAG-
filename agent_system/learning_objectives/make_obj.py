"""
Module Objective Generator

Given a topic name, use LLM's inherent knowledge to:
1. Generate hierarchical learning objectives
2. Structure with main objectives and sub-objectives
3. Output in JSON format for module generation

Usage:
    python make_obj.py --topic "Machine Learning"
    python make_obj.py --topic "Neural Networks" --temperature 0.8
"""

import argparse
import json
import sys
import os
from typing import List, Dict, Any, Optional
from pathlib import Path

# Add parent directory to path to import embedding module
current_dir = os.path.dirname(os.path.abspath(__file__))
parent_dir = os.path.abspath(os.path.join(current_dir, '../..'))
sys.path.insert(0, parent_dir)
sys.path.insert(0, current_dir)  # Add current directory for vllm_client

# Import VLLM client and embedder
try:
    from . import vllm_client
except ImportError:
    import vllm_client

from embedding import DocumentEmbedder


def retrieve_topic_context(topic: str, embedder: DocumentEmbedder, k: int = 10) -> str:
    """
    Retrieve relevant content from vector database for the topic.
    
    Args:
        topic: The topic name
        embedder: DocumentEmbedder instance with loaded vector stores
        k: Number of chunks to retrieve
    
    Returns:
        Formatted string with retrieved context
    """
    print(f"🔍 Retrieving relevant content from vector database for: {topic}")
    
    # Query the vector database
    results = embedder.hybrid_search(
        query=f"{topic} fundamentals concepts explanation",
        k=k
    )
    
    if not results:
        print("   ⚠️  No results found in vector database")
        return ""
    
    # Format retrieved context
    context_parts = []
    for i, result in enumerate(results[:k], 1):
        text = result.get('text', '')[:300]  # First 300 chars
        source = result.get('metadata', {}).get('source', 'unknown')
        granularity = result.get('metadata', {}).get('granularity', 'unknown')
        
        context_parts.append(f"[{i}] ({granularity} chunk from {source}):\n{text}...")
    
    context_str = "\n\n".join(context_parts)
    print(f"   ✅ Retrieved {len(results)} relevant chunks")
    
    return context_str


def create_objective_prompt(topic: str, context: str = "") -> str:
    """
    Create a prompt for the LLM to generate hierarchical learning objectives.
    
    Args:
        topic: The topic name (e.g., "Machine Learning", "Neural Networks")
    
    Returns:
        Formatted prompt string
    """
    
    # Add context section if available
    context_section = ""
    if context:
        context_section = f"""
AVAILABLE TEACHING MATERIALS:
Below are excerpts from actual course materials/textbooks in the knowledge base that cover "{topic}".
Use these to ensure your teaching objectives align with available content:

{context}

---
"""
    
    prompt = f"""You are an expert educator designing a comprehensive teaching module for "{topic}".

{context_section}
Task: Create a structured teaching plan with hierarchical objectives that define WHAT to teach and HOW to present the content.
{"NOTE: Base your objectives on the teaching materials provided above to ensure we have content to support each objective." if context else ""}

Requirements:
1. Create 5-6 MAIN TEACHING OBJECTIVES covering the topic progressively (fundamentals → advanced)
2. Each main objective should describe WHAT content to include and HOW to teach it
3. For each main objective, create 2-3 SUB-OBJECTIVES that break down specific teaching points
4. Focus on pedagogical approach: concepts to introduce, examples to provide, skills to demonstrate
5. Include both theoretical explanations and practical demonstrations
6. Each objective should have keywords to retrieve relevant teaching materials
7. KEEP IT CONCISE - total output must fit in 3000 tokens

Output Format (JSON only, no explanation):
{{
  "topic": "{topic}",
  "total_objectives": 5,
  "teaching_approach": "progressive, hands-on, concept-first",
  "objectives": [
    {{
      "id": "1",
      "title": "Brief teaching objective title",
      "teaching_goal": "What the instructor should teach and accomplish in this section",
      "content_to_cover": "Specific concepts, definitions, theories to present",
      "level": "beginner|intermediate|advanced",
      "keywords": ["key", "concepts", "to", "search", "for"],
      "sub_objectives": [
        {{
          "id": "1.1",
          "title": "Specific teaching point",
          "what_to_teach": "Exact concept/skill to demonstrate or explain",
          "how_to_teach": "Suggested approach (e.g., 'introduce with real-world example', 'demonstrate with code', 'explain using diagrams')",
          "keywords": ["specific", "terms"]
        }},
        {{
          "id": "1.2",
          "title": "Another teaching point",
          "what_to_teach": "Next concept to cover",
          "how_to_teach": "Teaching strategy for this point",
          "keywords": ["more", "terms"]
        }}
      ]
    }}
  ]
}}

Example structure for reference:
{{
  "id": "1",
  "title": "Introduction to Neural Network Fundamentals",
  "teaching_goal": "Establish foundational understanding of what neural networks are, their biological inspiration, and basic architecture",
  "content_to_cover": "Definition of neural networks, biological neurons vs artificial neurons, perceptron model, basic network architecture",
  "level": "beginner",
  "keywords": ["neural network definition", "perceptron", "artificial neuron", "network architecture", "biological inspiration"],
  "sub_objectives": [
    {{
      "id": "1.1",
      "title": "Biological inspiration and motivation",
      "what_to_teach": "How biological neurons work and why we model them computationally",
      "how_to_teach": "Start with visual comparison of biological neuron (dendrites, axon, synapses) to artificial neuron. Use diagrams to show signal flow.",
      "keywords": ["biological neuron", "artificial neuron", "brain inspiration"]
    }},
    {{
      "id": "1.2",
      "title": "The perceptron model",
      "what_to_teach": "Mathematical model of a single neuron: inputs, weights, bias, activation function",
      "how_to_teach": "Introduce mathematical notation step-by-step. Show simple numerical example (2-3 inputs) before generalizing to n inputs.",
      "keywords": ["perceptron", "weights", "bias", "activation function", "mathematical model"]
    }}
  ]
}}

IMPORTANT: Generate teaching-focused objectives for "{topic}". Focus on WHAT to teach and HOW to present it effectively.

Generate the hierarchical teaching objectives JSON for "{topic}":"""
    
    return prompt


def parse_llm_response(response_text: str, topic: str = "unknown") -> Dict[str, Any]:
    """
    Parse LLM response and extract JSON.
    
    Args:
        response_text: Raw text response from LLM
        topic: Topic name for fallback extraction
    
    Returns:
        Parsed JSON dict
    
    Raises:
        ValueError: If JSON cannot be extracted
    """
    # Try to find JSON in the response
    import re
    
    print("🔍 Parsing LLM response...")
    
    # Strategy 1: Look for JSON in code blocks
    code_block_match = re.search(r'```(?:json)?\s*(\{.*?\})\s*```', response_text, re.DOTALL)
    if code_block_match:
        print("   Strategy 1: Found JSON in code block")
        json_str = code_block_match.group(1)
    else:
        # Strategy 2: Try to extract full JSON from start
        # Look for opening { and find its matching closing }
        response_stripped = response_text.strip()
        if response_stripped.startswith('{'):
            print("   Strategy 2: Response starts with JSON, extracting...")
            # Find balanced braces
            depth = 0
            end_idx = 0
            for i, char in enumerate(response_stripped):
                if char == '{':
                    depth += 1
                elif char == '}':
                    depth -= 1
                    if depth == 0:
                        end_idx = i + 1
                        break
            
            if end_idx > 0:
                json_str = response_stripped[:end_idx]
                print(f"   Found balanced JSON structure ({len(json_str)} chars)")
            else:
                # JSON might be truncated - try to repair it
                print(f"   ⚠️  JSON appears incomplete, attempting repair...")
                json_str = response_stripped
                # Try to close unclosed arrays and objects
                if json_str.count('[') > json_str.count(']'):
                    json_str += ']' * (json_str.count('[') - json_str.count(']'))
                if json_str.count('{') > json_str.count('}'):
                    json_str += '}' * (json_str.count('{') - json_str.count('}'))
                print(f"   Repaired JSON ({len(json_str)} chars)")
        else:
            # Strategy 3: Find the largest JSON-like structure (fallback)
            # This handles cases where thinking text appears before JSON
            json_matches = list(re.finditer(r'\{[^{}]*\}', response_text, re.DOTALL))
            
            if not json_matches:
                print(f"   ❌ No JSON patterns found in response")
                print(f"   Response preview: {response_text[:300]}...")
                raise ValueError("No JSON found in LLM response")
            
            # Take the longest match (most likely to be the actual JSON)
            json_str = max([m.group(0) for m in json_matches], key=len)
            print(f"   Strategy 3: Found {len(json_matches)} JSON patterns, using longest ({len(json_str)} chars)")
    
    try:
        objectives = json.loads(json_str)
        print(f"   ✅ Successfully parsed JSON")
        return objectives
    except json.JSONDecodeError as e:
        print(f"   ⚠️  Initial parse failed: {str(e)[:100]}")
        
        # Try to fix common JSON issues
        # 1. Remove trailing commas before closing braces/brackets
        json_str_fixed = re.sub(r',(\s*[}\]])', r'\1', json_str)
        
        # 2. Fix unescaped newlines and quotes in string values
        # Replace unescaped newlines within string values
        json_str_fixed = re.sub(r'(?<!\\)\n', r'\\n', json_str_fixed)
        
        # 3. Fix unterminated strings by closing them before truncation point
        # Find last complete quote
        if '"' in json_str_fixed and json_str_fixed.count('"') % 2 != 0:
            # Odd number of quotes - add closing quote
            last_quote_pos = json_str_fixed.rfind('"')
            # Find if this is in the middle of a value
            if last_quote_pos > 0:
                # Truncate at last complete field
                json_str_fixed = json_str_fixed[:last_quote_pos]
                # Add closing quote, brackets, braces as needed
                json_str_fixed += '"'
        
        # 4. Add missing closing brackets/braces
        open_brackets = json_str_fixed.count('[') - json_str_fixed.count(']')
        open_braces = json_str_fixed.count('{') - json_str_fixed.count('}')
        if open_brackets > 0:
            json_str_fixed += ']' * open_brackets
        if open_braces > 0:
            json_str_fixed += '}' * open_braces
        
        print(f"   🔧 Attempting repair...")
        try:
            objectives = json.loads(json_str_fixed)
            print(f"   ✅ Successfully parsed repaired JSON")
            return objectives
        except json.JSONDecodeError as e2:
            print(f"   ⚠️  Repair failed, trying partial extraction...")
            # Last resort: try to extract complete objectives that were parsed
            # Look for complete objective objects
            obj_pattern = r'\{\s*"id"\s*:\s*"(\d+)"[^}]*\}'
            complete_objs = []
            for match in re.finditer(obj_pattern, json_str, re.DOTALL):
                try:
                    obj = json.loads(match.group(0))
                    complete_objs.append(obj)
                except:
                    continue
            
            if complete_objs:
                print(f"   ⚠️  Extracted {len(complete_objs)} complete objectives from truncated response")
                return {
                    "topic": topic,
                    "total_objectives": len(complete_objs),
                    "objectives": complete_objs,
                    "_truncated": True
                }
            
            print(f"   ❌ All parsing strategies failed")
            print(f"   JSON preview: {json_str[:200]}...")
            raise ValueError(f"Failed to parse JSON after repairs: {e2}")


def generate_objectives(topic: str, embedder: Optional[DocumentEmbedder] = None,
                       temperature: float = 0.7, max_tokens: int = 4096,
                       use_vector_db: bool = True, retrieval_k: int = 10) -> Dict[str, Any]:
    """
    Generate hierarchical learning objectives for a topic using LLM.
    
    Args:
        topic: Topic name
        embedder: DocumentEmbedder instance (optional, for vector DB retrieval)
        temperature: LLM sampling temperature (higher = more creative)
        max_tokens: Maximum tokens to generate
        use_vector_db: Whether to retrieve context from vector database
        retrieval_k: Number of chunks to retrieve from vector DB
    
    Returns:
        Dict containing topic and hierarchical objectives
    """
    print(f"🎯 Generating hierarchical learning objectives for: {topic}")
    print(f"   Temperature: {temperature}")
    print(f"   Using Vector DB: {use_vector_db}")
    print()
    
    # Retrieve context from vector database if available
    context = ""
    if use_vector_db and embedder is not None:
        try:
            context = retrieve_topic_context(topic, embedder, k=retrieval_k)
            print()
        except Exception as e:
            print(f"   ⚠️  Failed to retrieve from vector DB: {e}")
            print(f"   Continuing without vector DB context...")
            print()
    
    # Create prompt
    prompt = create_objective_prompt(topic, context)
    
    # Call LLM
    print("🤖 Calling LLM to generate comprehensive objective hierarchy...")
    result = vllm_client.infer_4b(
        prompt=prompt,
        max_tokens=max_tokens,
        temperature=temperature,
        enable_thinking=False  # Disable to get direct JSON output
    )
    
    if not result.get('ok'):
        raise RuntimeError(f"LLM call failed: {result.get('error', 'Unknown error')}")
    
    response_text = result.get('text', '')
    
    if not response_text:
        raise ValueError("Empty response from LLM")
    
    print("✅ LLM response received")
    print(f"   Response length: {len(response_text)} characters")
    print(f"   First 200 chars: {response_text[:200]}...")
    print()
    
    # Parse response
    try:
        objectives = parse_llm_response(response_text, topic)
        
        # Count total objectives including sub-objectives
        main_count = len(objectives.get('objectives', []))
        sub_count = sum(
            len(obj.get('sub_objectives', [])) 
            for obj in objectives.get('objectives', [])
        )
        
        # Warn if truncated
        if objectives.get('_truncated'):
            print(f"⚠️  Response was truncated, parsed {main_count} complete objectives")
        
        print(f"✅ Parsed {main_count} main objectives with {sub_count} sub-objectives")
        print(f"   Total learning points: {main_count + sub_count}")
        return objectives
    except ValueError as e:
        print(f"❌ Failed to parse objectives: {e}")
        print(f"Raw response preview:\n{response_text[:500]}...")
        raise


def save_objectives(objectives: Dict[str, Any], output_path: str):
    """
    Save objectives to JSON file.
    
    Args:
        objectives: Objectives dict
        output_path: Output file path
    """
    output_file = Path(output_path)
    output_file.parent.mkdir(parents=True, exist_ok=True)
    
    with open(output_file, 'w', encoding='utf-8') as f:
        json.dump(objectives, f, indent=2, ensure_ascii=False)
    
    print(f"💾 Objectives saved to: {output_path}")


def print_objectives(objectives: Dict[str, Any]):
    """
    Pretty print hierarchical objectives to console.
    
    Args:
        objectives: Objectives dict with hierarchical structure
    """
    print()
    print("="*80)
    print(f"📚 Teaching Module: {objectives.get('topic', 'Unknown')}")
    if 'teaching_approach' in objectives:
        print(f"🎯 Teaching Approach: {objectives.get('teaching_approach')}")
    print("="*80)
    print()
    
    for obj in objectives.get('objectives', []):
        # Print main objective
        print(f"{'='*3} {obj.get('id')}. {obj.get('title')} {'='*3}")
        print(f"    Level: {obj.get('level', 'unknown').upper()}")
        
        # Teaching-specific fields
        if 'teaching_goal' in obj:
            print(f"    Teaching Goal: {obj.get('teaching_goal')}")
        if 'content_to_cover' in obj:
            print(f"    Content to Cover: {obj.get('content_to_cover')}")
        
        # Fallback to description if present
        if 'description' in obj and 'teaching_goal' not in obj:
            print(f"    Description: {obj.get('description')}")
        
        keywords = obj.get('keywords', [])
        if keywords:
            print(f"    Keywords: {', '.join(keywords[:8])}")
        
        # Print sub-objectives
        sub_objectives = obj.get('sub_objectives', [])
        if sub_objectives:
            print(f"\n    📝 Teaching Points:")
            for sub_obj in sub_objectives:
                print(f"      • {sub_obj.get('id')}. {sub_obj.get('title')}")
                
                # Show what and how to teach
                if 'what_to_teach' in sub_obj:
                    print(f"        What: {sub_obj.get('what_to_teach')}")
                if 'how_to_teach' in sub_obj:
                    print(f"        How: {sub_obj.get('how_to_teach')}")
                
                # Fallback to description
                if 'description' in sub_obj and 'what_to_teach' not in sub_obj:
                    print(f"        {sub_obj.get('description')}")
                
                sub_keywords = sub_obj.get('keywords', [])
                if sub_keywords:
                    print(f"        Keywords: {', '.join(sub_keywords[:5])}")
                print()
        
        print()
    
    # Summary
    main_count = len(objectives.get('objectives', []))
    sub_count = sum(len(obj.get('sub_objectives', [])) for obj in objectives.get('objectives', []))
    
    print("="*80)
    print(f"📊 Summary: {main_count} main teaching objectives, {sub_count} teaching points")
    print(f"    Total content sections: {main_count + sub_count}")
    print("="*80)


def load_vector_stores(vs_dir: str = "../../data/vector_stores") -> DocumentEmbedder:
    """
    Load vector stores using DocumentEmbedder.
    
    Args:
        vs_dir: Path to vector stores directory
    
    Returns:
        DocumentEmbedder instance with loaded vector stores
    """
    print(f"📚 Loading vector stores from {vs_dir}")
    
    from langchain_community.vectorstores import FAISS
    from langchain_huggingface import HuggingFaceEmbeddings
    
    # Initialize embedder
    embedder = DocumentEmbedder(device='cuda')
    
    # Load vector stores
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
    
    print("   ✅ Vector stores loaded successfully")
    return embedder


def main():
    """Main entry point for objective generation."""
    parser = argparse.ArgumentParser(
        description="Generate hierarchical learning objectives for a topic using LLM (optionally with vector DB context)"
    )
    
    parser.add_argument(
        '--topic',
        type=str,
        required=True,
        help='Topic name (e.g., "Machine Learning", "Neural Networks")'
    )
    
    parser.add_argument(
        '--temperature',
        type=float,
        default=0.7,
        help='LLM sampling temperature (default: 0.7, range: 0.0-1.0)'
    )
    
    parser.add_argument(
        '--output',
        type=str,
        default=None,
        help='Output JSON file path (default: objectives/<topic_name>.json)'
    )
    
    parser.add_argument(
        '--no-print',
        action='store_true',
        help='Do not print objectives to console'
    )
    
    parser.add_argument(
        '--no-vector-db',
        action='store_true',
        help='Do not use vector database for context retrieval'
    )
    
    parser.add_argument(
        '--vector-store-path',
        type=str,
        default='../../data/vector_stores',
        help='Path to vector stores directory (default: ../../data/vector_stores)'
    )
    
    parser.add_argument(
        '--retrieval-k',
        type=int,
        default=10,
        help='Number of chunks to retrieve from vector DB (default: 10)'
    )
    
    args = parser.parse_args()
    
    # Load vector stores if requested
    embedder = None
    if not args.no_vector_db:
        try:
            embedder = load_vector_stores(args.vector_store_path)
            print()
        except Exception as e:
            print(f"⚠️  Failed to load vector stores: {e}")
            print(f"   Continuing without vector DB context...")
            print()
    
    # Generate objectives
    try:
        objectives = generate_objectives(
            topic=args.topic,
            embedder=embedder,
            temperature=args.temperature,
            use_vector_db=(embedder is not None),
            retrieval_k=args.retrieval_k
        )
        
        # Print to console
        if not args.no_print:
            print_objectives(objectives)
        
        # Save to file
        if args.output:
            output_path = args.output
        else:
            # Default: objectives/<topic_name>.json
            safe_topic = args.topic.replace(' ', '_').replace('/', '_').lower()
            output_path = f"objectives/{safe_topic}.json"
        
        save_objectives(objectives, output_path)
        
        print()
        print("✅ Hierarchical objective generation complete!")
        print(f"   Main teaching objectives: {len(objectives.get('objectives', []))}")
        sub_count = sum(len(obj.get('sub_objectives', [])) for obj in objectives.get('objectives', []))
        print(f"   Teaching points: {sub_count}")
        print(f"   Total content sections: {len(objectives.get('objectives', [])) + sub_count}")
        print()
        print(f"   Next step: Use these teaching objectives to query the vector database")
        print(f"   and retrieve relevant content for module generation.")
        
        return 0
        
    except Exception as e:
        print(f"❌ Error: {e}", file=sys.stderr)
        import traceback
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    sys.exit(main())
