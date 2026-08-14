"""
Regenerate cert.pem + key.pem with correct SANs so mobile browsers accept it.
Fixes:
  - IP addresses must be IP Address SANs, not DNS SANs
  - Adds all local LAN IPs so the phone can connect by IP
Run with: python scripts/gen_cert.py
"""
import datetime
import ipaddress
import os
import shutil
import socket

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.backends import default_backend
from cryptography.x509.oid import NameOID

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.normpath(os.path.join(SCRIPT_DIR, "..", "data", "security"))
CERT_PATH = os.path.join(DATA_DIR, "cert.pem")
KEY_PATH = os.path.join(DATA_DIR, "key.pem")
DESKTOP_CRT_PATH = os.path.join(os.path.expanduser("~"), "Desktop", "anora-cert.crt")


def _discover_local_ips():
    """Return all local IPv4 addresses (excluding link-local) for SAN inclusion."""
    ips = {"127.0.0.1"}
    # Primary outbound adapter (LAN IP the OS routes through)
    try:
        _s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        _s.connect(("8.8.8.8", 80))
        ips.add(_s.getsockname()[0])
        _s.close()
    except Exception:
        pass
    # All IPs the hostname resolves to
    try:
        for _info in socket.getaddrinfo(socket.gethostname(), None):
            addr = _info[4][0]
            if ":" not in addr and not addr.startswith("169.254."):
                ips.add(addr)
    except Exception:
        pass
    return sorted(ips)


LAN_IPS = _discover_local_ips()
hostname = socket.gethostname()

# --- Generate 2048-bit RSA key ---
key = rsa.generate_private_key(
    public_exponent=65537,
    key_size=2048,
    backend=default_backend(),
)

# --- Build Subject / Issuer ---
name = x509.Name([
    x509.NameAttribute(NameOID.COUNTRY_NAME, "US"),
    x509.NameAttribute(NameOID.STATE_OR_PROVINCE_NAME, "Local"),
    x509.NameAttribute(NameOID.LOCALITY_NAME, "Local"),
    x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Anora"),
    x509.NameAttribute(NameOID.COMMON_NAME, hostname),
])

now = datetime.datetime.now(datetime.timezone.utc)

# --- Build SAN: DNS names + proper IPv4 entries ---
san_entries = [
    x509.DNSName(hostname),
    x509.DNSName("localhost"),
]
for ip_str in LAN_IPS:
    san_entries.append(x509.IPAddress(ipaddress.IPv4Address(ip_str)))

cert = (
    x509.CertificateBuilder()
    .subject_name(name)
    .issuer_name(name)
    .public_key(key.public_key())
    .serial_number(x509.random_serial_number())
    .not_valid_before(now)
    .not_valid_after(now + datetime.timedelta(days=825))  # ~2 years, iOS limit
    .add_extension(x509.SubjectAlternativeName(san_entries), critical=False)
    .add_extension(
        x509.BasicConstraints(ca=True, path_length=None), critical=True
    )
    .sign(key, hashes.SHA256(), default_backend())
)

# --- Write key ---
with open(KEY_PATH, "wb") as f:
    f.write(key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.TraditionalOpenSSL,
        encryption_algorithm=serialization.NoEncryption(),
    ))

# --- Write cert ---
with open(CERT_PATH, "wb") as f:
    f.write(cert.public_bytes(serialization.Encoding.PEM))

desktop_export_ok = False
try:
    shutil.copyfile(CERT_PATH, DESKTOP_CRT_PATH)
    desktop_export_ok = True
except Exception:
    desktop_export_ok = False

print(f"[OK] New cert written to {CERT_PATH}")
print(f"[OK] New key written to  {KEY_PATH}")
print(f"     Valid until : {cert.not_valid_after_utc}")
print(f"     DNS SANs    : {hostname}, localhost")
print(f"     IP SANs     : {', '.join(LAN_IPS)}")
if desktop_export_ok:
    print(f"[OK] Desktop export: {DESKTOP_CRT_PATH}")
else:
    print("[WARN] Could not copy Desktop .crt export automatically.")
print()
print("Next steps:")
print("  1. Restart Anora with ./scripts/start-anora.sh")
for _ip in LAN_IPS:
    if not _ip.startswith("127."):
        print(f"  2. On your phone, open https://{_ip}:8787")
print("     The browser will warn about an untrusted cert.")
print("  3. To silence the warning permanently, email/AirDrop cert.pem to your")
print("     phone and install it as a trusted root (Settings > General > VPN &")
print("     Device Management on iOS, or Settings > Security > Install certificate")
print("     on Android), then enable full trust under Certificate Trust Settings.")
