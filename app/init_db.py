"""One-shot bootstrap job:  python -m app.init_db   (run once before starting app servers)."""
from app.bootstrap import bootstrap
from app.config import get_settings
from app.database import make_engine
from app.redis_client import make_redis

if __name__ == "__main__":
    settings = get_settings()
    bootstrap(make_engine(settings.database_url), make_redis(settings.redis_url), settings)
    print("database ready")
