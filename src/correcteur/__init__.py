"""Correcteur orthographique local déclenché par un double Ctrl+C."""


def main() -> int:
    from .app import main as _main

    return _main()
