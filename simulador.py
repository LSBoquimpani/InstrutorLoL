"""Partida de mentira: imita o cliente do LoL para testar o painel sem abrir o jogo."""
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PLANEJA, BANE, MARCA, ESCOLHE, TRAVA, CARREGA = 5, 17, 31, 41, 52, 58
JOGO = 90                 # segundos reais de "partida"
DURACAO = 28 * 60         # tempo de jogo equivalente
INIMIGOS = [("Malphite", 54, "TOP"), ("Zed", 238, "MIDDLE"), ("Vi", 254, "JUNGLE"), ("Caitlyn", 51, "BOTTOM"), ("Leona", 89, "UTILITY")]
ALIADOS = [("Garen", 86, "TOP"), ("Ahri", 103, "MIDDLE"), ("LeeSin", 64, "JUNGLE"), ("Jinx", 222, "BOTTOM"), ("Lulu", 117, "UTILITY")]
COMPRAS = [(0, [3340]), (1.4, [1086, 2003, 2003, 3340]), (5, [1086, 6670, 1001]), (9, [1086, 2523, 1001]), (13, [1086, 2523, 3006, 3086]),
           (16, [2523, 3006, 3085, 1038]), (21, [2523, 3006, 3085, 3031]), (25, [2523, 3006, 3085, 3031, 3035])]
COMPRAS_DE = {"top": [(0, [3340]), (1.2, [1055, 2003, 3340]), (6, [1055, 1001, 3044]), (12, [3047, 6631]), (20, [3047, 6631, 3071])],
              "jungle": [(0, [3340]), (1.2, [1101, 2003, 3340]), (6, [1101, 1001, 3044]), (12, [3047, 6631]), (20, [3047, 6631, 3071])],
              "mid": [(0, [3340]), (1.2, [1056, 2003, 2003, 3340]), (6, [1056, 1001, 1026]), (12, [3020, 6655]), (20, [3020, 6655, 3157])],
              "support": [(0, [3340]), (1.2, [3865, 2003, 2003, 3340]), (6, [3866, 1001]), (12, [3867, 3158, 3504]), (20, [3869, 3158, 3504, 3222])]}
NUM = {"top": 0, "mid": 1, "jungle": 2, "adc": 3, "support": 4}
EU, FUNCAO = 3, "adc"
MORTES = [(6.4, "Vi", ["Leona"]), (14.2, "Zed", []), (18.7, "Zed", ["Vi"]), (24.1, "Malphite", ["Caitlyn", "Leona"])]
ABATES = [(8.1, "Caitlyn"), (12.0, "Leona"), (17.2, "Zed"), (20.5, "Caitlyn"), (26.9, "Vi")]


def lcu(rota, s):
    fase = "ChampSelect" if s < TRAVA else "InProgress" if s < CARREGA + JOGO + 1 else "EndOfGame"
    if s < 3:
        fase = "Matchmaking"
    if rota.endswith("gameflow-phase"):
        return fase
    if rota.endswith("eog-stats-block"):
        return {"localPlayer": {"stats": {"TOTAL_DAMAGE_DEALT_TO_CHAMPIONS": 24310}}}
    if not rota.endswith("session") or fase != "ChampSelect":
        return None
    vis = max(0, int((s - BANE) / 5)) if s > BANE else 0
    travei = s >= ESCOLHE
    meu = [{"cellId": i, "championId": k if (i != EU and i < vis + 1 and s > BANE) or (i == EU and s >= MARCA) else 0,
            "championPickIntent": 0, "assignedPosition": p.lower()} for i, (_, k, p) in enumerate(ALIADOS)]
    deles = [{"cellId": 5 + i, "championId": k if i < vis else 0, "assignedPosition": ""} for i, (_, k, _) in enumerate(INIMIGOS)]
    ban = s >= BANE
    return {"localPlayerCellId": EU, "myTeam": meu, "theirTeam": deles,
            "bans": {"myTeamBans": [53] if ban else [], "theirTeamBans": [360] if ban else []},
            "timer": {"phase": "PLANNING" if s < PLANEJA else "FINALIZATION" if s > ESCOLHE + 5 else "BAN_PICK"},
            "actions": [[{"actorCellId": EU, "type": "ban", "championId": 53 if ban else 0, "completed": ban, "isInProgress": not ban}],
                        [{"actorCellId": EU, "type": "pick", "championId": 0, "completed": travei, "isInProgress": ban and s > BANE + 8 and not travei}]]}


def live(s):
    if not CARREGA <= s < CARREGA + JOGO:
        return None
    t = (s - CARREGA) / JOGO * DURACAO
    m = t / 60
    jog = []
    for time_, lista in (("ORDER", ALIADOS), ("CHAOS", INIMIGOS)):
        for c, _, pos in lista:
            eu = c == ALIADOS[EU][0]
            it = next(x for a, x in reversed(COMPRAS_DE.get(FUNCAO, COMPRAS)) if m >= a) if eu else ([3047, 3075, 3143] if c == "Malphite" and m > 18 else [])
            sc = {"kills": sum(m >= a for a, _ in ABATES), "deaths": sum(m >= a[0] for a in MORTES), "assists": int(m / 4),
                  "creepScore": int(m * (1.2 if FUNCAO == "support" else 5 if FUNCAO == "jungle" else 6.3)), "wardScore": m * (1.2 if FUNCAO == "support" else 0.6)} if eu else \
                 {"kills": int(m / 2.6) if c == "Zed" else int(m / 7), "deaths": int(m / 8), "assists": int(m / 6), "wardScore": m,
                  "creepScore": int(m * (7.2 if pos == "BOTTOM" else 1 if pos == "UTILITY" else 6) / 10) * 10}
            jog.append({"riotId": f"{c}Teste#BR1", "summonerName": f"{c}Teste#BR1", "riotIdGameName": f"{c}Teste", "team": time_,
                        "position": pos, "championName": c, "rawChampionName": f"game_character_displayname_{c}",
                        "level": min(18, 1 + int(m * (.62 if eu else .7))),
                        "summonerSpells": {"summonerSpellTwo": {"displayName": "Golpear", "rawDisplayName": "GeneratedTip_SummonerSpell_SummonerSmite_DisplayName"}} if pos == "JUNGLE" else {},
                        "items": [{"itemID": i, "count": 1} for i in it], "scores": sc})
    EU_NOME = ALIADOS[EU][0] + "Teste"
    ev = [{"EventID": 0, "EventName": "GameStart", "EventTime": 0}]
    for a, q, aj in MORTES:
        ev.append({"EventName": "ChampionKill", "EventTime": a * 60, "KillerName": q + "Teste", "VictimName": EU_NOME, "Assisters": [x + "Teste" for x in aj]})
    for a, q in ABATES:
        ev.append({"EventName": "ChampionKill", "EventTime": a * 60, "KillerName": EU_NOME, "VictimName": q + "Teste", "Assisters": []})
    ev.append({"EventName": "DragonKill", "EventTime": 700, "KillerName": "ViTeste", "DragonType": "Fire", "Assisters": []})
    ev.append({"EventName": "GameEnd", "EventTime": DURACAO - 20, "Result": "Win"})
    ev.sort(key=lambda e: e["EventTime"])
    for n, e in enumerate(ev):
        e["EventID"] = n
    return {"activePlayer": {"riotId": EU_NOME + "#BR1", "summonerName": EU_NOME + "#BR1", "currentGold": 500 + (t * 3.1) % 1900, "level": 5},
            "allPlayers": jog, "events": {"Events": [e for e in ev if e["EventTime"] <= t]},
            "gameData": {"gameMode": "CLASSIC", "gameTime": t}}


def inicia(vel=1, funcao="adc"):
    global EU, FUNCAO
    EU, FUNCAO = NUM[funcao], funcao
    ini = time.time()

    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            s = (time.time() - ini) * vel
            r = live(s) if self.path == "/live" else lcu(self.path, s)
            self.send_response(200 if r is not None else 404)
            self.end_headers()
            if r is not None:
                self.wfile.write(json.dumps(r).encode())

        def log_message(self, *a):
            pass
    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{srv.server_port}"
