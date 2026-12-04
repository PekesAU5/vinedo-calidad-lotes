# Publicar en PythonAnywhere (plan gratuito)

El plan Beginner cuesta $0: una app web en `TU_USUARIO.pythonanywhere.com` con HTTPS, 512 MB de disco
y 2 consolas. La app gratuita se apaga si no la renuevas: entra a la pestaña **Web** y pulsa
**Run until 3 months from today** cuando te lo pida.

En los comandos, cambia `TU_USUARIO` por tu usuario de PythonAnywhere.

## 1. Código y dependencias (consola Bash)

```bash
git clone https://github.com/PekesAU5/vinedo-calidad-lotes.git
cd vinedo-calidad-lotes
python3.13 -m venv ~/.venvs/vinedo
~/.venvs/vinedo/bin/pip install --no-cache-dir -r requirements.txt
```

`--no-cache-dir` evita llenar los 512 MB con la caché de pip.

## 2. Configuración y usuarios

```bash
cp .env.example .env
sed -i 's/^VINEDO_HSTS=0/VINEDO_HSTS=1/; s/^VINEDO_CONFIAR_PROXY=0/VINEDO_CONFIAR_PROXY=1/' .env
~/.venvs/vinedo/bin/python seed.py --claves-nuevas
```

`--claves-nuevas` crea los usuarios de `seed.example.json` con contraseñas aleatorias y las guarda en
`credenciales.txt`, sin mostrarlas en pantalla. Ábrelo desde la pestaña **Files**, guarda las
contraseñas en tu gestor y borra el archivo. Para cambiar correos o viñedos, copia
`seed.example.json` a `seed.json`, edítalo y vuelve a correr el comando.

## 3. App web (pestaña Web)

1. **Add a new web app** → **Manual configuration** → Python 3.13.
2. **Virtualenv**: `/home/TU_USUARIO/.venvs/vinedo`
3. **Source code**: `/home/TU_USUARIO/vinedo-calidad-lotes`
4. **WSGI configuration file**: borra su contenido y deja solo esto:

   ```python
   import sys
   RUTA = "/home/TU_USUARIO/vinedo-calidad-lotes"
   if RUTA not in sys.path:
       sys.path.insert(0, RUTA)
   from app import app as application  # noqa: E402
   ```

5. **Static files**: URL `/static/` → directorio `/home/TU_USUARIO/vinedo-calidad-lotes/static`
6. **Security**: activa **Force HTTPS**.
7. Pulsa **Reload**.

La primera carga tarda unos segundos porque calcula los perfiles K-means y los guarda en `perfiles.joblib`.

## Actualizar después de un cambio

```bash
cd ~/vinedo-calidad-lotes && git pull
~/.venvs/vinedo/bin/pip install --no-cache-dir -r requirements.txt
```

Luego pulsa **Reload** en la pestaña Web. `lotes.db` no está en git, así que tus lotes se conservan.
