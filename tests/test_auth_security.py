import time

from src.security import (
    SlidingWindowRateLimiter,
    hash_password,
    needs_rehash,
    sign_token,
    verify_password,
    verify_token,
)

SECRET = "test-secret"


def test_roundtrip_and_wrong_password():
    stored = hash_password("hunter22")
    assert verify_password("hunter22", stored)
    assert not verify_password("hunter23", stored)


def test_legacy_hash_still_verifies_and_flags_rehash():
    import hashlib
    salt = "abc123"
    digest = hashlib.pbkdf2_hmac("sha256", b"hunter22", salt.encode(), 120_000).hex()
    legacy = f"{salt}${digest}"
    assert verify_password("hunter22", legacy)
    assert needs_rehash(legacy)
    assert not needs_rehash(hash_password("hunter22"))


def test_token_expiry():
    token = sign_token("usr_1", SECRET, ttl=1)
    assert verify_token(token, SECRET) == "usr_1"
    time.sleep(1.1)
    assert verify_token(token, SECRET) is None


def test_token_tamper_rejected():
    token = sign_token("usr_1", SECRET)
    assert verify_token(token, "other-secret") is None
    assert verify_token("usr_2" + token[5:], SECRET) is None


def test_rate_limiter_blocks_then_evicts():
    rl = SlidingWindowRateLimiter(max_requests=2, window_seconds=1)
    assert rl.allow("k")[0]
    assert rl.allow("k")[0]
    blocked, retry = rl.allow("k")
    assert not blocked and retry >= 1
    time.sleep(1.1)
    assert rl.allow("k")[0]
