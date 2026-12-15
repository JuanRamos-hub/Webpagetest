# Sistema Ferretería

Aplicación de gestión para una red local. Incluye clientes, productos, inventario, caja y cuentas por cobrar y pagar. Los datos se almacenan en SQL Server.

## Requisitos

- Windows y Python 3.13 (versión probada con las dependencias del proyecto).
- SQL Server Express con instancia SQLEXPRESS y Microsoft ODBC Driver 17 o 18.
- Base de datos Ferreteria con las tablas dbo.registros y dbo.historial.

## Preparar el servidor

Desde PowerShell, dentro de la carpeta del proyecto, ejecuta cada comando por separado.

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Para una instalación nueva, crea la base y sus tablas con una cuenta de Windows con permisos en SQL Server.

```powershell
.\.venv\Scripts\python.exe -c "import datos as d; from contextlib import closing; d.create_database(); db=d.connect(); d.init(db); db.close()"
```

Si ya tienes datos, restaura tu respaldo SQL Server antes de iniciar. Los respaldos se conservan fuera de GitHub.

```powershell
.\Iniciar.cmd
```

Abre http://127.0.0.1:8787 en la PC principal. Las demás PC de la red privada usan la dirección IP y la clave temporal que muestra la consola. La cuenta del servidor necesita acceso a SQL Server y permisos de respaldo.

## Publicación

GitHub almacena el código. GitHub Pages sirve archivos estáticos y no ejecuta el servidor Python ni SQL Server. Para usar la aplicación en la red local, ejecútala en la PC principal. El acceso público por Internet requiere alojamiento adicional y configuración de seguridad.
