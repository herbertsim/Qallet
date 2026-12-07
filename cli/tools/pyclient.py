#!/usr/bin/env python3
"""Run the reference Python client with the test hooks a fixture replay needs.

BASALT_TEST_SIGNATURES: file with one hex SLH-DSA signature per line, returned in order instead of signing.
BASALT_TEST_SIGNATURE_LOG: file that receives, one per line, each signature the client produced.
BASALT_TEST_GENPKEY: PEM file returned instead of generating a new wallet key.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "client"))

import wallet  # noqa: E416

_openssl = wallet.openssl
_fixed = None


def openssl(*args, **kwargs):
    global _fixed
    if args[0] == "genpkey" and os.environ.get("BASALT_TEST_GENPKEY"):
        with open(os.environ["BASALT_TEST_GENPKEY"], "rb") as file:
            return file.read()
    if args[:2] == ("pkeyutl", "-sign"):
        if os.environ.get("BASALT_TEST_SIGNATURES"):
            if _fixed is None:
                with open(os.environ["BASALT_TEST_SIGNATURES"]) as file:
                    _fixed = [bytes.fromhex(line) for line in file.read().split()]
            return _fixed.pop(0)
        signature = _openssl(*args, **kwargs)
        if os.environ.get("BASALT_TEST_SIGNATURE_LOG"):
            with open(os.environ["BASALT_TEST_SIGNATURE_LOG"], "a") as file:
                file.write(signature.hex() + "\n")
        return signature
    return _openssl(*args, **kwargs)


wallet.openssl = openssl
wallet.main(sys.argv[1:])
