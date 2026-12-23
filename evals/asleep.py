"""Set aside calls the laptop slept through, so that they are asked again.

python -m evals.asleep evals/results/test-full.jsonl [--call dev-030 --why "..."]

Decided by the clock alone: a call that overlaps a sleep in the Windows log is moved to evals/results/set-aside.jsonl,
whether it was right or not. Run the same evals.live command afterwards to ask those callers again.
--call is for results saved before the time of each call was kept.
"""
import argparse, json, subprocess
from pathlib import Path

LOG = r"""
$u = { param($t) ([DateTimeOffset]$t).ToUnixTimeMilliseconds() / 1000 }
$since = (Get-Date).AddDays(-14)
$from = $null
Get-WinEvent -FilterHashtable @{LogName='System'; ProviderName='Microsoft-Windows-Kernel-Power'; Id=506,507; StartTime=$since} -ErrorAction SilentlyContinue | Sort-Object TimeCreated | ForEach-Object {
  if ($_.Id -eq 506) { $from = $_.TimeCreated } elseif ($from) { "$(& $u $from) $(& $u $_.TimeCreated)"; $from = $null } }
if ($from) { "$(& $u $from) 9999999999" }
Get-WinEvent -FilterHashtable @{LogName='System'; ProviderName='Microsoft-Windows-Power-Troubleshooter'; Id=1; StartTime=$since} -ErrorAction SilentlyContinue | ForEach-Object {
  "$(& $u $_.Properties[0].Value) $(& $u $_.Properties[1].Value)" }
exit 0
"""


def sleeps():
    out = subprocess.run(['powershell', '-NoProfile', '-Command', LOG], capture_output=True, text=True, check=True).stdout
    return sorted(tuple(float(x.replace(',', '.')) for x in line.split()) for line in out.splitlines() if line.strip())


def overlaps(began, ended, spans):
    return any(began < b and ended > a for a, b in spans)


def main():
    p = argparse.ArgumentParser()
    p.add_argument('file', type=Path)
    p.add_argument('--call')
    p.add_argument('--why', default='the laptop slept during this call')
    a = p.parse_args()
    rows, spans = [json.loads(x) for x in a.file.read_text(encoding='utf-8').splitlines()], sleeps()
    out = [r for r in rows if r['id'] == a.call or 'began' in r and overlaps(r['began'], r['ended'], spans)]
    if out:
        with open(a.file.parent / 'set-aside.jsonl', 'a', encoding='utf-8') as f:
            f.writelines(json.dumps({'from': a.file.name, 'set_aside': a.why} | r) + '\n' for r in out)
        a.file.write_text(''.join(json.dumps(r) + '\n' for r in rows if r not in out), encoding='utf-8')
    print(len(spans), 'sleeps in the log;', len(rows), 'calls,', sum('began' in r for r in rows), 'with times; set aside:', [r['id'] for r in out])


if __name__ == '__main__':
    main()
