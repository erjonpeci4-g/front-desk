"""Sets everything up and opens Front Desk. Run it again any time; only the first start is slow.

python start.py

First start: installs a few Python packages (about 60 MB), then downloads the speech and language models (about 2.2 GB).
After that nothing leaves your computer: calls are heard, understood and answered on it.
"""
import hashlib, socket, subprocess, sys, threading, time, urllib.request, venv, webbrowser, zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ENV, MODELS = HERE / '.venv-app', HERE / 'models'
PY = ENV / ('Scripts/python.exe' if sys.platform == 'win32' else 'bin/python')
URL = 'http://127.0.0.1:8018'
HF = 'https://huggingface.co/'
LLAMA = 'https://github.com/ggml-org/llama.cpp/releases/download/b13602/llama-b13602-bin-win-vulkan-x64.zip'
SPEAK, READ, LIVE = 'csukuangfj/vits-piper-en_US-libritts_r-medium', 'csukuangfj/sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8', 'csukuangfj/sherpa-onnx-nemo-streaming-fast-conformer-transducer-en-80ms-int8'
QWEN = 'https://registry.ollama.ai/v2/library/qwen3/blobs/sha256:3d0b790534fe4b79525fc3692950408dca41171676ed7e21db57af5c65ef6ab6'  # exactly the file the results were measured with
ESPEAK = ['en_dict', 'intonations', 'phondata', 'phondata-manifest', 'phonindex', 'phontab', 'lang/gmw/en', 'lang/gmw/en-US']
FILES = {
    'silero_vad_v5.onnx': 'https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/silero_vad_v5.onnx',
    'smart-turn-v3.2-cpu.onnx': HF + 'pipecat-ai/smart-turn-v3/resolve/main/smart-turn-v3.2-cpu.onnx',
    'Qwen3-1.7B-Q4_K_M.gguf': QWEN,
    **{f'piper-libritts/{f}': f'{HF}{SPEAK}/resolve/main/{f}' for f in ['en_US-libritts_r-medium.onnx', 'tokens.txt', *['espeak-ng-data/' + e for e in ESPEAK]]},
    **{f'live-80ms/{f}': f'{HF}{LIVE}/resolve/main/{f}' for f in ['encoder.int8.onnx', 'decoder.int8.onnx', 'joiner.int8.onnx', 'tokens.txt']},
    **{f'parakeet-v2/{f}': f'{HF}{READ}/resolve/main/{f}' for f in ['encoder.int8.onnx', 'decoder.int8.onnx', 'joiner.int8.onnx', 'tokens.txt']},
}

# Some networks have a broken IPv6, which Python would try first and wait on for a long time.
_all = socket.getaddrinfo
socket.getaddrinfo = lambda host, port, family=0, *a, **k: sorted(_all(host, port, family, *a, **k), key=lambda r: r[0] != socket.AF_INET)


def get(url):
    try:
        return urllib.request.urlopen(url, timeout=3).read()
    except OSError:
        return None


def packages():
    done, wanted = ENV / 'installed.txt', (HERE / 'requirements.txt').read_text()
    if PY.exists() and done.exists() and done.read_text() == wanted:
        return
    print('Installing the Python packages...')
    if not PY.exists():
        venv.create(ENV, with_pip=True)
    subprocess.run([PY, '-m', 'pip', 'install', '-q', '--disable-pip-version-check', '--timeout', '60', '--retries', '10', '-r', HERE / 'requirements.txt'], check=True)
    done.write_text(wanted)


def download(name, url):
    path = MODELS / name
    if path.exists():
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + '.part')
    for attempt in range(12):
        got = part.stat().st_size if part.exists() else 0
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={'Range': f'bytes={got}-'} if got else {}), timeout=60) as r:
                if got and r.status != 206:
                    got = 0
                size, last = got + int(r.headers.get('Content-Length', 0)), 0
                with open(part, 'ab' if got else 'wb') as f:
                    while chunk := r.read(1 << 20):
                        f.write(chunk)
                        got += len(chunk)
                        if size > 50e6 and time.time() - last > 2:
                            print(f'  {name}: {got / 1e9:.2f} of {size / 1e9:.2f} GB', flush=True)
                            last = time.time()
            if got >= size and 'sha256:' in url and hashlib.file_digest(open(part, 'rb'), 'sha256').hexdigest() != url.split('sha256:')[1]:
                part.unlink()  # damaged on the way: start again
                continue
            if got >= size:
                part.replace(path)
                return
        except OSError as e:
            if attempt == 11:
                raise
            time.sleep(2)
    raise OSError(f'could not download {name}')


def models():
    todo = [n for n in FILES if not (MODELS / n).exists()]
    if todo:
        print('Downloading the models (2.2 GB, only the first time)...')
    for name in todo:
        download(name, FILES[name])
    if not (MODELS / 'llama/llama-server.exe').exists():
        download('llama.zip', LLAMA)
        with zipfile.ZipFile(MODELS / 'llama.zip') as z:
            z.extractall(MODELS / 'llama')
        (MODELS / 'llama.zip').unlink()


def open_page():
    for _ in range(300):
        if get(URL + '/api/state') is not None:
            print(f'Ready: {URL}  (press Ctrl+C here to stop)')
            return webbrowser.open(URL)
        time.sleep(1)


if __name__ == '__main__':
    if sys.version_info < (3, 11):
        sys.exit('This needs Python 3.11 or newer: https://www.python.org/downloads')
    if sys.platform != 'win32':
        sys.exit('Front Desk has only been built and tested on Windows.')
    if get(URL + '/api/state') is not None:
        print(f'Already running: {URL}')
        webbrowser.open(URL)
        sys.exit()
    try:
        packages()
        models()
        if '--setup-only' in sys.argv:
            sys.exit()
        threading.Thread(target=open_page, daemon=True).start()
        subprocess.run([PY, '-X', 'utf8', HERE / 'app.py', *sys.argv[1:]], cwd=HERE)
    except subprocess.CalledProcessError as e:
        sys.exit(f'This step failed: {" ".join(map(str, e.cmd))}')
    except OSError as e:
        sys.exit(f'Something went wrong: {e}. Check your internet connection and run this again.')
    except KeyboardInterrupt:
        pass
