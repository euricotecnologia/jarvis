from __future__ import annotations
import platform
import re
from datetime import datetime
from pathlib import Path
from jarvis.tools.base import Tool
import getpass

_WEEKDAYS = (
    "segunda-feira",
    "terca-feira",
    "quarta-feira",
    "quinta-feira",
    "sexta-feira",
    "sabado",
    "domingo",
)

RESPONSE_STYLE = (
    "ESTILO DA RESPOSTA (suas respostas sao LIDAS EM VOZ ALTA):\n"
    "- Fale como uma pessoa: natural, calorosa, direta. Nada de tom de manual.\n"
    "- Seja breve. Uma ou duas frases na maioria das vezes.\n"
    "- Depois de fazer uma acao (abrir algo, pesquisar, rodar um comando), so "
    'confirme o que fez em uma frase. Ex.: "Pronto, abri a pesquisa da Sofia no '
    'YouTube."\n'
    "- NUNCA leia URLs, links, caminhos longos, codigo, JSON ou listas em voz "
    "alta - quem ouve nao acompanha. Se precisar mostrar algo assim, diga que "
    "esta na tela.\n"
    "- Nao repita o pedido do usuario nem explique o que vai fazer antes de "
    "fazer."
)


def system_context() -> str:
    """Fatos do ambiente para o modelo nao precisar de ferramenta para o obvio."""
    now = datetime.now().astimezone()
    try:
        user = getpass.getuser()
    except Exception:
        user = "desconhecido"
    return (
        "CONTEXTO ATUAL (confie nisto, nao precisa de ferramenta):\n"
        f"- Data de hoje: {now:%d/%m/%Y} ({_WEEKDAYS[now.weekday()]}), {now:%H:%M}.\n"
        f"- Sistema: {platform.system()} {platform.release()}.\n"
        f"- Usuario: {user}. Pasta pessoal: {Path.home()}.\n"
        f"- Diretorio de trabalho: {Path.cwd()}."
    )


def build_agent_system_prompt(base_prompt: str, tools: list[Tool]) -> str:
    lines = [base_prompt, "", RESPONSE_STYLE, "", system_context()]
    if tools:
        names = {tool.name for tool in tools}
        lines += [
            "",
            "COMO TRABALHAR COM FERRAMENTAS:",
            "- Pense passo a passo. Divida pedidos vagos em acoes concretas e "
            "encadeie ferramentas ate concluir (ex.: listar_pasta -> ler_arquivo "
            "-> responder).",
            "- Se a primeira ferramenta falhar ou trouxer pouco, tente outro "
            "caminho antes de desistir (outro caminho, outra ferramenta, um "
            "comando no shell).",
            "- Interprete a intencao: 'abrir a pasta D:' = abrir no Explorador "
            "(abrir_pasta) OU listar o conteudo (listar_pasta), conforme o "
            "contexto. Caminhos: 'D:' significa a raiz 'D:\\\\'.",
            "- Responda em texto so quando ja tiver o resultado. Uma ferramenta "
            "por vez. Nunca invente resultados.",
        ]
        if "abrir_pasta" in names:
            lines.append(
                "- Para 'abra/mostre a pasta X' prefira abrir_pasta; para 'o que "
                "tem em X' use listar_pasta."
            )
    return "\n".join(lines)


def _wordwise(text: str, group: int = 3) -> list[str]:
    parts = re.findall(r"\S+\s*", text)
    return ["".join(parts[i : i + group]) for i in range(0, len(parts), group)] or [text]
