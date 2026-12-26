"""Análise pós-jogo pelo Claude Code, usando a assinatura em que ele está conectado."""
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

AQUI = Path(__file__).parent

PEDIDO = """Você é um instrutor de League of Legends para um jogador brasileiro que quer melhorar.
Nesta partida ele jogou @@FUNCAO@@. Avalie o que importa nessa função: @@FOCO@@.
Analise a partida abaixo. Regras:
- Português do Brasil, frases curtas e diretas, para ler no celular. Sem elogio vazio.
- Use só os dados fornecidos; cite minutos e números. Não invente posição no mapa, teamfight ou intenção que os dados não mostram.
- O farm do placar pode ser atualizado em blocos de 10; não tire conclusão de diferença pequena.
- Se um dado estiver ausente (null), não o comente.
- Compare com as partidas anteriores se houver.
Responda SOMENTE com um JSON neste formato:
{"resumo":"até 2 frases","acertos":["até 2"],"erros":[{"momento":"12:30 ou Rota","o_que":"o que aconteceu","faca":"o que fazer da próxima vez"}],"itens":"1 ou 2 frases sobre a ordem de itens","metas":["1 ou 2 metas mensuráveis para a próxima partida"]}
No máximo 3 erros, do mais importante para o menos.

DADOS DA PARTIDA:
"""


FOCO = {"top": ("no topo", "farm, trocas e mortes na lane, torres e chegada nas lutas"),
        "jungle": ("na jungle", "dragões, Arauto e Barão, participação em abates cedo, mortes ao invadir e farm da selva"),
        "mid": ("no meio", "farm, vantagem na lane e participação em abates"),
        "adc": ("de atirador", "farm, mortes, dano e ordem de itens"),
        "support": ("de suporte", "visão, participação em abates, mortes e objetivos. Não cobre farm nem dano")}


class ErroClaude(Exception):
    pass


def achar_claude():
    casa = Path.home()
    for c in (shutil.which("claude"), casa / ".local/bin/claude.exe", casa / ".local/bin/claude",
              Path(os.environ.get("APPDATA", casa)) / "npm/claude.cmd"):
        if c and Path(c).exists():
            return str(c)
    return None


def extrair_json(texto):
    m = re.search(r"\{.*\}", texto, re.S)
    try:
        d = json.loads(m.group(0)) if m else None
    except ValueError:
        d = None
    if not isinstance(d, dict) or "resumo" not in d:
        return {"resumo": texto.strip()[:1500], "acertos": [], "erros": [], "itens": "", "metas": []}
    lista = lambda k: [str(x) for x in d.get(k) or []] if isinstance(d.get(k), list) else []
    erros = [{k: str(e.get(k, "")) for k in ("momento", "o_que", "faca")}
             for e in (d.get("erros") or []) if isinstance(e, dict)]
    return {"resumo": str(d["resumo"]), "acertos": lista("acertos")[:2], "erros": erros[:3],
            "itens": str(d.get("itens") or ""), "metas": lista("metas")[:2]}


def analisar(resumo, anteriores, modelo):
    exe = achar_claude()
    if not exe:
        raise ErroClaude("Claude Code não encontrado neste PC. Veja o passo 1 do LEIA-ME.")
    # Sem estas variáveis, o Claude Code usa a conta conectada (assinatura), e não uma chave paga por uso.
    amb = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")}
    vazio = AQUI / "partidas" / "_claude"
    vazio.mkdir(parents=True, exist_ok=True)
    cmd = [exe, "-p", "--output-format", "json", "--tools", "", "--strict-mcp-config", "--no-session-persistence"]
    if modelo:
        cmd += ["--model", modelo]
    onde, foco = FOCO[resumo.get("funcao", "adc")]
    texto = PEDIDO.replace("@@FUNCAO@@", onde).replace("@@FOCO@@", foco) + json.dumps({"partida": resumo, "partidas_anteriores": anteriores}, ensure_ascii=False)
    try:
        r = subprocess.run(cmd, input=texto, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=240, env=amb, cwd=vazio,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired:
        raise ErroClaude("O Claude demorou demais para responder.")
    except OSError as e:
        raise ErroClaude(f"Não consegui abrir o Claude Code: {e}")
    try:
        d = json.loads(r.stdout)
    except ValueError:
        d = {"is_error": True, "result": (r.stderr or r.stdout).strip()}
    if r.returncode or d.get("is_error"):
        msg = str(d.get("result") or "erro desconhecido")[:200]
        dica = " Abra o PowerShell, rode 'claude' e entre na sua conta." if re.search(r"log ?in|auth", msg, re.I) else ""
        raise ErroClaude(f"Claude Code respondeu: {msg}{dica}")
    return extrair_json(str(d.get("result", "")))


def por_regras(r):
    """Resumo simples para quando o Claude não puder responder."""
    erros, metas = [], []
    meta = r["meta_farm_por_minuto"]
    if r.get("meta_visao_por_minuto") and r["visao_por_minuto"] < r["meta_visao_por_minuto"]:
        erros.append({"momento": "Visão", "o_que": f"{r['visao_por_minuto']} por minuto, abaixo da meta de {r['meta_visao_por_minuto']}".replace(".", ","),
                      "faca": "Coloque sentinelas a cada volta à base e leve sempre uma Sentinela de Controle"})
        metas.append(f"Chegar a {min(r['meta_visao_por_minuto'], round(r['visao_por_minuto'] + 0.3, 1))} de visão por minuto".replace(".", ","))
    if meta and r["farm_por_minuto"] < meta:
        erros.append({"momento": "Farm", "o_que": f"{r['farm_por_minuto']} por minuto, abaixo da meta de {meta}".replace(".", ","),
                      "faca": "Limpe os acampamentos entre um gank e outro" if r.get("funcao") == "jungle" else "Pegue as tropas da rota lateral entre uma luta e outra"})
        metas.append(f"Chegar a {min(meta, round(r['farm_por_minuto'] + 0.5, 1))} de farm por minuto".replace(".", ","))
    m = [x["minuto"] for x in r["mortes"]]
    if len(m) >= 4:
        erros.append({"momento": m[0], "o_que": f"{len(m)} mortes, a primeira aos {m[0]}",
                      "faca": "Recue quando não souber onde está o jungle inimigo"})
        metas.append(f"Morrer no máximo {len(m) - 2} vezes")
    return {"resumo": f"{r['resultado']} em {r['duracao']}, com {r['kda']}.", "acertos": [], "erros": erros,
            "itens": "", "metas": metas[:2] or ["Repetir o farm desta partida" if meta else "Manter a visão desta partida"]}
