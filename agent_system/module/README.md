# Module Generator

Generate comprehensive educational chapters from learning objectives JSON files using vector database retrieval and LLM generation.

## Prerequisites

- Vector stores must be created (default location: `../../data/vector_stores`)
- VLLM server running and accessible
- Python dependencies installed

## Usage

```bash
python generate_module.py --input <json_file> [OPTIONS]
```

## Command-Line Options

| Option | Type | Default | Description |
|--------|------|---------|-------------|
| `--input` | string | required | Input JSON file with learning objectives |
| `--output` | string | `chapters/<topic>.md` | Output markdown file path |
| `--sections` | string | all | Comma-separated section IDs or range (e.g., "1,2,3" or "1-3") |
| `--use-kli` | flag | false | Use KLI framework (Knowledge-Learning-Information) |
| `--vector-store-path` | string | `../../data/vector_stores` | Path to vector stores directory |
| `--retrieval-k` | integer | 8 | Number of chunks to retrieve per section |
| `--no-sub-objectives` | flag | false | Skip sub-objectives, generate only main sections |
| `--temperature` | float | 0.7 | LLM temperature for content generation |

## Examples

### Generate full chapter with standard structure
```bash
python generate_module.py --input neural_networks.json
```

### Generate chapter with KLI framework
```bash
python generate_module.py --input neural_networks.json --use-kli
```

### Generate specific sections only
```bash
python generate_module.py --input neural_networks.json --sections 1,2,3
```

### Generate section range
```bash
python generate_module.py --input neural_networks.json --sections 1-5
```

### Generate without sub-objectives
```bash
python generate_module.py --input neural_networks.json --no-sub-objectives
```

### Custom vector store path and output
```bash
python generate_module.py --input neural_networks.json \
    --vector-store-path /path/to/vectors \
    --output custom_chapter.md
```

### Custom temperature and retrieval settings
```bash
python generate_module.py --input neural_networks.json \
    --temperature 0.8 \
    --retrieval-k 10
```

### Combined options
```bash
python generate_module.py --input neural_networks.json \
    --sections 1-3 \
    --use-kli \
    --no-sub-objectives \
    --output intro_chapters.md
```

## Content Structure

### Standard Structure

Each section includes:
- Clear concept introductions and definitions
- Detailed explanations with examples
- Analogies and real-world connections
- Step-by-step demonstrations
- Common misconceptions addressed
- Practical applications

### KLI Framework Structure

When `--use-kli` is enabled, each section follows:

1. **Knowledge Section**: Core concepts, definitions, fundamental principles
2. **Learning Section**: Examples, demonstrations, step-by-step explanations, visual descriptions
3. **Information Section**: Real-world applications, related concepts, further reading, common misconceptions

## Output Format

Generated content is saved as Markdown with:

- Chapter header with metadata (title, generation timestamp, teaching approach)
- Main sections with hierarchical headers (##, ###)
- Formatted text (bold, italics, code blocks, lists, blockquotes)
- Section separators
- Complete educational prose

## Token Limits

- Main objectives: 2048 tokens
- Sub-objectives: 1536 tokens

Content is generated section-by-section to handle context limits effectively.

## Notes

- Default temperature (0.7) balances creativity and coherence
- Thinking mode is disabled for faster generation
- Sections can be generated incrementally using `--sections`
- Both standard and KLI structures produce comprehensive educational content
- Output files are created in `chapters/` directory by default
