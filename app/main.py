"""API REST y capa HTTP de la aplicación GPS."""
from __future__ import annotations

import json
import logging
import os
import secrets
import threading
import time
from collections import OrderedDict
from urllib.parse import urlencode
from urllib.request import Request as URLRequest, urlopen

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .database import Base, engine, get_db
from .models import Favorite, Place, SharedRoute, User
from .routing import calculate_route
from .security import create_session, hash_password, require_user, user_id_from_request, verify_password

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WEB = os.path.join(ROOT, "web")
app = FastAPI(title="Sistema GPS", version="3.0")
app.mount("/static", StaticFiles(directory=WEB), name="static")
logger = logging.getLogger(__name__)
_search_cache: OrderedDict[tuple, tuple[float, list[dict]]] = OrderedDict()
_search_cache_lock = threading.Lock()
_SEARCH_CACHE_TTL_SECONDS = 180
_SEARCH_CACHE_LIMIT = 256


@app.on_event("startup")
def initialize_database() -> None:
    Base.metadata.create_all(bind=engine)


class Credentials(BaseModel):
    name: str = Field(default="", max_length=100)
    email: str = Field(min_length=5, max_length=254)
    password: str = Field(min_length=8, max_length=200)


class Point(BaseModel):
    lat: float = Field(ge=-85, le=85)
    lon: float = Field(ge=-180, le=180)


class RouteRequest(BaseModel):
    origin: Point
    destination: Point
    mode: str = Field(default="WALK", pattern="^(WALK|BICYCLE|DRIVE)$")
    provider: str = Field(default="auto", pattern="^(auto|astar|google)$")


class PlaceRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=1000)
    lat: float = Field(ge=-85, le=85)
    lon: float = Field(ge=-180, le=180)
    radius_m: int = Field(default=50, ge=10, le=1000)


class NoteRequest(BaseModel):
    note: str = Field(default="", max_length=500)


class ShareRequest(RouteRequest):
    places: list[dict] = Field(default_factory=list, max_length=100)
    coordinates: list[tuple[float, float]] = Field(min_length=2, max_length=20000)
    distance_m: int = Field(ge=0, le=10_000_000)
    duration_s: int = Field(ge=0, le=10_000_000)
    steps: list[str] = Field(default_factory=list, max_length=500)
    algorithm: str = Field(min_length=1, max_length=100)


def public_user(user: User) -> dict:
    return {"id": user.id, "name": user.name, "email": user.email}


def make_route(payload: RouteRequest) -> dict:
    provider = os.getenv("ROUTING_PROVIDER", "astar").lower() if payload.provider == "auto" else payload.provider
    return calculate_route(payload.origin.model_dump(), payload.destination.model_dump(), payload.mode, provider)


def check_email(email: str) -> str:
    value = email.strip().lower()
    if "@" not in value or "." not in value.rsplit("@", 1)[-1]:
        raise HTTPException(422, "Escribe un correo válido.")
    return value


def attach_session(response: Response, request: Request, user_id: int) -> None:
    response.set_cookie("sis_session", create_session(user_id), httponly=True, secure=request.url.scheme == "https", samesite="lax", max_age=14 * 86400, path="/")


@app.get("/")
def home():
    return FileResponse(os.path.join(WEB, "index.html"))


@app.get("/ruta/{token}", name="shared_page")
def shared_page(token: str):
    return FileResponse(os.path.join(WEB, "index.html"))


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.get("/api/config")
def config():
    routes_key = os.getenv("GOOGLE_ROUTES_API_KEY", "").strip()
    return {"google_maps_browser_key": os.getenv("GOOGLE_MAPS_BROWSER_KEY", "").strip(), "google_routes_enabled": bool(routes_key), "default_route_provider": os.getenv("ROUTING_PROVIDER", "astar").lower()}


@app.post("/api/register")
def register(payload: Credentials, request: Request, response: Response, session: Session = Depends(get_db)):
    if not payload.name.strip():
        raise HTTPException(422, "Escribe tu nombre.")
    user = User(name=payload.name.strip(), email=check_email(payload.email), password_hash=hash_password(payload.password))
    session.add(user)
    try:
        session.commit()
        session.refresh(user)
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(409, "Ese correo ya tiene una cuenta.") from exc
    attach_session(response, request, user.id)
    return public_user(user)


@app.post("/api/login")
def login(payload: Credentials, request: Request, response: Response, session: Session = Depends(get_db)):
    user = session.scalar(select(User).where(User.email == check_email(payload.email)))
    if user is None or not verify_password(payload.password, user.password_hash):
        raise HTTPException(401, "Correo o contraseña incorrectos.")
    attach_session(response, request, user.id)
    return public_user(user)


@app.post("/api/logout")
def logout(response: Response):
    response.delete_cookie("sis_session", path="/")
    return {"ok": True}


@app.get("/api/me")
def me(request: Request, session: Session = Depends(get_db)):
    user_id = user_id_from_request(request)
    user = session.get(User, user_id) if user_id is not None else None
    return {"user": public_user(user) if user else None}


@app.get("/api/search")
def search_places(q: str = Query(min_length=3, max_length=160), lat: float | None = None, lon: float | None = None):
    """Búsqueda global con Photon/OpenStreetMap, sesgada hacia el mapa actual."""
    query = q.strip()
    cache_key = (query.casefold(), round(lat, 2) if lat is not None else None, round(lon, 2) if lon is not None else None)
    now = time.monotonic()
    with _search_cache_lock:
        cached = _search_cache.get(cache_key)
        if cached and now - cached[0] < _SEARCH_CACHE_TTL_SECONDS:
            _search_cache.move_to_end(cache_key)
            return list(cached[1])
        if cached:
            del _search_cache[cache_key]

    # Photon rechaza "es" (el servidor público solo declara algunos idiomas).
    # Omitir lang deja que Photon responda en el idioma local de cada resultado.
    params = {"q": query, "limit": 8}
    if lat is not None and lon is not None:
        params.update({"lat": lat, "lon": lon, "zoom": 13, "location_bias_scale": 0.25})
    url = "https://photon.komoot.io/api/?" + urlencode(params)
    try:
        request = URLRequest(url, headers={"User-Agent": "SistemaGPS-AnalisisAlgoritmos/3.0"})
        with urlopen(request, timeout=12) as result:
            data = json.loads(result.read().decode("utf-8"))
    except Exception as exc:
        logger.warning("Photon search request failed (%s)", type(exc).__name__)
        raise HTTPException(503, "La búsqueda de lugares no responde ahora. Inténtalo de nuevo.") from exc
    places = []
    for feature in data.get("features", []):
        props, coords = feature.get("properties", {}), feature.get("geometry", {}).get("coordinates", [])
        if len(coords) != 2:
            continue
        name = props.get("name") or props.get("street") or props.get("city") or "Lugar"
        detail = []
        if props.get("housenumber") and props.get("street"):
            detail.append(f"{props['housenumber']} {props['street']}")
        elif props.get("street") and props["street"] != name:
            detail.append(props["street"])
        for part in (props.get("district"), props.get("city"), props.get("state"), props.get("country")):
            if part and part != name and part not in detail:
                detail.append(part)
        places.append({"name": name, "detail": ", ".join(detail), "label": ", ".join([name, *detail]), "lon": coords[0], "lat": coords[1]})
    with _search_cache_lock:
        _search_cache[cache_key] = (time.monotonic(), places)
        _search_cache.move_to_end(cache_key)
        while len(_search_cache) > _SEARCH_CACHE_LIMIT:
            _search_cache.popitem(last=False)
    return places


@app.post("/api/route")
def route(payload: RouteRequest):
    result = make_route(payload)
    return {**result, "origin": payload.origin.model_dump(), "destination": payload.destination.model_dump(), "mode": payload.mode}


def place_dict(place: Place, favorite: Favorite | None = None) -> dict:
    return {"id": place.id, "owner_id": place.owner_id, "name": place.name, "description": place.description, "lat": place.lat, "lon": place.lon, "radius_m": place.radius_m, "favorite": favorite is not None, "note": favorite.note if favorite else ""}


@app.get("/api/places")
def list_places(request: Request, session: Session = Depends(get_db)):
    user_id = user_id_from_request(request)
    from sqlalchemy import or_
    query = select(Place, Favorite).outerjoin(Favorite, (Favorite.place_id == Place.id) & (Favorite.user_id == user_id if user_id else Favorite.user_id == -1)).where(or_(Place.owner_id.is_(None), Place.owner_id == user_id) if user_id else Place.owner_id.is_(None)).order_by(Place.id.desc()).limit(500)
    return [place_dict(place, favorite) for place, favorite in session.execute(query).all()]


@app.post("/api/places")
def create_place(payload: PlaceRequest, user_id: int = Depends(require_user), session: Session = Depends(get_db)):
    place = Place(owner_id=user_id, name=payload.name.strip(), description=payload.description.strip(), lat=payload.lat, lon=payload.lon, radius_m=payload.radius_m)
    session.add(place)
    session.commit()
    session.refresh(place)
    return place_dict(place)


@app.get("/api/favorites")
def list_favorites(user_id: int = Depends(require_user), session: Session = Depends(get_db)):
    query = select(Place, Favorite).join(Favorite, Favorite.place_id == Place.id).where(Favorite.user_id == user_id).order_by(Place.name)
    return [place_dict(place, favorite) for place, favorite in session.execute(query).all()]


@app.post("/api/favorites/{place_id}")
def add_favorite(place_id: int, payload: NoteRequest, user_id: int = Depends(require_user), session: Session = Depends(get_db)):
    if session.get(Place, place_id) is None:
        raise HTTPException(404, "Lugar no encontrado.")
    favorite = session.scalar(select(Favorite).where(Favorite.user_id == user_id, Favorite.place_id == place_id))
    if favorite is None:
        favorite = Favorite(user_id=user_id, place_id=place_id, note=payload.note)
        session.add(favorite)
    else:
        favorite.note = payload.note
    session.commit()
    return {"ok": True}


@app.put("/api/favorites/{place_id}")
def edit_favorite(place_id: int, payload: NoteRequest, user_id: int = Depends(require_user), session: Session = Depends(get_db)):
    favorite = session.scalar(select(Favorite).where(Favorite.user_id == user_id, Favorite.place_id == place_id))
    if favorite is None:
        raise HTTPException(404, "Ese lugar no está en tus favoritos.")
    favorite.note = payload.note
    session.commit()
    return {"ok": True}


@app.delete("/api/favorites/{place_id}")
def delete_favorite(place_id: int, user_id: int = Depends(require_user), session: Session = Depends(get_db)):
    favorite = session.scalar(select(Favorite).where(Favorite.user_id == user_id, Favorite.place_id == place_id))
    if favorite is not None:
        session.delete(favorite)
        session.commit()
    return {"ok": True}


@app.post("/api/share")
def share_route(payload: ShareRequest, request: Request, user_id: int = Depends(require_user), session: Session = Depends(get_db)):
    # Comparte el resultado ya calculado en el navegador: volver a calcular aquí
    # duplicaba la descarga del grafo OSM y hacía que compartir tardara demasiado.
    token = secrets.token_urlsafe(9)
    shared = SharedRoute(token=token, owner_id=user_id, origin_lat=payload.origin.lat, origin_lon=payload.origin.lon, destination_lat=payload.destination.lat, destination_lon=payload.destination.lon, travel_mode=payload.mode, distance_m=payload.distance_m, duration_s=payload.duration_s, route_json=json.dumps(payload.coordinates), steps_json=json.dumps(payload.steps, ensure_ascii=False), places_json=json.dumps(payload.places, ensure_ascii=False), algorithm=payload.algorithm)
    session.add(shared)
    session.commit()
    return {"path": f"/ruta/{token}", "token": token}


@app.get("/api/share/{token}")
def get_shared_route(token: str, session: Session = Depends(get_db)):
    shared = session.scalar(select(SharedRoute).where(SharedRoute.token == token))
    if shared is None:
        raise HTTPException(404, "Este enlace de ruta no existe.")
    return {"origin": {"lat": shared.origin_lat, "lon": shared.origin_lon}, "destination": {"lat": shared.destination_lat, "lon": shared.destination_lon}, "mode": shared.travel_mode, "coordinates": json.loads(shared.route_json), "steps": json.loads(shared.steps_json), "places": json.loads(shared.places_json), "distance_m": shared.distance_m, "duration_s": shared.duration_s, "algorithm": shared.algorithm}
