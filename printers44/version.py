"""Versao da aplicacao e carimbo de build (Fase 6 do roadmap 4.5).

APP_VERSION e a versao do produto, editada a mao a cada release.
BUILD_COMMIT/BUILD_DATE/BUILD_PYTHON sao carimbados temporariamente por
tools/build_printers44.ps1 durante o PyInstaller e restaurados ao final
(o arquivo versionado volta ao estado "dev"); o executavel empacotado
carrega os valores reais. /api/health expoe os quatro campos para o
operador conferir o que esta rodando sem abrir o servidor.
"""

APP_VERSION = "4.5.0-dev"
BUILD_COMMIT = "dev"
BUILD_DATE = ""
BUILD_PYTHON = ""


def build_info():
    """Identidade do build em execucao (sem nenhum dado operacional)."""
    return {
        "version": APP_VERSION,
        "commit": BUILD_COMMIT,
        "buildDate": BUILD_DATE,
        "buildPython": BUILD_PYTHON,
    }
