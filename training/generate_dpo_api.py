#!/usr/bin/env python3
# generate_dpo_api.py
# Generate DPO-friendly JSONL via an LLM API. Deterministic prompt enumeration + 4-machine sharding.
# Output: newline JSONL with {"context","chosen","rejected"} compatible with DPO training script.

import os, sys, json, time, itertools, random
from pathlib import Path
from typing import List
from tqdm import tqdm

# ---------------- CONFIG ----------------
API_KEYS = [
    "sk_gx5grnqm_LRFKpHA0MJxs1suBXnVRTo27",  # <- replace
    "sk_57wj0oib_Nzda2b1QF9l5riXQVg3XOPM3",  # <- replace
    "sk_1f2xhyj4_1xwW9vX7SfapjYGRoqJOgdQb",
    "sk_9bsgkrwx_ciHIzX5P1LC1LXzRBPjsAy8I",
]
API_URL = "https://api.sarvam.ai/v1/chat/completions"  # change if needed
MODEL_NAME = "sarvam-m"  # API model name
OUTPUT_DIR = "dpo_api_dataset"
OUTPUT_JSONL = "dpo_pairs.jsonl"
TOTAL_SAMPLES = 100000          # total across all machines (script will stop when MACHINE chunk exhausted or this count for that machine)
BATCH_SIZE = 20                # how many objects to request per API call (>=1)
MAX_RETRIES = 5
SLEEP_ON_ERROR = 1.5
TEMPERATURE = 0.2
TOP_P = 0.95
MAX_TOKENS = 3000
# -------------------------------------

# MACHINE_ID from CLI (1..4)
if len(sys.argv) > 1:
    MACHINE_ID = int(sys.argv[1])
else:
    MACHINE_ID = int(os.getenv("MACHINE_ID", "1"))
if MACHINE_ID not in (1,2,3,4):
    raise SystemExit("Usage: python generate_dpo_api.py <MACHINE_ID:1-4>")

# --- deterministic keyword/templates/patterns (same as discussed) ---
KEYWORDS = sorted([
    "transformer","gradient descent","dropout","batch normalization","contrastive learning",
    "self-supervised","transfer learning","few-shot","prompt engineering","data augmentation",
    "causal inference","bias-variance tradeoff","learning rate schedule","embedding","attention",
    "loss landscape","optimizers: Adam","SGD","early stopping","model calibration",
    "federated learning","differential privacy","curriculum learning","knowledge distillation",
    "feature importance","shap","lime","autoencoder","vae","gan","graph neural network",
    "recurrent network","lstm","cnn","resnet","efficientnet","bayesian methods","mcmc",
    "hyperparameter tuning","bayesian optimization","grid search","random search",
    "contrastive loss","triplet loss","softmax","sigmoid","cross-entropy","kl-divergence",
    "word2vec","sentence embedding","bert","q-learning","policy gradients","ppo","sarsa",
    "reward shaping","exploration vs exploitation","out-of-distribution","robustness",
    "adversarial examples","explainability","causal discovery","structural equation model",
    "time series forecasting","prophet","arima","attention in time series","anomaly detection",
    "image classification","object detection","yolov5","semantic segmentation","unet"
])

TEMPLATES = [
    "Explain briefly for an advanced undergraduate: {keywords}. Question: {question}",
    "Compare two approaches related to {keywords}. Question: {question}",
    "Given a buggy snippet or reasoning about {keywords}, give a correct concise fix and a plausible incorrect alternative. Question: {question}",
    "Provide concise implementation steps for {keywords}. Question: {question}",
    "List a short correct pros-and-cons answer and then a common-sounding but incorrect conclusion for {keywords}. Question: {question}"
]

QUESTION_PATTERNS = [
    "How does {kw} affect model generalization?",
    "Explain when to use {kw} and when not to.",
    "Give a short step-by-step to implement {kw} in training.",
    "What is a common pitfall when using {kw}?",
    "Compare {kw} with an alternative approach (brief).",
    "Why might {kw} cause worse performance in some settings?",
    "Provide a concise intuitive explanation of {kw}.",
    "Describe one quick diagnostic to detect issues with {kw}."
]

# Build full deterministic prompt list — changed loop order:
# templates (outer) -> question patterns -> keyword pairs (innermost)
pairs = list(itertools.combinations(KEYWORDS, 2))   # 2628 unordered pairs
all_prompts: List[str] = []
for tmpl in TEMPLATES:
    for qp in QUESTION_PATTERNS:
        for a, b in pairs:
            kw_text = f"{a} and {b}"
            question_text = qp.format(kw=a)
            prompt = tmpl.format(keywords=kw_text, question=question_text) + " Keep answers concise (<= 3 sentences)."
            all_prompts.append(prompt)

TOTAL_PROMPTS = len(all_prompts)  # 105,120

# Slice into 4 contiguous chunks, assign to MACHINE_ID
chunk_size = TOTAL_PROMPTS // 4
sizes = [chunk_size, chunk_size, chunk_size, TOTAL_PROMPTS - 3*chunk_size]
start_idx = sum(sizes[:MACHINE_ID-1])
end_idx = start_idx + sizes[MACHINE_ID-1]
assigned_prompts = all_prompts[start_idx:end_idx]
# Within this machine, we will process assigned_prompts in order deterministically
MAX_SAMPLES_THIS_MACHINE = min(len(assigned_prompts), TOTAL_SAMPLES // 4 + (1 if MACHINE_ID <= (TOTAL_SAMPLES % 4) else 0))
# We'll stop either when we've generated all assigned prompts or when we've reached TOTAL_SAMPLES distributed roughly equally
print(f"[INFO] MACHINE_ID={MACHINE_ID} assigned_prompts {start_idx}:{end_idx} count={len(assigned_prompts)} max_samples_this_machine={MAX_SAMPLES_THIS_MACHINE}")

# System instruction to force strict JSON array output
SYSTEM_INSTRUCTION = (
    "You are a dataset generator for training preference models (DPO). "
    "For each prompt provided you MUST return a JSON ARRAY of objects ONLY (no surrounding text). "
    "Each object must have exactly these keys: "
    "\"category\" (value: \"ML/AI/DATA_SCIENCE\"), "
    "\"prompt\" (the user-facing prompt), "
    "\"chosen\" (a correct concise answer, 1-3 sentences), "
    "\"rejected\" (a plausible-sounding but incorrect/incomplete answer, 1-2 sentences). "
    "Make 'chosen' accurate and concise; make 'rejected' plausible but containing a subtle error or omission. "
    "Return strict valid JSON only."
)

# helper: API key rotation
current_key_index = 0
def current_api_key():
    return API_KEYS[current_key_index]
def rotate_key():
    global current_key_index
    current_key_index = (current_key_index + 1) % len(API_KEYS)
    print(f"[INFO] rotated API key -> index {current_key_index}")

def headers():
    return {"api-subscription-key": current_api_key(), "Content-Type":"application/json"}

# create user message payload asking for batch_size objects (we will inject concrete prompts list)
def build_user_message(prompts_subset):
    # prompts_subset: list of prompt strings (length = BATCH_SIZE)
    # ask model to return JSON array with objects corresponding to the prompts in order
    numbered_prompts = "\n".join([f"{i+1}. {prompts_subset[i]}" for i in range(len(prompts_subset))])
    schema_example = {"category":"ML/AI/DATA_SCIENCE","prompt":"...","chosen":"...","rejected":"..."}
    content = (
        f"Generate a JSON array with {len(prompts_subset)} objects. Each object MUST follow this schema exactly:\n"
        f"{json.dumps(schema_example)}\n\n"
        f"For each object, use the corresponding numbered prompt below (prompt 1 -> first object, etc.).\n\n"
        f"{numbered_prompts}\n\n"
        "Constraints:\n"
        "- chosen: correct, concise (1-3 sentences). No citations, no lists, no extra commentary.\n"
        "- rejected: plausible but incorrect or incomplete (1-2 sentences). Make the error subtle.\n"
        "- Return ONLY the JSON array and nothing else."
    )
    return {"role":"user","content":content}

# parse response robustly to extract JSON array substring
def extract_json_array(text):
    t = text.strip()
    if t.startswith("```"):
        # remove code fences if present
        # find first newline after opening fence and remove it
        if "\n" in t:
            t = t.split("\n",1)[1]
        t = t.rstrip("` \n")
    s = t.find('[')
    e = t.rfind(']')
    if s == -1 or e == -1 or e <= s:
        raise ValueError("No JSON array found in response.")
    json_text = t[s:e+1]
    return json.loads(json_text)

# request one batch (prompts) -> returns list of parsed objects
import requests
def request_batch(prompts_subset):
    payload = {
        "model": MODEL_NAME,
        "messages": [
            {"role":"system","content":SYSTEM_INSTRUCTION},
            build_user_message(prompts_subset)
        ],
        "temperature": TEMPERATURE,
        "top_p": TOP_P,
        "max_tokens": MAX_TOKENS
    }
    for attempt in range(MAX_RETRIES):
        try:
            r = requests.post(API_URL, headers=headers(), json=payload, timeout=180)
            if r.status_code == 429:
                print(f"[WARN] 429 on key idx {current_key_index}. Rotating key and retrying.")
                rotate_key()
                time.sleep(1 + 2**attempt)
                continue
            r.raise_for_status()
            j = r.json()
            # Sarvam-like response: j["choices"][0]["message"]["content"]
            choices = j.get("choices") or j.get("result") or []
            if not choices:
                raise ValueError("No choices in API response")
            raw = choices[0]["message"]["content"]
            parsed = extract_json_array(raw)
            # validate basic structure and normalize keys
            out = []
            for obj in parsed:
                if not isinstance(obj, dict): 
                    continue
                if all(k in obj for k in ("category","prompt","chosen","rejected")):
                    # normalize whitespace
                    for k in ("prompt","chosen","rejected"):
                        obj[k] = " ".join(str(obj[k]).split())
                    obj["category"] = "ML/AI/DATA_SCIENCE"
                    out.append(obj)
            if not out:
                raise ValueError("Parsed array contained no valid objects")
            return out
        except requests.exceptions.RequestException as e:
            print(f"[ERR] request exception: {e}; retrying...")
            time.sleep(SLEEP_ON_ERROR * (attempt+1))
            continue
        except ValueError as e:
            # parsing error
            print(f"[WARN] parse error: {e}; raw response head: {r.text[:500] if 'r' in locals() else 'n/a'}")
            time.sleep(SLEEP_ON_ERROR * (attempt+1))
            continue
        except json.JSONDecodeError as e:
            print(f"[WARN] json decode error: {e}; raw: {r.text[:500] if 'r' in locals() else 'n/a'}")
            time.sleep(SLEEP_ON_ERROR * (attempt+1))
            continue
    return []

# output file setup
Path(OUTPUT_DIR).mkdir(parents=True, exist_ok=True)
out_path = Path(OUTPUT_DIR) / OUTPUT_JSONL

# load existing keys to avoid duplicates (keyed by (prompt,chosen,rejected))
existing = set()
if out_path.exists():
    with out_path.open("r", encoding="utf-8") as f:
        for line in f:
            try:
                o = json.loads(line)
                existing.add((o.get("context") or o.get("prompt") or "", o.get("chosen",""), o.get("rejected","")))
            except Exception:
                continue

# generation loop using a while loop and a tqdm progress bar
written = 0
idx = 0
pbar = tqdm(total=MAX_SAMPLES_THIS_MACHINE, desc=f"Machine {MACHINE_ID} samples", unit="examples")
with out_path.open("a", encoding="utf-8") as fout:
    while idx < len(assigned_prompts) and written < MAX_SAMPLES_THIS_MACHINE:
        # build batch from idx
        rem = MAX_SAMPLES_THIS_MACHINE - written
        batch_size_local = min(BATCH_SIZE, rem, len(assigned_prompts) - idx)
        batch_prompts = assigned_prompts[idx : idx + batch_size_local]
        parsed_objs = request_batch(batch_prompts)
        if not parsed_objs:
            print("[WARN] empty parsed_objs; sleeping briefly and continuing")
            time.sleep(2)
            continue
        for obj in parsed_objs:
            out_obj = {"context": obj["prompt"], "chosen": obj["chosen"], "rejected": obj["rejected"]}
            key = (out_obj["context"], out_obj["chosen"], out_obj["rejected"])
            if key in existing:
                continue
            fout.write(json.dumps(out_obj, ensure_ascii=False) + "\n")
            existing.add(key)
            written += 1
            pbar.update(1)
            if written >= MAX_SAMPLES_THIS_MACHINE:
                break
        fout.flush()
        idx += batch_size_local
        time.sleep(0.35)
pbar.close()

print(f"[DONE] MACHINE_ID={MACHINE_ID} wrote {written} samples to {out_path.resolve()}")

# Optional: create train/val/test splits from the file produced on this machine
def split_local_jsonl(path: Path, train_ratio=0.8, val_ratio=0.1):
    with path.open("r", encoding="utf-8") as f:
        lines = [json.loads(l) for l in f if l.strip()]
    random.shuffle(lines)
    n = len(lines)
    tr = int(n * train_ratio)
    va = tr + int(n * val_ratio)
    splits = {"train": lines[:tr], "val": lines[tr:va], "test": lines[va:]}
    for name, data in splits.items():
        with (path.parent / f"{name}.json").open("w", encoding="utf-8") as g:
            json.dump(data, g, ensure_ascii=False, indent=2)
    print(f"[INFO] Saved local splits to {path.parent}")

split_local_jsonl(out_path)
