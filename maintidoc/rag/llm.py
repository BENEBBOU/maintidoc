"""Choix du LLM open source : Ollama (Qwen) > Qwen local via transformers > mode extractif (sans LLM)."""
from __future__ import annotations

from functools import lru_cache

import requests
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from maintidoc.config import get_settings


def ollama_disponible() -> bool:
    s = get_settings()
    try:
        tags = requests.get(f"{s.ollama_url}/api/tags", timeout=2).json()
        return any(m["name"].startswith(s.modele_ollama.split(":")[0]) for m in tags.get("models", []))
    except Exception:
        return False


class QwenTransformers(BaseChatModel):
    """Qwen2.5-Instruct exécuté localement (CPU) avec Hugging Face transformers, exposé comme ChatModel LangChain."""
    nom_modele: str
    temperature: float = 0.1
    max_new_tokens: int = 350

    @property
    def _llm_type(self) -> str:
        return "qwen-transformers-local"

    def _generate(self, messages: list[BaseMessage], stop=None, run_manager=None, **kwargs) -> ChatResult:
        import torch
        tokenizer, modele = _charger_transformers(self.nom_modele)
        roles = {"system": "system", "human": "user", "ai": "assistant"}
        conversation = [{"role": roles.get(m.type, "user"), "content": m.content} for m in messages]
        entrees = tokenizer.apply_chat_template(conversation, add_generation_prompt=True, return_tensors="pt",
                                                return_dict=True)
        with torch.inference_mode():
            sortie = modele.generate(**entrees, max_new_tokens=self.max_new_tokens,
                                     do_sample=self.temperature > 0, temperature=max(self.temperature, 1e-5),
                                     top_p=0.9, repetition_penalty=1.05, pad_token_id=tokenizer.eos_token_id)
        texte = tokenizer.decode(sortie[0, entrees["input_ids"].shape[1]:], skip_special_tokens=True)
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content=texte.strip()))])


@lru_cache(maxsize=1)
def _charger_transformers(nom: str):
    import torch
    from transformers import AutoModelForCausalLM, AutoTokenizer
    tokenizer = AutoTokenizer.from_pretrained(nom)
    modele = AutoModelForCausalLM.from_pretrained(nom, torch_dtype=torch.float32).eval()
    return tokenizer, modele


@lru_cache(maxsize=1)
def obtenir_llm() -> tuple[BaseChatModel | None, str]:
    """Renvoie (modèle, description). Modèle None = mode extractif."""
    s = get_settings()
    backend = s.backend_llm
    if backend in ("auto", "ollama") and ollama_disponible():
        from langchain_ollama import ChatOllama
        return (ChatOllama(model=s.modele_ollama, base_url=s.ollama_url, temperature=s.temperature_llm,
                           num_predict=s.max_tokens_reponse), f"ollama:{s.modele_ollama}")
    if backend == "ollama":
        raise RuntimeError(f"Ollama injoignable sur {s.ollama_url} ou modèle {s.modele_ollama} absent.")
    if backend in ("auto", "transformers"):
        try:
            _charger_transformers(s.modele_transformers)
            return (QwenTransformers(nom_modele=s.modele_transformers, temperature=s.temperature_llm,
                                     max_new_tokens=s.max_tokens_reponse), f"transformers:{s.modele_transformers}")
        except Exception as e:                       # modèle non téléchargeable, mémoire insuffisante...
            if backend == "transformers":
                raise
            print(f"[MaintiDoc] LLM local indisponible ({e}) : passage en mode extractif.")
    return None, "extractif"
