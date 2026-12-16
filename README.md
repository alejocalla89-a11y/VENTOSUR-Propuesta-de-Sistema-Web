# TransJuliaca - Sistema Web de Pasajes y Encomiendas

Prototipo web desarrollado en Django y SQLite para la gestión integrada de venta de pasajes interprovinciales, croquis de asientos, manifiestos, seguimiento de encomiendas, cierre de caja y reportes en PDF/Excel.

## Instalación y ejecución local

1. Clonar el repositorio:
   ```bash
   git clone https://github.com/DelmerRe/transporte-juliaca-django
   cd transporte-juliaca-django
2. Crear y activar entorno virtual
    ```bash
    python -m venv venv
    venv\Scripts\activate
3. instalar dependencias
    ```bash
    pip install -r requirements.txt
4. Crear la base de datos y cargar datos ficticios 
    ```bash
    python manage.py migrate
    python seed.py
5. Iniciar el servidor
    ```bash
    python manage.py runserver

6. Usuarios de prueba con la misma contraseña(123456):
-admin
-jefe_juliaca
-boletero1
-encomiendas1