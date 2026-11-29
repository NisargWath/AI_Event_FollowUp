"""Quick Gemini connectivity check.

Usage:
    python -m backend.check_gemini            # uses GEMINI_MODEL from .env
    python -m backend.check_gemini MODEL_NAME # test a specific model
"""
import sys

from google import genai

from .config import Config


def main() -> None:
    if not Config.GEMINI_API_KEY:
        raise SystemExit("GEMINI_API_KEY is not set. Add it to your local .env file.")

    model = sys.argv[1] if len(sys.argv) > 1 else Config.GEMINI_MODEL
    try:
        client = genai.Client(api_key=Config.GEMINI_API_KEY)

        names = []
        for m in client.models.list():
            actions = getattr(m, "supported_actions", None) or []
            if not actions or "generateContent" in actions:
                names.append(m.name.removeprefix("models/"))
        flash = sorted(n for n in names if n.startswith("gemini") and "flash" in n)
        print("Flash models available to this key:")
        for name in flash:
            print("  ", name)

        print(f"\nTesting model: {model}")
        response = client.models.generate_content(
            model=model, contents="Reply with the single word: ready"
        )
        print("Response:", (response.text or "").strip())
    except Exception as exc:  # never print the key
        print(f"Failed: {type(exc).__name__}: {exc}")
        raise SystemExit(1)


if __name__ == "__main__":
    main()