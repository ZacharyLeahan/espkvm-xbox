#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Provision a rig TLS identity and update one paired Xbox S3 over Wi-Fi."""
import argparse
from datetime import datetime, timezone
import http.client
import ipaddress
import json
import os
from pathlib import Path
import re
import socket
import ssl
import tempfile
import time

SERVER_NAME = "xbox-s3.local"


def init_identity(dest):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

    if dest.exists():
        raise ValueError("Identity directory already exists")
    dest.parent.mkdir(parents=True, exist_ok=True)
    ca_key = ec.generate_private_key(ec.SECP256R1())

    def subject(name):
        return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])

    ca_name = subject("Xbox S3 rig updater CA")

    def certificate(name, key, usage=None):
        b = (x509.CertificateBuilder().subject_name(subject(name)).issuer_name(ca_name)
             .public_key(key.public_key()).serial_number(x509.random_serial_number())
             .not_valid_before(datetime(1970, 1, 1, tzinfo=timezone.utc))
             .not_valid_after(datetime(2049, 12, 31, tzinfo=timezone.utc))
             .add_extension(x509.BasicConstraints(ca=usage is None,
                            path_length=0 if usage is None else None), critical=True)
             .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), False)
             .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), False)
             .add_extension(x509.KeyUsage(digital_signature=True, content_commitment=False,
                            key_encipherment=False, data_encipherment=False, key_agreement=False,
                            key_cert_sign=usage is None, crl_sign=usage is None,
                            encipher_only=False, decipher_only=False), True))
        if usage:
            b = b.add_extension(x509.ExtendedKeyUsage([usage]), False)
        if usage == ExtendedKeyUsageOID.SERVER_AUTH:
            b = b.add_extension(x509.SubjectAlternativeName([x509.DNSName(SERVER_NAME)]), False)
        return b.sign(ca_key, hashes.SHA256()).public_bytes(serialization.Encoding.PEM)

    # Generate everything before publishing the directory. Never replace a rig identity.
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        folder = Path(tmp) / "identity"
        folder.mkdir(mode=0o700)
        (folder/"ca.pem").write_bytes(certificate("Xbox S3 rig updater CA", ca_key))
        for role, name, usage in [("server", SERVER_NAME, ExtendedKeyUsageOID.SERVER_AUTH),
                                  ("client", "Xbox updater", ExtendedKeyUsageOID.CLIENT_AUTH)]:
            key = ec.generate_private_key(ec.SECP256R1())
            (folder/f"{role}.pem").write_bytes(certificate(name, key, usage))
            path = folder/f"{role}-key.pem"
            with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_BINARY", 0), 0o600), "wb") as f:
                f.write(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                          serialization.NoEncryption()))
        folder.rename(dest)
    print(f"Created private rig identity at {dest}")


class Receiver(http.client.HTTPSConnection):
    def connect(self):
        self.sock = self._context.wrap_socket(socket.create_connection((self.host, self.port), self.timeout),
                                              server_hostname=SERVER_NAME)


def update(args):
    ctx = ssl.create_default_context(cafile=str(args.identity/"ca.pem"))
    ctx.load_cert_chain(str(args.identity/"client.pem"), str(args.identity/"client-key.pem"))
    mac = args.mac.lower()
    if not re.fullmatch(r"(?:[0-9a-f]{2}:){5}[0-9a-f]{2}", mac):
        raise ValueError("Expected the paired station MAC")

    def request(method, path, body=None, headers=None, timeout=5):
        c = Receiver(str(args.ip), context=ctx, timeout=timeout)
        try:
            c.request(method, path, body=body, headers={"X-S3-MAC": mac, **(headers or {})})
            r = c.getresponse()
            data = r.read(1024)
            if not 200 <= r.status < 300:
                raise ValueError(f"HTTP {r.status}: {data.decode(errors='replace')}")
            return data
        finally:
            c.close()

    def status():
        s = json.loads(request("GET", "/ota"))
        if s["mac"].lower() != mac:
            raise ValueError("Receiver identity mismatch; check the player mapping")
        return s

    before = status()
    print("Running:", before, flush=True)
    if not args.image:
        return
    image = args.image.read_bytes()
    if (len(image) < 288 or image[0] != 0xe9 or image[0x50:0x70].rstrip(b'\0') != b'xbox_s3_dongle_ota'
            or any((args.identity/pem).read_bytes().replace(b'\r\n', b'\n') not in image.replace(b'\r\n', b'\n')
                   for pem in ("ca.pem", "server.pem"))):
        raise ValueError("Expected this rig's OTA-enabled S3 application binary")
    elf = image[0xb0:0xd0].hex()

    def confirm(s):
        result = json.loads(request("POST", "/ota/confirm", b"",
                                    {"X-S3-ELF": elf, "X-S3-Slot": s["slot"]}))
        if result["pending"] or result["elf"] != elf or result["slot"] != s["slot"]:
            raise ValueError("Confirmation did not match the new image")
        print("Confirmed over Wi-Fi:", result)

    if before["pending"]:
        if before["elf"] != elf:
            raise ValueError("Another image is awaiting confirmation")
        confirm(before)
        return
    if before["elf"] == elf and not args.reinstall:
        print("Already running this image")
        return
    target = "ota_1" if before["slot"] == "ota_0" else "ota_0"
    try:
        reply = request("POST", "/ota", image, {"Content-Type":"application/octet-stream"}, 95)
        if reply.decode() != target:
            raise ValueError("Unexpected destination slot")
    except (OSError, http.client.HTTPException) as exc:
        print(f"Upload response interrupted ({exc}); checking the receiver", flush=True)
    deadline = time.monotonic() + 85
    while time.monotonic() < deadline:
        time.sleep(1)
        try:
            s = status()
            if s["elf"] == elf and s["slot"] == target:
                confirm(s)
                return
        except (OSError, http.client.HTTPException):
            continue
    raise ValueError("New image not confirmed; an unconfirmed trial will roll back")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--identity", type=Path, required=True)
    sub = p.add_subparsers(dest="action", required=True)
    sub.add_parser("init")
    run = sub.add_parser("update")
    run.add_argument("ip", type=ipaddress.IPv4Address)
    run.add_argument("mac")
    run.add_argument("image", type=Path, nargs="?", help="omit for read-only status")
    run.add_argument("--reinstall", action="store_true", help="exercise an update to the same image")
    args = p.parse_args()
    if args.action == "init":
        init_identity(args.identity)
    else:
        update(args)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, http.client.HTTPException) as exc:
        raise SystemExit(str(exc))
