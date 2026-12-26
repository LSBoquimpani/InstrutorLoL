"""Nomes, preços e ícones de campeões e itens (Data Dragon, arquivos públicos da Riot)."""
import json
import re
import urllib.request
from pathlib import Path

AQUI = Path(__file__).parent
CDN = "https://ddragon.leagueoflegends.com"


FORMATO = 3
DANO = {"Belveth": False, "Qiyana": False, "Gwen": True}      # onde a ficha da Riot engana


def dano_magico(k, c):
    """A ficha da Riot vem zerada em alguns campeões (Vex, Seraphine, Rell): aí vale a classe."""
    i = c["info"]
    if k in DANO:
        return DANO[k]
    if not i["magic"] and not i["attack"]:
        return c["tags"][:1] in (["Mage"], ["Support"], ["Tank"])
    return i["magic"] > i["attack"]


class Catalogo:
    def __init__(self, online=True):
        self.arq = AQUI / "cache_lol.json"
        self.aviso, d = "", None
        try:
            d = json.loads(self.arq.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
        if not d or d.get("formato") != FORMATO:
            d = json.loads((AQUI / "reserva.json").read_text(encoding="utf-8"))
        self._usa(d)
        if online:
            self.atualiza()

    def _usa(self, d):
        self.versao, self.c, self.i, self.r, self.f = d["versao"], d["campeoes"], d["itens"], d["runas"], d["feiticos"]
        self.completo = d.get("formato") == FORMATO and not d.get("reserva")
        self.por_key = {c["key"]: k for k, c in self.c.items()}
        self.minusc = {k.lower(): k for k in self.c}

    def atualiza(self):
        """Confere se saiu patch novo e troca os dados. Devolve True se mudou."""
        try:
            v = self._get(f"{CDN}/api/versions.json")[0]
            if v == self.versao and self.completo:
                self.aviso = ""
                return False
            base = f"{CDN}/cdn/{v}/data/pt_BR"
            ch, it = self._get(f"{base}/champion.json")["data"], self._get(f"{base}/item.json")["data"]
            ru, fe = self._get(f"{base}/runesReforged.json"), self._get(f"{base}/summoner.json")["data"]
            runas = {}
            for a in ru:
                runas[str(a["id"])] = {"nome": a["name"], "icone": a["icon"]}
                for l in a["slots"]:
                    runas.update({str(r["id"]): {"nome": r["name"], "icone": r["icon"]} for r in l["runes"]})
            d = {"formato": FORMATO, "versao": v, "runas": runas,
                 "feiticos": {f["key"]: {"nome": f["name"], "id": f["id"]} for f in fe.values()},
                 "campeoes": {k: {"key": int(c["key"]), "nome": c["name"], "tags": c["tags"],
                                  "magico": dano_magico(k, c)} for k, c in ch.items()},
                 "itens": {k: {"nome": i["name"], "preco": i["gold"]["total"], "from": i.get("from", []), "tags": i.get("tags", []),
                               "anticura": bool(re.search(r"Feridas Dolorosas|Ferimentos", i.get("description", ""))),
                               "sr": bool(i.get("maps", {}).get("11") and i["gold"].get("purchasable"))} for k, i in it.items()}}
            self.arq.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
            self._usa(d)
            self.aviso = ""
            return True
        except Exception as e:
            self.aviso = f"Sem acesso aos dados atuais da Riot ({type(e).__name__}); usando os do patch {self.versao}."
            return False

    @staticmethod
    def _get(url):
        with urllib.request.urlopen(url, timeout=10) as r:
            return json.load(r)

    def id_campeao(self, key):
        return self.por_key.get(int(key or 0))

    def id_por_texto(self, bruto, nome=""):
        """'game_character_displayname_Jinx' -> 'Jinx'"""
        t = (bruto or "").rsplit("_", 1)[-1].lower()
        if t in self.minusc:
            return self.minusc[t]
        return next((k for k, c in self.c.items() if c["nome"] == nome), nome or None)

    def por_nome(self, nome):
        """Nome em inglês ou português, com ou sem pontuação -> código do campeão."""
        t = lambda x: re.sub(r"[^a-z]", "", x.lower())
        alvo = {"wukong": "monkeyking", "nunuwillump": "nunu", "renataglasc": "renata"}.get(t(nome), t(nome))
        return self.minusc.get(alvo) or next((k for k, c in self.c.items() if t(c["nome"]) == alvo), None)

    def key(self, k):
        return self.c.get(k, {}).get("key", 0)

    def magico(self, k):
        return self.c.get(k, {}).get("magico", False)

    def runa(self, i):
        r = self.r.get(str(i), {})
        return {"id": int(i), "nome": r.get("nome", f"Runa {i}"), "icone": f"{CDN}/cdn/img/{r.get('icone', '')}"}

    def feitico(self, i):
        f = self.f.get(str(i), {})
        return {"nome": f.get("nome", f"Feitiço {i}"), "icone": f"{CDN}/cdn/{self.versao}/img/spell/{f.get('id', '')}.png"}

    def nome(self, k):
        return self.c.get(k, {}).get("nome", k)

    def tags(self, k):
        return self.c.get(k, {}).get("tags", [])

    def cartao(self, k):
        return {"id": k, "nome": self.nome(k), "icone": f"{CDN}/cdn/{self.versao}/img/champion/{k}.png"}

    def item(self, i):
        return self.i.get(str(i), {})

    def existe(self, i):
        return self.item(i).get("sr", False)

    def nome_item(self, i):
        return self.item(i).get("nome", f"Item {i}")

    def preco(self, i):
        return self.item(i).get("preco", 0)

    def icone_item(self, i):
        return f"{CDN}/cdn/{self.versao}/img/item/{i}.png"

    def falta(self, alvo, tenho):
        """Ouro que falta para o item, descontando as peças que já estão no inventário."""
        inv, usados = [int(x) for x in tenho], []

        def custo(i, raiz=False):
            if not raiz and i in inv:
                inv.remove(i)
                usados.append(i)
                return 0
            fr = [int(x) for x in self.item(i).get("from", [])]
            if not fr:
                return self.preco(i)
            return self.preco(i) - sum(self.preco(x) for x in fr) + sum(custo(x) for x in fr)
        return custo(alvo, True), usados

    def pecas(self, alvo, tenho, ouro):
        """Peças do item que cabem no ouro atual, da mais cara para a mais barata."""
        inv, achadas = [int(x) for x in tenho], []

        def anda(i):
            for f in (int(x) for x in self.item(i).get("from", [])):
                if f in inv:
                    inv.remove(f)
                    continue
                falta = self.falta(f, inv)[0]
                if falta <= ouro:
                    achadas.append((falta, self.nome_item(f)))
                else:
                    anda(f)
        anda(alvo)
        vistos, r = set(), []
        for falta, nome in sorted(achadas, reverse=True):
            if nome not in vistos:
                vistos.add(nome)
                r.append({"nome": nome, "falta": falta})
        return r[:2]
