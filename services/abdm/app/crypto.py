"""
ABDM Integration Service — Cryptography Module

Implements the official ABDM (Ayushman Bharat Digital Mission) encryption specification:
- Key Agreement: Elliptic Curve Diffie-Hellman (ECDH) over Curve25519 (X25519)
- Key Derivation: HKDF-SHA256
- Symmetric Encryption: AES-GCM 256-bit with 128-bit authentication tag and 12-byte IV/Nonce
"""

import os
import base64
import hashlib
from typing import Tuple, Dict, Any

from cryptography.fernet import Fernet
from cryptography.hazmat.primitives.asymmetric import x25519
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    PublicFormat,
    PrivateFormat,
    NoEncryption,
)

from shared.ccip_shared.logging import get_logger

logger = get_logger(__name__)


class ABDMCrypto:
    """
    Handles key generation, ECDH key exchange, and AES-GCM encryption/decryption
    for health data exchange under ABDM M3 specifications.
    """

    @staticmethod
    def generate_key_pair() -> Tuple[str, str]:
        """
        Generates an X25519 private/public key pair.
        Returns:
            Tuple of (base64_private_key, base64_public_key)
        """
        private_key = x25519.X25519PrivateKey.generate()
        public_key = private_key.public_key()

        priv_bytes = private_key.private_bytes(
            encoding=Encoding.Raw,
            format=PrivateFormat.Raw,
            encryption_algorithm=NoEncryption(),
        )
        pub_bytes = public_key.public_bytes(
            encoding=Encoding.Raw,
            format=PublicFormat.Raw,
        )

        return (
            base64.b64encode(priv_bytes).decode("utf-8"),
            base64.b64encode(pub_bytes).decode("utf-8"),
        )

    @staticmethod
    def derive_shared_key(
        our_private_key_b64: str,
        their_public_key_b64: str,
        nonce_bytes: bytes,
    ) -> bytes:
        """
        Performs ECDH key agreement and derives an AES-GCM 256-bit key via HKDF.
        """
        our_priv_bytes = base64.b64decode(our_private_key_b64)
        their_pub_bytes = base64.b64decode(their_public_key_b64)

        our_private_key = x25519.X25519PrivateKey.from_private_bytes(our_priv_bytes)
        their_public_key = x25519.X25519PublicKey.from_public_bytes(their_pub_bytes)

        shared_secret = our_private_key.exchange(their_public_key)

        # HKDF-SHA256 to derive 32-byte (256-bit) AES key
        hkdf = HKDF(
            algorithm=hashes.SHA256(),
            length=32,
            salt=nonce_bytes,
            info=b"ABDM-HEALTH-DATA-TRANSFER",
        )
        aes_key = hkdf.derive(shared_secret)
        return aes_key

    @classmethod
    def encrypt_health_data(
        cls,
        data_str: str,
        sender_private_key_b64: str,
        recipient_public_key_b64: str,
    ) -> Dict[str, str]:
        """
        Encrypts FHIR clinical data string using ABDM AES-GCM specification.
        Returns:
            dict containing:
            - encrypted_data (base64)
            - nonce (base64)
            - iv (base64)
        """
        # Generate random 32-byte salt/nonce for HKDF and 12-byte IV for GCM
        nonce_bytes = os.urandom(32)
        iv_bytes = os.urandom(12)

        aes_key = cls.derive_shared_key(
            sender_private_key_b64, recipient_public_key_b64, nonce_bytes
        )

        aesgcm = AESGCM(aes_key)
        encrypted_bytes = aesgcm.encrypt(iv_bytes, data_str.encode("utf-8"), None)

        return {
            "encrypted_data": base64.b64encode(encrypted_bytes).decode("utf-8"),
            "nonce": base64.b64encode(nonce_bytes).decode("utf-8"),
            "iv": base64.b64encode(iv_bytes).decode("utf-8"),
        }

    @classmethod
    def decrypt_health_data(
        cls,
        encrypted_data_b64: str,
        nonce_b64: str,
        iv_b64: str,
        recipient_private_key_b64: str,
        sender_public_key_b64: str,
    ) -> str:
        """
        Decrypts ABDM health data payload back to raw FHIR / JSON text.
        """
        encrypted_bytes = base64.b64decode(encrypted_data_b64)
        nonce_bytes = base64.b64decode(nonce_b64)
        iv_bytes = base64.b64decode(iv_b64)

        aes_key = cls.derive_shared_key(
            recipient_private_key_b64, sender_public_key_b64, nonce_bytes
        )

        aesgcm = AESGCM(aes_key)
        decrypted_bytes = aesgcm.decrypt(iv_bytes, encrypted_bytes, None)
        return decrypted_bytes.decode("utf-8")

    @staticmethod
    def _derive_fernet_key(secret: str) -> bytes:
        """Derive a URL-safe base64 32-byte Fernet key from an arbitrary secret."""
        digest = hashlib.sha256(secret.encode("utf-8")).digest()
        return base64.urlsafe_b64encode(digest)

    @classmethod
    def encrypt_private_key(cls, private_key_b64: str, secret: str) -> str:
        """Encrypt an ephemeral X25519 private key for safe storage at rest."""
        f = Fernet(cls._derive_fernet_key(secret))
        return f.encrypt(private_key_b64.encode("utf-8")).decode("utf-8")

    @classmethod
    def decrypt_private_key(cls, encrypted_private_key: str, secret: str) -> str:
        """Decrypt an ephemeral X25519 private key retrieved from storage."""
        f = Fernet(cls._derive_fernet_key(secret))
        return f.decrypt(encrypted_private_key.encode("utf-8")).decode("utf-8")

