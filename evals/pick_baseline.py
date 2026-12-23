"""Tries the baseline in four ways on the 60 practice callers, as text, and keeps the best one for the test.

python -m evals.pick_baseline
"""
import json, os, re, subprocess, sys

from evals.naive import CHOICE, PROMPTS, SAMPLINGS

if __name__ == '__main__':
    right = {}
    for p in PROMPTS:
        for s in SAMPLINGS:
            out = subprocess.run([sys.executable, '-X', 'utf8', '-m', 'evals.textsim', 'dev', '--naive', '--show'], env={**os.environ, 'EVAL_BASELINE': f'{p}+{s}'},
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding='utf-8').stdout
            print(f'\n=== {p} {s}\n{out}', flush=True)
            right[f'{p}+{s}'] = int(re.search(r'dev: (\d+)/60', out)[1])
    best = max(right, key=right.get)
    CHOICE.write_text(json.dumps(dict(chosen=best.split('+'), right_of_60=right), indent=1))
    print(right, 'chosen:', best)
