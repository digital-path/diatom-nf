from datetime import datetime


def default_utc_now() -> datetime:
    from datetime import timezone

    return datetime.now(timezone.utc)


def brazil_now() -> datetime:
    """Retorna a data e hora atual no fuso horário de São Paulo."""

    from zoneinfo import ZoneInfo

    return datetime.now(ZoneInfo("America/Sao_Paulo"))
