# AI Elektroprojekce

Nástroj pro automatické rozmísťování elektroinstalačních prvků (zásuvky, vypínače, světla) do půdorysu bytu ve formátu DXF.

## Co to dělá

- Načte DXF výkres s půdorysem bytu
- Pomocí AI (GPT-4o-mini) rozumí přirozeným příkazům v češtině
- Automaticky rozmístí zásuvky, vypínače a světla podél stěn místností
- Uloží výsledek jako nový DXF soubor připravený pro CAD

## Požadavky

```bash
pip install ezdxf shapely openai
```

Je potřeba nastavit proměnnou prostředí `OPENAI_API_KEY`.

## Spuštění

```bash
python elektro.py
```

## Soubory

| Soubor | Popis |
|--------|-------|
| `elektro.py` | Hlavní aplikace s GUI |
| `aplikace.py` | Starší verze aplikace |
| `test.py` | Skript pro generování testovacího půdorysu |
