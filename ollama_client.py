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


class ToolsNotSupported(Exception):
    """Modelul ales nu suportă tool calling (Ollama răspunde cu eroare la parametrul "tools")."""


def chat_completion(model: str, messages: list, timeout: int = 120,
                    tools: list = None, run_tool=None, max_tool_calls: int = 5) -> str:
    """Trimite un istoric de conversație (listă de {role, content}) către Ollama
    și returnează răspunsul modelului. Folosit de modul conversațional (chat.py).

    Cu tools + run_tool: dacă modelul cere un tool, îl executăm cu run_tool(name, arguments)
    (returnează textul rezultatului), trimitem rezultatul cu role "tool" și repetăm, maxim max_tool_calls apeluri.
    Mesajele de tool sunt adăugate direct în messages. Ridică ToolsNotSupported
    dacă modelul nu acceptă tools."""
    tool_calls_done = 0
    try:
        while True:
            payload = {"model": model, "messages": messages, "stream": False}
            # după limită, cerem răspunsul final fără tools
            if tools and tool_calls_done < max_tool_calls:
                payload["tools"] = tools
            response = requests.post(OLLAMA_CHAT_URL, json=payload, timeout=timeout)
            if "tools" in payload and response.status_code == 400 and "does not support tools" in response.text:
                raise ToolsNotSupported(response.text)
            response.raise_for_status()
            message = response.json()["message"]
            tool_calls = message.get("tool_calls") or []
            if not tool_calls or "tools" not in payload:
                return message.get("content", "")

            messages.append(message)
            for call in tool_calls:
                name = call.get("function", {}).get("name", "")
                arguments = call.get("function", {}).get("arguments") or {}
                if isinstance(arguments, str):
                    try:
                        arguments = json.loads(arguments)
                    except json.JSONDecodeError:
                        arguments = {}
                if tool_calls_done < max_tool_calls:
                    content = run_tool(name, arguments if isinstance(arguments, dict) else {})
                    tool_calls_done += 1
                else:
                    content = f"Error: tool call limit reached ({max_tool_calls} per message)."
                messages.append({"role": "tool", "tool_name": name, "content": content})
    except ToolsNotSupported:
        raise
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
5. Tratează spațiul liber pe disc raportat ca o valoare verificată; nu cere utilizatorului să o
    verifice din nou.
6. Scrie corect gramatical.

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
