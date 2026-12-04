POLLER_SAMPLE_RATE: int = 10  # em segundos
POLLER_MAX_ATTEMPTS: int = 5  # Quantidade maxima de tentativas de processamento antes de o poller se auto-terminar
OLDER_THAN_SECONDS: int = (
    60 * 5
)  # Tempo em segundos para considerar um evento "stuck" (10 minutos)
POLLER_BACKOFF_SECONDS: int = (
    10  # Tempo de espera em segundos após um erro antes de tentar novamente
)
EMAIL_LISTENER_SAMPLE_RATE: int = 5  # em segundos
EMAIL_LISTENER_MAX_ATTEMPTS: int = 5  # Quantidade maxima de tentativas de processamento antes de o poller se auto-terminar
LOCKED_EVENT_RETRY_DELAY_SECONDS: int = (
    30  # Tempo em segundos para re-tentar processar um evento que está locked
)
EMAIL_TIME_SLEEP_SECONDS: int = 30
ORDER_CONFIRMATION_DELAYS_SECONDS: tuple[int, ...] = (1, 2, 4, 8)
