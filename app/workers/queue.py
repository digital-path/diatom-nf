from redis import Redis
from rq import Queue

from app.core.config import settings

redis_conn = Redis.from_url(str(settings.REDIS_DSN))
domain_queue = Queue("domain", connection=redis_conn)
