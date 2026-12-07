#!/usr/bin/env python3
"""Compile only this package, reading the existing wallet dependency products."""
import hashlib
import json
import os
import pathlib
import re
import subprocess
import sys
import time

from scan import ROOT, code, main, module_sources
from source_gate import is_module


def wait_for_lean():
    announced = False
    while True:
        # On shared hosts pgrep also matches shell command lines; inspect executable names.
        subprocess.run(['pgrep', '-fl', 'lake|lean '], stdout=subprocess.DEVNULL, check=False)
        lines = subprocess.check_output(['ps', '-axo', 'pid=,comm='], text=True).splitlines()
        busy = [line.strip() for line in lines if line.split() and
                pathlib.Path(line.split(maxsplit=1)[1]).name in {'lean', 'lake'}]
        if not busy:
            return
        if not announced:
            print('Waiting for active Lean or Lake: ' + ', '.join(busy), flush=True)
            announced = True
        time.sleep(1)


def run_lean(args, **kwargs):
    wait_for_lean()
    return subprocess.run(args, check=True, **kwargs)


def lean_sources(root):
    sources = {}
    for folder, dirs, names in os.walk(root, followlinks=True):
        dirs[:] = sorted(d for d in dirs if d not in {'.lake', 'vendor', 'target', '.git'})
        for name in sorted(names):
            if name.endswith('.lean'):
                path = pathlib.Path(folder) / name
                sources[path.relative_to(root).as_posix()] = path.read_bytes()
    return sources


def digest_manifest(manifest, base):
    for line in manifest.read_text().splitlines():
        digest, name = line.split('  ', 1)
        if hashlib.sha256((base / name).read_bytes()).hexdigest() != digest:
            raise ValueError('source digest mismatch: ' + name)


def dependency_products(wallet):
    digest_manifest(wallet / 'scripts/shell.sha256', wallet)
    verifier = ROOT.parent / 'slh/proofs'
    digest_manifest(verifier / 'scripts/source.sha256', verifier.parent)
    manifest = json.loads((wallet / 'lake-manifest.json').read_text())
    override_file = wallet / '.lake/package-overrides.json'
    overrides = {p['name']: p for p in json.loads(override_file.read_text())['packages']} if override_file.exists() else {}
    products = [ROOT / '.lake/build/lib/lean', wallet / '.lake/build/lib/lean']
    for pkg in manifest['packages']:
        original = (wallet / pkg['dir'] if pkg['type'] == 'path'
                    else wallet / manifest['packagesDir'] / pkg['name'])
        effective = overrides.pop(pkg['name'], pkg)
        if effective != pkg and not (pkg['type'] == effective['type'] == 'path' and
                                      pkg['name'] == '«basalt-slh-proofs»'):
            raise ValueError('unexpected dependency override: ' + pkg['name'])
        path = (wallet / effective['dir'] if effective['type'] == 'path' else original).resolve()
        if pkg['type'] == 'git':
            got = subprocess.check_output(['git', '-C', str(path), 'rev-parse', 'HEAD'], text=True).strip()
            dirty = subprocess.check_output(['git', '-C', str(path), 'status', '--porcelain', '--untracked-files=no'], text=True)
            if got != pkg['rev'] or dirty:
                raise ValueError('dependency revision/source mismatch: ' + pkg['name'])
        elif pkg['name'] == '«basalt-slh-proofs»':
            if original.resolve() != verifier.resolve() or lean_sources(path) != lean_sources(verifier):
                raise ValueError('cached verifier sources differ from checkout')
            for name in ('lean-toolchain', 'lakefile.toml', 'lake-manifest.json'):
                if (path / name).read_bytes() != (verifier / name).read_bytes():
                    raise ValueError('cached verifier configuration differs: ' + name)
        elif pkg['name'] == 'aeneas':
            files = sorted((p for p in path.rglob('*') if p.is_file() and
                            '.lake' not in p.relative_to(path).parts and
                            (p.suffix == '.lean' or p.name in {'lake-manifest.json', 'lean-toolchain'})),
                           key=lambda p: p.relative_to(path).as_posix())
            inventory = ''.join(hashlib.sha256(p.read_bytes()).hexdigest() + '  ./' +
                                p.relative_to(path).as_posix() + '\n' for p in files)
            expected = re.search(r'^want=([0-9a-f]{64})$', (wallet / 'scripts/link-aeneas.sh').read_text(), re.M)[1]
            if hashlib.sha256(inventory.encode()).hexdigest() != expected:
                raise ValueError('Aeneas source pin mismatch')
        else:
            raise ValueError('unexpected dependency: ' + pkg['name'])
        products.append(path / '.lake/build/lib/lean')
    if overrides:
        raise ValueError('unused dependency overrides')
    print('Wallet, verifier and dependency source pins verified (read-only)', flush=True)
    return products


def check():
    tmp = ROOT / '.lake/tmp'
    tmp.mkdir(parents=True, exist_ok=True)
    os.environ['TMPDIR'] = str(tmp)
    main()
    lean = os.environ.get('LEAN', 'lean')
    version = run_lean([lean, '--version'], capture_output=True, text=True).stdout
    if not re.search(r'\bversion 4\.36\.0\b', version):
        raise ValueError('expected Lean 4.36.0: ' + version)
    wallet = ROOT.parent / 'proofs'
    products = dependency_products(wallet)
    if not (products[1] / 'Basalt/Link.olean').is_file():
        raise ValueError('missing wallet products; run proofs/scripts/check.sh first')
    env = dict(os.environ, LEAN_PATH=os.pathsep.join(map(str, products)), LEAN_NUM_THREADS='1')
    sources = module_sources()
    built, visiting = set(), set()
    args = [lean, '-DwarningAsError=true', '-M8192', '-j1']

    def build(name):
        if name in built:
            return
        if name in visiting:
            raise ValueError('cyclic module import: ' + name)
        visiting.add(name)
        path = sources[name]
        for dep in re.findall(r'(?m)^\s*(?:public\s+|meta\s+)?import\s+(?:all\s+)?([\w.]+)', code(path.read_text())):
            if dep in sources:
                build(dep)
        output = products[0] / (name.replace('.', '/') + '.olean')
        output.parent.mkdir(parents=True, exist_ok=True)
        base = ROOT if path.is_relative_to(ROOT / 'RuntimeBridge') else ROOT / 'vendor/solanalib-runtime'
        print('BUILD ' + name, flush=True)
        run_lean(args + (['-DautoImplicit=false'] if base == ROOT else []) +
                 ['-R', str(base), '-o', str(output), str(path)], env=env)
        built.add(name)
        visiting.remove(name)

    for name in sorted(sources):
        build(name)
    audit = ROOT / '.lake/audit'
    audit.mkdir(parents=True, exist_ok=True)
    body = (wallet / 'scripts/Audit.lean').read_text()
    groups = {True: [], False: []}
    for name, path in sorted(sources.items()):
        if name == 'Solanalib.Runtime':
            facade = code(path.read_text())
            lines = [line.strip() for line in facade.splitlines() if line.strip()]
            if not all(line in {'module', '@[expose] public section'} or
                       re.fullmatch(r'public import Solanalib\.Runtime\.[A-Za-z]+', line) for line in lines):
                raise ValueError('runtime facade is no longer import-only')
            print('COVERED Solanalib.Runtime: 0 declarations (exact import-only facade)', flush=True)
            continue
        groups[is_module(path.read_text())].append(name)
    for modern, members in groups.items():
        if not members:
            continue
        imports = ''.join(('import all ' if modern else 'import ') + m + '\n' for m in members)
        source = ('module\npublic meta import Lean\n' if modern else 'import Lean\n') + imports + body
        path = audit / ('Module.lean' if modern else 'Plain.lean')
        path.write_text(source + '\naudit_owned "' + ' '.join(members) + '"\n')
        run_lean(args + [str(path)], env=env)
    print(f'PASS: {len(built)} modules built; all declaration-bearing modules audited', flush=True)


if __name__ == '__main__':
    try:
        check()
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        sys.exit(str(exc))
