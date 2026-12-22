"""Starts the language model, runs a command against it, stops it again.

python -m evals.serve <model.gguf> <command...>
"""
import subprocess, sys

from desk.llm import start

if __name__ == '__main__':
    p = start(sys.argv[1])
    try:
        sys.exit(subprocess.run(sys.argv[2:]).returncode)
    finally:
        p.kill()
