# Persona System Documentation

## Overview

The Persona System is a complete adaptive user modeling solution integrated into the RAG chatbot. It learns user preferences, skills, background, and communication style through conversation, storing this information in a separate vector database for dynamic context injection.

---

## Architecture

### Components

1. **PersonaStore** (`persona_store.py`)
   - Manages separate FAISS vector collection for persona chunks
   - Handles versioning and metadata tracking
   - Provides CRUD operations for persona facts

2. **PersonaExtractor** (`persona_extractor.py`)
   - LLM-based extraction of persona facts from user messages
   - Chunking of persona facts into atomic units
   - Confidence scoring and safety validation

3. **PersonaRetriever** (`persona_retriever.py`)
   - Semantic retrieval of relevant persona chunks
   - Fresh summarization on every retrieval (no caching)
   - Category-based filtering

4. **PersonaManager** (`persona_manager.py`)
   - Orchestrates the entire pipeline
   - Handles user confirmations and commands
   - Injects persona into system prompts
   - Maintains audit logs

---

## How It Works

### 🔄 Runtime Pipeline

Every user message triggers this pipeline:

```
User Message
    ↓
1. Extract Persona Candidates (LLM)
    ↓
2. Confidence Check
    ├─ High (≥0.9) → Auto-store
    └─ Low (<0.9) → Ask user confirmation
    ↓
3. Chunk into Atomic Facts
    ↓
4. Store in Persona Vector DB
    ↓
5. Increment User Version
    ↓
6. Retrieve Top-K Persona Chunks
    ↓
7. Generate Fresh Summary (LLM)
    ↓
8. Inject into System Prompt
    ↓
9. Agent Performs Task
    ↓
10. Log Persona Update
```

---

## Persona Extraction

### Categories

Five persona categories are extracted:

1. **preference** - Likes, dislikes, preferred approaches
   - Example: "Prefers concise explanations over detailed ones"
   - Example: "Dislikes overly formal language"

2. **bio** - Role, background, experience, identity
   - Example: "Role/Background: 3rd year CS student"
   - Example: "Studying machine learning and NLP"

3. **skill** - Programming languages, tools, domains of expertise
   - Example: "Skill: Python, PyTorch, Transformers"
   - Example: "Familiar with React and Node.js"

4. **do_not_say** - Topics to avoid, things not to mention
   - Example: "Do not mention competitive programming"
   - Example: "Avoid references to specific universities"

5. **tone** - Communication style preferences
   - Example: "prefers_concise: true"
   - Example: "tone: casual and friendly"

### Extraction Process

#### LLM-Based Extraction (Primary)

When LLM is available, the system uses a structured prompt:

```python
Extract persona facts from user message:
- Only extract what user explicitly states or strongly implies
- Provide confidence score (0.0-1.0)
- Categorize each fact
- Explain reasoning
```

**Example Input:**
```
User: "I'm a 3rd year CS student learning PyTorch. Keep explanations brief please."
```

**Example Output:**
```xml
<fact>
text: Role/Background: 3rd year CS student
category: bio
confidence: 0.95
reasoning: User explicitly stated their role and year
</fact>

<fact>
text: Skill: PyTorch
category: skill
confidence: 0.90
reasoning: User mentioned they are learning PyTorch
</fact>

<fact>
text: prefers_concise: true
category: tone
confidence: 0.85
reasoning: User explicitly requested brief explanations
</fact>
```

#### Rule-Based Extraction (Fallback)

When LLM is unavailable, pattern-based extraction is used:

```python
Patterns:
- "I (like|love|prefer) X" → preference (0.7 confidence)
- "I am a X" → bio (0.8 confidence)
- "I know/use X" → skill (0.8 confidence)
- "Keep it brief" → tone (0.7 confidence)
```

### Confidence-Based Storage Rules

```python
if confidence >= 0.9:
    # High confidence - auto-store
    store_immediately()
else:
    # Low confidence - ask user
    if ask_user_confirmation():
        store_with_ui_source()
    else:
        discard()
```

**Terminal Interaction Example:**
```
============================================================
📝 Persona Update Suggestion
============================================================
Category: PREFERENCE
Fact: Prefers detailed explanations with examples
Confidence: 75%
Reasoning: User asked for "more details" multiple times
============================================================
Should I remember this? (yes/no): yes
```

---

## Persona Storage

### Chunking

Before storage, persona facts are chunked into atomic units:

```python
# Long fact
"User is a 3rd year CS student studying machine learning, 
 with experience in Python, PyTorch, and Transformers. 
 Prefers concise explanations."

# Becomes 3 chunks
1. "User is a 3rd year CS student studying machine learning"
2. "Experience: Python, PyTorch, Transformers"
3. "prefers_concise: true"
```

**Chunking Rules:**
- Max 100 characters per chunk
- Split on sentence boundaries
- Group into 1-2 sentences max
- Preserve key-value style when possible

### Metadata

Every stored persona chunk includes:

```python
{
    "user_id": "default_user",
    "type": "persona",
    "category": "preference",  # preference|bio|skill|do_not_say|tone
    "source": "inferred",      # inferred|ui
    "confidence": 0.85,
    "created_at": "2025-11-14T10:30:00",
    "version": 5,
    "original_text": "Full original fact...",
    "reasoning": "Why this was extracted..."
}
```

### Vector Database

- **Separate collection**: `data/persona_stores/persona_{user_id}/`
- **Embedding model**: Same as primary model (all-mpnet-base-v2)
- **Indexing**: FAISS with metadata filtering
- **Versioning**: Incremented on every update

---

## Persona Retrieval

### Retrieval Process

Before every agent action:

1. **Query persona vector DB** with semantic search
2. **Retrieve top-K chunks** (default K=10)
3. **Filter by user_id and type="persona"**
4. **Organize by category**
5. **Generate fresh summary** (no caching)

### Summarization

**LLM-Based (Primary):**

```python
prompt = f"""
Persona facts:
- Role: 3rd year CS student
- Skill: Python, PyTorch
- Preference: Concise explanations
- Tone: Casual

Generate 2-6 sentence persona summary:
"""

# Output:
"The user is a 3rd year CS student with experience in Python 
 and PyTorch. They prefer concise, to-the-point explanations 
 with a casual communication style."
```

**Template-Based (Fallback):**

```python
parts = []
if bio:
    parts.append(f"The user {bio[0]}")
if skills:
    parts.append(f"Experience: {', '.join(skills[:3])}")
if preferences:
    parts.append(f"Preferences: {'; '.join(preferences[:2])}")

summary = ". ".join(parts)
```

---

## Prompt Injection

### System Prompt Enhancement

Persona context is injected after system role declaration:

```
<|im_start|>system
You are a helpful AI assistant...

============================================================
👤 USER PERSONA
============================================================

Summary: The user is a 3rd year CS student with experience 
in Python and PyTorch. They prefer concise, to-the-point 
explanations with a casual communication style.

Key Facts:
  • [BIO] Role/Background: 3rd year CS student
  • [SKILL] Python, PyTorch, Transformers
  • [PREFERENCE] Prefers concise explanations
  • [TONE] prefers_concise: true

⚠️  CONSTRAINTS - DO NOT:
  ✗ Mention competitive programming
  ✗ Use overly formal language

============================================================
Adapt your responses based on this persona.
============================================================

Now answer the user's question...
<|im_end|>
```

### When Persona is Injected

Persona is retrieved and injected:

1. **Before every agent action** in chat
2. **Before quiz generation**
3. **Before module creation**
4. **Before learning objective generation**
5. **Any tool that uses LLM**

---

## Terminal Commands

### Available Commands

```bash
# View current persona
show persona
view persona
my persona

# Reset all persona data
reset persona

# Delete specific categories
delete preference
delete preferences
delete bio
delete skills
delete skill
delete tone
delete constraints

# Regular chat
[Just type your message]

# Exit
exit
quit
```

### Command Examples

**Show Persona:**
```
🧑 You: show persona

============================================================
👤 YOUR PERSONA (v5)
============================================================

The user is a 3rd year CS student with experience in Python 
and PyTorch. They prefer concise explanations with a casual 
communication style.

Key Facts:
  • [BIO] Role/Background: 3rd year CS student
  • [SKILL] Python, PyTorch, Transformers
  • [PREFERENCE] Prefers concise explanations
  • [TONE] prefers_concise: true

Total chunks: 8
Categories: {'bio': 2, 'skill': 3, 'preference': 2, 'tone': 1}
Last updated: 2025-11-14T10:45:23
============================================================
```

**Reset Persona:**
```
🧑 You: reset persona
✓ Persona reset complete. All persona data deleted.
```

**Delete Category:**
```
🧑 You: delete preferences
✓ Deleted all preference persona facts.
```

---

## Safety and Guardrails

### Input Validation

Before storing any persona fact:

```python
# Check for sensitive information
sensitive_patterns = [
    r"\b\d{3}-\d{2}-\d{4}\b",  # SSN
    r"\b\d{16}\b",              # Credit card
    r"password",
    r"bank account"
]

# Check for harmful content
harmful_keywords = [
    "hate", "kill", "harm", 
    "illegal", "violence"
]

if matches_sensitive or contains_harmful:
    reject_fact()
```

### Extraction Rules

✅ **DO Extract:**
- Explicit user statements
- Strong implications from context
- Preferences expressed multiple times
- Background info user volunteers

❌ **DON'T Extract:**
- General questions (not about user)
- Topic information (unless user relates to it)
- Hallucinations or assumptions
- Sensitive personal data

### Confidence Calibration

```python
High (0.9-1.0):  Explicit statement, clear intent
Medium (0.7-0.9): Strong implication, contextual
Low (0.5-0.7):   Weak signal, uncertain
Very Low (<0.5): Don't extract
```

---

## Audit Logging

### Log Format

Every persona update is logged to:
```
data/persona_logs/persona_audit_YYYYMMDD.jsonl
```

**Log Entry:**
```json
{
  "timestamp": "2025-11-14T10:30:00",
  "user_id": "default_user",
  "action": "add",
  "version": 5,
  "facts": [
    {
      "text": "prefers_concise: true",
      "category": "tone",
      "source": "ui",
      "confidence": 0.85
    }
  ]
}
```

### Actions Logged

- `add`: Persona facts added
- `delete`: Specific facts deleted
- `reset`: All persona data cleared

---

## Examples

### Example 1: First Interaction

**User:** "I'm learning PyTorch for my ML class. Can you explain attention mechanisms?"

**Extraction:**
```
✅ Auto-stored (confidence=0.95):
   Category: bio
   Fact: "Learning PyTorch for ML class"

✅ Auto-stored (confidence=0.92):
   Category: skill
   Fact: "Skill: PyTorch"
```

**Persona Summary Generated:**
```
The user is learning PyTorch for a machine learning class.
```

**System Prompt Injection:**
```
============================================================
👤 USER PERSONA
============================================================
Summary: The user is learning PyTorch for a machine learning class.

Key Facts:
  • [BIO] Learning PyTorch for ML class
  • [SKILL] Skill: PyTorch
============================================================
```

**Bot Response:** Tailored to ML student learning PyTorch

---

### Example 2: Preference Learning

**User:** "That was too detailed. Can you keep it brief?"

**Extraction:**
```
📝 Persona Update Suggestion
============================================================
Category: TONE
Fact: prefers_concise: true
Confidence: 75%
Reasoning: User explicitly requested briefer responses
============================================================
Should I remember this? (yes/no): yes

✓ User-confirmed fact stored.
```

**Updated Persona:**
```
The user is learning PyTorch for a machine learning class.
They prefer concise, brief explanations.
```

**Future Responses:** Bot now gives shorter, more direct answers

---

### Example 3: Skill Addition

**User:** "I'm comfortable with React and Node.js. Can you help with a full-stack project?"

**Extraction:**
```
✅ Auto-stored (confidence=0.90):
   Category: skill
   Fact: "Skill: React, Node.js"

✅ Auto-stored (confidence=0.91):
   Category: preference
   Fact: "Interested in full-stack development"
```

**Updated Persona:**
```
The user is learning PyTorch for ML class with experience 
in React and Node.js. They're interested in full-stack 
development and prefer concise explanations.
```

---

## Failure Cases and Mitigations

### Failure Case 1: Over-Extraction

**Problem:** Extracting facts from general questions

**Example:**
```
User: "What is Python used for?"
Wrong: Extract "User uses Python" ❌
```

**Mitigation:**
- Extraction prompt emphasizes "user explicitly states"
- Confidence threshold (0.9) filters weak signals
- User confirmation for uncertain facts

---

### Failure Case 2: Hallucinated Preferences

**Problem:** Inferring preferences not actually expressed

**Example:**
```
User: "Explain neural networks"
Wrong: Extract "Prefers visual explanations" ❌
```

**Mitigation:**
- LLM trained to only extract explicit info
- Reasoning field forces justification
- Manual review via confirmation prompts

---

### Failure Case 3: Stale Persona

**Problem:** User preferences change over time

**Example:**
```
Old: "Prefers detailed explanations"
New: "Prefers brief summaries"
```

**Mitigation:**
- Versioning tracks changes over time
- Fresh summarization (no caching) adapts to recent facts
- Users can delete outdated preferences
- Confidence decay (future enhancement)

---

### Failure Case 4: Context Confusion

**Problem:** Extracting info about topics, not the user

**Example:**
```
User: "Python is great for data science"
Wrong: Extract "User does data science" ❌
Correct: No extraction (statement about Python, not user)
```

**Mitigation:**
- Extraction prompt: "about the user themselves"
- Rule-based extraction uses "I" patterns
- Reasoning field shows extraction logic

---

### Failure Case 5: Contradictory Facts

**Problem:** New fact contradicts stored fact

**Example:**
```
Stored: "Prefers Python"
New: "Actually prefers Java now"
```

**Current Mitigation:**
- Both stored, retrieval weights recent facts higher
- User can manually delete old preference

**Future Enhancement:**
- Contradiction detection
- Automatic replacement of conflicting facts

---

## Iterations and Reasoning Improvements

### Iteration 1: Basic Extraction
- **Approach:** Rule-based pattern matching only
- **Problem:** Missed nuanced preferences, low recall
- **Improvement:** Added LLM-based extraction

### Iteration 2: LLM Extraction
- **Approach:** LLM extracts with confidence scores
- **Problem:** Over-extraction, hallucinations
- **Improvement:** Added strict extraction guidelines, user confirmation

### Iteration 3: Confidence Thresholds
- **Approach:** Auto-store high confidence, confirm low confidence
- **Problem:** Some obvious facts still asked for confirmation
- **Improvement:** Tuned threshold to 0.9, improved confidence calibration

### Iteration 4: Chunking Strategy
- **Approach:** Store full extracted facts as single chunks
- **Problem:** Long facts, poor retrieval granularity
- **Improvement:** Atomic chunking (1-2 sentences max)

### Iteration 5: Fresh Summarization
- **Approach:** Cache persona summaries
- **Problem:** Stale summaries don't reflect recent facts
- **Improvement:** Generate fresh summary on every retrieval

### Iteration 6: Prompt Injection
- **Approach:** Append persona to end of prompt
- **Problem:** LLM ignores persona at end
- **Improvement:** Inject after system role, clear visual markers

### Iteration 7: Safety Guardrails
- **Approach:** Store all extracted facts
- **Problem:** Sensitive info sometimes extracted
- **Improvement:** Validation checks for sensitive data, harmful content

---

## Performance Considerations

### Latency

**Extraction:** ~200-500ms per message (LLM call)
**Storage:** ~50-100ms (embedding + FAISS insert)
**Retrieval:** ~100-200ms (semantic search)
**Summarization:** ~300-600ms (LLM call)

**Total overhead:** ~650-1400ms per message

**Mitigation:**
- Extraction runs in parallel with RAG retrieval
- Caching of embeddings
- Batch processing for multiple facts

### Storage

**Per persona fact:** ~1KB (embedding + metadata)
**Per user (50 facts):** ~50KB
**1000 users:** ~50MB

**Scalability:** FAISS handles millions of vectors efficiently

---

## Configuration

### Key Settings (config.yaml)

```yaml
persona:
  enabled: true                   # Enable/disable system
  auto_store_threshold: 0.9       # Confidence for auto-storage
  retrieval_k: 10                 # Chunks to retrieve
  store_dir: "data/persona_stores"
  audit_log_dir: "data/persona_logs"
```

### Tuning Recommendations

**More autonomous (fewer confirmations):**
```yaml
auto_store_threshold: 0.7  # Lower threshold
```

**More conservative (more confirmations):**
```yaml
auto_store_threshold: 0.95  # Higher threshold
```

**Richer context:**
```yaml
retrieval_k: 15  # More facts retrieved
```

**Lighter context:**
```yaml
retrieval_k: 6  # Fewer facts retrieved
```

---

## Future Enhancements

### Planned Features

1. **Multi-user support** - Separate personas per user ID
2. **Contradiction detection** - Identify and resolve conflicts
3. **Confidence decay** - Old facts lose confidence over time
4. **Persona analytics** - Dashboard showing persona evolution
5. **Export/import** - Transfer personas between systems
6. **Persona templates** - Pre-defined personas for testing
7. **Fact provenance** - Track which messages led to which facts
8. **Negative facts** - "User does NOT like X"

---

## Troubleshooting

### Issue: No persona being extracted

**Check:**
- Is `persona.enabled: true` in config.yaml?
- Is vLLM client initialized?
- Check logs for extraction errors

**Fix:**
```bash
# Enable persona in config
persona:
  enabled: true

# Check vLLM connection
# Ensure sme/chat/vllm_client.py is working
```

### Issue: Too many confirmation prompts

**Check:** `auto_store_threshold` value

**Fix:**
```yaml
# Lower threshold (more auto-storage)
persona:
  auto_store_threshold: 0.7
```

### Issue: Persona not affecting responses

**Check:**
- Is persona injection happening? (check logs)
- Are persona chunks being retrieved?
- Is persona summary meaningful?

**Fix:**
```bash
# View current persona
show persona

# Check if persona exists and has meaningful facts
```

### Issue: Incorrect fact extraction

**Check:** Extraction prompt and LLM temperature

**Fix:**
```python
# In persona_extractor.py
temperature=0.1  # Lower for more conservative extraction
```

**Manual correction:**
```bash
# Delete incorrect category
delete [category]

# Or reset and start over
reset persona
```

---

## Testing

### Manual Testing Checklist

- [ ] Basic extraction (explicit statement)
- [ ] Confidence confirmation (low confidence fact)
- [ ] Auto-storage (high confidence fact)
- [ ] Persona retrieval (show persona command)
- [ ] Prompt injection (check response adaptation)
- [ ] Category deletion (delete preference)
- [ ] Full reset (reset persona)
- [ ] Safety validation (try to store SSN)
- [ ] Contradiction handling (change preference)
- [ ] Persistence (restart app, check persona remains)

### Test Scenarios

**Scenario 1: New User**
```
1. Start with no persona
2. Make statement: "I'm a Python developer"
3. Verify extraction and storage
4. Check persona summary
5. Verify bot response adapts
```

**Scenario 2: Preference Change**
```
1. Store: "Prefers detailed explanations"
2. Later: "Actually, keep it brief"
3. Verify both stored
4. Check summary reflects current preference
```

**Scenario 3: Command Testing**
```
1. Build up persona (5+ facts)
2. show persona → verify display
3. delete skill → verify deletion
4. show persona → verify updated
5. reset persona → verify cleared
```

---

## API Reference

### PersonaManager

```python
persona_manager = PersonaManager(config, vllm_client)

# Process user message
result = persona_manager.process_user_message(
    user_id="user123",
    message="I'm learning PyTorch",
    conversation_history=[...],
    interactive=True
)

# Get persona context
context = persona_manager.get_persona_context(
    user_id="user123",
    query="neural networks"  # optional semantic filter
)

# Inject into prompt
enhanced_prompt = persona_manager.inject_persona_into_prompt(
    user_id="user123",
    base_prompt="You are a helpful assistant...",
    query="explain attention"
)

# Delete facts
persona_manager.delete_persona_facts(
    user_id="user123",
    category="preference"
)

# Reset all
persona_manager.reset_persona(user_id="user123")

# Get stats
stats = persona_manager.get_persona_stats(user_id="user123")
```

---

## Conclusion

The Persona System provides a complete, production-ready solution for adaptive user modeling in conversational AI. It balances automation with user control, accuracy with safety, and performance with rich context.

**Key Strengths:**
- ✅ Separate vector DB (isolated from RAG content)
- ✅ Confidence-based storage (auto + confirmation)
- ✅ Fresh summarization (no stale caching)
- ✅ Terminal-native (no UI required)
- ✅ Comprehensive auditing (full traceability)
- ✅ Safety guardrails (sensitive data protection)
- ✅ Simple commands (easy user control)
- ✅ Extensible architecture (easy to enhance)

**Use Cases:**
- Personalized tutoring systems
- Adaptive learning platforms
- Context-aware assistants
- Long-term conversation memory
- Multi-modal personalization

---

**Version:** 1.0
**Last Updated:** November 14, 2025
**Author:** LMA Persona System
