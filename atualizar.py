"""Atualização automática pelo GitHub. Só a biblioteca padrão: roda antes do resto do programa.

Troca apenas os arquivos listados no versao.json, conferindo a soma de cada um.
Nunca mexe no config.json, nas partidas nem nos caches."""
import hashlib
import io
import json
import shutil
import threading
import time
import urllib.request
import zipfile
from pathlib import Path

AQUI = Path(__file__).parent
REPO = "LSBoquimpani/InstrutorLoL"
AVISO = f"https://raw.githubusercontent.com/{REPO}/main/versao.json"
PACOTE = f"https://github.com/{REPO}/archive/refs/heads/main.zip"
INTOCAVEIS = {"config.json", "versao.json", "selecao.log"}
DO_USUARIO = {"dicas.json", "dados.json"}      # se você editou, a sua versão fica
_remoto = {"quando": 0, "versao": None, "buscando": False}


def _baixa(url, limite=5_000_000):
    with urllib.request.urlopen(url, timeout=10) as r:
        d = r.read(limite + 1)
    if len(d) > limite:
        raise ValueError("arquivo grande demais")
    return d


def local():
    try:
        return json.loads((AQUI / "versao.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"versao": "0", "data": "", "arquivos": {}}


def numero(v):
    return tuple(int(x) for x in str(v).split("."))


def soma(dados):
    return hashlib.sha256(dados).hexdigest()


def atualiza():
    """Baixa e instala a versão nova, se houver. Devolve True se trocou arquivos."""
    antes = local()
    if numero(json.loads(_baixa(AVISO))["versao"]) <= numero(antes["versao"]):
        return False
    z = zipfile.ZipFile(io.BytesIO(_baixa(PACOTE)))
    raiz = z.namelist()[0].split("/")[0] + "/"
    texto = z.read(raiz + "versao.json")
    nova = json.loads(texto)
    troca = {}
    for nome, esperado in nova["arquivos"].items():
        if Path(nome).name != nome or "\\" in nome or nome in INTOCAVEIS or nome.endswith(".bat"):
            raise ValueError(f"arquivo não permitido no pacote: {nome}")
        dados = z.read(raiz + nome)
        if soma(dados) != esperado:
            raise ValueError(f"{nome} chegou diferente do esperado")
        if nome.endswith(".py"):
            compile(dados, nome, "exec")
        alvo = AQUI / nome
        atual = soma(alvo.read_bytes()) if alvo.exists() else None
        if atual == esperado:
            continue
        if nome in DO_USUARIO and atual and atual != antes["arquivos"].get(nome):
            print(f"  {nome} foi editado por você: mantido como está.")
            continue
        troca[nome] = dados
    guarda = AQUI / "_anterior"
    guarda.mkdir(exist_ok=True)
    for nome, dados in troca.items():
        alvo, tmp = AQUI / nome, AQUI / (nome + ".novo")
        if alvo.exists():
            shutil.copy2(alvo, guarda / nome)
        tmp.write_bytes(dados)
        tmp.replace(alvo)
    (AQUI / "versao.json").write_bytes(texto)      # por último: se algo falhar antes, tenta de novo
    print(f"  Atualizado para a versão {nova['versao']}.")
    return True


def ao_iniciar():
    try:
        cfg = json.loads((AQUI / "config.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        cfg = {}
    if not cfg.get("atualizar_sozinho", True):
        return False
    try:
        return atualiza()
    except Exception as e:      # sem internet ou pacote com problema: segue com o que já tem
        print(f"! Não deu para atualizar ({type(e).__name__}). Abrindo a versão instalada.")
        return False


def _confere():
    try:
        _remoto["versao"] = str(json.loads(_baixa(AVISO))["versao"])
    except Exception:
        _remoto["versao"] = None
    finally:
        _remoto.update(quando=time.time(), buscando=False)


def situacao():
    """Para o painel. Não trava: a consulta ao GitHub roda em segundo plano."""
    if not _remoto["buscando"] and time.time() - _remoto["quando"] > (1800 if _remoto["versao"] else 300):
        _remoto["buscando"] = True
        threading.Thread(target=_confere, daemon=True).start()
    v, r = local(), _remoto["versao"]
    estado, nova = "sem_conferir", ""
    try:
        if r:
            estado = "nova" if numero(r) > numero(v["versao"]) else "atual"
            nova = r if estado == "nova" else ""
    except ValueError:
        pass
    return {"numero": v["versao"], "data": "/".join(reversed(v["data"].split("-"))), "estado": estado, "nova": nova}
