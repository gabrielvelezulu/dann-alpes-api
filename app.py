from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pymongo import MongoClient
from bson import ObjectId
from datetime import datetime

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"]
)

# Conexión al servidor MongoDB de la universidad
client = MongoClient("mongodb://ISIS2304D15202610:YLs2h9KWRe2S@157.253.236.88:8087/?authSource=admin")
db      = client["ISIS2304D15202610"]
reviews = db["reviews"]


# ─── Health check ─────────────────────────────────────────────
@app.get("/")
def inicio():
    return {"estado": "Dann-Alpes Reviews API funcionando correctamente"}


# ══════════════════════════════════════════════════════════════
# RFC1 — Top 10 hoteles por calificación promedio
# GET /consultas/top-hoteles?fecha_inicio=2024-01-01&fecha_fin=2024-12-31
# ══════════════════════════════════════════════════════════════
@app.get("/consultas/top-hoteles")
def rfc1_top_hoteles(fecha_inicio: str = "2024-01-01", fecha_fin: str = "2024-12-31"):
    pipeline = [
        { "$match": {
            "estado": "publicada",
            "fecha_creacion": { "$gte": fecha_inicio, "$lte": fecha_fin }
        }},
        { "$group": {
            "_id":                   "$hotel_id",
            "hotel_nombre":          { "$first": "$hotel_nombre" },
            "hotel_ciudad":          { "$first": "$hotel_ciudad" },
            "calificacion_promedio": { "$avg": "$calificacion" },
            "total_resenas":         { "$sum": 1 }
        }},
        { "$sort": { "calificacion_promedio": -1 } },
        { "$limit": 10 },
        { "$project": {
            "_id": 0,
            "hotel_id":              "$_id",
            "hotel_nombre":          1,
            "hotel_ciudad":          1,
            "calificacion_promedio": { "$round": ["$calificacion_promedio", 2] },
            "total_resenas":         1
        }}
    ]
    return list(reviews.aggregate(pipeline))


# ══════════════════════════════════════════════════════════════
# RFC2 — Evolución mensual de calificación de un hotel
# GET /consultas/evolucion/{hotel_id}?anio=2024
# ══════════════════════════════════════════════════════════════
@app.get("/consultas/evolucion/{hotel_id}")
def rfc2_evolucion(hotel_id: int, anio: int = 2024):
    fecha_inicio = f"{anio}-01-01"
    fecha_fin    = f"{anio}-12-31"
    pipeline = [
        { "$match": {
            "estado":   "publicada",
            "hotel_id": hotel_id,
            "fecha_creacion": { "$gte": fecha_inicio, "$lte": fecha_fin }
        }},
        { "$addFields": {
            "fecha_dt": { "$dateFromString": { "dateString": "$fecha_creacion" } }
        }},
        { "$group": {
            "_id":                   { "mes": { "$month": "$fecha_dt" } },
            "hotel_nombre":          { "$first": "$hotel_nombre" },
            "calificacion_promedio": { "$avg": "$calificacion" },
            "total_resenas":         { "$sum": 1 }
        }},
        { "$sort": { "_id.mes": 1 } },
        { "$project": {
            "_id": 0,
            "mes":                   "$_id.mes",
            "hotel_nombre":          1,
            "calificacion_promedio": { "$round": ["$calificacion_promedio", 2] },
            "total_resenas":         1
        }}
    ]
    return list(reviews.aggregate(pipeline))


# ══════════════════════════════════════════════════════════════
# RFC3 — Perfil comparativo de hoteles por ciudad
# GET /consultas/comparativo?ciudad=Bogota
# ══════════════════════════════════════════════════════════════
@app.get("/consultas/comparativo")
def rfc3_comparativo(ciudad: str = "Bogota"):
    pipeline = [
        { "$match": { "estado": "publicada", "hotel_ciudad": ciudad } },
        { "$group": {
            "_id":          "$hotel_id",
            "hotel_nombre": { "$first": "$hotel_nombre" },
            "calificacion_promedio": { "$avg": "$calificacion" },
            "total_resenas": { "$sum": 1 },
            "con_respuesta": { "$sum": { "$cond": [{ "$ne": ["$respuesta_admin", None] }, 1, 0] } },
            "destacadas":    { "$sum": { "$cond": ["$destacada", 1, 0] } }
        }},
        { "$addFields": {
            "pct_con_respuesta": { "$round": [{ "$multiply": [{ "$divide": ["$con_respuesta", "$total_resenas"] }, 100] }, 1] },
            "pct_destacadas":    { "$round": [{ "$multiply": [{ "$divide": ["$destacadas", "$total_resenas"] }, 100] }, 1] }
        }},
        { "$sort": { "calificacion_promedio": -1 } },
        { "$project": {
            "_id": 0,
            "hotel_id":              "$_id",
            "hotel_nombre":          1,
            "calificacion_promedio": { "$round": ["$calificacion_promedio", 2] },
            "total_resenas":         1,
            "pct_con_respuesta":     1,
            "pct_destacadas":        1
        }}
    ]
    resultado = list(reviews.aggregate(pipeline))
    if resultado:
        promedio_ciudad = round(
            sum(r["calificacion_promedio"] for r in resultado) / len(resultado), 2
        )
        for r in resultado:
            r["bajo_promedio_ciudad"] = r["calificacion_promedio"] < promedio_ciudad
        return {"ciudad": ciudad, "promedio_ciudad": promedio_ciudad, "hoteles": resultado}
    return {"ciudad": ciudad, "hoteles": []}


# ══════════════════════════════════════════════════════════════
# RF4 — Consultar reseñas de un hotel (público, paginado)
# GET /hotel/{hotel_id}/resenas?orden=fecha|utilidad&pagina=1&por_pagina=10
# ══════════════════════════════════════════════════════════════
@app.get("/hotel/{hotel_id}/resenas")
def ver_resenas_hotel(hotel_id: int, orden: str = "fecha", pagina: int = 1, por_pagina: int = 10):
    skip       = (pagina - 1) * por_pagina
    sort_field = "fecha_creacion" if orden == "fecha" else "total_votos"

    resultado = []
    if pagina == 1:
        destacada = reviews.find_one(
            {"hotel_id": hotel_id, "estado": "publicada", "destacada": True},
            {"_id": 1, "calificacion": 1, "texto": 1, "fecha_creacion": 1,
             "total_votos": 1, "respuesta_admin": 1, "cliente_id": 1, "destacada": 1}
        )
        if destacada:
            destacada["_id"] = str(destacada["_id"])
            resultado.append(destacada)

    cursor = reviews.find(
        {"hotel_id": hotel_id, "estado": "publicada", "destacada": False},
        {"_id": 1, "calificacion": 1, "texto": 1, "fecha_creacion": 1,
         "total_votos": 1, "respuesta_admin": 1, "cliente_id": 1, "destacada": 1}
    ).sort(sort_field, -1).skip(skip).limit(por_pagina)

    for r in cursor:
        r["_id"] = str(r["_id"])
        resultado.append(r)

    total = reviews.count_documents({"hotel_id": hotel_id, "estado": "publicada"})
    return {"total": total, "pagina": pagina, "resenas": resultado}


# ══════════════════════════════════════════════════════════════
# RF6 — Historial de reseñas del cliente
# GET /cliente/{cliente_id}/resenas?orden=fecha|hotel
# ══════════════════════════════════════════════════════════════
@app.get("/cliente/{cliente_id}/resenas")
def historial_cliente(cliente_id: int, orden: str = "fecha"):
    sort_field = "fecha_creacion" if orden == "fecha" else "hotel_nombre"
    sort_dir   = -1 if orden == "fecha" else 1

    cursor = reviews.find(
        {"cliente_id": cliente_id},
        {"_id": 1, "hotel_nombre": 1, "hotel_ciudad": 1, "calificacion": 1,
         "texto": 1, "fecha_creacion": 1, "estado": 1,
         "total_votos": 1, "respuesta_admin": 1}
    ).sort(sort_field, sort_dir)

    resultado = []
    for r in cursor:
        r["_id"] = str(r["_id"])
        resultado.append(r)
    return {"resenas": resultado}


# ══════════════════════════════════════════════════════════════
# RF1 — Crear reseña
# POST /resenas
# Body: { hotel_id, hotel_nombre, hotel_ciudad, cliente_id,
#         reserva_id, calificacion, texto }
# ══════════════════════════════════════════════════════════════
@app.post("/resenas")
def crear_resena(datos: dict):
    campos = ["hotel_id","hotel_nombre","hotel_ciudad","cliente_id","reserva_id","calificacion","texto"]
    for c in campos:
        if c not in datos:
            raise HTTPException(status_code=400, detail=f"Campo requerido faltante: {c}")

    if not (1 <= int(datos["calificacion"]) <= 5):
        raise HTTPException(status_code=400, detail="La calificacion debe estar entre 1 y 5")

    if len(datos["texto"]) < 10:
        raise HTTPException(status_code=400, detail="El texto debe tener al menos 10 caracteres")

    existente = reviews.find_one({"reserva_id": int(datos["reserva_id"])})
    if existente:
        raise HTTPException(status_code=409, detail="Ya existe una reseña para esta reserva")

    doc = {
        "hotel_id":        int(datos["hotel_id"]),
        "hotel_nombre":    datos["hotel_nombre"],
        "hotel_ciudad":    datos["hotel_ciudad"],
        "cliente_id":      int(datos["cliente_id"]),
        "reserva_id":      int(datos["reserva_id"]),
        "calificacion":    int(datos["calificacion"]),
        "texto":           datos["texto"],
        "fecha_creacion":  datetime.utcnow().isoformat(),
        "fecha_edicion":   None,
        "estado":          "publicada",
        "destacada":       False,
        "votos_utilidad":  [],
        "total_votos":     0,
        "respuesta_admin": None
    }
    result = reviews.insert_one(doc)
    return {"mensaje": "Reseña creada", "id": str(result.inserted_id)}


# ══════════════════════════════════════════════════════════════
# RF2 — Editar reseña
# PUT /resenas/{id}
# Body: { calificacion?, texto? }
# ══════════════════════════════════════════════════════════════
@app.put("/resenas/{id}")
def editar_resena(id: str, datos: dict):
    update = {}
    if "calificacion" in datos:
        if not (1 <= int(datos["calificacion"]) <= 5):
            raise HTTPException(status_code=400, detail="La calificacion debe estar entre 1 y 5")
        update["calificacion"] = int(datos["calificacion"])
    if "texto" in datos:
        if len(datos["texto"]) < 10:
            raise HTTPException(status_code=400, detail="El texto debe tener al menos 10 caracteres")
        update["texto"] = datos["texto"]
    if not update:
        raise HTTPException(status_code=400, detail="Nada que actualizar")

    update["fecha_edicion"] = datetime.utcnow().isoformat()
    result = reviews.update_one({"_id": ObjectId(id)}, {"$set": update})
    if result.matched_count == 0:
        raise HTTPException(status_code=404, detail="Reseña no encontrada")
    return {"mensaje": "Reseña actualizada"}


# ══════════════════════════════════════════════════════════════
# RF3 — Eliminar reseña (cliente)
# DELETE /resenas/{id}
# ══════════════════════════════════════════════════════════════
@app.delete("/resenas/{id}")
def eliminar_resena(id: str):
    result = reviews.update_one(
        {"_id": ObjectId(id)},
        {"$set": {"estado": "eliminada"}}
    )
    if result.matched_count == 0:
        raise HTTPException(status_code=404, detail="Reseña no encontrada")
    return {"mensaje": "Reseña eliminada"}


# ══════════════════════════════════════════════════════════════
# RF5 — Marcar reseña como útil
# POST /resenas/{id}/votar
# Body: { cliente_id }
# ══════════════════════════════════════════════════════════════
@app.post("/resenas/{id}/votar")
def votar_resena(id: str, datos: dict):
    cliente_id = int(datos.get("cliente_id", 0))
    if not cliente_id:
        raise HTTPException(status_code=400, detail="cliente_id requerido")

    review = reviews.find_one({"_id": ObjectId(id)})
    if not review:
        raise HTTPException(status_code=404, detail="Reseña no encontrada")
    if cliente_id in review.get("votos_utilidad", []):
        raise HTTPException(status_code=409, detail="Ya votaste por esta reseña")

    reviews.update_one(
        {"_id": ObjectId(id)},
        {"$push": {"votos_utilidad": cliente_id}, "$inc": {"total_votos": 1}}
    )
    return {"mensaje": "Voto registrado"}


# ══════════════════════════════════════════════════════════════
# RF7 — Responder / editar respuesta del admin
# POST /resenas/{id}/respuesta
# Body: { admin_id, texto }
# ══════════════════════════════════════════════════════════════
@app.post("/resenas/{id}/respuesta")
def responder_resena(id: str, datos: dict):
    if "admin_id" not in datos or "texto" not in datos:
        raise HTTPException(status_code=400, detail="admin_id y texto son requeridos")
    if len(datos["texto"]) < 5:
        raise HTTPException(status_code=400, detail="La respuesta debe tener al menos 5 caracteres")

    review = reviews.find_one({"_id": ObjectId(id)})
    if not review:
        raise HTTPException(status_code=404, detail="Reseña no encontrada")

    ahora = datetime.utcnow().isoformat()
    if review.get("respuesta_admin"):
        respuesta = {
            "admin_id":      int(datos["admin_id"]),
            "texto":         datos["texto"],
            "fecha":         review["respuesta_admin"]["fecha"],
            "fecha_edicion": ahora
        }
    else:
        respuesta = {
            "admin_id":      int(datos["admin_id"]),
            "texto":         datos["texto"],
            "fecha":         ahora,
            "fecha_edicion": None
        }

    reviews.update_one({"_id": ObjectId(id)}, {"$set": {"respuesta_admin": respuesta}})
    return {"mensaje": "Respuesta guardada"}


# ══════════════════════════════════════════════════════════════
# RF8 — Eliminar reseña (administrador por política)
# DELETE /resenas/{id}/admin
# ══════════════════════════════════════════════════════════════
@app.delete("/resenas/{id}/admin")
def eliminar_resena_admin(id: str):
    result = reviews.update_one(
        {"_id": ObjectId(id)},
        {"$set": {"estado": "eliminada"}}
    )
    if result.matched_count == 0:
        raise HTTPException(status_code=404, detail="Reseña no encontrada")
    return {"mensaje": "Reseña eliminada por administrador"}


# ══════════════════════════════════════════════════════════════
# RF9 — Destacar reseña (solo 1 por hotel)
# POST /resenas/{id}/destacar
# Body: { hotel_id }
# ══════════════════════════════════════════════════════════════
@app.post("/resenas/{id}/destacar")
def destacar_resena(id: str, datos: dict):
    hotel_id = int(datos.get("hotel_id", 0))
    if not hotel_id:
        raise HTTPException(status_code=400, detail="hotel_id requerido")

    reviews.update_many(
        {"hotel_id": hotel_id, "destacada": True},
        {"$set": {"destacada": False}}
    )
    result = reviews.update_one(
        {"_id": ObjectId(id)},
        {"$set": {"destacada": True}}
    )
    if result.matched_count == 0:
        raise HTTPException(status_code=404, detail="Reseña no encontrada")
    return {"mensaje": "Reseña destacada"}
