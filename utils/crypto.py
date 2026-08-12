import hashlib
import hmac

def hash_token(token: str, salt: str = "secret_salt") -> str:
    """Return a hashed version of the token"""
    return hmac.new(salt.encode(), token.encode(), hashlib.sha256).hexdigest()

def verify_hashed_token(token: str, hashed: str, salt: str = "secret_salt") -> bool:
    """Verify that a token matches its hash"""
    return hash_token(token, salt) == hashed
