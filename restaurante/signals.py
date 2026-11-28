from django.contrib.auth.signals import user_logged_in
from django.dispatch import receiver


@receiver(user_logged_in)
def pedir_abrir_caja(sender, request, user, **kwargs):
    """Marca la sesión para que la primera pantalla ofrezca abrir la caja (ver context_processors)."""
    request.session['pedir_caja'] = True
