"""Ruteo global con Google Routes opcional y A* propio sobre grafos OSM."""
from __future__ import annotations

import heapq
import json
import math
import os
import threading
from collections import OrderedDict
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import networkx as nx
import osmnx as ox
from fastapi import HTTPException

ox.settings.use_cache = True
ox.settings.log_console = False
# En hospedaje gratuito, no dejar la consulta a Overpass bloqueada por varios minutos.
# Si no entrega el grafo a tiempo, calculate_route usa el respaldo público OSRM.
ox.settings.requests_timeout = 25
MAX_GRAPHS = 3
MAX_LOCAL_BBOX_DEG = 0.20
_graphs: OrderedDict[tuple[float | str, ...], nx.MultiDiGraph] = OrderedDict()
_cache_lock = threading.Lock()


def haversine_m(a: tuple[float, float], b: tuple[float, float]) -> float:
    """Distancia en línea recta entre dos coordenadas (heurística admisible)."""
    lat1, lon1 = map(math.radians, a)
    lat2, lon2 = map(math.radians, b)
    dlat, dlon = lat2 - lat1, lon2 - lon1
    h = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 6_371_000 * 2 * math.atan2(math.sqrt(h), math.sqrt(1 - h))


def a_star(graph: nx.MultiDiGraph, start: int, goal: int) -> tuple[list[int], float]:
    """A* desde cero: min-heap, g(n), heurística Haversine y padres para reconstruir."""
    frontier: list[tuple[float, float, int]] = [(0.0, 0.0, start)]
    best_cost: dict[int, float] = {start: 0.0}
    parent: dict[int, int | None] = {start: None}
    adjacency: dict[int, dict[int, float]] = {}
    for u, v, _key, data in graph.edges(keys=True, data=True):
        weight = float(data.get("length", 1.0))
        neighbors = adjacency.setdefault(u, {})
        neighbors[v] = min(weight, neighbors.get(v, math.inf))

    while frontier:
        _priority, cost, node = heapq.heappop(frontier)
        if cost != best_cost.get(node):
            continue  # Entrada antigua de la cola después de mejorar el coste.
        if node == goal:
            break
        for neighbor, edge_cost in adjacency.get(node, {}).items():
            candidate = cost + edge_cost
            if candidate < best_cost.get(neighbor, math.inf):
                best_cost[neighbor] = candidate
                parent[neighbor] = node
                n = graph.nodes[neighbor]
                g = graph.nodes[goal]
                heuristic = haversine_m((n["y"], n["x"]), (g["y"], g["x"]))
                heapq.heappush(frontier, (candidate + heuristic, candidate, neighbor))

    if goal not in parent:
        raise HTTPException(404, "No existe una ruta conectada entre esos puntos para ese medio.")
    path: list[int] = []
    current: int | None = goal
    while current is not None:
        path.append(current)
        current = parent[current]
    path.reverse()
    return path, best_cost[goal]


def nearest_node_haversine(graph: nx.MultiDiGraph, point: dict) -> int:
    """Busca el nodo de la red más cercano sin depender de scikit-learn."""
    target = (float(point["lat"]), float(point["lon"]))
    best_node: int | None = None
    best_distance = math.inf
    for node, data in graph.nodes(data=True):
        distance = haversine_m(target, (float(data["y"]), float(data["x"])))
        if distance < best_distance:
            best_node, best_distance = node, distance
    if best_node is None:
        raise nx.NodeNotFound("El grafo de calles no contiene nodos.")
    return best_node


def _graph_for(origin: dict, destination: dict, mode: str) -> nx.MultiDiGraph:
    span_lat = abs(origin["lat"] - destination["lat"])
    span_lon = abs(origin["lon"] - destination["lon"])
    margin = max(0.012, min(0.045, max(span_lat, span_lon) * 0.30))
    north = min(85.0, max(origin["lat"], destination["lat"]) + margin)
    south = max(-85.0, min(origin["lat"], destination["lat"]) - margin)
    east = min(180.0, max(origin["lon"], destination["lon"]) + margin)
    west = max(-180.0, min(origin["lon"], destination["lon"]) - margin)
    if north - south > MAX_LOCAL_BBOX_DEG or east - west > MAX_LOCAL_BBOX_DEG:
        raise HTTPException(422, "Este recorrido supera la zona local de A*. Se intentará con el servicio público OSRM de OpenStreetMap.")
    key = (mode, round(west, 3), round(south, 3), round(east, 3), round(north, 3))
    with _cache_lock:
        cached = _graphs.get(key)
        if cached is not None:
            _graphs.move_to_end(key)
            return cached
    network_type = {"WALK": "walk", "BICYCLE": "bike", "DRIVE": "drive"}[mode]
    try:
        graph = ox.graph_from_bbox(bbox=(west, south, east, north), network_type=network_type, simplify=True, retain_all=True)
    except Exception as exc:
        raise HTTPException(503, "No se pudo descargar la red de calles de OpenStreetMap para esa zona.") from exc
    if graph.number_of_nodes() == 0:
        raise HTTPException(404, "OpenStreetMap no tiene caminos de ese tipo en la zona elegida.")
    with _cache_lock:
        _graphs[key] = graph
        while len(_graphs) > MAX_GRAPHS:
            _graphs.popitem(last=False)
    return graph


def _bearing(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat1, lat2 = math.radians(a[0]), math.radians(b[0])
    dlon = math.radians(b[1] - a[1])
    return (math.degrees(math.atan2(math.sin(dlon) * math.cos(lat2), math.cos(lat1) * math.sin(lat2) - math.sin(lat1) * math.cos(lat2) * math.cos(dlon))) + 360) % 360


def _basic_steps(points: list[list[float]]) -> list[str]:
    if len(points) < 2:
        return ["El origen y destino están en el mismo punto."]
    steps = ["Inicia el recorrido desde el origen."]
    previous_bearing = _bearing(tuple(points[0]), tuple(points[1]))
    segment_m = 0.0
    for index in range(2, len(points)):
        here = tuple(points[index - 1])
        nxt = tuple(points[index])
        segment_m += haversine_m(here, nxt)
        new_bearing = _bearing(here, nxt)
        delta = (new_bearing - previous_bearing + 540) % 360 - 180
        if abs(delta) >= 38 and segment_m >= 35:
            direction = "derecha" if delta > 0 else "izquierda"
            steps.append(f"Gira a la {direction} después de aproximadamente {round(segment_m)} m.")
            segment_m = 0
            previous_bearing = new_bearing
    steps.append("Continúa por la ruta marcada hasta llegar al destino.")
    return steps


def _decode_polyline(encoded: str) -> list[list[float]]:
    points: list[list[float]] = []
    lat = lon = index = 0
    while index < len(encoded):
        values = []
        for _ in range(2):
            result = shift = 0
            while True:
                byte = ord(encoded[index]) - 63
                index += 1
                result |= (byte & 0x1F) << shift
                shift += 5
                if byte < 0x20:
                    break
            values.append(~(result >> 1) if result & 1 else result >> 1)
        lat += values[0]
        lon += values[1]
        points.append([lat / 100000, lon / 100000])
    return points


def _google_route(origin: dict, destination: dict, mode: str) -> dict:
    key = os.getenv("GOOGLE_ROUTES_API_KEY", "").strip()
    if not key:
        raise HTTPException(503, "Google Routes no está configurado; selecciona A* local o agrega GOOGLE_ROUTES_API_KEY.")
    body = {
        "origin": {"location": {"latLng": {"latitude": origin["lat"], "longitude": origin["lon"]}}},
        "destination": {"location": {"latLng": {"latitude": destination["lat"], "longitude": destination["lon"]}}},
        "travelMode": mode,
        "computeAlternativeRoutes": False,
        "languageCode": "es",
        "units": "METRIC",
    }
    field_mask = "routes.distanceMeters,routes.duration,routes.polyline.encodedPolyline,routes.legs.steps.distanceMeters,routes.legs.steps.navigationInstruction.instructions"
    request = Request("https://routes.googleapis.com/directions/v2:computeRoutes", data=json.dumps(body).encode(), headers={"Content-Type": "application/json", "X-Goog-Api-Key": key, "X-Goog-FieldMask": field_mask}, method="POST")
    try:
        with urlopen(request, timeout=25) as response:
            data = json.loads(response.read().decode())
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:500]
        raise HTTPException(502, f"Google Routes respondió HTTP {exc.code}: {detail}") from exc
    except (URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise HTTPException(502, "No se pudo conectar con Google Routes. Verifica la API y la conexión.") from exc
    routes = data.get("routes", [])
    if not routes:
        raise HTTPException(404, "Google Routes no encontró un recorrido para esos puntos.")
    route = routes[0]
    seconds = int(float(str(route.get("duration", "0s")).rstrip("s")))
    steps = []
    for leg in route.get("legs", []):
        for step in leg.get("steps", []):
            instructions = step.get("navigationInstruction", {}).get("instructions")
            if instructions:
                steps.append(instructions)
    return {"coordinates": _decode_polyline(route["polyline"]["encodedPolyline"]), "distance_m": int(route["distanceMeters"]), "duration_s": seconds, "steps": steps, "algorithm": f"Google Routes API · {mode}"}


def _osrm_fallback(origin: dict, destination: dict, mode: str) -> dict:
    """Respaldo público cuando Overpass no permite descargar el grafo para A*."""
    profile = {"WALK": ("foot", "routed-foot"), "BICYCLE": ("bike", "routed-bike"), "DRIVE": ("car", "routed-car")}[mode]
    coordinates = f"{origin['lon']},{origin['lat']};{destination['lon']},{destination['lat']}"
    url = f"https://routing.openstreetmap.de/{profile[1]}/route/v1/{profile[0]}/{coordinates}?overview=full&steps=true&alternatives=true&geometries=geojson"
    try:
        request = Request(url, headers={"User-Agent": "SistemaGPS-AnalisisAlgoritmos/3.0"})
        with urlopen(request, timeout=20) as response:
            data = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        try:
            error_data = json.loads(exc.read().decode("utf-8", "replace"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            error_data = {}
        mode_name = {"WALK": "a pie", "BICYCLE": "en bicicleta", "DRIVE": "en vehículo"}[mode]
        if error_data.get("code") == "NoRoute":
            raise HTTPException(404, f"OpenStreetMap no tiene un camino continuo {mode_name} entre esos puntos. Prueba con un destino más cercano o elige otro punto junto a una vía.") from exc
        if error_data.get("code") == "NoSegment":
            raise HTTPException(404, f"OpenStreetMap no encontró una vía cercana para llegar {mode_name} a uno de esos puntos. Mueve el origen o destino más cerca de una calle.") from exc
        raise HTTPException(503, f"El servicio público de rutas de OpenStreetMap respondió HTTP {exc.code}. Intenta otra vez en un momento.") from exc
    except (URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise HTTPException(503, "El servicio público de rutas de OpenStreetMap no respondió. Intenta otra vez en un momento.") from exc
    routes = data.get("routes", [])
    if data.get("code") != "Ok" or not routes:
        raise HTTPException(404, "No se encontró ruta para esos puntos y ese medio de transporte.")
    # Cuando el motor propone alternativas, elegimos la de menor distancia.
    route = min(routes, key=lambda candidate: float(candidate.get("distance", math.inf)))
    steps: list[str] = []
    for leg in route.get("legs", []):
        for step in leg.get("steps", []):
            maneuver = step.get("maneuver", {})
            action = maneuver.get("type", "continue")
            modifier = maneuver.get("modifier", "")
            road = step.get("name") or "la vía"
            labels = {"depart": "Inicia", "arrive": "Llegaste", "turn": "Gira", "new name": "Continúa", "continue": "Continúa", "roundabout": "Entra a la rotonda", "end of road": "Al final de la vía, gira"}
            direction = {"left": "a la izquierda", "slight left": "ligeramente a la izquierda", "right": "a la derecha", "slight right": "ligeramente a la derecha", "straight": "recto"}.get(modifier, "")
            verb = labels.get(action, "Continúa")
            steps.append(" ".join(part for part in (verb, direction, f"por {road}" if action not in {"arrive", "depart"} else "") if part).strip() + ".")
    points = [[float(lat), float(lon)] for lon, lat in route["geometry"]["coordinates"]]
    return {"coordinates": points, "distance_m": round(route["distance"]), "duration_s": round(route["duration"]), "steps": steps, "algorithm": f"OSRM {profile[0]} · motor público de OpenStreetMap (respaldo de A*)"}


def calculate_route(origin: dict, destination: dict, mode: str, provider: str = "auto") -> dict:
    if mode not in {"WALK", "BICYCLE", "DRIVE"}:
        raise HTTPException(422, "Modo de transporte inválido.")
    provider = provider.lower()
    if provider not in {"auto", "astar", "google"}:
        raise HTTPException(422, "Motor de ruta inválido.")
    # Google solo se usa por elección explícita; el modo auto no activa servicios
    # facturables aunque exista una clave en el entorno.
    use_google = provider == "google"
    if use_google:
        return _google_route(origin, destination, mode)

    try:
        graph = _graph_for(origin, destination, mode)
    except HTTPException as exc:
        if exc.status_code not in {422, 503}:
            raise
        return _osrm_fallback(origin, destination, mode)
    try:
        start = nearest_node_haversine(graph, origin)
        goal = nearest_node_haversine(graph, destination)
        path, distance = a_star(graph, start, goal)
    except (nx.NodeNotFound, nx.NetworkXNoPath) as exc:
        raise HTTPException(404, "No se encontró camino para ese modo de transporte.") from exc
    points = [[float(graph.nodes[node]["y"]), float(graph.nodes[node]["x"])] for node in path]
    speeds_kmh = {"WALK": 4.8, "BICYCLE": 15.0, "DRIVE": 25.0}
    duration_s = round(distance / (speeds_kmh[mode] * 1000 / 3600))
    return {"coordinates": points, "distance_m": round(distance), "duration_s": duration_s, "steps": _basic_steps(points), "algorithm": "A* · heap mínimo + Haversine · OpenStreetMap"}
