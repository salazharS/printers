"""Manifesto de assets do pacote: fonte unica para spec e build (Fase 6).

Os assets empacotados derivam das pastas, nunca de lista manual:
``web/`` (paginas, CSS, JS, icones) e ``printers44/seeds/`` (dados seed
da Fase 3). ``tools/printers44.spec`` importa :func:`asset_manifest`;
``tools/build_printers44.ps1`` executa este modulo como script apenas
para conferir o manifesto antes de compilar (o PyInstaller consome o
spec). Arquivo novo em ``web/`` ou ``seeds/`` entra no bundle sem tocar
em script nenhum; arquivo removido sai sem deixar residuo.

Uso: ``python -m printers44.asset_manifest`` imprime uma linha
``origem<TAB>destino-no-bundle`` por asset, ordenado.
"""

from __future__ import annotations

import sys
from pathlib import Path

# (pasta relativa a raiz do projeto, destino dentro do bundle)
_ASSET_DIRS = (("web", "web"), ("printers44/seeds", "printers44/seeds"))


def asset_manifest(root=None):
    """Lista ordenada de (origem absoluta, destino no bundle).

    Levanta FileNotFoundError se uma pasta de assets nao existir ou
    estiver vazia: bundle sem paginas/seeds e erro de build, nao um
    executavel silenciosamente quebrado.
    """
    base = Path(root).resolve() if root else Path(__file__).resolve().parent.parent
    entries = []
    for relative, destination in _ASSET_DIRS:
        folder = base / relative
        files = sorted(path for path in folder.iterdir() if path.is_file()) \
            if folder.is_dir() else []
        if not files:
            raise FileNotFoundError(
                f"Pasta de assets ausente ou vazia: {folder}")
        entries.extend((path, destination) for path in files)
    return entries


def main(argv=None):
    try:
        entries = asset_manifest()
    except FileNotFoundError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    for source, destination in entries:
        print(f"{source}\t{destination}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
