from __future__ import annotations

import datetime as dt
import ipaddress
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

CA_COMMON_NAME = "VermintwitchDirector Root CA"
TWITCH_API_DNS = ["api.twitch.tv"]


def ensure_certificates(cert_dir: Path, force: bool = False) -> tuple[Path, Path, Path]:
    """Generate a single self-signed certificate for api.twitch.tv.

    Using a single self-signed cert installed directly into LocalMachine\\Root avoids
    Windows Schannel CERT_TRUST_REVOCATION_STATUS_UNKNOWN errors that occur on 2-tier
    CA->leaf chains without CRL/OCSP endpoints (matching trepz/vermintwitch behavior).
    Only ca.crt (public cert, no private key) goes to the game machine.
    """
    cert_dir.mkdir(parents=True, exist_ok=True)
    ca_crt_path = cert_dir / "ca.crt"
    server_crt_path = cert_dir / "server.pem"
    server_key_path = cert_dir / "server.key"

    if (
        not force
        and ca_crt_path.exists()
        and server_crt_path.exists()
        and server_key_path.exists()
    ):
        return ca_crt_path, server_crt_path, server_key_path

    now = dt.datetime.now(dt.timezone.utc)

    server_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = x509.Name(
        [
            x509.NameAttribute(NameOID.COMMON_NAME, CA_COMMON_NAME),
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "VermintwitchDirector"),
        ]
    )
    san_entries: list[x509.GeneralName] = [
        x509.DNSName(dns) for dns in TWITCH_API_DNS
    ]
    san_entries.append(x509.IPAddress(ipaddress.IPv4Address("127.0.0.1")))

    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(server_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(days=1))
        .not_valid_after(now + dt.timedelta(days=825))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(x509.SubjectAlternativeName(san_entries), critical=False)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                content_commitment=False,
                key_encipherment=True,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=True,
                crl_sign=False,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(
            x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]),
            critical=False,
        )
        .add_extension(
            x509.SubjectKeyIdentifier.from_public_key(server_key.public_key()),
            critical=False,
        )
        .sign(private_key=server_key, algorithm=hashes.SHA256())
    )

    cert_pem = cert.public_bytes(serialization.Encoding.PEM)
    ca_crt_path.write_bytes(cert_pem)
    server_crt_path.write_bytes(cert_pem)
    server_key_path.write_bytes(
        server_key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.TraditionalOpenSSL,
            encryption_algorithm=serialization.NoEncryption(),
        )
    )

    return ca_crt_path, server_crt_path, server_key_path


if __name__ == "__main__":
    base = Path(__file__).resolve().parent
    ca_crt, srv_crt, srv_key = ensure_certificates(base / "certs", force=True)
    print(f"Public cert: {ca_crt}")
    print(f"Server cert: {srv_crt}")
    print(f"Server key : {srv_key}")
