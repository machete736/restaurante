# Subir el sistema a la nube (PythonAnywhere)

Por qué PythonAnywhere: guarda en disco las **fotos de los platos** y la **base de datos** sin servicios
extra, sirve Django con HTTPS y no hay que administrar un servidor.

| Plan | Costo | Para qué |
|---|---|---|
| Beginner | Gratis | Probar. Dirección `TU_USUARIO.pythonanywhere.com`; hay que entrar cada 3 meses a renovarlo. |
| Hacker | ~5 USD/mes | Uso real del restaurante. Permite dominio propio (ej. `mirestaurante.com`). |

> En todo este documento reemplaza `TU_USUARIO` por tu usuario de PythonAnywhere.

---

## 1. Subir el código a GitHub (una sola vez)

En tu PC, dentro de `C:\Restautante`:

```bash
git init
git add .
git commit -m "Sistema de restaurante"
```

Crea un repositorio **privado** en github.com (ej. `restaurante`) y súbelo:

```bash
git remote add origin https://github.com/TU_CUENTA_GITHUB/restaurante.git
git branch -M main
git push -u origin main
```

`.gitignore` ya excluye `db.sqlite3`, `media/` y `venv/`: los datos y las fotos no se suben a GitHub.

## 2. Crear la cuenta y descargar el código

1. Regístrate en https://www.pythonanywhere.com
2. Abre **Consoles → Bash** y ejecuta:

```bash
git clone https://github.com/TU_CUENTA_GITHUB/restaurante.git
cd restaurante
mkvirtualenv --python=python3.13 restaurante   # Django 6.1 necesita Python 3.12 o superior
pip install -r requirements.txt
```

> Como el repositorio es privado, GitHub pedirá usuario y un *token* (Settings → Developer settings →
> Personal access tokens) en lugar de la contraseña.

## 3. Crear la aplicación web

1. Pestaña **Web → Add a new web app → Manual configuration → Python 3.13**.
2. En **Virtualenv** escribe: `/home/TU_USUARIO/.virtualenvs/restaurante`
3. En **Code → Source code**: `/home/TU_USUARIO/restaurante`
4. Abre el enlace del **WSGI configuration file**, borra todo y pega:

```python
import os
import sys

sys.path.insert(0, '/home/TU_USUARIO/restaurante')

os.environ['DJANGO_SETTINGS_MODULE'] = 'core.settings'
os.environ['DJANGO_DEBUG'] = '0'
os.environ['DJANGO_SECRET_KEY'] = 'PEGA_AQUI_UNA_CLAVE_LARGA'
os.environ['DJANGO_ALLOWED_HOSTS'] = 'TU_USUARIO.pythonanywhere.com'
os.environ['DJANGO_CSRF_TRUSTED_ORIGINS'] = 'https://TU_USUARIO.pythonanywhere.com'

from django.core.wsgi import get_wsgi_application
application = get_wsgi_application()
```

Para generar la clave secreta, en la consola Bash:

```bash
python -c "import secrets; print(secrets.token_urlsafe(50))"
```

5. En **Static files** agrega dos filas:

| URL | Directory |
|---|---|
| `/static/` | `/home/TU_USUARIO/restaurante/staticfiles` |
| `/media/` | `/home/TU_USUARIO/restaurante/media` |

6. En **Security** activa **Force HTTPS**.

## 4. Preparar la base de datos

En la consola Bash (con el virtualenv activo: `workon restaurante`):

```bash
cd ~/restaurante
python manage.py migrate
python manage.py collectstatic --noinput
python manage.py createsuperuser          # el usuario del dueño/administrador
python manage.py loaddata demo            # opcional: carta y 8 mesas de ejemplo
```

Pulsa **Reload** en la pestaña Web y entra a `https://TU_USUARIO.pythonanywhere.com`.

## 5. Primer uso

1. Entra con el superusuario → **Dashboard**.
2. **Platos y fotos**: sube la foto de cada plato (desde el celular se puede tomar la foto directamente).
3. **Mesas**: ajusta número y capacidad.
4. **Usuarios**: crea uno por persona y asígnale el grupo **Mesero**, **Cocina** o **Caja**.
5. En cada celular/tablet abre la dirección y en el menú del navegador elige
   **"Agregar a pantalla de inicio"**: queda como una app.

## 6. Actualizar cuando haya cambios

En tu PC: `git add . && git commit -m "..." && git push`. Luego en la consola de PythonAnywhere:

```bash
cd ~/restaurante && workon restaurante
git pull
pip install -r requirements.txt
python manage.py migrate
python manage.py collectstatic --noinput
```

Y pulsa **Reload** en la pestaña Web.

## 7. Copias de seguridad

Pestaña **Tasks** → tarea diaria (ej. 04:00):

```bash
mkdir -p ~/backups && sqlite3 ~/restaurante/db.sqlite3 ".backup '/home/TU_USUARIO/backups/db-$(date +\%F).sqlite3'" && find ~/backups -name 'db-*' -mtime +30 -delete
```

Guarda 30 días de copias. Para bajar una a tu PC: pestaña **Files → backups**.

> Base de datos: se usa SQLite, suficiente para un restaurante con varios celulares a la vez.
> Si el negocio crece (varias sucursales, mucho tráfico) conviene pasar a PostgreSQL/MySQL.

## Impresión desde la nube

- **PC con impresora USB:** abrir el sistema en el navegador de la PC e imprimir normal.
- **Tablet/celular Android:** impresora térmica con **Bluetooth** + app gratuita **RawBT** como servicio
  de impresión; el botón "Imprimir" del recibo la usa.
