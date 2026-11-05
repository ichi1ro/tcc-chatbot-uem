#!/usr/bin/env python
"""Ponto de entrada dos comandos de gerenciamento do ambiente Django do TCC."""

from __future__ import annotations

import os
import sys


def main() -> None:
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "rag_tcc_django.settings")
    from django.core.management import execute_from_command_line

    execute_from_command_line(sys.argv)


if __name__ == "__main__":
    main()
