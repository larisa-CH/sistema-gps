-- Modelo entidad-relación PostgreSQL para el Sistema GPS.
CREATE TABLE IF NOT EXISTS usuarios (
    id BIGSERIAL PRIMARY KEY,
    name VARCHAR(100) NOT NULL,
    email VARCHAR(254) NOT NULL UNIQUE,
    password_hash VARCHAR(300) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_usuarios_email ON usuarios(email);

CREATE TABLE IF NOT EXISTS lugares_importantes (
    id BIGSERIAL PRIMARY KEY,
    owner_id BIGINT REFERENCES usuarios(id) ON DELETE CASCADE,
    name VARCHAR(120) NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    lat DOUBLE PRECISION NOT NULL CHECK (lat BETWEEN -85 AND 85),
    lon DOUBLE PRECISION NOT NULL CHECK (lon BETWEEN -180 AND 180),
    radius_m INTEGER NOT NULL DEFAULT 50 CHECK (radius_m BETWEEN 10 AND 1000),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_lugares_owner ON lugares_importantes(owner_id);

CREATE TABLE IF NOT EXISTS favoritos (
    id BIGSERIAL PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES usuarios(id) ON DELETE CASCADE,
    place_id BIGINT NOT NULL REFERENCES lugares_importantes(id) ON DELETE CASCADE,
    note VARCHAR(500) NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT uq_favoritos_usuario_lugar UNIQUE (user_id, place_id)
);
CREATE INDEX IF NOT EXISTS ix_favoritos_usuario ON favoritos(user_id);
CREATE INDEX IF NOT EXISTS ix_favoritos_lugar ON favoritos(place_id);

CREATE TABLE IF NOT EXISTS rutas_compartidas (
    id BIGSERIAL PRIMARY KEY,
    token VARCHAR(32) NOT NULL UNIQUE,
    owner_id BIGINT REFERENCES usuarios(id) ON DELETE SET NULL,
    origin_lat DOUBLE PRECISION NOT NULL,
    origin_lon DOUBLE PRECISION NOT NULL,
    destination_lat DOUBLE PRECISION NOT NULL,
    destination_lon DOUBLE PRECISION NOT NULL,
    travel_mode VARCHAR(16) NOT NULL CHECK (travel_mode IN ('WALK','BICYCLE','DRIVE')),
    distance_m INTEGER NOT NULL,
    duration_s INTEGER NOT NULL,
    route_json TEXT NOT NULL,
    steps_json TEXT NOT NULL DEFAULT '[]',
    places_json TEXT NOT NULL DEFAULT '[]',
    algorithm VARCHAR(100) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_rutas_token ON rutas_compartidas(token);
