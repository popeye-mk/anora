"""Inspect cert.pem for SAN entries, validity, and key pair health using stdlib only."""

import datetime
import ssl


CERT_PATH = "v:/jarvis/data/security/cert.pem"
KEY_PATH = "v:/jarvis/data/security/key.pem"


def main() -> None:
    try:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(CERT_PATH, KEY_PATH)
        print("[OK] cert.pem + key.pem load cleanly")
    except Exception as exc:
        print(f"[ERROR] load_cert_chain failed: {exc}")
        return

    try:
        cert = ssl._ssl._test_decode_cert(CERT_PATH)
    except Exception as exc:
        print(f"[ERROR] Could not decode certificate: {exc}")
        return

    subject = ", ".join("=".join(item) for group in cert.get("subject", []) for item in group)
    issuer = ", ".join("=".join(item) for group in cert.get("issuer", []) for item in group)
    not_before_raw = str(cert.get("notBefore", "")).strip()
    not_after_raw = str(cert.get("notAfter", "")).strip()

    print(f"Subject : {subject or 'unknown'}")
    print(f"Issuer  : {issuer or 'unknown'}")
    print(f"Valid   : {not_before_raw or 'unknown'}  ->  {not_after_raw or 'unknown'}")

    try:
        not_after = datetime.datetime.strptime(not_after_raw, "%b %d %H:%M:%S %Y %Z").replace(
            tzinfo=datetime.timezone.utc
        )
        expired = datetime.datetime.now(datetime.timezone.utc) > not_after
        print(f"Expired : {expired}")
    except Exception:
        print("Expired : unknown")

    san_entries = cert.get("subjectAltName", []) or []
    dns_names = [value for kind, value in san_entries if kind == "DNS"]
    ip_addrs = [value for kind, value in san_entries if kind == "IP Address"]
    print(f"SAN DNS : {dns_names}")
    print(f"SAN IPs : {ip_addrs}")
    if not san_entries:
        print("[WARN] No SubjectAlternativeName entries found; modern browsers will reject this certificate.")


if __name__ == "__main__":
    main()
