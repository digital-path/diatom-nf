def register_routers(app):
    from app.modules.application_settings.api import router as settings_api
    from app.modules.application_settings.views import router as settings_views
    from app.modules.integration_monitoring.api import (
        router as integration_monitoring_api,
    )
    from app.modules.integration_monitoring.views import (
        router as integration_monitoring_views,
    )
    from app.modules.xml_import.api import router as xml_api
    from app.modules.xml_import.views import router as xml_router

    app.include_router(xml_router)
    app.include_router(xml_api)
    app.include_router(settings_views)
    app.include_router(settings_api)
    app.include_router(integration_monitoring_views)
    app.include_router(integration_monitoring_api)
