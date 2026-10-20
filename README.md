# Sistema Financiero CrediLocal

Sistema de crédito directo ("fiado") para bodegas, hecho con Django. Curso **SI642 · Finanzas e Ingeniería Económica** (UPC).

Cada tienda registra clientes y ventas a crédito. El sistema calcula el cronograma de cuotas con el **método francés**, los intereses compensatorios y moratorios, y aplica cada pago en el orden **mora, interés, capital**.

## Qué necesitas

- Python 3.12 o superior
- Git

## Instalación (Windows, PowerShell)

Abre PowerShell en la carpeta donde quieres el proyecto y ejecuta, uno por uno:

```powershell
git clone URL_DEL_REPOSITORIO
cd NOMBRE_DE_LA_CARPETA

python -m venv venv
venv\Scripts\python.exe -m pip install -r requirements.txt

venv\Scripts\python.exe manage.py migrate
venv\Scripts\python.exe manage.py createsuperuser
```

`createsuperuser` te pide un correo y una contraseña. Es tu usuario administrador.

Después, dale el rol de administrador del sistema (cambia `TU_CORREO` por el que escribiste):

```powershell
venv\Scripts\python.exe manage.py shell -c "from core.models import Usuario; u = Usuario.objects.get(email='TU_CORREO'); u.rol = 'ADMIN_SISTEMA'; u.save()"
```

## Ejecutar

```powershell
venv\Scripts\python.exe manage.py runserver
```

Abre <http://127.0.0.1:8000/login/> e ingresa con el correo y la contraseña que creaste.

## Primeros pasos dentro del sistema

1. Entra a **Tiendas** y crea una tienda con **+ Nueva tienda**. El RUC debe ser válido (11 dígitos, empieza con 10, 15, 16, 17 o 20 y pasa el dígito verificador).
2. El formulario pide el correo del administrador de la tienda. Al guardar, el sistema muestra su contraseña **una sola vez**: anótala. Cierra sesión e ingresa con esas credenciales.
3. Con la cuenta de la tienda registra **Clientes**, **Productos** y **Ventas**. Cada cliente tiene su tasa, su tipo de tasa (nominal o efectiva) y su capitalización.

No hay registro público: todas las cuentas las crea un administrador.

## Dónde están las fórmulas de finanzas

Todas están en `sales_finances/utils_finance.py`, con la unidad y la diapositiva del PPT de donde salen. Para comprobar que el código da lo mismo que los ejemplos del profesor:

```powershell
venv\Scripts\python.exe manage.py probar_formulas
```

Debe terminar en `26 ejemplos, 0 con diferencias`.

## Otros comandos útiles

```powershell
venv\Scripts\python.exe manage.py check            # revisa que el proyecto no tenga errores
venv\Scripts\python.exe manage.py revisar_datos    # lista datos guardados que no pasan las validaciones
venv\Scripts\python.exe manage.py generar_corte    # genera el corte de mora y el estado de cuenta
```

## Estructura

| Carpeta | Qué contiene |
|---|---|
| `backend/` | Configuración de Django y rutas principales |
| `core/` | Usuarios, tiendas, login y validaciones |
| `catalog/` | Productos |
| `sales_finances/` | Clientes, ventas, cronogramas, pagos, mora y fórmulas |
| `files/` | Documentos de apoyo (diseño de la base de datos) |

## Trabajo en equipo

- La base de datos (`db.sqlite3`) **no se sube** a Git: cada persona crea la suya con `migrate`.
- Antes de empezar a trabajar: `git pull`.
- Para subir tus cambios: `git add .`, `git commit -m "qué cambiaste"` y `git push`.
- Si agregas una librería nueva, anótala en `requirements.txt`.
