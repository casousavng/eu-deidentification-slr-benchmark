#!/usr/bin/env python3
"""Atalho antigo. A ferramenta está em Mestrado/ferramentas. Não editar esta cópia."""
import sys

sys.path.insert(0, "/Users/andresousa/Documents/Faculdade/Mestrado/ferramentas")
from auditoria_texto.cli import main

if __name__ == "__main__":
    argv = sys.argv[1:]
    if not any(arg.endswith(".tex") for arg in argv):
        argv = ["main.tex", *argv]
    if "--so" not in argv:
        argv = ["--so", "detetor", *argv]
    sys.exit(main(argv))
