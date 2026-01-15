# Quiz Generator

Generate multiple-choice questions (MCQs) from learning objectives JSON files using vector database retrieval and LLM generation.

## Prerequisites

- Vector stores must be created (default location: `../../data/vector_stores`)
- VLLM server running and accessible
- Python dependencies installed

## Usage

```bash
python generate_quiz.py --input <json_file> [OPTIONS]
```

## Command-Line Options

| Option | Type | Default | Description |
|--------|------|---------|-------------|
| `--input` | string | required | Input JSON file with learning objectives |
| `--output` | string | `quizzes/<topic>_quiz.json` | Output JSON file path |
| `--sections` | string | all | Comma-separated section IDs (e.g., "1,2,3") |
| `--questions-per-topic` | integer | auto | Fixed number of questions per topic |
| `--vector-store-path` | string | `../../data/vector_stores` | Path to vector stores directory |
| `--retrieval-k` | integer | 8 | Number of chunks to retrieve per topic |
| `--no-sub-objectives` | flag | false | Skip sub-objectives generation |
| `--temperature` | float | 0.8 | LLM temperature for generation |

## Examples

### Generate full quiz with auto-determined question count
```bash
python generate_quiz.py --input neural_networks.json
```

### Generate quiz with fixed questions per topic
```bash
python generate_quiz.py --input neural_networks.json --questions-per-topic 5
```

### Generate quiz for specific sections only
```bash
python generate_quiz.py --input neural_networks.json --sections 1,2,3
```

### Generate quiz without sub-objectives
```bash
python generate_quiz.py --input neural_networks.json --no-sub-objectives
```

### Custom vector store path and output
```bash
python generate_quiz.py --input neural_networks.json \
    --vector-store-path /path/to/vectors \
    --output custom_quiz.json
```

### Custom temperature and retrieval settings
```bash
python generate_quiz.py --input neural_networks.json \
    --temperature 0.9 \
    --retrieval-k 10
```

### Combined options
```bash
python generate_quiz.py --input neural_networks.json \
    --sections 1,2,3 \
    --questions-per-topic 4 \
    --no-sub-objectives \
    --output custom_sections_quiz.json
```

## Auto Question Count Logic

When `--questions-per-topic` is not specified, the system determines question count based on:

- Beginner level: 2 questions
- Intermediate level: 3 questions
- Advanced level: 4 questions
- +1 if objective has sub-objectives
- +1 if more than 5 keywords
- Maximum cap: 6 questions per topic

## Output Format

Generated quiz is saved as JSON with the following structure:

```json
{
  "metadata": {
    "topic": "Topic Name",
    "generated_at": "2025-11-14 10:30:00",
    "teaching_approach": "...",
    "sections_covered": [1, 2, 3],
    "total_objectives": 10,
    "questions_per_topic": 3
  },
  "total_questions": 45,
  "questions": [
    {
      "id": "1_Q1",
      "objective_id": "1",
      "objective_title": "Introduction to Neural Networks",
      "question": "What is a perceptron?",
      "options": {
        "A": "Option A text",
        "B": "Option B text",
        "C": "Option C text",
        "D": "Option D text"
      },
      "correct_answer": "A",
      "explanation": "Explanation text"
    }
  ]
}
```

## Notes

- Default temperature (0.8) balances diversity and coherence
- Thinking mode is disabled for faster generation
- Each question includes explanation for the correct answer
- Questions are automatically validated during parsing
- Malformed questions are skipped with warnings
