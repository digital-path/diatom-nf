def register_routers(app):
    from app.modules.xml_import.api import router as xml_api
    from app.modules.xml_import.views import router as xml_router

    app.include_router(xml_router)
    app.include_router(xml_api)
