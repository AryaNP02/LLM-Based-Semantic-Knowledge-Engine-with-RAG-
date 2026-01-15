# Persona System - Quick Start Guide

## 🚀 Get Started in 3 Steps

### Step 1: Enable Persona System

Edit `config.yaml`:

```yaml
persona:
  enabled: true  # Change this to true
  auto_store_threshold: 0.9
  # ... rest of config
```

### Step 2: Run the Chat

```bash
cd /path/to/lma-major-project-abcd
python sme/chat/main.py
```

### Step 3: Try It Out!

```
🧑 You: I'm a 3rd year CS student learning PyTorch. Keep answers brief.

[System extracts and stores persona facts automatically]

🧑 You: show persona

============================================================
👤 YOUR PERSONA (v1)
============================================================
Summary: The user is a 3rd year CS student learning PyTorch.
They prefer brief, concise responses.
...
```

---

## 📋 Available Commands

| Command | Description | Example |
|---------|-------------|---------|
| `show persona` | View current persona | `show persona` |
| `my persona` | Alias for show persona | `my persona` |
| `reset persona` | Delete all persona data | `reset persona` |
| `delete preference` | Delete preference facts | `delete preference` |
| `delete bio` | Delete bio facts | `delete bio` |
| `delete skill` | Delete skill facts | `delete skill` |
| `exit` | Exit chat | `exit` |

---

## 💡 Example Conversations

### Example 1: Learning Your Role

```
🧑 You: I'm a Python developer new to machine learning.

✅ Auto-stored (confidence=0.95):
   Category: bio
   Fact: "Role: Python developer"

✅ Auto-stored (confidence=0.92):
   Category: bio  
   Fact: "Background: new to machine learning"

🤖 Bot: Great! I'll tailor my explanations for someone with 
        programming experience but new to ML concepts...
```

### Example 2: Preference Confirmation

```
🧑 You: Can you give more detailed explanations?

============================================================
📝 Persona Update Suggestion
============================================================
Category: TONE
Fact: prefers_detailed: true
Confidence: 78%
Reasoning: User requested more detailed explanations
============================================================
Should I remember this? (yes/no): yes

✓ User-confirmed fact stored.

🤖 Bot: I'll provide more detailed explanations from now on...
```

### Example 3: Managing Persona

```
🧑 You: show persona

============================================================
👤 YOUR PERSONA (v3)
============================================================
Summary: The user is a Python developer new to machine learning.
They prefer detailed explanations with code examples.

Key Facts:
  • [BIO] Role: Python developer
  • [BIO] Background: new to machine learning
  • [PREFERENCE] Prefers detailed explanations
  • [TONE] prefers_detailed: true

Total chunks: 4
Categories: {'bio': 2, 'preference': 1, 'tone': 1}
============================================================

🧑 You: delete preference

✓ Deleted all preference persona facts.

🧑 You: show persona
[Updated persona without preferences shown]
```

---

## 🎯 What Gets Extracted?

### ✅ Will Extract

- **Explicit statements**: "I am a student", "I like Python"
- **Clear preferences**: "Keep it brief", "I prefer detailed explanations"
- **Background info**: "I'm learning PyTorch", "I work with React"
- **Skills**: "I know Python", "I'm experienced with SQL"
- **Style preferences**: "Be casual", "Use formal language"

### ❌ Won't Extract

- **General questions**: "What is Python?" (not about you)
- **Topic information**: "Python is great" (not about you)
- **Hallucinations**: Facts not stated or implied
- **Sensitive data**: SSN, passwords, credit cards (filtered out)

---

## ⚙️ Configuration Options

### Basic Settings

```yaml
persona:
  enabled: true                    # Turn on/off
  auto_store_threshold: 0.9        # Confidence for auto-storage
  retrieval_k: 10                  # Persona facts to retrieve
  default_user_id: "default_user"  # User ID for single-user mode
```

### Tuning Auto-Storage

**More confirmations (conservative):**
```yaml
auto_store_threshold: 0.95  # Only very confident facts auto-stored
```

**Fewer confirmations (aggressive):**
```yaml
auto_store_threshold: 0.7   # More facts auto-stored
```

**No confirmations (fully automatic):**
```yaml
auto_store_threshold: 0.5   # Almost all facts auto-stored (not recommended)
```

### Retrieval Tuning

**Richer context:**
```yaml
retrieval_k: 15  # More persona facts in context
```

**Lighter context:**
```yaml
retrieval_k: 6   # Fewer persona facts in context
```

---

## 🔍 How It Works

### Pipeline Overview

```
User Message
    ↓
Extract persona facts (LLM)
    ↓
Check confidence
    ├─ High (≥0.9) → Auto-store
    └─ Low (<0.9) → Ask confirmation
    ↓
Store in separate persona DB
    ↓
Retrieve relevant persona (semantic search)
    ↓
Generate fresh summary (LLM)
    ↓
Inject into system prompt
    ↓
Agent responds (personalized)
```

### Confidence Levels

| Range | Meaning | Action |
|-------|---------|--------|
| 0.9-1.0 | High confidence, explicit statement | Auto-store |
| 0.7-0.9 | Medium confidence, strong implication | Ask confirmation |
| 0.5-0.7 | Low confidence, weak signal | Ask confirmation |
| <0.5 | Very low, likely noise | Don't extract |

---

## 📁 File Structure

```
sme/persona/
├── __init__.py              # Package init
├── persona_store.py         # Vector DB management
├── persona_extractor.py     # Fact extraction
├── persona_retriever.py     # Retrieval & summarization
├── persona_manager.py       # Main orchestrator
├── README.md                # Full documentation
├── QUICKSTART.md           # This file
└── examples.py              # Integration examples

data/
├── persona_stores/          # Vector DBs (per user)
│   └── persona_default_user/
│       ├── index.faiss
│       └── index.pkl
└── persona_logs/            # Audit logs
    └── persona_audit_20251114.jsonl
```

---

## 🐛 Troubleshooting

### "No persona extracted"

**Causes:**
- Persona system not enabled
- Message doesn't contain personal info
- vLLM client not connected

**Fixes:**
```yaml
# Enable in config.yaml
persona:
  enabled: true
```

Try explicit statements: "I am...", "I like...", "I prefer..."

### "Too many confirmation prompts"

**Cause:** High auto-store threshold

**Fix:**
```yaml
persona:
  auto_store_threshold: 0.7  # Lower threshold
```

### "Persona not affecting responses"

**Checks:**
1. Is persona being retrieved? (check logs)
2. Does persona have meaningful facts? (`show persona`)
3. Is prompt injection working? (check logs)

**Fix:**
Try adding more explicit preferences:
```
🧑 You: I prefer concise explanations with Python code examples.
```

### "Wrong fact extracted"

**Fix:** Delete and correct
```
🧑 You: delete [category]
# Then provide correct information
🧑 You: Actually, I prefer [correct preference]
```

Or reset completely:
```
🧑 You: reset persona
```

---

## 🔗 Integration with Other Agents

### Quiz Generation

```python
from sme.persona import PersonaManager

# Initialize
persona_manager = PersonaManager(config, vllm_client)

# Generate quiz with persona
persona_context = persona_manager.get_persona_context(user_id)
enhanced_prompt = persona_manager.inject_persona_into_prompt(
    user_id, base_quiz_prompt, query="neural networks"
)

# Quiz now adapted to user's level and preferences
```

### Module Creation

```python
# Get persona context
persona_context = persona_manager.get_persona_context(user_id)

# Inject into module prompt
enhanced_module_prompt = persona_manager.inject_persona_into_prompt(
    user_id, base_module_prompt, query="transformers"
)

# Module now personalized to user's background
```

See `examples.py` for complete integration examples.

---

## 📊 Viewing Audit Logs

Logs are stored in `data/persona_logs/persona_audit_YYYYMMDD.jsonl`

```bash
# View today's logs
cat data/persona_logs/persona_audit_$(date +%Y%m%d).jsonl | jq

# Count updates
cat data/persona_logs/persona_audit_*.jsonl | grep '"action": "add"' | wc -l
```

Each log entry contains:
- Timestamp
- User ID
- Action (add/delete/reset)
- Version number
- Facts added/deleted
- Confidence scores
- Source (ui/inferred)

---

## 🎓 Best Practices

### For Users

1. **Be explicit** - "I am..." works better than "Someone might..."
2. **State preferences clearly** - "Keep it brief" > "Maybe shorter?"
3. **Use commands** - `show persona` to see what's stored
4. **Correct mistakes** - `delete [category]` if something's wrong
5. **Start fresh if needed** - `reset persona` clears everything

### For Developers

1. **Enable in config** - Always set `persona.enabled: true`
2. **Pass vLLM client** - Needed for extraction and summarization
3. **Inject before every action** - Quiz, module, RAG, etc.
4. **Handle confirmation prompts** - Set `interactive=True` for terminal
5. **Check audit logs** - Debug extraction issues

---

## 🚦 Next Steps

1. ✅ Enable persona in config
2. ✅ Run chat and try commands
3. ✅ Test with different preferences
4. ✅ Integrate into other agents (quiz, module)
5. ✅ Check audit logs to verify tracking

---

## 📚 Further Reading

- **Full Documentation**: See `README.md` for complete details
- **Integration Examples**: See `examples.py` for code samples
- **Configuration**: See `config.yaml` for all settings
- **Architecture**: See `README.md` for pipeline details

---

## ❓ FAQ

**Q: Does persona persist across sessions?**
A: Yes! Persona is stored in `data/persona_stores/` and loads automatically.

**Q: Can I have multiple users?**
A: Yes! Change `default_user_id` or pass different `user_id` to `process_user_message()`.

**Q: How do I disable persona?**
A: Set `persona.enabled: false` in config.yaml.

**Q: Can I export my persona?**
A: Currently manual - copy `data/persona_stores/persona_[user_id]/` directory.

**Q: Does it work without LLM?**
A: Partially - falls back to rule-based extraction, less accurate.

**Q: Is my data safe?**
A: Yes - sensitive info is filtered, data stays local, audit logs track changes.

---

**Version:** 1.0  
**Last Updated:** November 14, 2025  
**Support:** See `README.md` for troubleshooting
