"""
epc_catalogo_utils.py — Normalización canónica de ramas Foton (Inglés/Español)
e iconografía técnica por sistema automotriz.
"""
from __future__ import annotations
import re

# Reglas ordenadas de clasificación y traducción canónica de ramas del EPC Foton
_REGLAS_RAMA: list[tuple[re.Pattern, str, str]] = [
    (re.compile(r"\b(engine|motor|powertrain|cylinder|crankshaft|camshaft|lubrication|oil pump)\b", re.I),
     "Motor y tren motriz", "motor"),
    (re.compile(r"\b(intake|exhaust|admisi[oó]n|escape|muffler|intercooler|air cleaner|silenciador)\b", re.I),
     "Sistema de admisión y escape", "admision"),
    (re.compile(r"\b(fuel|feeding|alimentaci[oó]n|combustible|inyecci[oó]n|tanque)\b", re.I),
     "Sistema de combustible", "combustible"),
    (re.compile(r"\b(cooling|refrigeraci[oó]n|enfriamiento|radiator|radiador)\b", re.I),
     "Sistema de refrigeración", "refrigeracion"),
    (re.compile(r"\b(clutch|embrague)\b", re.I),
     "Sistema de embrague", "transmision"),
    (re.compile(r"\b(transmission|transmisi[oó]n|driving|tracci[oó]n|gearbox|caja de cambios|propeller shaft|card[aá]n)\b", re.I),
     "Sistema de transmisión", "transmision"),
    (re.compile(r"\b(front axle|rear axle|drive axle|eje delantero|eje trasero|diferencial|puente)\b", re.I),
     "Ejes y diferencial", "ejes"),
    (re.compile(r"\b(four assembly|cuatro ruedas|wheel|rueda|neum[aá]tico|rim|hub)\b", re.I),
     "Conjunto de ruedas y cubos", "ruedas"),
    (re.compile(r"\b(suspensi[oó]n|spring|muelle|ballesta|shock absorber|amortiguador)\b", re.I),
     "Sistema de suspensión", "suspension"),
    (re.compile(r"\b(steering|direcci[oó]n)\b", re.I),
     "Sistema de dirección", "direccion"),
    (re.compile(r"\b(brak(e|ing)|freno|abs)\b", re.I),
     "Sistema de frenos", "frenos"),
    (re.compile(r"\b(frame|chassis|chasis|bastidor)\b", re.I),
     "Chasis y bastidor", "chasis"),
    (re.compile(r"\b(cargo compartment|compartimento de carga|plat[oó]n|tolva|caja de carga)\b", re.I),
     "Compartimento de carga y techo", "carga"),
    (re.compile(r"\b(body|trim|interior|cab(in)?|carrocer[ií]a|moldura|cabina|door|puerta|seat|asiento|bumper|parachoques)\b", re.I),
     "Carrocería, cabina y molduras", "cabina"),
    (re.compile(r"\b(electr(ical|ic|onic)|el[eé]ctrico|harness|arn[eé]s|lighting|iluminaci[oó]n|battery|bater[ií]a|instrument)\b", re.I),
     "Sistema eléctrico e instrumentos", "electrico"),
    (re.compile(r"\b(hvac|air condition(ing)?|aire acondicionado|calefacci[oó]n|ventilaci[oó]n)\b", re.I),
     "Climatización y aire acondicionado", "clima"),
    (re.compile(r"\b(attachments?|accesorios?|implementos?|tools?|herramientas?|emblems?|labels?|device|other|otros)\b", re.I),
     "Accesorios e implementos", "accesorios"),
]


def canonizar_rama(rama_raw: str) -> tuple[str, str]:
    """
    Recibe el nombre crudo de la rama (en inglés, español o mixto chino/inglés)
    y devuelve (nombre_canonico_es, categoria_icono).
    """
    limpio = (rama_raw or "").strip()
    if not limpio:
        return ("General", "general")

    # Quitar prefijo chino si viene separado por '/'
    if "/" in limpio:
        partes = [p.strip() for p in limpio.split("/") if p.strip()]
        if partes:
            limpio = partes[-1]

    for patron, nombre_es, icono in _REGLAS_RAMA:
        if patron.search(limpio):
            return (nombre_es, icono)

    # Capitalizar limpio si no cayó en ninguna regla conocida
    return (limpio[:1].upper() + limpio[1:], "general")
