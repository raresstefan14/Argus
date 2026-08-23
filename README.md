<p align="center">
  <img src="assets/logo.png" alt="Argus logo" width="180">
</p>

# Argus — Local Offline System Copilot

Copilot de diagnostic care rulează 100% local: citește CPU/RAM/procese/conexiuni de
rețea de pe calculatorul tău și folosește un model LLM local (prin Ollama) ca să-ți
explice ce vede — în stilul potrivit pentru tine (cybersecurity / programator /
student / netehnic).

Nicio dată nu iese pe internet. Modelul rulează pe propriul tău calculator.

## 1. Instalează Ollama
Descarcă de pe https://ollama.com și instalează-l (Windows/Mac/Linux).

Apoi descarcă un model (recomandat pentru laptop-uri normale, fără GPU puternic):
```bash
ollama pull llama3.2
```
(modelul are ~2GB, e suficient de rapid pe CPU pentru acest proiect)

## 2. Instalează dependențele Python
```bash
pip install -r requirements.txt
```

## 3. Rulează copilotul
```bash
python main.py --persona student
```

Opțiuni:
- `--persona` → `cybersecurity`, `programmer`, `student`, sau `nontechnical`
- `--model` → orice model ai descărcat în Ollama (implicit `llama3.2`)
- `--save-report` → salvează raportul brut JSON local, util pentru debugging

Exemplu:
```bash
python main.py --persona cybersecurity --model llama3.2
```

## Structura proiectului
```
collector.py       # Adună datele: CPU, RAM, disc, procese, conexiuni de rețea
personas.py         # Cele 4 stiluri de explicație
ollama_client.py    # Trimite raportul către modelul local și primește diagnosticul
main.py              # Punctul de intrare (CLI)
```

## Ce urmează (roadmap, nu e implementat încă)
- [ ] Integrare NetScanner (scanare porturi + servicii pe rețeaua locală) ca modul separat
- [ ] Rulare continuă în fundal + alertare când apare ceva nou/suspect
- [ ] Interfață grafică simplă (în loc de linia de comandă)
- [ ] Detectare automată a persoanei (în loc de flag manual), pe baza modului în care
      utilizatorul pune întrebări
- [ ] Bază locală de semnături/CVE-uri cunoscute, pentru cross-reference offline

## Notă despre permisiuni
Pe unele sisteme (mai ales Windows/macOS), citirea conexiunilor de rețea per-proces
necesită drepturi de administrator. Dacă vezi un mesaj de "acces refuzat", încearcă
să rulezi cu `sudo` (Linux/Mac) sau ca administrator (Windows) — sau ignoră deocamdată,
restul raportului (CPU/RAM/procese) funcționează oricum fără drepturi speciale.
