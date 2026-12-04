import logging
import os
import secrets

from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

# Load the signing key from ignored local/deployment configuration; never use a hardcoded fallback.
JWT_SECRET_KEY = os.getenv("JWT_SECRET_KEY", "").strip()
if not JWT_SECRET_KEY:
    JWT_SECRET_KEY = secrets.token_urlsafe(64)
    logger.warning(
        "JWT_SECRET_KEY is not configured; generated an ephemeral local key. "
        "Set JWT_SECRET_KEY in the ignored .env file to preserve tokens across restarts."
    )

# Keep the accepted algorithm fixed in code and use a short access-token lifetime.
JWT_ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 30
# Restrict browser origins to the configured local app hosts or deployment allowlist.
CORS_ORIGINS = tuple(
    origin.strip()
    for origin in os.getenv(
        "CORS_ORIGINS",
        "http://127.0.0.1:5173,http://localhost:5173",
    ).split(",")
    if origin.strip()
)