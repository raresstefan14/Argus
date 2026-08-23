"""
ollama_client.py — Trimite raportul de diagnostic către un model LLM local (Ollama).
Totul rămâne pe acest calculator — nicio cerere nu iese pe internet.

Cerință: Ollama trebuie să ruleze local (implicit pe http://localhost:11434)
și modelul ales trebuie descărcat în prealabil, ex:
    ollama pull llama3.2
"""

import json
import requests

OLLAMA_URL = "http://localhost:11434/api/generate"
OLLAMA_CHAT_URL = "http://localhost:11434/api/chat"


def chat_completion(model: str, messages: list, timeout: int = 120) -> str:
    """Trimite un istoric de conversație (listă de {role, content}) către Ollama
    și returnează răspunsul modelului. Folosit de modul conversațional (chat.py)."""
    try:
        response = requests.post(
            OLLAMA_CHAT_URL,
            json={"model": model, "messages": messages, "stream": False},
            timeout=timeout,
        )
        response.raise_for_status()
        return response.json()["message"]["content"]
    except requests.exceptions.ConnectionError:
        return (
            "❌ Nu m-am putut conecta la Ollama pe http://localhost:11434.\n"
            "Verifică dacă serviciul Ollama rulează."
        )
    except requests.exceptions.Timeout:
        return "❌ Modelul a durat prea mult să răspundă (timeout)."
    except Exception as e:
        return f"❌ Eroare neașteptată la comunicarea cu Ollama: {e}"


def build_prompt(system_prompt: str, report: dict, flags: dict) -> str:
    flags_json = json.dumps(flags, indent=2, ensure_ascii=False, default=str)
    system_info = report.get("system", {})

    return f"""{system_prompt}

Sistem analizat: {system_info.get('os', 'necunoscut')} ({system_info.get('hostname', '')}), \
{system_info.get('cpu_cores_logical', '?')} nuclee logice.

Mai jos ai o listă de OBSERVAȚII DEJA VERIFICATE de un program (nu de tine) — sunt singurele
lucruri relevante găsite în acest raport:

{flags_json}

Reguli stricte de răspuns:
1. Discută DOAR elementele din lista de mai sus. NU inventa alte procese, conexiuni sau riscuri
   care nu apar explicit acolo.
2. Dacă menționezi un proces sau o conexiune, numește-l EXACT (nume, PID sau IP) — niciodată
   generic ("unele procese", "conexiuni necunoscute").
3. Dacă "nothing_flagged" este true, spune clar și scurt că nu ai găsit nimic neobișnuit — nu
   inventa griji doar ca să pari util.
4. Nu te contrazice: dacă spui că nivelul de risc e scăzut, restul răspunsului trebuie să fie
   consistent cu asta.
5. Scrie corect gramatical.

Structurează răspunsul așa:
**Nivel de risc general**: Scăzut / Mediu / Ridicat
**Observații**: (listă concretă, cu nume exacte — sau "Nimic neobișnuit găsit" dacă e cazul)
**Recomandări**: (doar dacă există observații reale; altfel, o singură propoziție de închidere)"""


def ask_ollama(model: str, system_prompt: str, report: dict, flags: dict, timeout: int = 120) -> str:
    prompt = build_prompt(system_prompt, report, flags)
    try:
        response = requests.post(
            OLLAMA_URL,
            json={"model": model, "prompt": prompt, "stream": False},
            timeout=timeout,
        )
        response.raise_for_status()
        return response.json()["response"]
    except requests.exceptions.ConnectionError:
        return (
            "❌ Nu m-am putut conecta la Ollama pe http://localhost:11434.\n"
            "Verifică dacă serviciul Ollama rulează (comanda 'ollama serve' sau aplicația Ollama)."
        )
    except requests.exceptions.Timeout:
        return "❌ Modelul a durat prea mult să răspundă (timeout). Încearcă un model mai mic sau mărește timeout-ul."
    except Exception as e:
        return f"❌ Eroare neașteptată la comunicarea cu Ollama: {e}"
