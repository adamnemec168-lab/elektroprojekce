import ezdxf
import math

doc = ezdxf.new()
msp = doc.modelspace()

# Vrstvy
doc.layers.add(name="STENY", color=7)
doc.layers.add(name="DVERE", color=3)
doc.layers.add(name="POPIS", color=2)

def stena(x1, y1, x2, y2):
    msp.add_line((x1,y1), (x2,y2), dxfattribs={"layer": "STENY"})

def popis(text, x, y):
    msp.add_text(text, dxfattribs={"insert": (x,y), "height": 180, "layer": "POPIS"})

def dvere(x, y, smer, sirka=800):
    """
    Dveře = zárubeň (čára) + oblouk otevírání.
    smer: 0=doprava, 90=nahoru, 180=doleva, 270=dolů
    """
    rad = math.radians(smer)
    # Konec zárubeň
    ex = x + math.cos(rad) * sirka
    ey = y + math.sin(rad) * sirka
    msp.add_line((x,y), (ex,ey), dxfattribs={"layer": "DVERE"})
    # Oblouk — kolmo na zárubeň
    rad_oblouk = math.radians(smer + 90)
    # Střed oblouku je na začátku zárubeň
    start_a = smer + 90
    end_a = smer + 180
    msp.add_arc(
        center=(x, y),
        radius=sirka,
        start_angle=smer,
        end_angle=smer + 90,
        dxfattribs={"layer": "DVERE"}
    )

# ===== PŮDORYS BYTU 2+kk =====
#
#  +------------------+--------+
#  |                  |        |
#  |    loznice       |koupelna|
#  |    3500x3500     |2500x2500
#  |                  |        |
#  +--------+---------+--------+
#  |        |                  |
#  | chodba | obyvaci_pokoj    |
#  | 1500x  | + kuchyn         |
#  | 4500   | 6000x4500        |
#  |        |                  |
#  +--------+------------------+
#
# Celý byt: 7500 x 8000 mm

# === VNĚJŠÍ STĚNY ===
stena(0, 0, 7500, 0)      # spodní
stena(7500, 0, 7500, 8000) # pravá
stena(7500, 8000, 0, 8000) # horní
stena(0, 8000, 0, 0)       # levá

# === VNITŘNÍ STĚNY ===
# Chodba — svislá stěna
stena(1500, 0, 1500, 4500)

# Chodba — vodorovná stěna (odděluje chodbu od ložnice)
stena(0, 4500, 1500, 4500)

# Ložnice — pravá stěna
stena(5000, 4500, 5000, 8000)

# Koupelna — spodní stěna
stena(5000, 5500, 7500, 5500)

# Kuchyň — spodní stěna (odděluje kuchyň od koupelny)
stena(5000, 5500, 5000, 4500)

# === DVEŘE ===
# Vchodové dveře — levá vnější stěna, dole (900mm, otevírají se doprava dovnitř)
# Otvor ve stěně: y=1000 až y=1900
stena(0, 0, 0, 1000)          # stěna pod dveřmi
stena(0, 1900, 0, 4500)       # stěna nad dveřmi
dvere(0, 1000, 0, 900)        # dveře otevírají doprava

# Dveře chodba → obývací pokoj (800mm)
# Otvor ve stěně x=1500: y=500 až y=1300
stena(1500, 0, 1500, 500)
stena(1500, 1300, 1500, 4500)
dvere(1500, 1300, 180, 800)   # otevírají doleva do obýváku

# Dveře chodba → ložnice (800mm)
# Otvor ve stěně y=4500: x=0 až x=800
stena(800, 4500, 1500, 4500)
dvere(800, 4500, 270, 800)    # otevírají dolů do chodby

# Dveře chodba → koupelna (700mm)
# Otvor ve stěně x=1500: y=3200 až y=3900
stena(1500, 3900, 1500, 4500)
# koupelna je vpravo od chodby — ale v tomto layoutu koupelna není přímo u chodby
# takže dveře koupelny jsou z obýváku: x=5000, y=4500 až y=5200
stena(5000, 4500, 5000, 4800)
stena(5000, 5500, 5000, 5500)
dvere(5000, 5200, 0, 700)     # otevírají doprava do koupelny

# === POPISKY MÍSTNOSTÍ ===
popis("chodba",         200,  2000)
popis("obyvaci_pokoj", 3000,  2000)
popis("loznice",       2500,  6000)
popis("koupelna",      5800,  6500)
popis("kuchyn",        5800,  7500)

# === TEXTOVÝ POPIS DVEŘÍ (pro detekci) ===
# Přidáme atributové značky u dveří aby aplikace věděla kde jsou
msp.add_text("DVERE_VCHOD",   dxfattribs={"insert": (100, 1400),  "height": 100, "layer": "DVERE"})
msp.add_text("DVERE_OBYVAK",  dxfattribs={"insert": (1600, 900),  "height": 100, "layer": "DVERE"})
msp.add_text("DVERE_LOZNICE", dxfattribs={"insert": (300, 4600),  "height": 100, "layer": "DVERE"})
msp.add_text("DVERE_KOUPELNA",dxfattribs={"insert": (5100, 4900), "height": 100, "layer": "DVERE"})

doc.saveas("/Users/adamnemec/elektroprojekce/byt_dvere.dxf")
print("Hotovo! byt_dvere.dxf uložen.")
