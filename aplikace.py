import json
import math
import tkinter as tk
from tkinter import filedialog, messagebox, scrolledtext
import ezdxf
from openai import OpenAI
from shapely.geometry import Polygon, MultiLineString
from shapely.ops import polygonize
import threading

klient = OpenAI()

# ===== FUNKCE PRO PRÁCI S VÝKRESEM =====

def nacti_mistnosti(soubor):
    doc = ezdxf.readfile(soubor)
    msp = doc.modelspace()
    lines = []
    mistnosti = []
    for entita in msp:
        typ = entita.dxftype()
        if typ == "LWPOLYLINE" and entita.is_closed:
            body = [(p[0], p[1]) for p in entita.get_points()]
            polygon = Polygon(body)
            plocha = polygon.area / 1_000_000
            if plocha > 1:
                mistnosti.append({
                    "id": len(mistnosti) + 1,
                    "plocha_m2": round(plocha, 1),
                    "polygon": polygon,
                    "steny": body
                })
        if typ == "LINE":
            start = (entita.dxf.start.x, entita.dxf.start.y)
            end = (entita.dxf.end.x, entita.dxf.end.y)
            lines.append((start, end))
    if lines:
        multi = MultiLineString(lines)
        for poly in polygonize(multi):
            plocha = poly.area / 1_000_000
            if plocha > 1:
                mistnosti.append({
                    "id": len(mistnosti) + 1,
                    "plocha_m2": round(plocha, 1),
                    "polygon": poly,
                    "steny": list(poly.exterior.coords)
                })
    return mistnosti

def parsuj_prikaz(text, mistnosti):
    seznam = [f"č.{m['id']} ({m['plocha_m2']} m²)" for m in mistnosti]
    odpoved = klient.chat.completions.create(
        model="gpt-4o-mini",
        messages=[
            {
                "role": "system",
                "content": f"""Jsi asistent pro elektroprojekci bytů.
Dostupné místnosti: {', '.join(seznam)}
Vrať POUZE JSON, žádný jiný text:
{{"mistnost_id": cislo, "pocet": cislo, "typ": "zasuvka"}}
Pokud místnost není specifikována, použij id 1."""
            },
            {"role": "user", "content": text}
        ]
    )
    return json.loads(odpoved.choices[0].message.content)

def vloz_zasuvky(soubor_in, soubor_out, mistnost, pocet):
    doc = ezdxf.readfile(soubor_in)
    msp = doc.modelspace()
    if "E-ZASUVKY" not in doc.layers:
        doc.layers.add(name="E-ZASUVKY", color=3)
    nazev_bloku = "ZASUVKA_230V"
    if nazev_bloku not in doc.blocks:
        b = doc.blocks.new(name=nazev_bloku)
        b.add_lwpolyline([(0,0),(60,0),(60,60),(0,60)], close=True)
        b.add_circle(center=(30,30), radius=15)
        b.add_line(start=(30,0), end=(30,-25))
    steny = mistnost["steny"]
    if steny[0] == steny[-1]:
        steny = steny[:-1]
    usecky = []
    for i in range(len(steny)):
        s = steny[i]
        e = steny[(i + 1) % len(steny)]
        dx = e[0] - s[0]
        dy = e[1] - s[1]
        delka = math.sqrt(dx*dx + dy*dy)
        if delka > 0:
            uhel = math.degrees(math.atan2(dy, dx)) - 90
            usecky.append({"start": s, "end": e, "delka": delka, "uhel": uhel})
    obvod = sum(u["delka"] for u in usecky)
    krok = obvod / (pocet + 1)
    zb = krok
    pozice = []
    for u in usecky:
        while zb <= u["delka"]:
            t = zb / u["delka"]
            x = u["start"][0] + t * (u["end"][0] - u["start"][0])
            y = u["start"][1] + t * (u["end"][1] - u["start"][1])
            pozice.append({"x": round(x), "y": round(y), "uhel": round(u["uhel"])})
            zb += krok
        zb -= u["delka"]
    for pos in pozice[:pocet]:
        msp.add_blockref(
            nazev_bloku,
            insert=(pos["x"], pos["y"]),
            dxfattribs={"layer": "E-ZASUVKY", "rotation": pos["uhel"]}
        )
    doc.saveas(soubor_out)
    return len(pozice[:pocet])

# ===== GUI APLIKACE =====

class ElektroprojekceApp:
    def __init__(self, root):
        self.root = root
        self.root.title("AI Elektroprojekce")
        self.root.geometry("600x500")
        self.root.configure(bg="#f0f0f0")
        
        self.soubor = None
        self.mistnosti = []
        
        self.vytvor_gui()
    
    def vytvor_gui(self):
        # Nadpis
        nadpis = tk.Label(
            self.root,
            text="AI Elektroprojekce",
            font=("Helvetica", 20, "bold"),
            bg="#f0f0f0",
            fg="#2c3e50"
        )
        nadpis.pack(pady=20)
        
        # Tlačítko načíst výkres
        self.btn_nacist = tk.Button(
            self.root,
            text="📂  Načíst DXF výkres",
            font=("Helvetica", 13),
            bg="#3498db",
            fg="white",
            padx=20,
            pady=10,
            relief="flat",
            cursor="hand2",
            command=self.nacist_vykres
        )
        self.btn_nacist.pack(pady=10)
        
        # Info o souboru
        self.label_soubor = tk.Label(
            self.root,
            text="Žádný soubor nenačten",
            font=("Helvetica", 11),
            bg="#f0f0f0",
            fg="#7f8c8d"
        )
        self.label_soubor.pack()
        
        # Pole pro příkaz
        tk.Label(
            self.root,
            text="Zadej příkaz:",
            font=("Helvetica", 12),
            bg="#f0f0f0",
            fg="#2c3e50"
        ).pack(pady=(20, 5))
        
        self.pole_prikaz = tk.Entry(
            self.root,
            font=("Helvetica", 12),
            width=45,
            relief="solid",
            bd=1
        )
        self.pole_prikaz.pack(pady=5)
        self.pole_prikaz.insert(0, "např. dej 5 zásuvek do místnosti 1")
        self.pole_prikaz.bind("<FocusIn>", self.vymaz_placeholder)
        
        # Tlačítko spustit
        self.btn_spustit = tk.Button(
            self.root,
            text="⚡  Vložit zásuvky",
            font=("Helvetica", 13),
            bg="#2ecc71",
            fg="white",
            padx=20,
            pady=10,
            relief="flat",
            cursor="hand2",
            command=self.spustit,
            state="disabled"
        )
        self.btn_spustit.pack(pady=15)
        
        # Log okno
        self.log = scrolledtext.ScrolledText(
            self.root,
            height=8,
            font=("Courier", 10),
            bg="#2c3e50",
            fg="#ecf0f1",
            relief="flat"
        )
        self.log.pack(padx=20, pady=10, fill="x")
        
        self.log_zprava("Aplikace připravena. Načti DXF výkres.")
    
    def vymaz_placeholder(self, event):
        if self.pole_prikaz.get() == "např. dej 5 zásuvek do místnosti 1":
            self.pole_prikaz.delete(0, tk.END)
    
    def log_zprava(self, text):
        self.log.insert(tk.END, f"→ {text}\n")
        self.log.see(tk.END)
    
    def nacist_vykres(self):
        soubor = filedialog.askopenfilename(
            title="Vyber DXF výkres",
            filetypes=[("DXF soubory", "*.dxf"), ("Všechny soubory", "*.*")]
        )
        if soubor:
            self.soubor = soubor
            nazev = soubor.split("/")[-1]
            self.label_soubor.config(text=f"✅ {nazev}", fg="#27ae60")
            self.log_zprava(f"Načítám výkres: {nazev}")
            
            try:
                self.mistnosti = nacti_mistnosti(soubor)
                self.log_zprava(f"Nalezeno {len(self.mistnosti)} místností:")
                for m in self.mistnosti:
                    self.log_zprava(f"   Místnost č.{m['id']}: {m['plocha_m2']} m²")
                self.btn_spustit.config(state="normal")
            except Exception as e:
                self.log_zprava(f"Chyba: {e}")
    
    def spustit(self):
        prikaz = self.pole_prikaz.get()
        if not prikaz or prikaz == "např. dej 5 zásuvek do místnosti 1":
            messagebox.showwarning("Chyba", "Zadej příkaz!")
            return
        
        self.btn_spustit.config(state="disabled", text="Zpracovávám...")
        self.log_zprava(f"Příkaz: {prikaz}")
        
        # Spustíme v samostatném vlákně aby GUI nezamrzlo
        thread = threading.Thread(target=self.zpracuj, args=(prikaz,))
        thread.start()
    
    def zpracuj(self, prikaz):
        try:
            self.log_zprava("AI analyzuje příkaz...")
            akce = parsuj_prikaz(prikaz, self.mistnosti)
            self.log_zprava(f"Pochopil jsem: místnost č.{akce['mistnost_id']}, {akce['pocet']} zásuvek")
            
            cilova = next(m for m in self.mistnosti if m["id"] == akce["mistnost_id"])
            
            vystup = self.soubor.replace(".dxf", "_elektro.dxf")
            pocet = vloz_zasuvky(self.soubor, vystup, cilova, akce["pocet"])
            
            self.log_zprava(f"Hotovo! Vloženo {pocet} zásuvek.")
            self.log_zprava(f"Uloženo jako: {vystup.split('/')[-1]}")
            
            messagebox.showinfo("Hotovo!", f"Vloženo {pocet} zásuvek.\nSoubor uložen jako:\n{vystup.split('/')[-1]}")
        
        except Exception as e:
            self.log_zprava(f"Chyba: {e}")
        
        finally:
            self.btn_spustit.config(state="normal", text="⚡  Vložit zásuvky")

# ===== SPUSTIT APLIKACI =====
if __name__ == "__main__":
    root = tk.Tk()
    app = ElektroprojekceApp(root)
    root.mainloop()