#!/usr/bin/env python3
"""
Persona System Integration Example

This example shows how to integrate the persona system into other agents
(quiz generation, module creation, learning objectives, etc.)
"""

from pathlib import Path
import sys

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from sme.persona import PersonaManager
import yaml


def load_config():
    """Load configuration from config.yaml"""
    config_path = Path(__file__).parent.parent.parent / "config.yaml"
    with open(config_path, 'r') as f:
        return yaml.safe_load(f)


def example_quiz_generation_with_persona():
    """
    Example: Generate quiz adapted to user persona
    """
    print("="*60)
    print("Example 1: Quiz Generation with Persona")
    print("="*60)
    
    # Initialize persona manager
    config = load_config()
    persona_manager = PersonaManager(
        config=config,
        vllm_client=None  # Pass your vLLM client here
    )
    
    user_id = "student_123"
    
    # Simulate some stored persona
    # (In real usage, this would be extracted from conversation)
    persona_facts = [
        {
            "text": "Role: 2nd year CS student",
            "category": "bio",
            "source": "inferred",
            "confidence": 0.95
        },
        {
            "text": "Skill: Python, basic ML concepts",
            "category": "skill",
            "source": "inferred",
            "confidence": 0.90
        },
        {
            "text": "Prefers practical examples over theory",
            "category": "preference",
            "source": "ui",
            "confidence": 0.85
        }
    ]
    
    # Store persona facts
    persona_manager.store.add_persona_chunks(user_id, persona_facts)
    print("✓ Stored persona facts")
    
    # Get persona context for quiz generation
    persona_context = persona_manager.get_persona_context(
        user_id=user_id,
        query="neural networks quiz"  # Topic-specific retrieval
    )
    
    print(f"\n📋 Retrieved Persona:")
    print(f"Summary: {persona_context['summary']}")
    print(f"Bullet Points: {persona_context['bullet_points']}")
    
    # Base prompt for quiz generation
    base_quiz_prompt = """<|im_start|>system
You are a quiz generation assistant. Generate 5 multiple-choice questions
about neural networks suitable for the user.
<|im_end|>
<|im_start|>user
Generate a quiz about neural networks.
<|im_end|>
<|im_start|>assistant
"""
    
    # Inject persona
    enhanced_quiz_prompt = persona_manager.inject_persona_into_prompt(
        user_id=user_id,
        base_prompt=base_quiz_prompt,
        query="neural networks"
    )
    
    print(f"\n📝 Enhanced Quiz Prompt Preview:")
    print(enhanced_quiz_prompt[:500] + "...")
    
    # Now you would call your LLM with enhanced_quiz_prompt
    # The quiz will be adapted to: 2nd year level, Python examples, practical focus
    
    print("\n✓ Quiz prompt enhanced with persona")
    print("="*60)


def example_module_generation_with_persona():
    """
    Example: Generate learning module adapted to user persona
    """
    print("\n" + "="*60)
    print("Example 2: Module Generation with Persona")
    print("="*60)
    
    config = load_config()
    persona_manager = PersonaManager(config=config, vllm_client=None)
    
    user_id = "student_456"
    
    # Store different persona
    persona_facts = [
        {
            "text": "Role: Self-taught developer transitioning to AI",
            "category": "bio",
            "source": "inferred",
            "confidence": 0.92
        },
        {
            "text": "Skill: Strong in software engineering, new to ML",
            "category": "skill",
            "source": "inferred",
            "confidence": 0.88
        },
        {
            "text": "Prefers detailed explanations with code examples",
            "category": "preference",
            "source": "ui",
            "confidence": 0.90
        },
        {
            "text": "tone: practical and code-focused",
            "category": "tone",
            "source": "inferred",
            "confidence": 0.85
        }
    ]
    
    persona_manager.store.add_persona_chunks(user_id, persona_facts)
    print("✓ Stored persona facts")
    
    # Get persona for module generation
    persona_context = persona_manager.get_persona_context(user_id)
    
    print(f"\n📚 Retrieved Persona:")
    print(f"Summary: {persona_context['summary']}")
    
    # Base module prompt
    base_module_prompt = """<|im_start|>system
You are a learning module creator. Create a comprehensive module
about transformer architecture.
<|im_end|>
<|im_start|>user
Create a module teaching transformer architecture.
<|im_end|>
<|im_start|>assistant
"""
    
    # Inject persona
    enhanced_module_prompt = persona_manager.inject_persona_into_prompt(
        user_id=user_id,
        base_prompt=base_module_prompt,
        query="transformer architecture"
    )
    
    # The module will be adapted to:
    # - Assume software eng background
    # - Explain ML concepts from scratch
    # - Provide detailed code examples
    # - Practical, hands-on approach
    
    print("\n✓ Module prompt enhanced with persona")
    print("="*60)


def example_rag_with_persona():
    """
    Example: RAG retrieval with persona context
    """
    print("\n" + "="*60)
    print("Example 3: RAG Query with Persona")
    print("="*60)
    
    config = load_config()
    persona_manager = PersonaManager(config=config, vllm_client=None)
    
    user_id = "student_789"
    
    # Store persona
    persona_facts = [
        {
            "text": "Learning style: Visual learner, prefers diagrams",
            "category": "preference",
            "source": "ui",
            "confidence": 0.88
        },
        {
            "text": "prefers_concise: true",
            "category": "tone",
            "source": "inferred",
            "confidence": 0.90
        },
        {
            "text": "Do not use advanced mathematical notation without explanation",
            "category": "do_not_say",
            "source": "ui",
            "confidence": 0.95
        }
    ]
    
    persona_manager.store.add_persona_chunks(user_id, persona_facts)
    print("✓ Stored persona facts")
    
    # Get persona with constraints
    persona_context = persona_manager.get_persona_context(user_id)
    
    print(f"\n🔍 Retrieved Persona:")
    print(f"Summary: {persona_context['summary']}")
    print(f"Constraints: {persona_context['constraints']}")
    
    # Base RAG prompt
    base_rag_prompt = """<|im_start|>system
You are a helpful AI assistant. Answer based on the retrieved context.

Context: [RAG retrieved documents here...]
<|im_end|>
<|im_start|>user
Explain backpropagation in neural networks.
<|im_end|>
<|im_start|>assistant
"""
    
    # Inject persona
    enhanced_rag_prompt = persona_manager.inject_persona_into_prompt(
        user_id=user_id,
        base_prompt=base_rag_prompt,
        query="backpropagation"
    )
    
    # The response will:
    # - Be concise
    # - Suggest visual diagrams
    # - Explain math notation when used
    # - Avoid unexplained complex math
    
    print("\n✓ RAG prompt enhanced with persona")
    print("="*60)


def example_persona_commands():
    """
    Example: Using persona management commands
    """
    print("\n" + "="*60)
    print("Example 4: Persona Management Commands")
    print("="*60)
    
    config = load_config()
    persona_manager = PersonaManager(config=config, vllm_client=None)
    
    user_id = "test_user"
    
    # Add some facts
    facts = [
        {"text": "Likes Python", "category": "preference", "source": "ui", "confidence": 0.9},
        {"text": "Dislikes Java", "category": "preference", "source": "ui", "confidence": 0.9},
        {"text": "CS student", "category": "bio", "source": "ui", "confidence": 0.95},
        {"text": "Knows PyTorch", "category": "skill", "source": "ui", "confidence": 0.9}
    ]
    persona_manager.store.add_persona_chunks(user_id, facts)
    print("✓ Added persona facts")
    
    # Show persona
    print("\n--- Show Persona ---")
    response = persona_manager.handle_command(user_id, "show persona")
    print(response)
    
    # Delete preferences
    print("\n--- Delete Preferences ---")
    response = persona_manager.handle_command(user_id, "delete preferences")
    print(response)
    
    # Show updated persona
    print("\n--- Show Updated Persona ---")
    response = persona_manager.handle_command(user_id, "show persona")
    print(response)
    
    # Reset all
    print("\n--- Reset Persona ---")
    response = persona_manager.handle_command(user_id, "reset persona")
    print(response)
    
    print("="*60)


def example_audit_trail():
    """
    Example: Checking audit logs
    """
    print("\n" + "="*60)
    print("Example 5: Audit Trail")
    print("="*60)
    
    config = load_config()
    persona_manager = PersonaManager(config=config, vllm_client=None)
    
    user_id = "audit_test_user"
    
    # Perform several operations
    facts = [
        {"text": "Test fact 1", "category": "bio", "source": "ui", "confidence": 0.9}
    ]
    persona_manager.store.add_persona_chunks(user_id, facts)
    print("✓ Added fact (logged)")
    
    persona_manager.delete_persona_facts(user_id, category="bio")
    print("✓ Deleted category (logged)")
    
    persona_manager.reset_persona(user_id)
    print("✓ Reset persona (logged)")
    
    # Check audit log
    import json
    from datetime import datetime
    
    log_file = persona_manager.audit_log_dir / f"persona_audit_{datetime.now().strftime('%Y%m%d')}.jsonl"
    
    if log_file.exists():
        print(f"\n📋 Audit Log ({log_file}):")
        with open(log_file, 'r') as f:
            for line in f:
                entry = json.loads(line)
                print(f"  [{entry['timestamp']}] {entry['action']} - v{entry['version']}")
    
    print("="*60)


def main():
    """Run all examples"""
    print("\n🚀 Persona System Integration Examples\n")
    
    try:
        example_quiz_generation_with_persona()
        example_module_generation_with_persona()
        example_rag_with_persona()
        example_persona_commands()
        example_audit_trail()
        
        print("\n✅ All examples completed successfully!")
        print("\nNext Steps:")
        print("1. Enable persona in config.yaml: persona.enabled = true")
        print("2. Run the chat: python sme/chat/main.py")
        print("3. Try commands: 'show persona', 'reset persona'")
        print("4. Watch persona adapt to your preferences!")
        
    except Exception as e:
        print(f"\n❌ Error: {e}")
        import traceback
        traceback.print_exc()


if __name__ == "__main__":
    main()
