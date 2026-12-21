"""Autenticação local/AD e sessões temporárias do painel Printers."""

import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import ssl
import tempfile
import threading
import time
from collections import defaultdict, deque
from urllib.parse import urlparse


PASSWORD_ITERATIONS = 600_000
IDLE_SESSION_SECONDS = 2 * 60 * 60
ABSOLUTE_SESSION_SECONDS = 24 * 60 * 60
LOGIN_WINDOW_SECONDS = 15 * 60
LOGIN_MAX_FAILURES = 8


class AuthenticationError(ValueError):
    """Falha de login com mensagem segura para exibição ao usuário."""


def _write_json_atomic(path, value):
    directory = os.path.dirname(path)
    os.makedirs(directory, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=".users_", suffix=".tmp", dir=directory)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as stream:
            json.dump(value, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        # A troca atômica perde a ACL específica do arquivo anterior.
        try:
            from .secret_storage import restrict_sensitive_file
            restrict_sensitive_file(path)
        except (OSError, RuntimeError):
            logging.exception("Falha ao restringir a ACL de %s", os.path.basename(path))
    finally:
        if os.path.exists(temporary):
            os.remove(temporary)


def _username_key(value):
    return str(value or "").strip().casefold()


def _validate_local_username(username):
    username = str(username or "").strip()
    if not 3 <= len(username) <= 64 or not re.fullmatch(r"[A-Za-z0-9._-]+", username):
        raise AuthenticationError("Use um nome local com 3 a 64 caracteres: letras, números, ponto, hífen ou sublinhado.")
    return username


def _password_record(password):
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PASSWORD_ITERATIONS)
    return {"passwordScheme": "pbkdf2_sha256", "passwordIterations": PASSWORD_ITERATIONS,
            "passwordSalt": salt.hex(), "passwordHash": digest.hex()}


_DUMMY_PASSWORD_USER = _password_record(secrets.token_urlsafe(32))


def _verify_password(password, user):
    try:
        if user.get("passwordScheme") != "pbkdf2_sha256":
            return False
        iterations = int(user.get("passwordIterations", 0))
        if not 100_000 <= iterations <= 2_000_000:
            return False
        salt = bytes.fromhex(user["passwordSalt"])
        expected = bytes.fromhex(user["passwordHash"])
        actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
        return hmac.compare_digest(actual, expected)
    except (KeyError, TypeError, ValueError):
        return False


def _ldap_role_for_memberships(access, identifiers):
    """Resolve o perfil por membros de grupos locais do Printers, não grupos do AD."""
    user_ids = {_username_key(item) for item in identifiers if _username_key(item)}
    matched_roles = []
    has_configured_members = False
    for role, field in (("admin", "adminMembers"), ("technician", "technicianMembers"),
                        ("viewer", "viewerMembers")):
        members = access.get(field) or []
        if isinstance(members, str):
            members = members.splitlines()
        if not isinstance(members, (tuple, list, set)):
            has_configured_members = True
            members = []
        member_ids = {_username_key(member) for member in members if _username_key(member)}
        has_configured_members = has_configured_members or bool(member_ids)
        if member_ids & user_ids:
            matched_roles.append(role)
    if matched_roles:
        return min(matched_roles, key={"admin": 0, "technician": 1, "viewer": 2}.get)
    if has_configured_members:
        return None
    # Fail-closed também aqui, para chamadores que não passam por
    # load_settings: só Visualização/Técnico são perfis padrão válidos.
    default_role = access.get("defaultRole", "viewer")
    return default_role if default_role in ("viewer", "technician") else "viewer"


def _ldap_server(ldap3, ldap_url, ca_certificate_path=""):
    parsed = urlparse(str(ldap_url or "").strip())
    if (parsed.scheme.lower() not in ("ldap", "ldaps") or not parsed.hostname or parsed.username or parsed.password
            or parsed.path not in ("", "/") or parsed.query or parsed.fragment):
        raise AuthenticationError("Informe um endereço LDAP válido, como ldap://controlador.empresa.local:389.")
    encrypted = parsed.scheme.lower() == "ldaps"
    try:
        port = parsed.port or (636 if encrypted else 389)
    except ValueError as exc:
        raise AuthenticationError("A porta do servidor LDAP é inválida.") from exc
    if not 1 <= port <= 65535:
        raise AuthenticationError("A porta do servidor LDAP é inválida.")
    options = {"port": port, "use_ssl": encrypted, "connect_timeout": 5, "get_info": ldap3.NONE}
    if encrypted:
        ca_certificate = str(ca_certificate_path or "").strip() or None
        options["tls"] = ldap3.Tls(validate=ssl.CERT_REQUIRED, version=ssl.PROTOCOL_TLS_CLIENT,
                                   valid_names=[parsed.hostname], ca_certs_file=ca_certificate)
    return ldap3.Server(parsed.hostname, **options), encrypted


def authenticate_ldap(username, password, access):
    """Autentica pelo diretório e aplica allowlist/perfil configuráveis."""
    username = str(username or "").strip()
    password = str(password or "")
    ldap_url = str(access.get("ldapsUrl") or "").strip()
    base_dn = str(access.get("baseDn") or "").strip()
    if not ldap_url or not base_dn or not password:
        raise AuthenticationError("Usuário ou senha inválidos.")
    if len(username) > 256 or len(password) > 1024 or any(ord(char) < 32 for char in username):
        raise AuthenticationError("Usuário ou senha inválidos.")

    try:
        import ldap3
        from ldap3.utils.conv import escape_filter_chars

        server, _encrypted = _ldap_server(ldap3, ldap_url, access.get("caCertificatePath"))
        bind_username = str(access.get("ldapBindUsername") or "").strip()
        bind_password = str(access.get("_ldapBindPassword") or "")
        if bool(bind_username) != bool(bind_password):
            raise AuthenticationError("Configure a conta de serviço e sua senha protegida nas configurações LDAP.")
        service_bound = bool(bind_username)
        bind_user = bind_username if service_bound else username.strip()
        bind_secret = bind_password if service_bound else password
        if not service_bound:
            if "\\" in bind_user:
                bind_user = bind_user.rsplit("\\", 1)[1]
            domain = str(access.get("userDomain") or "").strip().lstrip("@").strip()
            if domain and "@" not in bind_user:
                bind_user = f"{bind_user}@{domain}"
        connection = ldap3.Connection(server, user=bind_user, password=bind_secret, auto_bind=True,
                                      receive_timeout=8, read_only=True, raise_exceptions=True)
        try:
            search_username = username.strip().rsplit("\\", 1)[-1]
            query = str(access.get("authenticationQuery") or "sAMAccountName=").strip()
            if not re.fullmatch(r"[A-Za-z][A-Za-z0-9-]*=", query):
                raise AuthenticationError("Atributo de usuário LDAP inválido.")
            username_attribute = query[:-1]
            user_filter = str(access.get("userFilter") or "(objectClass=person)").strip()
            if user_filter.startswith(("&", "|", "!")):
                user_filter = f"({user_filter})"
            if not user_filter.startswith("(") or not user_filter.endswith(")") or len(user_filter) > 512:
                raise AuthenticationError("Filtro de usuários LDAP inválido.")
            if username_attribute.casefold() == "samaccountname" and "@" in search_username:
                search_username, _, _ = search_username.partition("@")
                search_filter = f"({username_attribute}={escape_filter_chars(search_username)})"
            else:
                search_filter = f"({username_attribute}={escape_filter_chars(search_username)})"
            connection.search(base_dn,
                              f"(&{user_filter}{search_filter})",
                              search_scope=ldap3.SUBTREE,
                              attributes=[access.get("displayNameAttribute") or "displayName",
                                          access.get("emailAttribute") or "mail",
                                          "userPrincipalName", "sAMAccountName"])
            if len(connection.entries) != 1:
                raise AuthenticationError("Usuário ou senha inválidos.")
            entry = connection.entries[0]
            if service_bound:
                # Snipe-style flow: service account searches; the located user's DN
                # is then bound with the password supplied at login.
                user_connection = ldap3.Connection(server, user=str(entry.entry_dn), password=password,
                                                   auto_bind=True, receive_timeout=8, read_only=True,
                                                   raise_exceptions=True)
                user_connection.unbind()
            user_ids = [username, str(entry.entry_dn)]
            for attribute in ("userPrincipalName", "sAMAccountName"):
                if attribute in entry:
                    value = str(entry[attribute].value or "").strip()
                    if value:
                        user_ids.append(value)
            role = _ldap_role_for_memberships(access, user_ids)
            if role is None:
                raise AuthenticationError("Usuário ou senha inválidos.")
            display_attribute = str(access.get("displayNameAttribute") or "displayName")
            email_attribute = str(access.get("emailAttribute") or "mail")
            display_name = str(entry[display_attribute].value or "").strip() if display_attribute in entry else ""
            identity = (str(entry.userPrincipalName.value or "").strip()
                        if "userPrincipalName" in entry else username.strip())
            result = {"username": identity or username.strip(), "displayName": display_name or identity,
                      "role": role, "provider": "ldap", "_authorizationIds": user_ids}
            if email_attribute in entry:
                result["email"] = str(entry[email_attribute].value or "").strip()
            return result
        finally:
            connection.unbind()
    except AuthenticationError:
        raise
    except Exception as exc:
        # Não registrar nome/senha, mensagens de bind ou dados retornados pelo diretório.
        raise AuthenticationError("Não foi possível validar a conta no Active Directory.") from exc


def test_ldap_connection(access, bind_password, sample_username=""):
    """Testa TLS/bind da conta de serviço e uma busca opcional, sem validar perfil."""
    ldap_url = str(access.get("ldapsUrl") or "").strip()
    base_dn = str(access.get("baseDn") or "").strip()
    bind_username = str(access.get("ldapBindUsername") or "").strip()
    if not ldap_url or not base_dn or bool(bind_username) != bool(bind_password):
        raise AuthenticationError("Informe servidor e DN base. Para bind autenticado, preencha usuário e senha da conta de serviço.")
    try:
        import ldap3
        from ldap3.utils.conv import escape_filter_chars
        server, encrypted = _ldap_server(ldap3, ldap_url, access.get("caCertificatePath"))
        connection_options = {"auto_bind": True, "receive_timeout": 8, "read_only": True, "raise_exceptions": True}
        if bind_username:
            connection_options.update(user=bind_username, password=bind_password)
        connection = ldap3.Connection(server, **connection_options)
        try:
            found = None
            if sample_username:
                query = str(access.get("authenticationQuery") or "sAMAccountName=")
                attribute = query[:-1]
                if not re.fullmatch(r"[A-Za-z][A-Za-z0-9-]*", attribute):
                    raise AuthenticationError("A consulta de autenticação está inválida.")
                user = str(sample_username).strip().rsplit("\\", 1)[-1]
                if attribute.casefold() == "samaccountname" and "@" in user:
                    user = user.partition("@")[0]
                filter_text = str(access.get("userFilter") or "(objectClass=person)").strip()
                if filter_text.startswith(("&", "|", "!")):
                    filter_text = f"({filter_text})"
                connection.search(base_dn, f"(&{filter_text}({attribute}={escape_filter_chars(user)}))",
                                  search_scope=ldap3.SUBTREE, attributes=["distinguishedName"])
                found = len(connection.entries)
            return {"tested": True, "bound": True, "encrypted": encrypted,
                    "anonymous": not bool(bind_username), "sampleFound": found}
        finally:
            connection.unbind()
    except AuthenticationError:
        raise
    except Exception as exc:
        raise AuthenticationError("Não foi possível conectar ou pesquisar no diretório. Confira endereço/porta, certificado se usar LDAPS, conta de serviço, DN base e filtro.") from exc


class AuthenticationManager:
    def __init__(self, root):
        self.users_path = os.path.join(root, "config", "local_users.json")
        self._lock = threading.RLock()
        self._sessions = {}
        self._failures = defaultdict(deque)

    def _read_users(self):
        try:
            with open(self.users_path, "r", encoding="utf-8") as source:
                users = json.load(source)
        except FileNotFoundError:
            return []
        if not isinstance(users, list) or any(not isinstance(user, dict) for user in users):
            raise RuntimeError("O arquivo local de usuários está inválido; autenticação negada.")
        return users

    def local_admin_exists(self):
        with self._lock:
            return any(user.get("role") == "admin" and user.get("provider") == "local" and user.get("enabled", True)
                       for user in self._read_users())

    def create_initial_admin(self, username, password):
        username = _validate_local_username(username)
        password = str(password or "")
        if len(password) < 14 or len(password) > 1024:
            raise AuthenticationError("A senha do administrador deve ter entre 14 e 1024 caracteres.")
        with self._lock:
            users = self._read_users()
            if any(user.get("role") == "admin" and user.get("provider") == "local" and user.get("enabled", True)
                   for user in users):
                raise AuthenticationError("O administrador local já foi configurado.")
            if any(_username_key(user.get("username")) == _username_key(username) for user in users):
                raise AuthenticationError("Esse nome de usuário já está em uso.")
            users.append({"username": username, "provider": "local", "role": "admin", "enabled": True,
                          **_password_record(password)})
            _write_json_atomic(self.users_path, users)
        return {"username": username, "displayName": username, "role": "admin", "provider": "local"}

    def _check_rate_limit(self, remote_ip):
        now = time.monotonic()
        with self._lock:
            attempts = self._failures[remote_ip]
            while attempts and now - attempts[0] >= LOGIN_WINDOW_SECONDS:
                attempts.popleft()
            return len(attempts) >= LOGIN_MAX_FAILURES

    def _record_failure(self, remote_ip):
        now = time.monotonic()
        with self._lock:
            attempts = self._failures[remote_ip]
            while attempts and now - attempts[0] >= LOGIN_WINDOW_SECONDS:
                attempts.popleft()
            attempts.append(now)

    def authenticate(self, provider, username, password, remote_ip, access):
        username = str(username or "").strip()
        password = str(password or "")
        if self._check_rate_limit(remote_ip):
            raise AuthenticationError("Muitas tentativas. Aguarde 15 minutos antes de tentar novamente.")
        if len(username) > 256 or len(password) > 1024:
            self._record_failure(remote_ip)
            raise AuthenticationError("Usuário ou senha inválidos.")
        user = None
        if provider == "local":
            with self._lock:
                user = next((candidate for candidate in self._read_users()
                             if candidate.get("provider") == "local" and candidate.get("enabled", True)
                             and _username_key(candidate.get("username")) == _username_key(username)), None)
            if user and password and _verify_password(password, user):
                role = user.get("role")
                if role != "admin":
                    self._record_failure(remote_ip)
                    raise AuthenticationError("Usuário ou senha inválidos.")
                identity = {"username": user["username"], "displayName": user["username"],
                            "role": role, "provider": "local"}
            else:
                if not user and password:
                    _verify_password(password, _DUMMY_PASSWORD_USER)
                self._record_failure(remote_ip)
                raise AuthenticationError("Usuário ou senha inválidos.")
        elif provider == "ldap":
            if not access.get("ldapEnabled"):
                self._record_failure(remote_ip)
                raise AuthenticationError("O login LDAP está desativado.")
            try:
                identity = authenticate_ldap(username, password, access)
            except AuthenticationError:
                self._record_failure(remote_ip)
                raise
        else:
            raise AuthenticationError("Selecione um método de login válido.")
        with self._lock:
            self._failures.pop(remote_ip, None)
        return self.create_session(identity)

    def create_session(self, identity):
        now = time.monotonic()
        token = secrets.token_urlsafe(32)
        with self._lock:
            if len(self._sessions) >= 2048:
                expired = [key for key, item in self._sessions.items()
                           if now - item["lastActivity"] >= IDLE_SESSION_SECONDS
                           or now - item["created"] >= ABSOLUTE_SESSION_SECONDS]
                for key in expired:
                    self._sessions.pop(key, None)
            if len(self._sessions) >= 2048:
                raise AuthenticationError("O limite de sessões simultâneas foi atingido. Tente novamente mais tarde.")
            self._sessions[token] = {**identity, "created": now, "lastActivity": now}
        return token

    def get_session(self, token):
        if not token:
            return None
        now = time.monotonic()
        with self._lock:
            session = self._sessions.get(token)
            if not session:
                return None
            if now - session["lastActivity"] >= IDLE_SESSION_SECONDS or now - session["created"] >= ABSOLUTE_SESSION_SECONDS:
                self._sessions.pop(token, None)
                return None
            session["lastActivity"] = now
            return {key: session[key] for key in ("username", "displayName", "role", "provider")}

    def refresh_ldap_session(self, token, access):
        """Reavalia o perfil LDAP com as listas atuais antes de autorizar a requisição."""
        now = time.monotonic()
        with self._lock:
            session = self._sessions.get(token)
            if not session:
                return None
            if now - session["lastActivity"] >= IDLE_SESSION_SECONDS or now - session["created"] >= ABSOLUTE_SESSION_SECONDS:
                self._sessions.pop(token, None)
                return None
            if session.get("provider") != "ldap":
                return {key: session[key] for key in ("username", "displayName", "role", "provider")}
            if not access.get("ldapEnabled"):
                self._sessions.pop(token, None)
                return None
            identifiers = session.get("_authorizationIds") or [session.get("username", "")]
            role = _ldap_role_for_memberships(access, identifiers)
            if role is None:
                self._sessions.pop(token, None)
                return None
            session["role"] = role
            session["lastActivity"] = now
            return {key: session[key] for key in ("username", "displayName", "role", "provider")}

    def revoke_session(self, token):
        with self._lock:
            self._sessions.pop(token, None)

