from app.db.session import SessionProd


async def get_session():
    """
    Retorna uma sessão assíncrona conforme o ambiente informado.
    """
    async with SessionProd() as session:
        yield session
