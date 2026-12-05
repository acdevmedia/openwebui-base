#!/usr/bin/env python3
"""Pass vLLM output through, highlight capacity lines and explain out-of-memory failures."""
import re
import sys

CAPACITY = re.compile(r'KV cache size|Maximum concurrency|Available KV cache memory|supported_?max_len|max_model_len', re.I)
OOM = re.compile(r'out of memory|OutOfMemoryError|No available memory for the cache blocks|larger than the maximum number of tokens', re.I)
HINT = ('[vllm] DIAGNOSTIC: not enough GPU memory for this profile. Settings are not reduced automatically. '
        'Lower MAX_MODEL_LEN or MAX_NUM_SEQS, use a larger GPU, or set KV_CACHE_DTYPE=fp8 and check output quality.')

hinted = False
for line in sys.stdin:
    sys.stdout.write('[vllm] ' + line)
    if CAPACITY.search(line):
        sys.stdout.write('[vllm] CAPACITY: ' + line)
    if not hinted and OOM.search(line):
        print(HINT)
        hinted = True
    sys.stdout.flush()
