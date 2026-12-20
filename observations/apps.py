from django.apps import AppConfig


class ObservationsConfig(AppConfig):
    name = 'observations'

    def ready(self):
        # /catalog.js's short-lived cache is emptied whenever catalogue data is saved or deleted
        from . import catalog_cache
        catalog_cache.connect()
