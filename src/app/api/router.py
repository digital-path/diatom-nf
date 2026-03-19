def register_routers(app):
    from src.app.modules.xml_import.views import router as xml_router
    from src.app.modules.xml_import.api import router as xml_api

    app.include_router(xml_router)
    app.include_router(xml_api)
