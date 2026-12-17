"""Chiffrement des secrets au repos (graines TOTP, clés de signature) en AES-256-GCM.

L'AAD lie chaque secret à son enregistrement : un secret copié d'une ligne à une autre en base ne se déchiffre pas.
Repris du moteur NORN (Bleuet).
"""
import base64
import binascii
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM


class DecryptError(ValueError):
    """Secret illisible : format inconnu, clé maître changée, AAD différente (secret recopié d'une autre ligne)."""


class SecretBox:
    PREFIX = "v1:"

    def __init__(self, key_b64: str | None):
        if not key_b64:
            raise RuntimeError("Clé maître absente : fournissez le secret Docker scope_master_key")
        try:
            key = base64.b64decode(key_b64, validate=True)
        except binascii.Error as e:
            raise RuntimeError("La clé maître doit être encodée en base64") from e
        if len(key) != 32:
            raise RuntimeError("La clé maître doit faire 32 octets encodés en base64")
        self._aes = AESGCM(key)

    def encrypt(self, plaintext: str, aad: str) -> str:
        nonce = os.urandom(12)
        ct = self._aes.encrypt(nonce, plaintext.encode(), aad.encode())
        return self.PREFIX + base64.b64encode(nonce + ct).decode()

    def decrypt(self, token: str, aad: str) -> str:
        if not isinstance(token, str) or not token.startswith(self.PREFIX):
            raise DecryptError("Format de secret inconnu")
        try:
            raw = base64.b64decode(token[len(self.PREFIX):], validate=True)
            return self._aes.decrypt(raw[:12], raw[12:], aad.encode()).decode()
        except (InvalidTag, ValueError, TypeError, binascii.Error, UnicodeDecodeError) as e:
            raise DecryptError("Secret illisible") from e


_box: SecretBox | None = None


def box() -> SecretBox:
    global _box
    if _box is None:
        from app.core.config import settings
        _box = SecretBox(settings.master_key_b64)
    return _box


def reset() -> None:
    """Oublie la clé chargée (tests, rotation)."""
    global _box
    _box = None


# Secrets chiffrés : à tenir à jour pour la rotation de la clé maître. Colonnes (table, colonne, préfixe d'AAD « <préfixe>:<id> ») ;
# réglages (clé de la table settings, AAD fixe).
SECRET_COLUMNS = [("users", "totp_secret", "totp"), ("contrat_documents", "cle_enc", "doc")]
SECRET_SETTINGS = [("bleuet.key_enc", "bleuet:key")]
