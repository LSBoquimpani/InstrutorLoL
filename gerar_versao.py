"""Para quem publica: python gerar_versao.py 2.2 — reescreve o versao.json antes do commit."""
import datetime
import json
import sys
from pathlib import Path

from atualizar import soma

AQUI = Path(__file__).parent
ARQUIVOS = ["analise.py", "atualizar.py", "catalogo.py", "instrutor.py", "opgg.py", "regras.py", "simulador.py", "painel.html",
            "dados.json", "dicas.json", "reserva.json", "icone-192.png", "icone-512.png", "LEIA-ME.txt"]

v = {"versao": sys.argv[1], "data": datetime.date.today().isoformat(),
     "arquivos": {n: soma((AQUI / n).read_bytes()) for n in ARQUIVOS}}
(AQUI / "versao.json").write_text(json.dumps(v, indent=1), encoding="utf-8", newline="\n")
print(v["versao"], v["data"], len(v["arquivos"]), "arquivos")
