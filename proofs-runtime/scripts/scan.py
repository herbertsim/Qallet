#!/usr/bin/env python3
"""Inventory bridge and pinned runtime sources using the wallet source rules."""
import hashlib
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parent / 'slh/proofs/scripts'))
from source_gate import FORBIDDEN, code


def module_sources():
    out = {}
    for directory in (ROOT / 'RuntimeBridge', ROOT / 'vendor/solanalib-runtime/Solanalib'):
        for path in sorted(directory.rglob('*.lean')):
            base = ROOT if directory.name == 'RuntimeBridge' else directory.parent
            name = '.'.join(path.relative_to(base).with_suffix('').parts)
            if name in out:
                raise ValueError('duplicate module: ' + name)
            out[name] = path
    unexpected = [p for p in ROOT.rglob('*.lean')
                  if '.lake' not in p.relative_to(ROOT).parts and p not in out.values()]
    if unexpected:
        raise ValueError('unchecked Lean sources: ' + ', '.join(str(p.relative_to(ROOT)) for p in unexpected))
    if not any(n.startswith('RuntimeBridge.') for n in out):
        raise ValueError('missing bridge modules')
    return out


def vendor():
    base = ROOT / 'vendor/solanalib-runtime'
    expected = {}
    manifest = ROOT / 'scripts/vendor.sha256'
    if hashlib.sha256(manifest.read_bytes()).hexdigest() != (
            '1a446bcc395821d36002ed1cccc8a729df8d86b4758b2a09d2554db08dcdc8e5'):
        raise ValueError('vendor manifest differs from the pinned upstream inventory')
    for line in manifest.read_text().splitlines():
        digest, name = line.split('  ', 1)
        if not re.fullmatch('[0-9a-f]{64}', digest) or name in expected:
            raise ValueError('invalid vendor digest entry')
        expected[name] = digest
    actual = {p.relative_to(base).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
              for p in base.rglob('*') if p.is_file()}
    if actual != expected or sum(n.endswith('.lean') for n in actual) != 39:
        raise ValueError('vendored source exact-set/digest mismatch')
    print('vendor: 39 modules and license/provenance digests verified')


def main():
    vendor()
    sources = module_sources()
    for name, path in sources.items():
        src = code(path.read_text())
        words = set(re.findall(r'\w+', src))
        # Runtime uses exit as a constructor, as the verifier uses stop locally.
        if path.is_relative_to(ROOT / 'vendor'):
            words -= {'stop', 'exit'}
        elif not re.search(r'(?<![.\w])exit\b', src):
            words.discard('exit')  # The SBF trace constructor is Final.exit.
        bad = words & FORBIDDEN
        if re.search(r'(?:#\s*|^\s*)(?:stop|exit)\b', src, re.MULTILINE):
            bad.add('early termination')
        if re.search(r'\+\s*native\b|native\s*:=\s*true', src):
            bad.add('native evaluation')
        if re.search(r'warningAsError\s+false\b', src):
            bad.add('warnings disabled')
        if bad:
            raise ValueError(f'{name}: {", ".join(sorted(bad))}')
    print(f'source gate: {len(sources)} modules')


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError) as exc:
        sys.exit(str(exc))
