#!/usr/bin/env python3
"""Record, at image build time, the flags and attention backends the installed vLLM really has."""
import os
import sys
from pathlib import Path

# The build host has no GPU. vLLM's own CPU target lets the parser compute its defaults;
# the flag names and the backend registry are the same. This affects this build step only.
os.environ['VLLM_TARGET_DEVICE'] = 'cpu'

from vllm.entrypoints.common.cli_args import make_arg_parser
from vllm.utils.argparse_utils import FlexibleArgumentParser
from vllm.v1.attention.backends.registry import AttentionBackendEnum

out = Path(sys.argv[1])
parser = make_arg_parser(FlexibleArgumentParser())
flags = sorted(f for f in parser._option_string_actions if f.startswith('--'))
backends = sorted(m.name for m in AttentionBackendEnum)
assert len(flags) > 50 and '--max-model-len' in flags, f'introspection looks wrong: {len(flags)} flags'
assert backends, 'no attention backends found'
(out / 'vllm-flags.txt').write_text('\n'.join(flags) + '\n')
(out / 'vllm-attention-backends.txt').write_text('\n'.join(backends) + '\n')
print(f'recorded {len(flags)} flags; backends: {", ".join(backends)}')
