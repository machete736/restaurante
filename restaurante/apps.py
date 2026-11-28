from django.apps import AppConfig


class RestauranteConfig(AppConfig):
    name = 'restaurante'

    def ready(self):
        from . import signals  # noqa: F401  (registra los receptores)
