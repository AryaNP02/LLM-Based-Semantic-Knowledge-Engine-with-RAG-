# Learning Objective Generator

Generate hierarchical learning objectives for educational topics using LLM with optional vector database context retrieval.

## Prerequisites

- VLLM server running and accessible
- Python dependencies installed
- Vector stores (optional, for context-aware generation at `../../data/vector_stores`)

## Usage

```bash
python make_obj.py --topic "<topic_name>" [OPTIONS]
```

## Command-Line Options

| Option | Type | Default | Description |
|--------|------|---------|-------------|
| `--topic` | string | required | Topic name (e.g., "Machine Learning", "Neural Networks") |
| `--temperature` | float | 0.7 | LLM sampling temperature (range: 0.0-1.0) |
| `--output` | string | `objectives/<topic>.json` | Output JSON file path |
| `--no-print` | flag | false | Do not print objectives to console |
| `--no-vector-db` | flag | false | Do not use vector database for context retrieval |
| `--vector-store-path` | string | `../../data/vector_stores` | Path to vector stores directory |
| `--retrieval-k` | integer | 10 | Number of chunks to retrieve from vector DB |

## Examples

### Generate objectives with vector DB context
```bash
python make_obj.py --topic "Neural Networks"
```

### Generate objectives without vector DB
```bash
python make_obj.py --topic "Machine Learning" --no-vector-db
```

### Custom temperature for more creative output
```bash
python make_obj.py --topic "Deep Learning" --temperature 0.9
```

### Custom output path
```bash
python make_obj.py --topic "Computer Vision" --output my_objectives.json
```

### Suppress console output
```bash
python make_obj.py --topic "NLP" --no-print
```

### Custom vector store path and retrieval
```bash
python make_obj.py --topic "Reinforcement Learning" \
    --vector-store-path /path/to/vectors \
    --retrieval-k 15
```

### Combined options
```bash
python make_obj.py --topic "Transformers" \
    --temperature 0.8 \
    --retrieval-k 12 \
    --output transformers_objectives.json
```

## Output Structure

Generated JSON contains hierarchical teaching objectives:

```json
{
  "topic": "Topic Name",
  "total_objectives": 10,
  "teaching_approach": "progressive, hands-on, concept-first",
  "objectives": [
    {
      "id": "1",
      "title": "Main objective title",
      "teaching_goal": "What the instructor should teach",
      "content_to_cover": "Specific concepts to present",
      "level": "beginner|intermediate|advanced",
      "keywords": ["search", "terms"],
      "sub_objectives": [
        {
          "id": "1.1",
          "title": "Sub-objective title",
          "what_to_teach": "Exact concept to demonstrate",
          "how_to_teach": "Teaching approach/strategy",
          "keywords": ["specific", "terms"]
        }
      ]
    }
  ]
}
```

## Objective Structure

### Main Objectives
- 8-12 main teaching objectives covering topic progressively
- Each includes teaching goal, content coverage, difficulty level
- Keywords for content retrieval

### Sub-Objectives
- 3-5 teaching points per main objective
- Specifies what to teach and how to teach it
- Focused keywords for targeted retrieval

## Vector Database Integration

When vector stores are available:
- Retrieves relevant teaching materials from knowledge base
- Aligns generated objectives with available content
- Ensures objectives are grounded in existing materials
- Uses hybrid search with configurable chunk count

When `--no-vector-db` is used:
- Relies purely on LLM's inherent knowledge
- May generate objectives without existing supporting content

## Temperature Settings

| Temperature | Use Case |
|-------------|----------|
| 0.3-0.5 | Conservative, focused objectives |
| 0.6-0.8 | Balanced creativity and structure (recommended) |
| 0.9-1.0 | More creative, diverse approaches |

## Notes

- Default output directory is `objectives/`
- Topic names with spaces/slashes are sanitized for filenames
- Thinking mode is disabled for faster generation
- Generated objectives designed for downstream module generation
- Console output includes hierarchical view of all objectives
