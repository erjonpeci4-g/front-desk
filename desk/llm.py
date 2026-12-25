"""Starts llama-server, which runs the language model."""
import subprocess, time, urllib.request
from pathlib import Path

from .power import full_speed

ROOT = Path(__file__).resolve().parent.parent
PORT = 8031


def start(model, server=ROOT / 'models/llama/llama-server.exe', port=PORT, slots=2, extra=()):
    p = subprocess.Popen([str(server), '-m', str(model), '--port', str(port), '--host', '127.0.0.1', '-ngl', '99', '-c', str(4096 * slots), '-np', str(slots),
                          '--no-webui', '-fa', 'on', '--jinja', *extra], stdout=open(ROOT / 'llama.log', 'w'), stderr=subprocess.STDOUT)
    full_speed(p)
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
