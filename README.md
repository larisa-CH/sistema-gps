# Sistema GPS Web

Aplicación web adaptable para calcular y compartir rutas en todo el mundo. Permite recorridos a pie, en bicicleta y en vehículo, ubicación GPS o puntos elegidos en el mapa, autocompletado de lugares, favoritos, notas personales y geocercas.

## Arquitectura

```mermaid
flowchart LR
  Browser[HTML, CSS, JavaScript] --> API[FastAPI REST]
  Browser --> Map[Google Maps JS o Leaflet]
  API --> DB[(PostgreSQL Neon)]
  API --> Search[Photon y datos OpenStreetMap]
  API --> AStar[A* propio con heap]
  API --> Routes[OSRM público como respaldo]
```

El backend y el frontend se sirven en el mismo origen. El sistema usa PostgreSQL mediante `DATABASE_URL` tanto localmente como en Render; no tiene modo SQLite. Al iniciar, SQLAlchemy crea las tablas en la base configurada y `schema.sql` contiene el DDL equivalente para PostgreSQL.

## Análisis del algoritmo

El modo local construye una red vial de OpenStreetMap por región y ejecuta **A*** implementado en `app/routing.py`:

1. Cada intersección es un nodo y cada tramo permitido por el modo elegido es una arista ponderada por longitud en metros.
2. `heapq` mantiene la frontera de exploración como min-heap, priorizada por `f(n) = g(n) + h(n)`.
3. `g(n)` acumula la distancia recorrida; `h(n)` usa la distancia Haversine hasta el destino.
4. El diccionario `parent` reconstruye el recorrido al alcanzar el destino.
5. La respuesta muestra el motor usado, distancia, duración estimada y pasos básicos.

Por defecto, A* de OpenStreetMap resuelve rutas dentro de una zona local de 0.20 grados. Si la zona excede ese límite o Overpass no entrega el grafo, la aplicación usa OSRM sobre datos OpenStreetMap para pie, bicicleta o auto. El servicio público no ofrece garantía de disponibilidad y limita el uso a una solicitud por segundo; para un sistema con tráfico real habría que alojar un motor propio o contratar un servicio. Google Routes queda opcional y solo se activa configurando explícitamente `ROUTING_PROVIDER=google`; el modo predeterminado no lo llama.

## Estructura del proyecto

```text
sis_gps/
├── app/
│   ├── database.py       # Conexión PostgreSQL y sesión SQLAlchemy
│   ├── main.py           # API REST, autenticación, favoritos y rutas compartidas
│   ├── models.py         # Entidades relacionales
│   ├── routing.py        # A*, Haversine, OSMnx y Google Routes
│   └── security.py       # PBKDF2 y cookie de sesión firmada
├── web/
│   ├── app.js            # Mapa, GPS, búsqueda, geocercas y UI
│   ├── index.html
│   └── styles.css
├── schema.sql            # Script PostgreSQL de tablas e índices
├── .env.example          # Variables de ejemplo, sin claves
├── render.yaml           # Configuración de Render
├── requirements.txt
├── requirements_gps.txt
└── sistema_gps_corregido.py  # Inicia la aplicación localmente
```

## Ejecutar localmente

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
```

Pega la cadena de conexión PostgreSQL de Neon en `DATABASE_URL` dentro de `.env` y genera un valor largo para `SESSION_SECRET`. La aplicación requiere PostgreSQL incluso para ejecutarse localmente. Arranca con:

```powershell
python sistema_gps_corregido.py
```

Abre `http://127.0.0.1:8000`. También puedes iniciar con `uvicorn app.main:app --reload`.

## Google Maps y claves

- Sin claves, la página muestra Leaflet/OpenStreetMap y usa A* local.
- Para el mapa integrado de Google, configura `GOOGLE_MAPS_BROWSER_KEY`. Esta clave se envía al navegador, así que restríngela a **Maps JavaScript API** y a los dominios de tu app.
- La configuración gratuita predeterminada usa A* local y OSRM público como respaldo; no requiere clave de Google.
- Google Routes es opcional: solo se usa al configurar `ROUTING_PROVIDER=google` junto con `GOOGLE_ROUTES_API_KEY` en el servidor. Esa clave nunca se envía al navegador.
- Para probar la Routes API sin configurar facturación, Google ofrece una Maps Demo Key gratuita, limitada a 100 solicitudes diarias por API. Coloca esa clave en `GOOGLE_ROUTES_API_KEY` y cambia `ROUTING_PROVIDER=google`; la clave Demo es para prototipos, no para producción. Consulta [cómo obtener una Demo Key](https://developers.google.com/maps/documentation/routes/get-api-key).
- La búsqueda de texto usa Photon, servicio público basado en OpenStreetMap. La búsqueda y el mapa dependen de conexión a Internet.

No publiques `.env` ni subas claves al repositorio. Separa la clave del navegador de la clave de servidor y pon restricciones de aplicación/API en Google Cloud.

## Despliegue de prueba en Render + Neon

1. Sube el código a un repositorio de GitHub, sin `.env` ni contraseñas.
2. En Neon crea un proyecto PostgreSQL gratuito. Copia la cadena de conexión **pooled** y conserva `sslmode=require` si el proveedor lo incluye.
3. En Render crea un **Blueprint** desde el repositorio y usa `render.yaml`, o crea un Web Service con:
   - Build: `pip install -r requirements.txt`
   - Start: `uvicorn app.main:app --host 0.0.0.0 --port $PORT --proxy-headers`
4. En Render configura `DATABASE_URL` con la cadena de Neon. Render ejecuta el backend FastAPI y sirve la interfaz web con una URL HTTPS; GitHub almacena el código y Neon almacena los datos. Si vas a probar Google sin facturación, pega la Maps Demo Key en `GOOGLE_ROUTES_API_KEY` y cambia `ROUTING_PROVIDER` a `google` en **Environment**. El mapa sigue usando Leaflet y no requiere `GOOGLE_MAPS_BROWSER_KEY`.
5. Genera `SESSION_SECRET` aleatoria y no reutilices la del ejemplo.
6. Render entrega una URL HTTPS. Ábrela desde el celular y autoriza ubicación para usar GPS y geocercas.

Render Free puede suspender el servicio tras 15 minutos sin tráfico y tardar cerca de un minuto en despertar. Los datos se guardan en Neon, no en el disco temporal de Render. Neon aplica límites de uso y almacenamiento que pueden cambiar; consulta las cuotas actuales antes de publicar.

## Endpoints

| Método | Ruta | Función |
|---|---|---|
| GET | `/api/config` | Proveedor de mapa y ruteo configurado |
| GET | `/api/search?q=...` | Sugerencias globales de lugares |
| POST | `/api/route` | Cálculo A* local y respaldo OSRM; Google es opcional |
| POST | `/api/register`, `/api/login` | Crear sesión e iniciar sesión |
| POST | `/api/logout`, GET `/api/me` | Cerrar sesión y consultar usuario |
| GET/POST | `/api/places` | Ver y registrar lugares importantes |
| GET/POST/PUT/DELETE | `/api/favorites` | Favoritos y notas personales |
| POST | `/api/share` | Guardar ruta y generar enlace único |
| GET | `/api/share/{token}` | Leer una ruta compartida |

La API REST también publica documentación interactiva en `/docs`.
