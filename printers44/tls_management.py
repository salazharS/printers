"""Criação segura de CSR e instalação de certificado de servidor HTTPS."""

import ipaddress
import os
import re
import secrets
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path


def _cryptography():
    try:
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
        from cryptography.x509.oid import NameOID, ExtendedKeyUsageOID
    except ImportError as exc:
        raise ValueError("O suporte a certificados está ausente. Atualize as dependências do serviço.") from exc
    return x509, hashes, serialization, rsa, NameOID, ExtendedKeyUsageOID


def _protect_private_key(path):
    # Mesmo helper dos demais arquivos sensíveis: inclui a conta do serviço,
    # que a versão anterior excluía da própria chave que precisa ler.
    from .secret_storage import restrict_sensitive_file
    try:
        restrict_sensitive_file(str(path))
    except (OSError, RuntimeError) as exc:
        raise ValueError("Não foi possível restringir a chave privada ao serviço e aos administradores.") from exc


def _requests(root):
    from .storage import get_document
    data = get_document(root, "tlsRequests", {})
    return data if isinstance(data, dict) else {}


def _save_requests(root, data):
    from .storage import set_document
    set_document(root, "tlsRequests", data)


def _safe_request(root, request_id):
    if not re.fullmatch(r"[a-f0-9]{32}", str(request_id or "")):
        raise ValueError("Solicitação de certificado inválida.")
    folder = (Path(root) / "certs" / "requests").resolve()
    private_key = (folder / f"{request_id}.key.pem").resolve()
    if folder not in private_key.parents:
        raise ValueError("Solicitação de certificado inválida.")
    info = _requests(root).get(request_id)
    if not isinstance(info, dict) or info.get("requestId") != request_id \
            or not private_key.is_file():
        raise ValueError(
            "A solicitação expirou ou não foi encontrada neste servidor.")
    return info, private_key


def generate_csr(root, server_name, organization=""):
    x509, hashes, serialization, rsa, NameOID, _ = _cryptography()
    server_name = str(server_name or "").strip().rstrip(".")
    if not server_name or len(server_name) > 253 or any(c.isspace() for c in server_name):
        raise ValueError("Informe o nome DNS ou endereço IP usado pelos navegadores.")
    try:
        san = x509.IPAddress(ipaddress.ip_address(server_name))
    except ValueError:
        if not re.fullmatch(r"(?i)(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)(?:\.(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?))*", server_name):
            raise ValueError("O nome do certificado deve ser DNS ou IP válido.")
        san = x509.DNSName(server_name)
    organization = str(organization or "").strip()
    if len(organization) > 128 or any(ord(c) < 32 for c in organization):
        raise ValueError("Nome da organização inválido.")
    key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
    name = [x509.NameAttribute(NameOID.COMMON_NAME, server_name)]
    if organization:
        name.append(x509.NameAttribute(NameOID.ORGANIZATION_NAME, organization))
    csr = x509.CertificateSigningRequestBuilder().subject_name(x509.Name(name)).add_extension(
        x509.SubjectAlternativeName([san]), critical=False
    ).sign(key, hashes.SHA256())
    request_id = secrets.token_hex(16)
    folder = Path(root) / "certs" / "requests"
    folder.mkdir(parents=True, exist_ok=True)
    cutoff = datetime.now(timezone.utc).timestamp() - 30 * 24 * 60 * 60
    requests = _requests(root)
    for old_id, old_info in list(requests.items()):
        try:
            created = datetime.fromisoformat(str(old_info.get("createdAt")))
            if created.timestamp() < cutoff:
                requests.pop(old_id, None)
                for suffix in (".key.pem", ".csr.pem"):
                    (folder / f"{old_id}{suffix}").unlink(missing_ok=True)
        except (TypeError, ValueError, OSError):
            continue
    key_path = folder / f"{request_id}.key.pem"
    key_path.write_bytes(key.private_bytes(serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    _protect_private_key(key_path)
    info = {"requestId": request_id, "serverName": server_name, "createdAt": datetime.now(timezone.utc).isoformat()}
    requests[request_id] = info
    _save_requests(root, requests)
    (folder / f"{request_id}.csr.pem").write_bytes(csr.public_bytes(serialization.Encoding.PEM))
    return {**info, "csr": csr.public_bytes(serialization.Encoding.PEM).decode("ascii")}


def install_certificate(root, request_id, certificate_pem):
    x509, _, serialization, _, _, extended_key_usage_oid = _cryptography()
    info, key_path = _safe_request(root, request_id)
    pem = str(certificate_pem or "").encode("utf-8")
    if len(pem) > 1_000_000:
        raise ValueError("O certificado enviado excede o tamanho permitido.")
    try:
        certs = x509.load_pem_x509_certificates(pem)
    except (ValueError, AttributeError) as exc:
        # Support older cryptography releases while still requiring a PEM leaf certificate.
        match = re.search(rb"-----BEGIN CERTIFICATE-----.*?-----END CERTIFICATE-----", pem, re.S)
        if not match:
            raise ValueError("Cole o certificado assinado em formato PEM.") from exc
        certs = [x509.load_pem_x509_certificate(match.group(0))]
    if not certs:
        raise ValueError("Nenhum certificado PEM foi encontrado.")
    leaf = certs[0]
    private_key = serialization.load_pem_private_key(key_path.read_bytes(), password=None)
    cert_public = leaf.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    key_public = private_key.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    if not secrets.compare_digest(cert_public, key_public):
        raise ValueError("Este certificado não corresponde à solicitação e à chave privada guardadas.")
    try:
        san = leaf.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    except x509.ExtensionNotFound as exc:
        raise ValueError("O certificado precisa conter Subject Alternative Name (SAN).") from exc
    try:
        expected_ip = ipaddress.ip_address(info["serverName"])
        matches_name = expected_ip in san.get_values_for_type(x509.IPAddress)
    except ValueError:
        matches_name = info["serverName"].casefold() in {n.rstrip(".").casefold() for n in san.get_values_for_type(x509.DNSName)}
    if not matches_name:
        raise ValueError("O SAN do certificado não corresponde ao nome usado para criar a solicitação.")
    try:
        if leaf.extensions.get_extension_for_class(x509.BasicConstraints).value.ca:
            raise ValueError("O certificado enviado é de autoridade certificadora, não de servidor.")
    except x509.ExtensionNotFound:
        pass
    now = datetime.now(timezone.utc)
    not_before = leaf.not_valid_before_utc
    not_after = leaf.not_valid_after_utc
    if now < not_before or now >= not_after:
        raise ValueError("O certificado ainda não é válido ou já expirou.")
    try:
        eku = leaf.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value
        if extended_key_usage_oid.SERVER_AUTH not in eku:
            raise ValueError("O certificado não permite autenticação de servidor TLS.")
    except x509.ExtensionNotFound:
        pass
    folder = Path(root) / "certs"
    folder.mkdir(parents=True, exist_ok=True)
    cert_path = folder / f"printers-{request_id}-chain.pem"
    cert_path.write_bytes(pem)
    private_key_path = folder / f"printers-{request_id}-key.pem"
    os.replace(key_path, private_key_path)
    _protect_private_key(private_key_path)
    request_folder = Path(root) / "certs" / "requests"
    (request_folder / f"{request_id}.csr.pem").unlink(missing_ok=True)
    requests = _requests(root)
    requests.pop(request_id, None)
    _save_requests(root, requests)
    return {"certificatePath": str(cert_path.resolve()), "privateKeyPath": str(private_key_path.resolve()),
            "serverName": info["serverName"], "expiresAt": not_after.isoformat(),
            "certificateCount": len(certs)}
