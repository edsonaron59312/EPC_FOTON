import xml.etree.ElementTree as ET
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
xml_path = BASE_DIR / "resultados_epc" / "c3d" / "C3D_1S10371100001_T_A" / "C3D_1S10371100001_T.interactivity.xml"

if not xml_path.exists():
    c3d_dir = BASE_DIR / "resultados_epc" / "c3d"
    xml_path = next(c3d_dir.glob("*/*.interactivity.xml"))

tree = ET.parse(xml_path)
root = tree.getroot()

print("=" * 60)
print("1. MUESTRA DE NODOS <part> EN <parts>:")
print("=" * 60)
for p in list(root.iter('part'))[:3]:
    print(f"Tag: <{p.tag}> | Atributos: {p.attrib}")
    for h in list(p)[:4]:
        print(f"   Hijo: <{h.tag}> {h.attrib} -> {(h.text or '').strip()}")

print("\n" + "=" * 60)
print("2. MUESTRA DE NODOS <view> EN <views>:")
print("=" * 60)
for v in list(root.iter('view'))[:3]:
    print(f"Tag: <{v.tag}> | Atributos: {v.attrib}")
    for h in list(v)[:5]:
        print(f"   Hijo: <{h.tag}> {h.attrib} -> {(h.text or '').strip()}")

print("\n" + "=" * 60)
print("3. MUESTRA DE FILAS <row> O <item> EN <dplist> / <table>:")
print("=" * 60)
for r in list(root.iter('row'))[:2]:
    print(f"Fila <row>: {r.attrib}")
    for e in list(r):
        print(f"   <entry>: {e.attrib} -> {''.join(e.itertext()).strip()}")