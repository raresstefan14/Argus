"""
main.py — Local Offline System Copilot (MVP), one-shot mode.
Run: python main.py --persona student --model llama3.2 --lang english
"""

import argparse
import json
import sys

from settings import load_settings

from collector import build_report
from analyzer import build_flags
from personas import get_system_prompt, PERSONAS, DEFAULT_PERSONA
from ollama_client import ask_ollama


def main():
    parser = argparse.ArgumentParser(
        description="Local diagnostic copilot — analyzes CPU/RAM/processes/network and explains what it sees, tailored to your profile."
    )
    parser.add_argument(
        "--persona",
        choices=list(PERSONAS.keys()),
        default=DEFAULT_PERSONA,
        help="Who are you: cybersecurity, programmer, student, or nontechnical",
    )
    parser.add_argument("--model", default=load_settings()["model"])
    parser.add_argument(
        "--lang",
        default="english",
        help="Response language, e.g.: english, german, french",
    )
    parser.add_argument("--save-report", action="store_true")
    args = parser.parse_args()

    print("🔍 Gathering system data (may take a few seconds)...")
    report = build_report()
    flags = build_flags(report)

    if args.save_report:
        with open("last_report.json", "w", encoding="utf-8") as f:
            json.dump(report, f, indent=2, ensure_ascii=False, default=str)
        print("📄 Report saved to last_report.json")

    print(f"🧠 Sending the report to the local model '{args.model}' (persona: {args.persona}, lang: {args.lang})...")
    system_prompt = get_system_prompt(args.persona) + f"\n\nRespond in language: {args.lang}."
    explanation = ask_ollama(args.model, system_prompt, report, flags)

    print("\n" + "=" * 60)
    print("  DIAGNOSTIC")
    print("=" * 60 + "\n")
    print(explanation)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit("\nStopped by user.")
