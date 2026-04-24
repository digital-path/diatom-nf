from rq import Worker

from app.core.logging import logger

from .queue import domain_queue, redis_conn

if __name__ == "__main__":
    worker = Worker([domain_queue], connection=redis_conn)
    logger.info("Starting worker...")
    worker.work()



