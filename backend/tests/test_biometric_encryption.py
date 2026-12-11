"""
Face/voice templates are encrypted at rest; the app still sees plain lists.
Uses an in-memory SQLite database, never the real one.
"""
import json

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import Column, Integer, MetaData, Table, create_engine, insert, select, text

from app.config import settings
from app.core import field_crypto as FC

FACE = [0.123456, -0.5, 0.75] + [0.01] * 125


@pytest.fixture(autouse=True)
def fresh_keys(monkeypatch):
    monkeypatch.setattr(settings, "BIOMETRIC_ENCRYPTION_KEYS", Fernet.generate_key().decode())
    FC.reset_for_tests()
    yield
    FC.reset_for_tests()


def test_round_trip():
    enc = FC.encrypt_value(FACE)
    assert FC.is_encrypted(enc)
    assert "0.123456" not in json.dumps(enc)          # no plaintext numbers stored
    assert FC.decrypt_value(enc) == FACE


def test_none_and_legacy_plain_values_pass_through():
    assert FC.encrypt_value(None) is None
    assert FC.decrypt_value(None) is None
    assert FC.decrypt_value(FACE) == FACE              # row saved before encryption existed


def test_encrypting_twice_does_not_double_wrap():
    enc = FC.encrypt_value(FACE)
    assert FC.encrypt_value(enc) is enc


def test_tampered_ciphertext_is_rejected():
    enc = FC.encrypt_value(FACE)
    enc["ct"] = enc["ct"][:-4] + ("AAAA" if not enc["ct"].endswith("AAAA") else "BBBB")
    with pytest.raises(Exception):
        FC.decrypt_value(enc)


def test_key_rotation_reads_old_data(monkeypatch):
    old_key = settings.BIOMETRIC_ENCRYPTION_KEYS
    old = FC.encrypt_value(FACE)
    new_key = Fernet.generate_key().decode()
    monkeypatch.setattr(settings, "BIOMETRIC_ENCRYPTION_KEYS", f"{new_key},{old_key}")
    FC.reset_for_tests()
    assert FC.decrypt_value(old) == FACE               # old key still decrypts
    monkeypatch.setattr(settings, "BIOMETRIC_ENCRYPTION_KEYS", new_key)
    FC.reset_for_tests()
    with pytest.raises(Exception):
        FC.decrypt_value(old)                          # after dropping the old key it can't


def test_development_key_is_derived_when_none_is_set(monkeypatch):
    monkeypatch.setattr(settings, "BIOMETRIC_ENCRYPTION_KEYS", "")
    FC.reset_for_tests()
    assert "derived" in FC.status()
    assert FC.decrypt_value(FC.encrypt_value(FACE)) == FACE


def test_column_type_stores_ciphertext_and_returns_lists():
    engine = create_engine("sqlite://")
    meta = MetaData()
    t = Table("t", meta, Column("id", Integer, primary_key=True), Column("emb", FC.EncryptedJSON))
    meta.create_all(engine)
    with engine.begin() as conn:
        conn.execute(insert(t).values(id=1, emb=FACE))
        conn.execute(insert(t).values(id=2, emb=None))
        conn.execute(text("INSERT INTO t (id, emb) VALUES (3, :v)"), {"v": json.dumps(FACE)})   # legacy row
        raw = conn.execute(text("SELECT emb FROM t WHERE id = 1")).scalar()
        assert "0.123456" not in raw and FC.MARKER in raw
        rows = dict(conn.execute(select(t.c.id, t.c.emb)).all())
    assert rows[1] == FACE and rows[2] is None and rows[3] == FACE


def test_models_use_the_encrypted_type():
    from app.models.biometric import BiometricProfile
    from app.models.research import BiometricProbe
    from app.models.user import User
    for col in (User.face_embedding, User.voice_embedding, BiometricProfile.face_embedding,
                BiometricProfile.voice_embedding, BiometricProbe.embedding):
        assert isinstance(col.property.columns[0].type, FC.EncryptedJSON), col
