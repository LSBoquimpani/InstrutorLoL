"""Builds, runas, feitiços e confrontos do OP.GG (servidor oficial, dados públicos, só leitura)."""
import json
import re
import threading
import time
import urllib.request
from pathlib import Path

AQUI = Path(__file__).parent
URL = "https://mcp-api.op.gg/mcp"
VALIDADE = 24 * 3600
FORMATO = 3
# rivais mais comuns de cada função, só para puxar os números gerais do campeão
COMUM = {"top": ("Garen", "Darius"), "jungle": ("LeeSin", "JarvanIV"), "mid": ("Ahri", "Zed"), "adc": ("Jhin", "Kaisa"),
         "support": ("Thresh", "Nami")}
NO_LUGAR = {"top": "no topo", "jungle": "na jungle", "mid": "no meio", "adc": "de atirador", "support": "de suporte"}
POUCAS = 300                   # abaixo disso o campeão quase não é jogado na função


def chama(ferramenta, **args):
    corpo = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                        "params": {"name": ferramenta, "arguments": dict(args, client_app="InstrutorLoL/2.0")}}).encode()
    rq = urllib.request.Request(URL, corpo, {"Content-Type": "application/json",
                                             "Accept": "application/json, text/event-stream"})
    with urllib.request.urlopen(rq, timeout=20) as r:
        texto = r.read().decode("utf-8")
    if texto.lstrip()[:1] != "{":        # resposta em formato de eventos
        texto = next(l[5:] for l in texto.splitlines() if l.startswith("data:"))
    res = json.loads(texto)
    if "error" in res or res.get("result", {}).get("isError"):
        raise ValueError(str(res)[:200])
    return res["result"]["content"][0]["text"]


def limpa(d):
    """Fica só com números e códigos do que veio; nomes são sempre os da Riot."""
    ints = lambda l: [int(x) for x in l]
    slots = [{} for _ in range(6)]
    for s in d.get("single_items") or []:
        if 1 <= int(s["depth"]) <= 6:
            slots[int(s["depth"]) - 1] = {str(int(i["ids"][0])): [int(i["play"]), int(i["win"])] for i in s["items"] if i["ids"]}
    m = d.get("skill_masteries") or []
    st = d.get("starter_items") or []
    return {"slots": slots,
            "botas": [[int(b["ids"][0]), int(b["play"])] for b in d.get("boots") or [] if b["ids"]],
            "iniciais": [[ints(x["ids"]), int(x["play"])] for x in st if x["ids"]],
            "feiticos": [[ints(f["ids"]), int(f["play"]), int(f["win"])] for f in d.get("summoner_spells") or []],
            "runas": [{"arvores": [int(r["primary_page_id"]), int(r["secondary_page_id"])], "p": ints(r["primary_rune_ids"]),
                       "s": ints(r["secondary_rune_ids"]), "f": ints(r["stat_mod_ids"]), "play": int(r["play"]), "win": int(r["win"])}
                      for r in d.get("runes") or []],
            "habilidades": [x for x in (m[0]["ids"] if m else []) if x in ("Q", "W", "E")],
            "contra": {str(int(c["champion_id"])): [int(c["play"]), int(c["win"])] for c in d.get("counters") or []},
            "media": round(100 * float(d["summary"]["average_stats"]["win_rate"]), 2),
            "vantagem": str(d.get("lane_advantage_champion") or ""),
            "solo": str(d.get("lane_solo_kill_advantage_champion") or ""), "estilo": str(d.get("recommended_play_style") or ""),
            "posicoes": [str(p["name"]).lower() for p in d["summary"].get("positions") or []]}


def soma(a, b, peso):
    """Junta o confronto (com mais peso) aos números gerais, quando o confronto tem poucas partidas."""
    r = dict(b, vantagem=a["vantagem"], solo=a["solo"], estilo=a["estilo"], slots=[], habilidades=b["habilidades"] or a["habilidades"])
    for x, y in zip(a["slots"], b["slots"]):
        r["slots"].append({k: [x.get(k, [0, 0])[n] * peso + y.get(k, [0, 0])[n] for n in (0, 1)] for k in {**y, **x}})
    return r


class Builds:
    def __init__(self, cat, online=True):
        self.cat, self.online = cat, online
        self.arq = AQUI / "cache_builds.json"
        self.trava = threading.Lock()
        self.buscando, self.falhou = set(), {}
        self.mem = {}
        try:
            d = json.loads(self.arq.read_text(encoding="utf-8"))
            if d.get("formato") == FORMATO:
                self.mem = d["builds"]
        except (OSError, ValueError):
            pass

    def nome_api(self, c):
        """MissFortune -> MISS_FORTUNE, Kaisa -> KAISA (formato conferido com os 172 campeões)."""
        if c in ("Bard", "Nunu"):        # nomes diferentes em português
            return {"Bard": "BARD", "Nunu": "NUNU_WILLUMP"}[c]
        return re.sub(r"[^A-Z ]", "", self.cat.nome(c).upper()).replace(" ", "_")

    def comum(self, c, pos="adc"):
        return next(x for x in COMUM[pos] if x != c)

    def fresco(self, x):
        return x and x["patch"] == self.cat.versao and time.time() - x["quando"] < VALIDADE

    def _busca(self, c, rival, pos):
        chave = f"{c}|{rival}|{pos}"
        try:
            j = json.loads(chama("lol_get_lane_matchup_guide", my_champion=self.nome_api(c),
                                 opponent_champion=self.nome_api(rival), position=pos, lang="pt_BR"))
            b = limpa(j["data"])
            with self.trava:
                self.mem[chave] = {"patch": self.cat.versao, "quando": time.time(), "b": b}
                tmp = self.arq.with_suffix(".tmp")
                tmp.write_text(json.dumps({"formato": FORMATO, "builds": self.mem}), encoding="utf-8")
                tmp.replace(self.arq)
            self.falhou.pop(chave, None)
        except Exception as e:           # rede fora, serviço mudou, campeão sem dados
            self.falhou[chave] = time.time()
            print(f"! OP.GG sem resposta para {c} contra {rival}: {type(e).__name__}")
        finally:
            self.buscando.discard(chave)

    def pede(self, c, rival, espera=False, pos="adc"):
        chave = f"{c}|{rival}|{pos}"
        x = self.mem.get(chave)
        if self.online and not self.fresco(x) and chave not in self.buscando \
                and time.time() - self.falhou.get(chave, 0) > 60:
            self.buscando.add(chave)
            if espera:
                self._busca(c, rival, pos)
            else:
                threading.Thread(target=self._busca, args=(c, rival, pos), daemon=True).start()
        return self.mem.get(chave)

    def pega(self, c, rival=None, pos="adc"):
        """Devolve (build, origem). Não trava: o que falta chega em segundo plano."""
        cm = self.comum(c, pos)
        g = self.pede(c, cm, pos=pos)
        r = self.pede(c, rival, pos=pos) if rival and rival not in (c, cm) else (g if rival == cm else None)
        jogos = lambda x: sum(v[0] for v in x["b"]["slots"][0].values()) if x else 0
        nr, ng = jogos(r), jogos(g)
        patch = lambda x: ".".join(x["patch"].split(".")[:2])
        outra = next((p for p in (g or r or {"b": {"posicoes": []}})["b"]["posicoes"] if p in COMUM), None)
        if not outra and not self.fresco(g):
            t = {p: m.get(c, [0, 0])[1] for p, m in self.meta().items()}
            outra = max(t, key=t.get) if any(t.values()) and not t.get(pos) else None
        if max(nr, ng) < POUCAS and outra and outra != pos:
            return self.emprestado(c, pos, outra)
        if not nr and not ng:
            aguardando = any(k.startswith(c + "|") and k.endswith("|" + pos) for k in self.buscando)
            return None, {"texto": "Buscando dados deste campeão…" if aguardando else
                          f"Sem dados do OP.GG para este campeão {NO_LUGAR[pos]}" + (". Mostrando uma build genérica." if pos == "adc" else "."), "ok": False}
        base = r if nr else g
        velho = "" if base["patch"] == self.cat.versao else f" (salvo no patch {patch(base)})"
        if nr >= 1000 or (nr and not ng):
            b, txt, n = dict(r["b"]), f"contra {self.cat.nome(rival)}", nr
        elif nr:
            b, txt, n = soma(r["b"], g["b"], 3), f"com peso maior contra {self.cat.nome(rival)}", nr + ng
        else:
            b, txt, n = dict(g["b"], vantagem="", solo="", estilo=""), "", ng
        if r and g and r is not g:       # feitiços vêm com poucas partidas: junta as duas amostras
            f = {}
            for ids, p, w in r["b"]["feiticos"] + g["b"]["feiticos"]:
                k = tuple(sorted(ids))
                f[k] = [f.get(k, [0, 0])[0] + p, f.get(k, [0, 0])[1] + w]
            b["feiticos"] = [[list(k), *v] for k, v in f.items()]
            i = {}
            for ids, p in r["b"]["iniciais"] + g["b"]["iniciais"]:
                k = tuple(sorted(ids))
                i[k] = i.get(k, 0) + p
            b["iniciais"] = [[list(k), v] for k, v in i.items()]
        amostra = f"{n / 1000:.0f} mil" if n >= 10000 else f"{n:,}".replace(",", ".")
        return b, {"ok": not velho, "texto": f"OP.GG, patch {patch(base)}{velho}, {amostra} partidas {txt}".strip()
                   + (". Amostra pequena" if n < 500 else "")}

    def emprestado(self, c, pos, outra):
        """Campeão fora da função dele: usa itens e runas da função principal, com o feitiço e o começo certos."""
        b, origem = self.pega(c, None, outra)
        if not b:
            return b, origem
        b = dict(b, posicoes=[outra], emprestado=True)      # confrontos são de outra função
        if pos == "jungle":
            b.update(feiticos=[[[4, 11], 1, 0]], iniciais=[[[1101, 2003], 1]])
        elif pos == "support":
            b.update(iniciais=[[[2003, 2003], 1]])
        elif outra == "jungle":
            b.update(feiticos=[], iniciais=[])
        return b, {"ok": False, "texto": f"{self.cat.nome(c)} quase não aparece {NO_LUGAR[pos]}. Itens e runas são de quem joga com ele {NO_LUGAR[outra]}."}

    def meta(self):
        """{função: {campeão: [vitória %, escolha %, nível]}} do patch atual."""
        x = self.mem.get("_meta")
        if self.online and not self.fresco(x) and "_meta" not in self.buscando and time.time() - self.falhou.get("_meta", 0) > 600:
            self.buscando.add("_meta")
            threading.Thread(target=self._meta, daemon=True).start()
        return x["b"] if x else {}

    def _meta(self):
        try:
            b = {}
            for pos in COMUM:
                t = chama("lol_list_lane_meta_champions", position=pos, lang="en_US",
                          desired_output_fields=[f"data.positions.{pos}[].{{champion,win_rate,pick_rate,tier}}"])
                b[pos] = {}
                for nome, wr, pr, nivel in re.findall(r'\w+\("([^"]+)",([\d.]+),([\d.]+),(\d+)\)', t):
                    k = self.cat.por_nome(nome)
                    if k:
                        b[pos][k] = [round(float(wr) * 100, 1), round(float(pr) * 100, 1), int(nivel)]
                if not b[pos]:
                    raise ValueError("lista vazia")
            with self.trava:
                self.mem["_meta"] = {"patch": self.cat.versao, "quando": time.time(), "b": b}
        except Exception:
            self.falhou["_meta"] = time.time()
        finally:
            self.buscando.discard("_meta")
