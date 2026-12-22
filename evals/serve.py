"""Starts llama-server with one model, runs a command against it, stops it again.

python -m evals.serve <model.gguf> <command...>
"""
import subprocess, sys, time, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PORT = 8031


def start(model, server=ROOT / 'models/llama/llama-server.exe', port=PORT, slots=2, extra=()):
    p = subprocess.Popen([str(server), '-m', str(model), '--port', str(port), '--host', '127.0.0.1', '-ngl', '99', '-c', str(4096 * slots), '-np', str(slots),
                          '--no-webui', '-fa', 'on', '--jinja', *extra], stdout=open(ROOT / 'llama.log', 'w'), stderr=subprocess.STDOUT)
    for _ in range(240):
        try:
            if urllib.request.urlopen(f'http://127.0.0.1:{port}/health', timeout=2).status == 200:
                return p
        except OSError:
            pass
        if p.poll() is not None:
            break
        time.sleep(.25)
    p.kill()
    raise SystemExit('llama-server did not start, see llama.log: ' + (ROOT / 'llama.log').read_text(errors='ignore')[-600:])


if __name__ == '__main__':
    p = start(sys.argv[1])
    try:
        sys.exit(subprocess.run(sys.argv[2:]).returncode)
    finally:
        p.kill()
