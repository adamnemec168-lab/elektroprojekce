import json
import math
import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext
import ezdxf
from openai import OpenAI
from shapely.geometry import Polygon, MultiLineString, Point, LineString
from shapely.ops import polygonize
import threading

klient = OpenAI()

BLOK_ZASUVKA      = "ZASUVKA_230V"
BLOK_ZASUVKA_IP44 = "ZASUVKA_IP44"
BLOK_VYPINAC      = "VYPINAC"
BLOK_SVETLO       = "SVETLO"
BLOK_ROZVADEC     = "ROZVADEC"

VRSTVA_ZASUVKY  = "E-ZASUVKY"
VRSTVA_VYPINACE = "E-VYPINACE"
VRSTVA_SVETLA   = "E-SVETLA"
VRSTVA_ROZVADEC = "E-ROZVADEC"
ELEKTRO_VRSTVY  = [VRSTVA_ZASUVKY, VRSTVA_VYPINACE, VRSTVA_SVETLA, VRSTVA_ROZVADEC]

MAX_ZASUVEK_NA_OKRUH = 10
MIN_OD_ROHU = 200
ODSAZENI = 80

CSN_PRAVIDLA = {
    "obyvaci_pokoj": {"zasuvky": 6,  "svetla": 1},
    "loznice":       {"zasuvky": 4,  "svetla": 1},
    "kuchyn":        {"zasuvky": 6,  "svetla": 1},
    "koupelna":      {"zasuvky": 1,  "svetla": 1, "ip44": True},
    "chodba":        {"zasuvky": 1,  "svetla": 1},
    "default":       {"zasuvky": 3,  "svetla": 1},
}

# ===== BLOKY =====
def vytvor_bloky(doc):
    if BLOK_ZASUVKA not in doc.blocks:
        b = doc.blocks.new(name=BLOK_ZASUVKA)
        b.add_lwpolyline([(-60,-60),(60,-60),(60,60),(-60,60)], close=True)
        b.add_line(start=(-38,-38), end=(38,38))
        b.add_line(start=(38,-38), end=(-38,38))

    if BLOK_ZASUVKA_IP44 not in doc.blocks:
        b = doc.blocks.new(name=BLOK_ZASUVKA_IP44)
        b.add_lwpolyline([(-60,-60),(60,-60),(60,60),(-60,60)], close=True)
        b.add_line(start=(-38,-38), end=(38,38))
        b.add_line(start=(38,-38), end=(-38,38))
        b.add_circle(center=(0,0), radius=22)

    if BLOK_VYPINAC not in doc.blocks:
        b = doc.blocks.new(name=BLOK_VYPINAC)
        b.add_lwpolyline([(-60,-60),(60,-60),(60,60),(-60,60)], close=True)
        b.add_circle(center=(0,0), radius=32)

    if BLOK_SVETLO not in doc.blocks:
        b = doc.blocks.new(name=BLOK_SVETLO)
        b.add_circle(center=(0,0), radius=120)
        b.add_line(start=(-85,-85), end=(85,85))
        b.add_line(start=(85,-85), end=(-85,85))

    if BLOK_ROZVADEC not in doc.blocks:
        b = doc.blocks.new(name=BLOK_ROZVADEC)
        b.add_lwpolyline([(-150,-200),(150,-200),(150,200),(-150,200)], close=True)
        b.add_text("R", dxfattribs={"insert": (-50,-75), "height": 150})

# ===== VYMAZÁNÍ STARÉHO ELEKTRA =====
def vymaz_stare_elektro(msp):
    ke_smazani = []
    for entita in msp:
        try:
            if entita.dxf.layer in ELEKTRO_VRSTVY:
                ke_smazani.append(entita)
        except:
            pass
    for e in ke_smazani:
        msp.delete_entity(e)

# ===== DETEKCE DVEŘÍ =====
def nacti_dvere(msp):
    """
    Detekuje dveře z výkresu.
    Dveře = ARC na vrstvě DVERE nebo bloky s názvem obsahujícím 'door'/'dver'.
    Vrátí seznam bodů kde jsou dveře (střed oblouku = bod u stěny).
    """
    dvere = []
    for entita in msp:
        typ = entita.dxftype()
        if typ == "ARC" and entita.dxf.layer == "DVERE":
            dvere.append({
                "x": entita.dxf.center.x,
                "y": entita.dxf.center.y,
                "radius": entita.dxf.radius,
                "typ": "arc"
            })
        if typ == "INSERT":
            try:
                nazev = entita.dxf.name.lower()
                if any(k in nazev for k in ["door", "dver", "dvere"]):
                    dvere.append({
                        "x": entita.dxf.insert.x,
                        "y": entita.dxf.insert.y,
                        "radius": 400,
                        "typ": "blok"
                    })
            except:
                pass
    return dvere

def najdi_dvere_u_mistnosti(mistnost, vsechny_dvere, tolerance=300):
    """Najde dveře které leží na hranici dané místnosti."""
    poly = mistnost["polygon"]
    dvere_mistnosti = []
    for d in vsechny_dvere:
        bod = Point(d["x"], d["y"])
        # Dveře jsou na hranici místnosti (ne uvnitř, ne daleko)
        vzdalenost = poly.exterior.distance(bod)
        if vzdalenost < tolerance:
            dvere_mistnosti.append(d)
    return dvere_mistnosti

def pozice_vypinac_u_dveri(mistnost, dvere_mistnosti):
    """
    Umístí vypínač těsně vedle dveří, uvnitř místnosti.
    Pokud nejsou dveře detekovány, použije nejdelší stěnu.
    """
    if dvere_mistnosti:
        # Vezmi první dveře u místnosti
        d = dvere_mistnosti[0]
        dx_in, dy_in = smer_dovnitr(mistnost, d["x"], d["y"])
        # Posuň o šířku dveří + malý offset vedle
        offset_vedle = d.get("radius", 400) + 150
        # Zjisti úhel stěny u dveří
        steny = list(mistnost["steny"])
        if steny[0] == steny[-1]:
            steny = steny[:-1]
        nejblizsi_uhel = 0
        min_dist = float('inf')
        for i in range(len(steny)):
            s = steny[i]
            e = steny[(i+1) % len(steny)]
            line = LineString([s, e])
            dist = line.distance(Point(d["x"], d["y"]))
            if dist < min_dist:
                min_dist = dist
                ddx = e[0] - s[0]
                ddy = e[1] - s[1]
                nejblizsi_uhel = math.degrees(math.atan2(ddy, ddx))
        # Posuň podél stěny o offset_vedle
        rad = math.radians(nejblizsi_uhel)
        vx = d["x"] + math.cos(rad) * offset_vedle + dx_in
        vy = d["y"] + math.sin(rad) * offset_vedle + dy_in
        uhel = nejblizsi_uhel - 90
        return {"x": round(vx), "y": round(vy), "uhel": round(uhel)}
    else:
        return pozice_vypinac_nejdelsi_stena(mistnost)

def pozice_vypinac_nejdelsi_stena(mistnost):
    steny = list(mistnost["steny"])
    if len(steny) > 1 and steny[0] == steny[-1]:
        steny = steny[:-1]
    nejdelsi = None
    max_d = 0
    for i in range(len(steny)):
        s = steny[i]
        e = steny[(i+1) % len(steny)]
        dx = e[0]-s[0]; dy = e[1]-s[1]
        d = math.sqrt(dx*dx+dy*dy)
        if d > max_d:
            max_d = d
            nejdelsi = (s, e, dx, dy, d)
    if not nejdelsi or nejdelsi[4] < 600:
        return None
    s, e, dx, dy, d = nejdelsi
    t = MIN_OD_ROHU / d
    uhel = math.degrees(math.atan2(dy, dx)) - 90
    sx = s[0]+t*dx; sy = s[1]+t*dy
    ox, oy = smer_dovnitr(mistnost, sx, sy)
    return {"x": round(sx+ox), "y": round(sy+oy), "uhel": round(uhel)}

def najdi_vchodove_dvere(vsechny_dvere, mistnosti):
    """Najde vchodové dveře — ty které jsou na vnější hranici bytu."""
    if not vsechny_dvere:
        return None
    # Vchodové dveře jsou typicky u chodby nebo nejmenší místnosti
    chodby = [m for m in mistnosti if m["nazev"] == "chodba"]
    if chodby and vsechny_dvere:
        chodba = chodby[0]
        dvere_chodby = najdi_dvere_u_mistnosti(chodba, vsechny_dvere, tolerance=500)
        if dvere_chodby:
            return dvere_chodby[0]
    return vsechny_dvere[0] if vsechny_dvere else None

# ===== DETEKCE MÍSTNOSTÍ =====
def nacti_mistnosti(soubor):
    doc = ezdxf.readfile(soubor)
    msp = doc.modelspace()
    lines = []
    mistnosti = []
    texty = []

    for entita in msp:
        typ = entita.dxftype()
        if typ == "LWPOLYLINE" and entita.is_closed:
            body = [(p[0], p[1]) for p in entita.get_points()]
            if len(body) >= 4:
                try:
                    polygon = Polygon(body)
                    plocha = polygon.area / 1_000_000
                    if plocha > 2:
                        mistnosti.append({
                            "id": len(mistnosti)+1,
                            "plocha_m2": round(plocha, 1),
                            "polygon": polygon,
                            "steny": body,
                            "nazev": "neznama",
                            "centroid": (polygon.centroid.x, polygon.centroid.y)
                        })
                except:
                    pass
        if typ == "LINE":
            start = (entita.dxf.start.x, entita.dxf.start.y)
            end = (entita.dxf.end.x, entita.dxf.end.y)
            lines.append((start, end))
        if typ in ("TEXT", "MTEXT"):
            try:
                if typ == "TEXT":
                    bod = (entita.dxf.insert.x, entita.dxf.insert.y)
                    obsah = entita.dxf.text.lower()
                else:
                    bod = (entita.dxf.insert.x, entita.dxf.insert.y)
                    obsah = entita.plain_mtext().lower()
                texty.append({"bod": bod, "text": obsah})
            except:
                pass

    if lines:
        multi = MultiLineString(lines)
        for poly in polygonize(multi):
            try:
                plocha = poly.area / 1_000_000
                if plocha > 2:
                    mistnosti.append({
                        "id": len(mistnosti)+1,
                        "plocha_m2": round(plocha, 1),
                        "polygon": poly,
                        "steny": list(poly.exterior.coords),
                        "nazev": "neznama",
                        "centroid": (poly.centroid.x, poly.centroid.y)
                    })
            except:
                pass

    for mistnost in mistnosti:
        poly = mistnost["polygon"]
        for text in texty:
            bod = Point(text["bod"])
            if poly.contains(bod):
                mistnost["nazev"] = urci_typ(text["text"], mistnost["plocha_m2"])
                break
        if mistnost["nazev"] == "neznama":
            mistnost["nazev"] = urci_typ("", mistnost["plocha_m2"])

    return mistnosti

def urci_typ(text, plocha):
    text = text.lower()
    if any(k in text for k in ["obýv","obyv","salon","pokoj"]):
        return "obyvaci_pokoj"
    if any(k in text for k in ["lož","loz","spac","ložnice"]):
        return "loznice"
    if any(k in text for k in ["kuchy","kuchyň"]):
        return "kuchyn"
    if any(k in text for k in ["koupel","wc","záchod","koupelna"]):
        return "koupelna"
    if any(k in text for k in ["chodb","vstup","předsíň","chodba"]):
        return "chodba"
    if plocha > 15: return "obyvaci_pokoj"
    if plocha > 10: return "loznice"
    if plocha > 6:  return "kuchyn"
    if plocha > 3:  return "koupelna"
    return "chodba"

# ===== POZICE =====
def smer_dovnitr(mistnost, bx, by):
    cx, cy = mistnost["centroid"]
    dx = cx-bx; dy = cy-by
    delka = math.sqrt(dx*dx+dy*dy)
    if delka == 0:
        return 0, 0
    return (dx/delka)*ODSAZENI, (dy/delka)*ODSAZENI

def pozice_po_stenach(mistnost, pocet):
    steny = list(mistnost["steny"])
    if len(steny) > 1 and steny[0] == steny[-1]:
        steny = steny[:-1]
    usecky = []
    for i in range(len(steny)):
        s = steny[i]
        e = steny[(i+1) % len(steny)]
        dx = e[0]-s[0]; dy = e[1]-s[1]
        delka = math.sqrt(dx*dx+dy*dy)
        if delka > MIN_OD_ROHU*3:
            uhel = math.degrees(math.atan2(dy,dx))-90
            usecky.append({"start":s,"end":e,"delka":delka,"uhel":uhel})
    if not usecky:
        return []
    celkova = sum(max(0, u["delka"]-2*MIN_OD_ROHU) for u in usecky)
    if celkova <= 0:
        return []
    krok = celkova/(pocet+1)
    pozice = []
    zb = krok
    for u in usecky:
        ef = max(0, u["delka"]-2*MIN_OD_ROHU)
        if ef <= 0:
            continue
        dx = u["end"][0]-u["start"][0]
        dy = u["end"][1]-u["start"][1]
        delka = u["delka"]
        while zb <= ef:
            t = (MIN_OD_ROHU+zb)/delka
            sx = u["start"][0]+t*dx
            sy = u["start"][1]+t*dy
            ox, oy = smer_dovnitr(mistnost, sx, sy)
            pozice.append({"x":round(sx+ox),"y":round(sy+oy),"uhel":round(u["uhel"])})
            zb += krok
        zb -= ef
    return pozice[:pocet]

def pozice_stred(mistnost):
    cx, cy = mistnost["centroid"]
    return {"x": round(cx), "y": round(cy)}

def pozice_rozvadec(mistnosti, vchodove_dvere):
    """Rozvaděč u vchodových dveří, těsně u stěny uvnitř."""
    chodby = [m for m in mistnosti if m["nazev"] == "chodba"]
    m = chodby[0] if chodby else min(mistnosti, key=lambda x: x["plocha_m2"])

    if vchodove_dvere:
        # Umísti rozvaděč vedle vchodových dveří
        dx_in, dy_in = smer_dovnitr(m, vchodove_dvere["x"], vchodove_dvere["y"])
        sirka = vchodove_dvere.get("radius", 900)
        # Najdi úhel stěny u vchodových dveří
        steny = list(m["steny"])
        if steny[0] == steny[-1]:
            steny = steny[:-1]
        min_dist = float('inf')
        uhel_steny = 0
        for i in range(len(steny)):
            s = steny[i]
            e = steny[(i+1) % len(steny)]
            line = LineString([s, e])
            dist = line.distance(Point(vchodove_dvere["x"], vchodove_dvere["y"]))
            if dist < min_dist:
                min_dist = dist
                ddx = e[0]-s[0]; ddy = e[1]-s[1]
                uhel_steny = math.degrees(math.atan2(ddy, ddx))
        rad = math.radians(uhel_steny)
        rx = vchodove_dvere["x"] + math.cos(rad)*(sirka+200) + dx_in*2
        ry = vchodove_dvere["y"] + math.sin(rad)*(sirka+200) + dy_in*2
        return {"x": round(rx), "y": round(ry)}
    else:
        cx, cy = m["centroid"]
        return {"x": round(cx), "y": round(cy)}

# ===== VLOŽENÍ PRVKŮ =====
def vloz_prvky(soubor_in, soubor_out, mistnosti, instrukce):
    doc = ezdxf.readfile(soubor_in)
    msp = doc.modelspace()

    vymaz_stare_elektro(msp)
    vytvor_bloky(doc)

    for vrstva in ELEKTRO_VRSTVY:
        if vrstva not in doc.layers:
            doc.layers.add(name=vrstva)

    # Detekuj dveře
    vsechny_dvere = nacti_dvere(msp)
    vchodove_dvere = najdi_vchodove_dvere(vsechny_dvere, mistnosti)

    statistiky = {"zasuvky":0, "vypinace":0, "svetla":0, "rozvadec":0}
    okruh = 1
    z_v_okruhu = 1
    s_cislo = 1
    vsechny_zasuvky = []

    for mistnost in mistnosti:
        nazev = mistnost["nazev"]
        pravidla = CSN_PRAVIDLA.get(nazev, CSN_PRAVIDLA["default"])
        je_koupelna = pravidla.get("ip44", False)
        blok_z = BLOK_ZASUVKA_IP44 if je_koupelna else BLOK_ZASUVKA
        pocet_z = instrukce.get("zasuvky", pravidla["zasuvky"])

        for pos in pozice_po_stenach(mistnost, pocet_z):
            vsechny_zasuvky.append({"pos": pos, "blok": blok_z})

        # Vypínač u dveří
        dvere_mistnosti = najdi_dvere_u_mistnosti(mistnost, vsechny_dvere)
        pos_v = pozice_vypinac_u_dveri(mistnost, dvere_mistnosti)
        if pos_v:
            msp.add_blockref(BLOK_VYPINAC,
                insert=(pos_v["x"], pos_v["y"]),
                dxfattribs={"layer": VRSTVA_VYPINACE, "rotation": pos_v["uhel"]})
            msp.add_text(f"S{s_cislo}",
                dxfattribs={"layer": VRSTVA_VYPINACE,
                            "insert": (pos_v["x"]+80, pos_v["y"]+80),
                            "height": 100})
            statistiky["vypinace"] += 1

        # Svítidlo — stejné číslo jako vypínač
        pos_s = pozice_stred(mistnost)
        msp.add_blockref(BLOK_SVETLO,
            insert=(pos_s["x"], pos_s["y"]),
            dxfattribs={"layer": VRSTVA_SVETLA, "rotation": 0})
        msp.add_text(f"S{s_cislo}",
            dxfattribs={"layer": VRSTVA_SVETLA,
                        "insert": (pos_s["x"]+140, pos_s["y"]+140),
                        "height": 100})
        statistiky["svetla"] += 1
        s_cislo += 1

    # Zásuvky s okruhy
    for i, z in enumerate(vsechny_zasuvky):
        if i > 0 and i % MAX_ZASUVEK_NA_OKRUH == 0:
            okruh += 1
            z_v_okruhu = 1
        pos = z["pos"]
        msp.add_blockref(z["blok"],
            insert=(pos["x"], pos["y"]),
            dxfattribs={"layer": VRSTVA_ZASUVKY, "rotation": pos["uhel"]})
        msp.add_text(f"Z{okruh}.{z_v_okruhu}",
            dxfattribs={"layer": VRSTVA_ZASUVKY,
                        "insert": (pos["x"]+80, pos["y"]+80),
                        "height": 100})
        statistiky["zasuvky"] += 1
        z_v_okruhu += 1

    # Rozvaděč u vchodových dveří
    pos_r = pozice_rozvadec(mistnosti, vchodove_dvere)
    msp.add_blockref(BLOK_ROZVADEC,
        insert=(pos_r["x"], pos_r["y"]),
        dxfattribs={"layer": VRSTVA_ROZVADEC, "rotation": 0})
    msp.add_text(f"RPO ({okruh} okr.)",
        dxfattribs={"layer": VRSTVA_ROZVADEC,
                    "insert": (pos_r["x"]+200, pos_r["y"]+250),
                    "height": 100})
    statistiky["rozvadec"] = 1

    doc.saveas(soubor_out)
    return statistiky

# ===== AI =====
def parsuj_prikaz(text, mistnosti):
    seznam = [f"č.{m['id']} {m['nazev']} ({m['plocha_m2']} m²)" for m in mistnosti]
    odpoved = klient.chat.completions.create(
        model="gpt-4o-mini",
        messages=[
            {
                "role": "system",
                "content": f"""Jsi asistent pro elektroprojekci bytů dle ČSN 33 2130.
Dostupné místnosti: {', '.join(seznam)}
Vrať POUZE JSON:
{{"mistnost_id": cislo_nebo_null, "zasuvky": cislo_nebo_null, "vse_mistnosti": true_nebo_false}}
Pokud uživatel chce celý byt, dej vse_mistnosti: true.
Pokud nespecifikuje počty, dej null."""
            },
            {"role": "user", "content": text}
        ]
    )
    return json.loads(odpoved.choices[0].message.content)

# ===== GUI =====
class ElektroprojekceApp:
    def __init__(self, root):
        self.root = root
        self.root.title("AI Elektroprojekce v2.0")
        self.root.geometry("660x600")
        self.root.configure(bg="#f0f0f0")
        self.soubor = None
        self.mistnosti = []
        self.vytvor_gui()

    def vytvor_gui(self):
        tk.Label(self.root, text="⚡ AI Elektroprojekce",
            font=("Helvetica", 20, "bold"),
            bg="#f0f0f0", fg="#2c3e50").pack(pady=15)

        self.btn_nacist = tk.Button(self.root,
            text="📂  Načíst DXF výkres",
            font=("Helvetica", 13), bg="#3498db", fg="white",
            padx=20, pady=8, relief="flat", cursor="hand2",
            command=self.nacist_vykres)
        self.btn_nacist.pack(pady=5)

        self.label_soubor = tk.Label(self.root,
            text="Žádný soubor nenačten",
            font=("Helvetica", 11), bg="#f0f0f0", fg="#7f8c8d")
        self.label_soubor.pack()

        tk.Label(self.root, text="Zadej příkaz:",
            font=("Helvetica", 12), bg="#f0f0f0", fg="#2c3e50").pack(pady=(15,3))

        self.pole_prikaz = tk.Entry(self.root,
            font=("Helvetica", 12), width=50, relief="solid", bd=1)
        self.pole_prikaz.pack(pady=3)
        self.pole_prikaz.insert(0, "rozlož elektro do celého bytu dle ČSN")

        tk.Label(self.root,
            text="Např: 'celý byt dle ČSN' | 'v ložnici 4 zásuvky' | 'kuchyň 6 zásuvek'",
            font=("Helvetica", 10), bg="#f0f0f0", fg="#95a5a6").pack()

        frame_btns = tk.Frame(self.root, bg="#f0f0f0")
        frame_btns.pack(pady=12)

        self.btn_spustit = tk.Button(frame_btns,
            text="⚡  Vložit elektro",
            font=("Helvetica", 13), bg="#2ecc71", fg="white",
            padx=15, pady=8, relief="flat", cursor="hand2",
            command=self.spustit, state="disabled")
        self.btn_spustit.pack(side="left", padx=5)

        self.btn_csn = tk.Button(frame_btns,
            text="📋  Celý byt dle ČSN",
            font=("Helvetica", 13), bg="#e67e22", fg="white",
            padx=15, pady=8, relief="flat", cursor="hand2",
            command=self.spustit_csn, state="disabled")
        self.btn_csn.pack(side="left", padx=5)

        self.log = scrolledtext.ScrolledText(self.root,
            height=12, font=("Courier", 10),
            bg="#2c3e50", fg="#ecf0f1", relief="flat")
        self.log.pack(padx=20, pady=10, fill="x")
        self.log_zprava("Aplikace připravena. Načti DXF výkres.")

    def log_zprava(self, text):
        self.log.insert(tk.END, f"→ {text}\n")
        self.log.see(tk.END)

    def nacist_vykres(self):
        soubor = filedialog.askopenfilename(
            title="Vyber DXF výkres",
            filetypes=[("DXF soubory", "*.dxf"), ("Všechny soubory", "*.*")])
        if soubor:
            self.soubor = soubor
            nazev = soubor.split("/")[-1]
            self.label_soubor.config(text=f"✅ {nazev}", fg="#27ae60")
            self.log_zprava(f"Načítám: {nazev}")
            try:
                self.mistnosti = nacti_mistnosti(soubor)
                self.log_zprava(f"Nalezeno {len(self.mistnosti)} místností:")
                for m in self.mistnosti:
                    self.log_zprava(f"   č.{m['id']} {m['nazev']}: {m['plocha_m2']} m²")
                self.btn_spustit.config(state="normal")
                self.btn_csn.config(state="normal")
            except Exception as e:
                self.log_zprava(f"Chyba: {e}")

    def spustit_csn(self):
        self.btn_csn.config(state="disabled", text="Zpracovávám...")
        self.btn_spustit.config(state="disabled")
        self.log_zprava("Spouštím dle ČSN pro celý byt...")
        threading.Thread(target=self.zpracuj_csn).start()

    def zpracuj_csn(self):
        try:
            vystup = self.soubor.replace(".dxf", "_elektro.dxf")
            stats = vloz_prvky(self.soubor, vystup, self.mistnosti, {})
            self.log_zprava("Hotovo!")
            self.log_zprava(f"   Zásuvky: {stats['zasuvky']}")
            self.log_zprava(f"   Vypínače: {stats['vypinace']}")
            self.log_zprava(f"   Svítidla: {stats['svetla']}")
            self.log_zprava(f"   Rozvaděč: {stats['rozvadec']}")
            self.log_zprava(f"Uloženo: {vystup.split('/')[-1]}")
            messagebox.showinfo("Hotovo!",
                f"Elektro vloženo dle ČSN!\n\n"
                f"Zásuvky: {stats['zasuvky']}\n"
                f"Vypínače: {stats['vypinace']}\n"
                f"Svítidla: {stats['svetla']}\n"
                f"Rozvaděč: {stats['rozvadec']}\n\n"
                f"Soubor: {vystup.split('/')[-1]}")
        except Exception as e:
            self.log_zprava(f"Chyba: {e}")
        finally:
            self.btn_spustit.config(state="normal")
            self.btn_csn.config(state="normal", text="📋  Celý byt dle ČSN")

    def spustit(self):
        prikaz = self.pole_prikaz.get()
        if not prikaz:
            messagebox.showwarning("Chyba", "Zadej příkaz!")
            return
        self.btn_spustit.config(state="disabled", text="Zpracovávám...")
        self.btn_csn.config(state="disabled")
        self.log_zprava(f"Příkaz: {prikaz}")
        threading.Thread(target=self.zpracuj, args=(prikaz,)).start()

    def zpracuj(self, prikaz):
        try:
            self.log_zprava("AI analyzuje...")
            akce = parsuj_prikaz(prikaz, self.mistnosti)
            if akce.get("vse_mistnosti"):
                cilove = self.mistnosti
            else:
                mid = akce.get("mistnost_id", 1)
                cilove = [m for m in self.mistnosti if m["id"] == mid]
            instrukce = {}
            if akce.get("zasuvky"):
                instrukce["zasuvky"] = akce["zasuvky"]
            vystup = self.soubor.replace(".dxf", "_elektro.dxf")
            stats = vloz_prvky(self.soubor, vystup, cilove, instrukce)
            self.log_zprava(f"Hotovo! Z:{stats['zasuvky']} V:{stats['vypinace']} S:{stats['svetla']}")
            self.log_zprava(f"Uloženo: {vystup.split('/')[-1]}")
            messagebox.showinfo("Hotovo!",
                f"Zásuvky: {stats['zasuvky']}\nVypínače: {stats['vypinace']}\nSvítidla: {stats['svetla']}\n\n{vystup.split('/')[-1]}")
        except Exception as e:
            self.log_zprava(f"Chyba: {e}")
        finally:
            self.btn_spustit.config(state="normal", text="⚡  Vložit elektro")
            self.btn_csn.config(state="normal")

if __name__ == "__main__":
    root = tk.Tk()
    app = ElektroprojekceApp(root)
    root.mainloop()