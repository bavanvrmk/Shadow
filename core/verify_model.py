"""Run a small real request with python -m core.verify_model."""
from core.llm_client import LLMClient, model_name


if __name__ == "__main__":
    try:
        LLMClient().check_connection()
    except RuntimeError as exc:
        raise SystemExit(str(exc)) from None
    print(f"Antigravity responded successfully ({model_name()}).")
