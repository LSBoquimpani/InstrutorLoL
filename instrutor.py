"""Instrutor de LoL: lê o cliente do jogo neste PC e mostra um painel no celular."""
import argparse
import base64
import json
import socket
import ssl
import subprocess
import sys
import threading
import time
import traceback
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import atualizar

# atualiza antes de carregar o resto; se trocou arquivos, abre de novo já na versão nova
if __name__ == "__main__" and atualizar.ao_iniciar():
    sys.exit(subprocess.call([sys.executable, __file__, *sys.argv[1:]]))

import analise
import regras
from catalogo import Catalogo
from opgg import Builds

AQUI = Path(__file__).parent
SEM_TLS = ssl.create_default_context()      # usado só para 127.0.0.1, onde o LoL usa certificado próprio
SEM_TLS.check_hostname = False
SEM_TLS.verify_mode = ssl.CERT_NONE
LOCAL = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=SEM_TLS))


META_VISAO = 1.5                # pontos de visão por minuto, para suporte


def mmss(s):
    return f"{int(s) // 60}:{int(s) % 60:02d}"


class Fonte:
    """Leitura (somente leitura) do cliente e da partida, sempre em 127.0.0.1."""

    def __init__(self, cfg, sim=None):
        self.cfg, self.sim = cfg, sim

    def _get(self, url, senha=None):
        rq = urllib.request.Request(url)
        if senha:
            rq.add_header("Authorization", "Basic " + base64.b64encode(f"riot:{senha}".encode()).decode())
        try:
            with LOCAL.open(rq, timeout=3) as r:
                return json.load(r)
        except (urllib.error.URLError, OSError, ValueError):
            return None

    def _pastas(self):
        if self.cfg.get("pasta_do_lol"):
            yield Path(self.cfg["pasta_do_lol"])
        try:
            j = json.loads(Path(r"C:\ProgramData\Riot Games\RiotClientInstalls.json").read_text(encoding="utf-8"))
            yield from (Path(p) for p in j.get("associated_client", {}))
        except (OSError, ValueError):
            pass
        yield from (Path(f"{d}:/Riot Games/League of Legends") for d in "CDE")

    def cliente(self, caminho):
        if self.sim:
            return self._get(self.sim + "/lcu" + caminho)
        for p in self._pastas():
            try:
                _, _, porta, senha, _ = (p / "lockfile").read_text().strip().split(":")
            except (OSError, ValueError):
                continue
            r = self._get(f"https://127.0.0.1:{int(porta)}{caminho}", senha)
            if r is not None:
                return r
        return None

    def partida(self):
        if self.sim:
            return self._get(self.sim + "/live")
        return self._get("https://127.0.0.1:2999/liveclientdata/allgamedata")


class Gravador:
    """Grava a partida em partidas/*.jsonl, trocando nomes de jogadores por campeões."""

    def __init__(self, pasta):
        pasta.mkdir(parents=True, exist_ok=True)
        self.arq = pasta / (time.strftime("%Y-%m-%d_%Hh%M%S") + ".jsonl")
        self.linhas, self.eventos, self.ult, self.extra = [], {}, -99, {}
        self.bota = None              # True: já completou (mesmo que suma do inventário)

    def anota(self, foto, eventos):
        novos = [e for e in eventos if e["id"] not in self.eventos]
        for e in novos:
            self.eventos[e["id"]] = e
        if foto["t"] - self.ult >= 5 or novos:
            self.ult = foto["t"]
            linha = dict(foto, eventos=novos)
            self.linhas.append(linha)
            with self.arq.open("a", encoding="utf-8") as f:
                f.write(json.dumps(linha, ensure_ascii=False) + "\n")


class Instrutor:
    def __init__(self, cfg, fonte, cat, builds, pasta):
        self.cfg, self.f, self.cat, self.builds, self.pasta = cfg, fonte, cat, builds, pasta
        self.estado = {"fase": "espera", "cliente": False}
        self.grav = self.eu = None
        self.falhas = 0
        self.fim = None               # última tela de fim de jogo
        self.prox_manut = 0
        self.travado = None           # (meu campeão, inimigos) da última seleção
        self.ult_registro = None
        self.manual = None            # função tocada no celular
        self.funcao = "adc"

    def pool(self, funcao):
        """Seus campeões na função; sem lista, os mais fortes do patch."""
        return self.cfg["campeoes"].get(funcao) or regras.fortes(funcao, self.builds.meta())

    def define_funcao(self, informada, campeao=None, golpear=False):
        """Ordem: toque no celular, cliente do jogo, Golpear, função mais jogada do campeão, a última usada."""
        certa = self.manual or regras.DO_CLIENTE.get((informada or "").lower()) or ("jungle" if golpear else None)
        self.funcao = certa or (regras.funcao_principal(campeao, self.builds.meta()) if campeao else None) or self.funcao
        return {"atual": self.funcao, "certa": bool(certa), "todas": regras.FUNCOES}

    def publica(self, fase, **k):
        self.estado = dict(k, fase=fase, simulacao=bool(self.f.sim), t=time.time())

    # ---------- ciclo ----------
    def passo(self):
        jogo = self.f.partida()
        if jogo and jogo.get("allPlayers") and jogo.get("gameData"):
            self.falhas = 0
            if self.em_jogo(jogo):
                return
        fase = self.f.cliente("/lol-gameflow/v1/gameflow-phase")
        if self.grav:
            self.falhas += 1
            acabou = any(e["tipo"] == "GameEnd" for e in self.grav.eventos.values())
            ainda = fase in ("InProgress", "Reconnect")
            if (acabou and self.falhas >= 2) or (not ainda and self.falhas >= 4) or self.falhas >= 90:
                self.encerra()
            return
        if fase == "ChampSelect":
            s = self.f.cliente("/lol-champ-select/v1/session")
            if s and not s.get("benchEnabled"):      # ARAM não tem ban nem escolha
                self.fim = None
                self.selecao(s)
                return
        if fase in ("GameStart", "InProgress") and self.estado["fase"] in ("travado", "carregando"):
            # refaz o plano: os dados do campeão podem ter chegado depois da confirmação
            self.estado = dict(self.estado, fase="carregando", plano=self.plano(*self.travado) if self.travado else self.estado["plano"])
            return
        self.manutencao()
        if self.fim:
            self.estado = self.fim
            return
        self.publica("espera", cliente=fase is not None, na_fila=fase in ("Matchmaking", "ReadyCheck", "Lobby"), patch=self.cat.versao,
                     aviso=self.cat.aviso, prontos=self.prontos())

    def prontos(self):
        return sum(1 for f, l in self.cfg["campeoes"].items() for c in l if f"{c}|{self.builds.comum(c, f)}|{f}" in self.builds.mem)

    def manutencao(self):
        """Fora de partida: confere patch novo (a cada 3 h; 5 min se estiver sem rede) e renova as builds."""
        agora = time.time()
        if agora < self.prox_manut:
            return
        if self.cat.atualiza():
            print(f"Patch novo: {self.cat.versao}. Atualizando builds.")
        self.prox_manut = agora + (300 if self.cat.aviso else 3 * 3600)
        self.builds.meta()
        for f, l in self.cfg["campeoes"].items():
            for c in l:
                self.builds.pega(c, None, f)

    # ---------- seleção de campeões ----------
    def selecao(self, s):
        cat, eu_cel = self.cat, s.get("localPlayerCellId")
        nomes = lambda time_: [cat.id_campeao(p.get("championId")) for p in time_]
        meu_time, deles = s.get("myTeam") or [], s.get("theirTeam") or []
        eu = next((p for p in meu_time if p.get("cellId") == eu_cel), {})
        acoes = [a for g in s.get("actions") or [] for a in g]
        b = s.get("bans") or {}
        banidos = {cat.id_campeao(x) for x in (b.get("myTeamBans") or []) + (b.get("theirTeamBans") or [])}
        banidos |= {cat.id_campeao(a.get("championId")) for a in acoes if a.get("type") == "ban" and a.get("completed")}
        inimigos = [i for i in nomes(deles) if i]
        aliados = [i for p, i in zip(meu_time, nomes(meu_time)) if i and p is not eu]
        intencoes = {cat.id_campeao(p.get("championPickIntent")) for p in meu_time if p is not eu}
        minhas = [a for a in acoes if a.get("actorCellId") == eu_cel]
        meu_pick = next((a for a in minhas if a.get("type") == "pick"), {})
        # o campeão marcado aparece em lugares diferentes conforme o modo de seleção
        meu = next((c for c in map(cat.id_campeao, (eu.get("championId"), meu_pick.get("championId"),
                                                    eu.get("championPickIntent"))) if c), None)
        self.registra(s, eu, minhas, meu)
        if self.estado["fase"] not in ("ban", "escolha", "travado"):
            self.manual = None            # seleção nova
        funcao = self.define_funcao(eu.get("assignedPosition"), meu)
        f, meta = self.funcao, self.builds.meta()
        comum = {"aviso": "", "funcao": funcao, "inimigos": [cat.cartao(i) for i in inimigos], "aliados": [cat.cartao(i) for i in aliados]}
        banindo = any(a.get("type") == "ban" and not a.get("completed") for a in acoes)
        fase = (s.get("timer") or {}).get("phase")
        if banindo or fase == "PLANNING":
            fora = {x for x in banidos | intencoes if x}
            alvo = meu or next((c for c in self.pool(f) if c not in fora), None)
            feito = any(a.get("type") == "ban" and a.get("completed") for a in minhas)
            self.publica("ban", opcoes=regras.bans(alvo, self.builds.pega(alvo, None, f)[0] if alvo else None, fora, meta, cat, f), alvo=cat.nome(alvo) if alvo else "",
                         alvo_assumido=not meu, feito=feito, **comum)
        elif meu and (meu_pick.get("completed") or fase in ("FINALIZATION", "GAME_STARTING")):
            self.travado = (meu, inimigos)
            self.publica("travado", campeao=cat.cartao(meu), plano=self.plano(meu, inimigos), **comum)
        else:
            fora = {x for x in banidos | set(inimigos) | set(aliados) if x}
            ops, etq = regras.escolhas(self.pool(f), self.builds, fora, inimigos, aliados, cat, f)
            self.publica("escolha", opcoes=ops, etiquetas=etq, minha_vez=bool(meu_pick.get("isInProgress")),
                         campeao=cat.cartao(meu) if meu else None, plano=self.plano(meu, inimigos) if meu else None, **comum)

    def registra(self, s, eu, minhas, meu):
        """Guarda em selecao.log o que o cliente informou, sem nomes de jogadores."""
        x = {"fase": (s.get("timer") or {}).get("phase"), "meu": meu, "campeao": eu.get("championId"),
             "intencao": eu.get("championPickIntent"), "rota": eu.get("assignedPosition"),
             "acoes": [{k: a.get(k) for k in ("type", "championId", "completed", "isInProgress")} for a in minhas],
             "inimigos_visiveis": sum(1 for p in s.get("theirTeam") or [] if p.get("championId"))}
        if x == self.ult_registro:
            return
        self.ult_registro = x
        try:
            arq = self.pasta.parent / "selecao.log"
            modo = "w" if arq.exists() and arq.stat().st_size > 200_000 else "a"
            with arq.open(modo, encoding="utf-8") as f:
                f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + json.dumps(x, ensure_ascii=False) + "\n")
        except OSError:
            pass

    def plano(self, meu, inimigos):
        # na seleção o jogo esconde a função dos inimigos: aqui é um palpite pelo que cada um mais joga
        deles = regras.atribui(inimigos, self.builds.meta())
        return regras.plano(meu, inimigos, deles, self.builds, self.cat, self.manual or self.funcao)

    # ---------- partida ----------
    def em_jogo(self, j):
        cat, ap, t = self.cat, j.get("activePlayer") or {}, j["gameData"].get("gameTime", 0)
        jog = j["allPlayers"]
        ident = {ap.get(k) for k in ("riotId", "summonerName", "riotIdGameName")} - {None, ""}
        eu = next((p for p in jog if {p.get("riotId"), p.get("summonerName"), p.get("riotIdGameName")} & ident), None)
        if j["gameData"].get("mapNumber", 11) not in (11, 12):   # só Summoner's Rift e ARAM
            return False
        if not eu:                    # assistindo a uma partida: não há jogador ativo
            return False
        camp = lambda p: cat.id_por_texto(p.get("rawChampionName"), p.get("championName"))
        meu = camp(eu)
        rivais = [p for p in jog if p.get("team") != eu.get("team")]
        golpear = lambda p: "Smite" in json.dumps(p.get("summonerSpells") or {})
        funcao = self.define_funcao(eu.get("position"), meu, golpear(eu))
        fn, meta = self.funcao, self.builds.meta()
        por_pos = {regras.DO_CLIENTE.get((p.get("position") or "").lower()): p for p in rivais}
        por_pos.pop(None, None)
        certo = len(por_pos) == len(rivais)
        if not certo:                 # partida personalizada: o jogo não diz a função
            quem_ = regras.atribui([camp(p) for p in rivais], meta, {camp(p) for p in rivais if golpear(p)})
            por_pos = {f: next(p for p in rivais if camp(p) == c) for f, c in quem_.items()}
        if j["gameData"].get("mapNumber", 11) != 11:
            por_pos = {}              # ARAM não tem lanes
        rival = por_pos.get(fn)
        ids = lambda p: [i["itemID"] for i in p.get("items") or [] for _ in range(max(1, i.get("count", 1)))]
        pl = lambda p: p.get("scores") or {}
        ouro = int(ap.get("currentGold") or 0)

        if not self.grav or (self.grav.linhas and t + 60 < self.grav.linhas[-1]["t"]):
            if self.grav:
                self.encerra()
            self.grav, self.fim = Gravador(self.pasta), None
        quem = {}
        for p in jog:
            for k in ("riotId", "summonerName", "riotIdGameName"):
                if p.get(k):
                    quem[p[k]] = "EU" if p is eu else camp(p) + (" (aliado)" if p["team"] == eu["team"] else " (inimigo)")
        ev = []
        for e in (j.get("events") or {}).get("Events") or []:
            x = {"id": e["EventID"], "tipo": e["EventName"], "t": round(e["EventTime"])}
            for a, b in (("KillerName", "autor"), ("VictimName", "vitima")):
                if a in e:
                    x[b] = quem.get(e[a], "tropas/torre/monstro")
            if "Assisters" in e:
                x["ajuda"] = [quem.get(n, "?") for n in e["Assisters"]]
            for a, b in (("Result", "resultado"), ("DragonType", "dragao"), ("TurretKilled", "torre")):
                if a in e:
                    x[b] = e[a]
            ev.append(x)
        foto = {"t": round(t), "ouro": ouro, "eu": meu, "modo": j["gameData"].get("gameMode"),
                "rival": camp(rival) if rival else None, "funcao": fn,
                "jogadores": [{"c": camp(p), "meu_time": p["team"] == eu["team"], "sou_eu": p is eu, "nivel": p.get("level"),
                               "k": pl(p).get("kills", 0), "d": pl(p).get("deaths", 0), "a": pl(p).get("assists", 0),
                               "farm": pl(p).get("creepScore", 0), "visao": round(pl(p).get("wardScore", 0), 1),
                               "itens": ids(p)} for p in jog]}
        self.grav.anota(foto, ev)

        jog_ = lambda p: {"c": camp(p), "nivel": p.get("level") or 1, "itens": ids(p), "k": pl(p).get("kills", 0), "d": pl(p).get("deaths", 0), "a": pl(p).get("assists", 0)}
        viva = self.cfg["adaptar_durante_a_partida"]
        zera = lambda x: x if viva else dict(x, itens=[], k=0, d=0, a=0)      # só a composição dos times
        b, origem = self.builds.pega(meu, camp(rival) if rival else None, fn)
        b = b or regras.generico(fn)
        peso, frases, prf = regras.leitura(zera(jog_(eu)), [zera(jog_(p)) for p in rivais],
                                           [zera(jog_(p)) for p in jog if p.get("team") == eu.get("team") and p is not eu],
                                           ouro, t if viva else 0, jog_(rival) if rival and viva else None, cat, fn)
        ops, feitos = regras.itens(b, ids(eu), ouro, peso, cat)
        runa_magica = any(x.get("id") == regras.RUNA_BOTAS for x in (ap.get("fullRunes") or {}).get("generalRunes") or [])
        # a missão do atirador leva a bota para um espaço que o jogo não lista: lembra que ela existiu
        no_inventario = any("Boots" in cat.item(i).get("tags", []) and i not in regras.BOTAS_BASE for i in ids(eu))
        if no_inventario:
            self.grav.bota = True
        bota = None if self.grav.bota else regras.botas(
            b, ids(eu), ouro, t, peso, prf, feitos, ops[0]["falta"] if ops else None, pl(eu).get("deaths", 0), runa_magica, cat)
        r = {"opcoes": regras.junta(ops, bota), "etiquetas": regras.etiquetas(prf)}
        # botão no celular: marcar ou desfazer
        botao = "desfazer" if self.grav.bota and not no_inventario else \
            "marcar" if bota and any(o is bota for o in r["opcoes"]) else ""
        # até comprar o primeiro item (ou 2 min), o que importa é a compra inicial
        comprou = any(cat.preco(i) >= 300 for i in ids(eu))
        comeco = [] if comprou or t >= 120 or j["gameData"].get("mapNumber", 11) != 11 else regras.inicial(b, [camp(p) for p in rivais], cat, fn)
        if not self.grav.extra:
            fr = ap.get("fullRunes") or {}
            fs = eu.get("summonerSpells") or {}
            self.grav.extra = {"runas": [x.get("displayName") for x in fr.get("generalRunes") or []],
                               "feiticos": [v.get("displayName") for v in fs.values() if isinstance(v, dict)],
                               "build_de_referencia": [cat.nome_item(max(s, key=lambda k: s[k][0])) for s in b["slots"][:4] if s]}
        lane = None
        if t < 15 * 60 or fn == "jungle":
            lane = regras.lane(meu, fn, {f: camp(p) for f, p in por_pos.items()}, b, cat, certo, jog_(eu) if viva else None,
                               {camp(p): jog_(p) for p in rivais} if viva else None, t)
        if lane and "frente" in lane["estilo"]:      # o cartão da lane já diz isso
            frases = [x for x in frases if not x.endswith("em itens")]
        mapa = fn in ("jungle", "support") and j["gameData"].get("mapNumber", 11) == 11
        if mapa and t >= 240 and ouro >= cat.preco(regras.SENTINELA) and regras.SENTINELA not in ids(eu) and len(frases) < 2:
            frases = frases + [f"Você está sem {cat.nome_item(regras.SENTINELA)} ({cat.preco(regras.SENTINELA)} de ouro)"]
        minutos = max(t / 60, 0.1)
        sc = pl(eu)
        self.publica("jogo", tempo=mmss(t), ouro=ouro, campeao=cat.cartao(meu), itens=r, inicial=comeco, leitura=frases, origem=origem,
                     kda=f"{sc.get('kills', 0)}/{sc.get('deaths', 0)}/{sc.get('assists', 0)}",
                     farm=sc.get("creepScore", 0),
                     farm_min=round(sc.get("creepScore", 0) / minutos, 1) if t >= 180 else None,
                     meta_farm=self.meta_farm(fn), visao=round(sc.get("wardScore", 0)), funcao=funcao, lane=lane,
                     objetivos=regras.objetivos(self.grav.eventos.values(), t, j["gameData"].get("gameMode")) if mapa else [],
                     botao_bota=botao,
                     visao_min=round(sc.get("wardScore", 0) / minutos, 1) if t >= 180 else None, meta_visao=META_VISAO,
                     rival={"nome": cat.nome(camp(rival)), "farm": pl(rival).get("creepScore", 0)} if rival else None)
        return True

    def meta_farm(self, f):
        """Suporte não tem meta de farm; na jungle, um a menos por minuto."""
        return {"support": 0, "jungle": self.cfg["meta_farm_por_minuto"] - 1}.get(f, self.cfg["meta_farm_por_minuto"])

    # ---------- fim ----------
    def resumo(self, g, dano=None):
        L = g.linhas
        u = L[-1]
        eu = lambda f: next(p for p in f["jogadores"] if p["sou_eu"])
        riv = lambda f: next((p for p in f["jogadores"] if not p["meu_time"] and p["c"] == f["rival"]), None)
        minha = eu(u)
        marcos = []
        for m in range(5, int(u["t"] // 60) + 1, 5):
            f = min(L, key=lambda x: abs(x["t"] - m * 60))
            if abs(f["t"] - m * 60) > 60:
                continue
            r = riv(f)
            marcos.append({"minuto": m, "meu_farm": eu(f)["farm"], "meu_nivel": eu(f)["nivel"], "ouro_sem_gastar": f["ouro"],
                           "farm_rival": r and r["farm"], "nivel_rival": r and r["nivel"]})
        compras, vistos = [], {}
        for f in L:
            agora = {}
            for i in eu(f)["itens"]:
                agora[i] = agora.get(i, 0) + 1
            for i, n in agora.items():
                if n > vistos.get(i, 0) and self.cat.preco(i) >= 300:
                    compras.append({"minuto": mmss(f["t"]), "item": self.cat.nome_item(i),
                                    "completo": self.cat.preco(i) >= 2000})
            vistos = agora
        evs = sorted(g.eventos.values(), key=lambda e: e["t"])
        obj = [{"minuto": mmss(e["t"]), "o_que": e["tipo"], "autor": e.get("autor")} for e in evs
               if e["tipo"] in ("DragonKill", "BaronKill", "HeraldKill", "TurretKilled", "InhibKilled")]
        fim = next((e.get("resultado") for e in evs if e["tipo"] == "GameEnd"), None)
        fn = u.get("funcao", "adc")
        time_k = sum(p["k"] for p in u["jogadores"] if p["meu_time"])
        return {"campeao": self.cat.nome(u["eu"]), "modo": u["modo"], "duracao": mmss(u["t"]), "segundos": u["t"],
                "resultado": {"Win": "Vitória", "Lose": "Derrota"}.get(fim, "Resultado não registrado"),
                "kda": f"{minha['k']}/{minha['d']}/{minha['a']}",
                "participacao_em_abates_pct": round(100 * (minha["k"] + minha["a"]) / time_k) if time_k else None,
                "farm": minha["farm"], "farm_por_minuto": round(minha["farm"] / max(1, u["t"] / 60), 1),
                "meta_farm_por_minuto": self.meta_farm(fn) or None, "visao": minha["visao"], "funcao": fn,
                "visao_por_minuto": round(minha["visao"] / max(1, u["t"] / 60), 1), "meta_visao_por_minuto": META_VISAO if fn == "support" else None,
                "dano_a_campeoes": dano, "rival_na_rota": self.cat.nome(u["rival"]) if u["rival"] else None,
                "marcos": marcos, "compras": compras, **g.extra,
                "mortes": [{"minuto": mmss(e["t"]), "por": e.get("autor"), "com": e.get("ajuda", [])}
                           for e in evs if e["tipo"] == "ChampionKill" and e.get("vitima") == "EU"],
                "abates": [mmss(e["t"]) for e in evs if e["tipo"] == "ChampionKill" and e.get("autor") == "EU"],
                "objetivos": obj, "gravacao_comeca_em": mmss(L[0]["t"]),
                "times": [{"campeao": self.cat.nome(p["c"]), "lado": "aliado" if p["meu_time"] else "inimigo",
                           "kda": f"{p['k']}/{p['d']}/{p['a']}", "farm": p["farm"]} for p in u["jogadores"]]}

    def dano_final(self):
        """Tenta ler o dano na tela de fim de jogo. Leitura sem suporte oficial: pode não vir."""
        for _ in range(1 if self.f.sim else 10):
            e = self.f.cliente("/lol-end-of-game/v1/eog-stats-block")
            try:
                return int(e["localPlayer"]["stats"]["TOTAL_DAMAGE_DEALT_TO_CHAMPIONS"])
            except (TypeError, KeyError, ValueError):
                time.sleep(2)
        return None

    def historico(self):
        h = []
        for a in sorted(self.pasta.glob("*.resumo.json"))[-6:]:
            try:
                h.append(json.loads(a.read_text(encoding="utf-8")))
            except (OSError, ValueError):
                pass
        return h

    def encerra(self):
        g, self.grav, self.falhas, self.manual = self.grav, None, 0, None
        if not g.linhas or g.linhas[-1]["t"] < 60 * self.cfg["minutos_minimos_para_analise"]:
            print("Partida curta: sem análise.")
            return
        tela = {"fase": "analisando", "simulacao": bool(self.f.sim)}
        self.fim = self.estado = tela
        threading.Thread(target=self._analisa, args=(g, tela), daemon=True).start()

    def _analisa(self, g, tela):
        try:
            r = self.resumo(g, self.dano_final())
            res = self.analisa_resumo(r, g.arq)
        except Exception as e:
            traceback.print_exc()
            res = {"fase": "fim", "erro_claude": f"A análise falhou: {e}", "analise": None, "partida": None}
        res["simulacao"] = bool(self.f.sim)
        if self.fim is tela:          # nenhuma seleção nova começou enquanto analisava
            self.fim = res

    def analisa_resumo(self, r, arq):
        antes = [{k: h["partida"].get(k) for k in ("campeao", "resultado", "duracao", "kda", "farm_por_minuto", "visao")}
                 | {"metas": h["analise"]["metas"]} for h in self.historico()
                 if h.get("arquivo") != arq.name][-5:]
        erro = ""
        if self.cfg["analise_com_claude"] and not self.f.sim:
            try:
                print("Pedindo a análise ao Claude...")
                a = analise.analisar(r, antes, self.cfg.get("modelo_claude"))
            except analise.ErroClaude as e:
                erro, a = str(e), analise.por_regras(r)
                print("!", erro)
        else:
            a = analise.por_regras(r)
        arq.with_name(arq.stem + ".resumo.json").write_text(
            json.dumps({"arquivo": arq.name, "partida": r, "analise": a, "por_claude": not erro}, ensure_ascii=False, indent=1),
            encoding="utf-8")
        print("Análise pronta.")
        return {"fase": "fim", "partida": r, "analise": a, "erro_claude": erro}

    def reanalisa(self):
        h = self.historico()
        if not h:
            sys.exit("Ainda não há partida gravada.")
        self.fim = self.analisa_resumo(h[-1]["partida"], self.pasta / h[-1]["arquivo"])
        self.fim["simulacao"] = False

    def roda(self):
        if not self.f.sim:
            self.manutencao()
        while True:
            try:
                self.passo()
            except Exception:
                traceback.print_exc()
            time.sleep(1)


def enderecos():
    try:
        ips = set(socket.gethostbyname_ex(socket.gethostname())[2])
    except OSError:
        ips = set()
    ips = [i for i in ips if not i.startswith(("127.", "169.254."))]
    return sorted(ips, key=lambda i: (not i.startswith("192.168."), i))


def servidor(inst, porta):
    pagina = (AQUI / "painel.html").read_bytes()
    manifesto = json.dumps({"name": "Instrutor de LoL", "short_name": "Instrutor LoL", "start_url": "/", "display": "fullscreen",
                            "background_color": "#000000", "theme_color": "#000000",
                            "icons": [{"src": f"/icone-{t}.png", "sizes": f"{t}x{t}", "type": "image/png", "purpose": "any"} for t in (192, 512)]
                            + [{"src": "/icone-512.png", "sizes": "512x512", "type": "image/png", "purpose": "maskable"}]}).encode()
    fixos = {"/": (pagina, "text/html; charset=utf-8"), "/manifest.webmanifest": (manifesto, "application/manifest+json"),
             **{f"/icone-{t}.png": ((AQUI / f"icone-{t}.png").read_bytes(), "image/png") for t in (192, 512)}}

    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            rota = self.path.split("?")[0]
            if rota in fixos:
                corpo, tipo = fixos[rota]
            elif rota == "/estado":
                corpo, tipo = json.dumps(dict(inst.estado, versao=atualizar.situacao(),
                                              lol={"patch": ".".join(inst.cat.versao.split(".")[:2]), "ok": not inst.cat.aviso}),
                                         ensure_ascii=False).encode(), "application/json; charset=utf-8"
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", tipo)
            self.send_header("Content-Length", str(len(corpo)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(corpo)

        def do_POST(self):            # só aceita uma das cinco funções
            rota = self.path
            f = rota.partition("/funcao/")[2]
            ok = f in regras.FUNCOES
            if ok:
                inst.manual = f
            g = inst.grav
            if rota in ("/bota/sim", "/bota/nao") and g:
                g.bota, ok = rota.endswith("sim"), True
            self.send_response(204 if ok else 404)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, *a):
            pass
    ThreadingHTTPServer.allow_reuse_address = sys.platform != "win32"
    return ThreadingHTTPServer(("0.0.0.0", porta), H)


def le_campeoes(x):
    """Aceita a lista antiga (só atirador) ou uma lista por função."""
    if isinstance(x, list):
        x = {"atirador": x}
    nomes = {n.lower(): f for f, n in regras.FUNCOES.items()}
    ruim = [k for k in x if k.lower() not in nomes]
    if ruim:
        raise ValueError(f"Função não reconhecida no config.json: {', '.join(ruim)}. Use topo, jungle, meio, atirador ou suporte.")
    return {nomes[k.lower()]: list(v) for k, v in x.items()}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--simular", action="store_true", help="mostra uma partida de mentira")
    ap.add_argument("--funcao", default="adc", choices=list(regras.FUNCOES), help="função na simulação")
    ap.add_argument("--velocidade", type=float, default=1)
    ap.add_argument("--reanalisar", action="store_true", help="pede de novo a análise da última partida")
    a = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    cfg = {"campeoes": ["Jinx"], "porta": 8765, "meta_farm_por_minuto": 7, "pasta_do_lol": "", "analise_com_claude": True,
           "modelo_claude": "sonnet", "minutos_minimos_para_analise": 8, "adaptar_durante_a_partida": True}
    arq = AQUI / "config.json"
    if not arq.exists():          # instalação nova, baixada do GitHub
        arq.write_text(json.dumps(dict(cfg, campeoes={n.lower(): [] for n in regras.FUNCOES.values()}), indent=2), encoding="utf-8")
    cfg.update(json.loads(arq.read_text(encoding="utf-8-sig")))
    try:
        cfg["campeoes"] = le_campeoes(cfg["campeoes"])
    except ValueError as e:
        sys.exit(str(e))
    cat = Catalogo()
    if cat.aviso:
        print("!", cat.aviso)
    ruins = [c for l in cfg["campeoes"].values() for c in l if c not in cat.c]
    if ruins:
        sys.exit(f"Campeão não reconhecido no config.json: {', '.join(ruins)}. Use o nome sem espaço, como MissFortune.")
    sim = None
    if a.simular:
        import simulador
        sim = simulador.inicia(a.velocidade, a.funcao)
    inst = Instrutor(cfg, Fonte(cfg, sim), cat, Builds(cat), AQUI / "partidas" / ("simuladas" if sim else "reais"))
    try:
        srv = servidor(inst, cfg["porta"])
    except OSError:
        sys.exit(f"A porta {cfg['porta']} já está em uso. O instrutor já está aberto em outra janela?")
    print(f"\n  INSTRUTOR DE LOL  versão {atualizar.local()['versao']}  (dados do patch {cat.versao})\n")
    ips = enderecos()
    print(f"  Abra no navegador do celular:  http://{ips[0] if ips else 'IP-DO-PC'}:{cfg['porta']}")
    for i in ips[1:]:
        print(f"  Se não abrir, tente:           http://{i}:{cfg['porta']}")
    if not sim and cfg["analise_com_claude"] and not analise.achar_claude():
        print("\n  ! Claude Code não encontrado: a análise pós-jogo será simples. Veja o LEIA-ME.")
    print("\n  Deixe esta janela aberta enquanto joga. Para sair, feche-a.\n")
    if a.reanalisar:
        threading.Thread(target=lambda: (inst.reanalisa(), inst.roda()), daemon=True).start()
    else:
        threading.Thread(target=inst.roda, daemon=True).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
