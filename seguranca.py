"""Criptografia e autenticacao das conexoes.

Todo o trafego passa por TLS. Como o certificado e gerado na hora por cada
computador (nao ha autoridade certificadora numa rede domestica), quem
garante que nao ha ninguem no meio do caminho e a propria senha: a prova
enviada por cada lado e calculada sobre a senha E a impressao digital do
certificado visto naquela conexao. Um intermediario apresentaria outro
certificado e a prova nao bateria.
"""

import datetime
import hashlib
import hmac
import os
import secrets
import ssl
import string
import tempfile
import threading
import time

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

# Sem caracteres faceis de confundir ao ditar a senha (0/o, 1/i/l).
PASSWORD_ALPHABET = "".join(
    c for c in string.ascii_lowercase + string.digits if c not in "0o1il"
)


def generate_password(length: int = 8) -> str:
    return "".join(secrets.choice(PASSWORD_ALPHABET) for _ in range(length))


def derive_key(password: str, salt: bytes) -> bytes:
    # scrypt e lento de proposito: encarece testar senhas em massa.
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=32)


def make_proof(key: bytes, role: str, nonce: str, cert_der: bytes) -> str:
    message = "|".join([role, nonce, hashlib.sha256(cert_der).hexdigest()])
    return hmac.new(key, message.encode("utf-8"), hashlib.sha256).hexdigest()


def proof_matches(expected: str, received) -> bool:
    return isinstance(received, str) and hmac.compare_digest(
        expected.encode("utf-8"), received.encode("utf-8")
    )


def create_server_context():
    """Retorna (contexto TLS, certificado em DER) com um certificado novo."""
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "AcessoRemoto")])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=3650))
        .sign(key, hashes.SHA256())
    )
    pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ) + cert.public_bytes(serialization.Encoding.PEM)

    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    # O canal de controle so recebe; sem isso sobrariam dados nao lidos no
    # cliente e o fechamento descartaria os ultimos eventos enviados.
    context.num_tickets = 0
    # O modulo ssl so carrega chaves a partir de arquivo.
    fd, path = tempfile.mkstemp(suffix=".pem")
    try:
        with os.fdopen(fd, "wb") as file:
            file.write(pem)
        context.load_cert_chain(path)
    finally:
        os.unlink(path)
    return context, cert.public_bytes(serialization.Encoding.DER)


def create_client_context() -> ssl.SSLContext:
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    # O certificado e conferido por make_proof, nao por uma autoridade.
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    return context


class AttemptLimiter:
    """Bloqueia por um tempo o endereco que errar a senha varias vezes."""

    def __init__(self, max_failures: int = 5, block_seconds: float = 60, clock=time.monotonic):
        self.max_failures = max_failures
        self.block_seconds = block_seconds
        self._clock = clock
        self._lock = threading.Lock()
        self._failures = {}  # ip -> (quantidade, instante da ultima)

    def try_acquire(self, ip: str) -> bool:
        """Reserva uma tentativa, ja contada como erro ate success() ser
        chamado; assim, tentativas simultaneas nao escapam do limite."""
        now = self._clock()
        with self._lock:
            self._failures = {
                k: v for k, v in self._failures.items() if now - v[1] < self.block_seconds
            }
            count, _ = self._failures.get(ip, (0, now))
            if count >= self.max_failures:
                return False
            self._failures[ip] = (count + 1, now)
            return True

    def success(self, ip: str) -> None:
        with self._lock:
            self._failures.pop(ip, None)
