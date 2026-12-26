"""Decide o que mostrar: junta os números do OP.GG, os campeões dos dois times e o placar da partida."""
import json
import math
from itertools import permutations
from pathlib import Path

from opgg import NO_LUGAR

D = json.loads((Path(__file__).parent / "dados.json").read_text(encoding="utf-8"))
L = {k: set(v) for k, v in D["listas"].items()}
GENERICO = dict(D["generico"], solo="", estilo="", posicoes=["adc"])
VAZIO = {"slots": [{} for _ in range(6)], "botas": [], "feiticos": [], "runas": [], "habilidades": [], "contra": {}, "iniciais": [],
         "media": 50.0, "vantagem": "", "solo": "", "estilo": "", "posicoes": []}
DICAS = json.loads((Path(__file__).parent / "dicas.json").read_text(encoding="utf-8"))
FUNCOES = {"top": "Topo", "jungle": "Jungle", "mid": "Meio", "adc": "Atirador", "support": "Suporte"}
DO_CLIENTE = {"top": "top", "jungle": "jungle", "middle": "mid", "bottom": "adc", "utility": "support"}
ATLAS, SENTINELA = 3865, 2055
PEN_ARMADURA, PEN_MAGICA = {3036, 3033, 6694, 3302, 3071}, {3135, 3137, 3302}
SOBREVIDA = {3026, 6673, 3156, 3157, 3139, 3102, 3814, 6665, 3053, 3143}
LIMPA_CONTROLE = {3139}
EXCLUSIVOS = [{3036, 3033, 6694, 3302, 3071}, {6673, 3156, 3053}, {3135, 3137, 3302}]
# textos e ícones do cliente do LoL (patch 16.24)
FRAGMENTOS = {5001: ("+10 a 180 de Vida (por nível)", "HealthPlus"), 5005: ("+10% de Velocidade de Ataque", "AttackSpeed"),
              5007: ("+8 de Aceleração de Habilidade", "CDRScaling"), 5008: ("+9 de Força Adaptativa", "AdaptiveForce"),
              5010: ("+2,5% de Velocidade de Movimento", "MovementSpeed"), 5011: ("+65 de Vida", "HealthScaling"),
              5013: ("+15% de Tenacidade e Resistência a Lentidão", "Tenacity")}


def fragmento(i):
    nome, icone = FRAGMENTOS.get(i, (f"Fragmento {i}", ""))
    return {"nome": nome, "icone": f"https://ddragon.leagueoflegends.com/cdn/img/perk-images/StatMods/StatMods{icone}Icon.png"}


def pct(x):
    return f"{x:.1f}".replace(".", ",") + "%"


def taxa(play, win, k=800, media=50.0):
    """Taxa de vitória puxada para a média quando há poucas partidas."""
    return 100 * (win + k * media / 100) / (play + k)


def perfil(inimigos, cat):
    c = [i for i in inimigos if i]
    n = lambda k: sum(1 for i in c if i in L[k])
    return {"tanques": sum(1 for i in c if cat.tags(i)[:1] == ["Tank"]), "cura": n("cura"),
            "mergulho": n("mergulho"), "controle": n("controle"), "poke": n("poke")}


def etiquetas(p):
    nomes = {"tanques": "Tanques", "cura": "Muita cura", "mergulho": "Pulam em você",
             "controle": "Muito controle", "poke": "Dano de longe"}
    return [nomes[k] for k in nomes if p.get(k, 0) >= 2]


# ---------- ban e escolha ----------
def generico(funcao):
    return GENERICO if funcao == "adc" else VAZIO


def atribui(campeoes, meta, golpear=()):
    """Distribui os campeões nas funções em que mais são jogados. golpear: quem está com esse feitiço (só na partida)."""
    c = [i for i in dict.fromkeys(campeoes) if i][:5]
    if not meta or not c:
        return {}

    def parte(i, f):
        if golpear:
            if (i in golpear) != (f == "jungle"):
                return -1
        t = {p: meta[p].get(i, [0, 0])[1] for p in meta}
        return t.get(f, 0) / sum(t.values()) if sum(t.values()) else 0.2
    melhor = max(permutations(FUNCOES, len(c)), key=lambda fs: sum(parte(i, f) for i, f in zip(c, fs)))
    return {f: i for i, f in zip(c, melhor) if parte(i, f) >= 0.15}


def funcao_principal(c, meta):
    t = {f: meta[f].get(c, [0, 0])[1] for f in meta}
    return max(t, key=t.get) if t and max(t.values()) else None


def fortes(funcao, meta, n=5):
    """Os melhores do patch na função, para quem não informou seus campeões."""
    m = meta.get(funcao, {})
    return sorted((c for c in m if m[c][1] >= 2), key=lambda c: (m[c][2], -m[c][0]))[:n]


def bans(meu, b, fora, meta, cat, funcao="adc"):
    notas = {}
    if b and meu:
        for key, (play, win) in b["contra"].items():
            k, t = cat.id_campeao(key), taxa(play, win)
            if k and t < 49.3:
                notas[k] = ((50 - t) * (0.5 + 0.5 * min(1, play / 2500)),
                            f"{cat.nome(meu)} vence {pct(100 * win / play)} contra este campeão")
    parado = meu not in L["movel"]
    for k, txt in D["suportes_perigosos"].items() if funcao == "adc" else ():
        nota = (1.5 if parado else 0.8) + (meta.get("support", {}).get(k, [50])[0] - 50) * 0.3
        if nota > notas.get(k, (0,))[0]:
            notas[k] = (nota, txt)
    for k in fortes(funcao, meta, 8):     # completa a lista quando o confronto não diz muito
        if k not in notas:
            notas[k] = (0.1 + (meta[funcao][k][0] - 50) * 0.05, f"Um dos mais fortes do patch {NO_LUGAR[funcao]}")
    ordem = sorted((k for k in notas if k not in set(fora) | {meu}), key=lambda k: -notas[k][0])
    return [dict(cat.cartao(k), motivo=notas[k][1]) for k in ordem[:3]]


def escolhas(pool, builds, fora, inimigos, aliados, cat, funcao="adc"):
    p = perfil(inimigos, cat)
    vistos, al = [i for i in inimigos if i], [a for a in aliados if a]
    sem_magico = len(al) >= 3 and not any(cat.magico(a) for a in al)
    sem_fisico = len(al) >= 3 and all(cat.magico(a) for a in al)
    sem_inic = len(al) >= 3 and not any(a in L["iniciacao"] for a in al)
    deles = atribui(vistos, builds.meta())
    outras = {i for f, i in deles.items() if f != funcao}      # provavelmente jogam em outra função
    saida = []
    for c in pool:
        if c in fora:
            continue
        b = builds.pega(c, None, funcao)[0]
        nota, razoes = (b["media"] if b else 49.5), []
        for i in vistos if b else []:
            play, win = b["contra"].get(str(cat.key(i)), [0, 0])
            if play < 1000 or i in outras:               # quase nunca joga nesta rota
                continue
            dif = taxa(play, win, media=b["media"]) - b["media"]
            nota += dif * 1.3
            if abs(dif) >= 0.7:
                wr, n = 100 * win / play, cat.nome(i)
                razoes.append((abs(dif) + 1, f"Vence {pct(wr)} contra {n}" if dif > 0 and wr >= 50 else f"Rende mais que a média contra {n}" if dif > 0
                               else f"Cuidado: vence só {pct(wr)} contra {n}" if wr < 49.5 else f"Rende menos que a média contra {n}"))
        sit = [(p["tanques"] >= 2 and c in L["antitanque"], 1.3, "Boa contra tanques"),
               (p["mergulho"] >= 2 and c in L["movel"], 1.0, "Consegue escapar de quem pula nela"),
               (p["mergulho"] >= 2 and c in L["parado"], -1.3, "Tem pouca fuga contra quem pula nela"),
               (sem_inic and c in L["inicia_adc"] | L["iniciacao"], 1.5, "Seu time ainda não tem quem inicie a luta"),
               (sem_magico and cat.magico(c), 1.2, "Traz o dano mágico que falta no seu time"),
               (sem_fisico and not cat.magico(c), 1.2, "Traz o dano físico que falta no seu time"),
               (p["controle"] >= 2 and c == "Sivir", 1.0, "O escudo bloqueia controle"),
               (len(vistos) >= 3 and p["mergulho"] < 2 and p["poke"] < 2 and c in L["em_area"], 0.6, "Acerta vários inimigos na luta")]
        for vale, v, txt in sit:
            if vale:
                nota += v
                razoes.append((abs(v), txt))
        razoes.sort(reverse=True)
        motivo = ". ".join(r for _, r in razoes[:2]) or (f"Vence {pct(b['media'])} das partidas neste patch" if b else "Buscando dados…")
        saida.append(dict(cat.cartao(c), motivo=motivo, nota=round(nota, 2)))
    saida.sort(key=lambda x: -x["nota"])
    return saida[:3], etiquetas(p)


# ---------- runas e feitiços ----------
def runas(b, p, cat):
    pgs = b["runas"]
    if not pgs:
        return None
    total = sum(r["play"] for r in pgs) or 1
    melhor = None
    for r in pgs:
        nota = 40 * math.sqrt(r["play"] / total) + max(-6, min(6, 1.5 * (taxa(r["play"], r["win"], 400) - 50)))
        por = []
        if p["tanques"] >= 2 and 8017 in r["p"]:
            nota += 9
            por.append(f"{cat.runa(8017)['nome']} rende mais contra tanques")
        if p["tanques"] == 0 and sum(p.values()) and 8014 in r["p"]:
            nota += 4
            por.append(f"{cat.runa(8014)['nome']} finaliza alvos frágeis")
        if (p["mergulho"] >= 2 or p["poke"] >= 2) and r["arvores"][1] == 8400:
            nota += 6
            por.append("a árvore secundária ajuda a sobreviver")
        if melhor is None or nota > melhor[0]:
            melhor = (nota, r, por)
    _, r, por = melhor
    motivo = "; ".join(por) or "Página mais forte neste patch"
    return {"arvore": cat.runa(r["arvores"][0]), "secundaria": cat.runa(r["arvores"][1]), "principais": [cat.runa(x) for x in r["p"]],
            "secundarias": [cat.runa(x) for x in r["s"]], "fragmentos": [fragmento(x) for x in r["f"]],
            "motivo": motivo[0].upper() + motivo[1:]}


def feiticos(b, p, cat, funcao="adc"):
    fs = [f for f in b["feiticos"] if len(f[0]) == 2 and (11 in f[0]) == (funcao == "jungle")]
    if not fs:
        return None
    total, l = sum(f[1] for f in fs) or 1, []
    for ids, play, win in fs:
        if play / total < 0.03:
            continue
        nota, motivo = 40 * math.sqrt(play / total), "O mais usado com este campeão"
        if 11 in ids:
            motivo = "Golpear é obrigatório para fazer a selva"
        if 1 in ids and p["controle"] >= 2:
            nota += 8 * (p["controle"] - 1)
            motivo = "Purificar tira o controle, e o outro time tem bastante"
        if 3 in ids and p["mergulho"] >= 2:
            nota += 7
            motivo = "Exaustão segura quem pula em você"
        if 21 in ids and p["mergulho"] >= 2:
            nota += 4
            motivo = "Barreira ajuda contra quem pula em você"
        l.append((nota, sorted(ids, key=lambda x: x != 4), motivo))
    l.sort(key=lambda x: -x[0])
    f = lambda x, padrao=None: {"nomes": [cat.feitico(i) for i in x[1]], "motivo": padrao if padrao and x[2].startswith("O mais") else x[2]}
    return {"principal": f(l[0], "A combinação mais usada neste confronto"), "alternativa": f(l[1], "Segunda opção mais usada") if len(l) > 1 else None}


# ---------- leitura da partida ----------
def valor(itens, cat):
    return sum(cat.preco(i) for i in itens)


def leitura(eu, inimigos, aliados, ouro, tempo, rival, cat, funcao="adc"):
    """Só usa o que o placar do jogo mostra. Devolve pesos por tipo de item e frases curtas."""
    peso, frases = {}, []

    def soma_(tipo, v, motivo):
        if v > 0:
            a = peso.get(tipo, (0, ""))
            peso[tipo] = (a[0] + v, motivo if v > a[0] else a[1])

    p = perfil([i["c"] for i in inimigos], cat)
    ap = cat.magico(eu["c"])
    grandes = lambda j: [i for i in j["itens"] if cat.preco(i) >= 2000]
    # armadura e resistência que eles realmente compraram
    com_arm = [i for i in inimigos if any("Armor" in cat.item(x).get("tags", []) for x in grandes(i))]
    com_rm = [i for i in inimigos if any("SpellBlock" in cat.item(x).get("tags", []) for x in grandes(i))]
    alvo = com_rm if ap else com_arm
    soma_("penetracao", 4 * p["tanques"] + 9 * len(alvo),
          f"{len(alvo)} inimigos já compraram {'resistência mágica' if ap else 'armadura'}" if len(alvo) > 1
          else f"{cat.nome(alvo[0]['c'])} já comprou {'resistência mágica' if ap else 'armadura'}" if alvo else "O outro time tem tanques")
    # cura
    forte_cura = [i for i in inimigos if i["c"] in L["cura"] and i["k"] + i["a"] >= 8]
    rouba = [i for i in inimigos if any("LifeSteal" in cat.item(x).get("tags", []) for x in grandes(i))]
    aliado_corta = any(cat.item(x).get("anticura") for a in aliados for x in a["itens"])
    v = 8 * p["cura"] + 6 * len(forte_cura) + 3 * len(rouba)
    if v >= 14:
        soma_("anticura", v / (2.5 if aliado_corta else 1), "O outro time se cura muito" + (", mas um aliado já corta a cura" if aliado_corta else ""))
    # quem está forte
    meu_valor = valor(eu["itens"], cat)
    fortes = [i for i in inimigos if (i["k"] >= 5 and i["k"] >= i["d"] + 3) or
              (tempo > 600 and i["k"] >= 3 and valor(i["itens"], cat) > meu_valor * 1.3 + 1500)]
    fortes.sort(key=lambda i: -(i["k"] - i["d"] / 2 + valor(i["itens"], cat) / 2000))
    for f in fortes[:1]:
        mag, pula = cat.magico(f["c"]), f["c"] in L["mergulho"]
        txt = f"{cat.nome(f['c'])} está forte ({f['k']}/{f['d']}/{f['a']})"
        frases.append(f"{txt}, com dano {'mágico' if mag else 'físico'}")
        soma_("resistencia_magica" if mag else "armadura", 12, txt)
        soma_("sobrevida", 12 if pula else 6, txt)
    # quem fica na frente se protege do tipo de dano que o outro time mais tem
    resistente = funcao != "adc" and cat.tags(eu["c"])[:1] in (["Tank"], ["Fighter"]) or \
        funcao == "support" and "Tank" in cat.tags(eu["c"])
    magicos = sum(cat.magico(i["c"]) for i in inimigos)
    if resistente and len(inimigos) >= 4:
        fisicos = len(inimigos) - magicos
        if magicos >= 3:
            soma_("resistencia_magica", 5 * (magicos - 2), f"{magicos} inimigos causam dano mágico")
        elif fisicos >= 4:
            soma_("armadura", 5 * (fisicos - 3), f"{fisicos} inimigos causam dano físico")
    # minhas mortes
    if eu["d"] >= 4 and eu["d"] > eu["k"] + eu["a"] / 3:
        frases.append(f"Você já morreu {eu['d']} vezes")
        soma_("sobrevida", 5 + 2 * min(4, eu["d"] - 4), f"Você já morreu {eu['d']} vezes")
    if p["mergulho"] >= 2:
        soma_("sobrevida", (3 * p["mergulho"] - 2) * (0.4 if resistente else 1), "Há inimigos que pulam em você")
    if p["controle"] >= 2:
        soma_("limpa_controle", 5 * p["controle"] - 2, "Há muito controle de grupo")
    if p["poke"] >= 2:
        soma_("roubo_de_vida", 5, "Eles causam dano de longe")
    # vantagem ou desvantagem contra o oponente direto
    if rival and tempo > 300:
        dif = meu_valor + ouro - valor(rival["itens"], cat)
        # o ouro guardado do rival não aparece no placar: só conta diferença grande
        if dif < -1000:
            frases.append(f"Você está atrás de {cat.nome(rival['c'])} em itens")
            soma_("barato", 8, "Mais barato: fecha antes enquanto você está atrás")
        elif dif > 3000:
            frases.append(f"Você está na frente de {cat.nome(rival['c'])} em itens")
            if not resistente and funcao != "support":
                soma_("dano", 5, "")
    if tempo > 25 * 60:
        soma_("sobrevida", 5, "No fim do jogo, uma morte pode decidir a partida")
    if len(alvo) >= 2:
        frases.append(peso["penetracao"][1])
    return peso, frases[:2], p


def _tipos(iid, cat):
    it = cat.item(iid)
    t, r = set(it.get("tags", [])), []
    if iid in PEN_ARMADURA or iid in PEN_MAGICA:
        r.append("penetracao")
    if it.get("anticura"):
        r.append("anticura")
    if "SpellBlock" in t:
        r.append("resistencia_magica")
    if "Armor" in t:
        r.append("armadura")
    if iid in SOBREVIDA:
        r.append("sobrevida")
    if iid in LIMPA_CONTROLE:
        r.append("limpa_controle")
    if t & {"LifeSteal", "SpellVamp"}:
        r.append("roubo_de_vida")
    if cat.preco(iid) <= 2800:
        r.append("barato")
    if not {"resistencia_magica", "armadura", "sobrevida"} & set(r):
        r.append("dano")
    return r


def itens(b, tenho, ouro, peso, cat):
    """Até 3 opções para o próximo item completo."""
    tenho = [int(i) for i in tenho]
    feitos = [i for i in tenho if cat.preco(i) >= 2000]
    n = min(len(feitos), 5)
    slot = b["slots"][n] or next((s for s in reversed(b["slots"][:n + 1]) if s), {})
    total = sum(v[0] for v in slot.values()) or 1
    media = 100 * sum(v[1] for v in slot.values()) / total
    # candidatos: o que se compra nesta etapa e o que este campeão compra logo depois
    cand = {k: v[0] / total for k, v in slot.items() if v[0] / total >= 0.03}
    for s in b["slots"][n + 1:n + 3]:
        ts = sum(v[0] for v in s.values()) or 1
        for k, v in s.items():
            if v[0] / ts >= 0.05:
                cand.setdefault(k, slot.get(k, [0])[0] / total)
    escala = [0.35, 0.6, 0.9, 1, 1, 1][n]          # no começo, a build pesa mais que a situação
    notas = []
    for k, parte in cand.items():
        iid = int(k)
        if iid in tenho or not cat.existe(iid) or cat.preco(iid) < 2000 or any(iid in g and g & set(feitos) for g in EXCLUSIVOS):
            continue
        nota = 40 * math.sqrt(parte)
        if k in slot:
            nota += max(-6, min(6, 1.5 * (taxa(*slot[k], 400, media) - media)))
        sit = sorted(((peso[t][0] * escala, peso[t][1]) for t in _tipos(iid, cat) if t in peso), reverse=True)
        nota += sum(v for v, _ in sit)
        falta, _ = cat.falta(iid, tenho)
        nota += 16 * (cat.preco(iid) - falta) / cat.preco(iid)      # peças que você já tem
        por = [x for x in sit if x[0] >= 4 and x[1]]
        motivo = por[0][1] if por else \
            f"Escolhido em {round(100 * parte)}% das partidas nesta etapa" if parte >= 0.03 else "Opção para mais tarde"
        notas.append((nota, iid, motivo, falta))
    notas.sort(key=lambda t: -t[0])
    ops, usados = [], set()
    for nota, iid, motivo, falta in notas:
        g = {x for x, y in enumerate(EXCLUSIVOS) if iid in y}
        if g & usados:
            continue
        usados |= g
        ops.append({"nota": nota, "id": iid, "nome": cat.nome_item(iid), "preco": cat.preco(iid), "falta": falta, "icone": cat.icone_item(iid),
                    "motivo": motivo, "pecas": [] if falta <= ouro else cat.pecas(iid, tenho, ouro)})
        if len(ops) == 3:
            break
    return ops, len(feitos)


BOTAS_BASE = {1001, 2422}        # 2422 = botas grátis da runa Calçados Mágicos
RUNA_BOTAS = 8304


def botas(b, tenho, ouro, tempo, peso, p, feitos, item_falta, mortes, runa_magica, cat):
    """A bota concorre com os outros itens. Devolve o cartão com a nota do momento, ou None se não é hora."""
    base = BOTAS_BASE & set(tenho)
    if any("Boots" in cat.item(i).get("tags", []) and i not in BOTAS_BASE for i in tenho):
        return None                       # já completou
    if runa_magica and not base:
        return None                       # a runa entrega as botas e impede comprar antes
    if not b["botas"]:
        return None                       # sem dados, ou campeão que não compra botas
    total, l = sum(x[1] for x in b["botas"]) or 1, []
    opc = {i: n / total for i, n in b["botas"]}
    opc.setdefault(3111, 0)
    opc.setdefault(3047, 0)
    for i, parte in opc.items():
        nota, motivo = 40 * math.sqrt(parte), ""
        if i == 3111 and (p["controle"] >= 2 or "resistencia_magica" in peso):
            nota += 6 * max(0, p["controle"] - 1) + peso.get("resistencia_magica", (0,))[0]
            motivo = "contra controle e dano mágico"
        if i == 3047 and "armadura" in peso:
            nota += peso["armadura"][0]
            motivo = "contra dano físico"
        if cat.existe(i) and nota > 5:
            l.append((nota, i, motivo))
    if not l:
        return None
    l.sort(key=lambda x: -x[0])
    iid, por = l[0][1], l[0][2]
    ou = f". Ou {cat.nome_item(l[1][1])}{', ' + l[1][2] if l[1][2] else ''}" if len(l) > 1 else ""
    inv = [1001 if i == 2422 else i for i in tenho]
    fecha_item = item_falta is not None and ouro >= item_falta      # dá para completar um item grande agora

    if feitos == 0 and not base:          # primeiras voltas à base: só a bota simples
        if tempo < 150:
            return None
        nota = 22 if tempo < 270 or fecha_item else 55
        return {"id": 1001, "nome": cat.nome_item(1001), "preco": cat.preco(1001), "falta": cat.preco(1001), "icone": cat.icone_item(1001),
                "motivo": f"Barata e ajuda a desviar na rota. Depois vira {cat.nome_item(iid)}", "pecas": [], "nota": nota}
    falta = cat.falta(iid, inv)[0]
    if feitos == 0:                       # completa cedo só se couber no ouro e o item grande estiver longe
        nota = 52 if tempo >= 420 and ouro >= falta and not fecha_item else 24
        if por and mortes >= 3:
            nota += 12
    else:                                 # depois do primeiro item grande é a hora padrão
        nota = 30 if fecha_item else 65
    motivo = (f"Boa {por}" if por else "Hora de completar: já tem item grande" if feitos else "A mais usada com este campeão") + ou
    return {"id": iid, "nome": cat.nome_item(iid), "preco": cat.preco(iid), "falta": falta, "icone": cat.icone_item(iid),
            "motivo": motivo, "pecas": [] if falta <= ouro else cat.pecas(iid, inv, ouro), "nota": nota}


def junta(ops, bota):
    """Coloca a bota entre os itens pela nota e mostra no máximo 3."""
    return sorted(ops + ([bota] if bota else []), key=lambda o: -o["nota"])[:3]


def inicial(b, inimigos, cat, funcao="adc"):
    """Até 2 compras para abrir a partida, dentro dos 500 de ouro do começo."""
    total, l = sum(n for _, n in b["iniciais"]) or 1, []
    entram = sum(1 for i in inimigos if i in L["iniciacao"] or i in L["mergulho"])
    for ids, n in b["iniciais"]:
        if funcao == "support" and not any("GoldPer" in cat.item(i).get("tags", []) for i in ids):
            ids = [ATLAS] + ids           # o OP.GG lista só as poções
        preco = sum(cat.preco(i) for i in ids)
        if n / total < 0.03 or not 300 <= preco <= 500 or not all(cat.existe(i) for i in ids):
            continue
        nota, motivo = 40 * math.sqrt(n / total), f"Escolhida em {round(100 * n / total)}% das partidas"
        if funcao == "adc" and 1055 in ids and entram >= 3:
            nota += 5
            motivo = "Dá mais vida, e o outro time tem quem entre em você"
        vistos = list(dict.fromkeys(sorted(ids, key=lambda i: -cat.preco(i))))
        if funcao == "support" and ATLAS in ids:
            motivo = "O item de suporte dá ouro e vira sentinelas"
        nome = " + ".join((f"{ids.count(i)}x " if ids.count(i) > 1 else "") + cat.nome_item(i) for i in vistos)
        l.append((nota, {"nome": nome, "preco": preco, "motivo": motivo, "icone": cat.icone_item(vistos[0])}))
    l.sort(key=lambda x: -x[0])
    return [x for _, x in l[:2]]


def dica(c, cat):
    """(o que evitar, quando atacar) contra este campeão."""
    if c in DICAS:
        return DICAS[c]
    t = cat.tags(c)[:1]
    return {"Tank": ["gastar tudo nele: ele aguenta", "quando ele gastar a entrada"],
            "Marksman": ["trocar de longe no alcance dele", "quando ele gastar a fuga"],
            "Support": ["ser pego pelo controle dele", "quando o controle dele errar"],
            "Mage": ["ficar parado no alcance das habilidades", "logo depois que ele gastar as habilidades"]
            }.get(t[0] if t else "", ["trocar com todas as habilidades dele prontas", "logo depois que ele gastar a entrada"])


def counters(b, meu, inimigos, cat):
    """Quem costuma ganhar de você e de quem você costuma ganhar, na mesma função (OP.GG)."""
    if not b or b.get("emprestado"):
        return None
    l = []
    for key, (play, win) in b["contra"].items():
        k = cat.id_campeao(key)
        if k and k != meu and play >= 200:
            l.append((100 * win / play, k))
    corta = lambda x: [dict(cat.cartao(k), vence=pct(w), inimigo=k in inimigos)     # 5, mais os do outro time
                       for n, (w, k) in enumerate(x) if n < 5 or k in inimigos]
    r = {"ruins": corta(sorted(x for x in l if x[0] < 49.5)),
         "bons": corta(sorted((x for x in l if x[0] > 50.5), reverse=True)),
         "iguais": [dict(cat.cartao(k), vence=pct(w), inimigo=True) for w, k in l if 49.5 <= w <= 50.5 and k in inimigos]}
    return r if r["ruins"] or r["bons"] else None


def confronto(b, meu, rival, funcao, cat):
    """Quem costuma levar vantagem e como jogar, segundo o OP.GG. Vazio quando não há dados do confronto."""
    quem = {"rota": cat.por_nome(b.get("vantagem", "")), "solo": cat.por_nome(b.get("solo", ""))}
    fr, n = [], cat.nome(rival)
    if b.get("vantagem"):
        q = {k: "sua" if v == meu else f"de {n}" if v == rival else "" for k, v in quem.items()}
        onde = "Na selva" if funcao == "jungle" else "Na lane"
        if q["rota"] and q["rota"] == q["solo"]:
            fr.append(f"{onde} e no 1x1, a vantagem costuma ser {q['rota']}")
        elif q["rota"] or q["solo"]:
            fr += [f"{o}, a vantagem costuma ser {v}" for o, v in ((onde, q["rota"]), ("No 1x1", q["solo"])) if v]
        else:
            fr.append("Confronto equilibrado")
    estilo = {"aggressive": ("Jogue agressivo e force trocas", "Invada e force lutas cedo"),
              "defensive": ("Jogue recuado e espere o erro dele", "Evite encontrar com ele cedo: faça a selva e ajude as lanes")}.get(b.get("estilo"))
    return ". ".join(fr), estilo[funcao == "jungle"] if estilo else ""


def lane(meu, funcao, deles, b, cat, certo, eu=None, jog=None, tempo=0):
    """Cartão do oponente direto. deles: {função: campeão}. eu/jog: placar, só durante a partida."""
    ordem = [funcao] + {"adc": ["support"], "support": ["adc"]}.get(funcao, [])
    l = [deles[f] for f in ordem if deles.get(f)]
    if not l:
        return None
    ops = []
    for c in l:
        evite, puna = dica(c, cat)
        j = (jog or {}).get(c)
        ops.append(dict(cat.cartao(c), evite=evite, puna=puna,
                        placar=f"nível {j['nivel']}, {j['k']}/{j['d']}/{j['a']}" if j else ""))
    direto = deles.get(funcao)
    vant, estilo = confronto(b, meu, direto, funcao, cat) if direto else ("", "")
    if tempo >= 15 * 60:
        estilo = ""                       # conselho de começo de partida
    if eu and direto and direto in jog:   # o placar vale mais que a média do confronto
        estilo = momento(eu, jog[direto], funcao, cat) or estilo
    return {"titulo": "Jungle inimigo" if funcao == "jungle" else "Sua lane", "oponentes": ops, "vantagem": vant, "estilo": estilo,
            "certo": certo}


def momento(eu, r, funcao, cat):
    """Uma frase sobre a situação atual contra o oponente direto."""
    n, selva = cat.nome(r["c"]), funcao == "jungle"
    if r["nivel"] >= 6 > eu["nivel"]:
        return f"{n} já tem o R e você não: evite lutar até o nível 6"
    if eu["nivel"] >= 6 > r["nivel"]:
        return f"Você já tem o R e {n} não: boa hora para lutar"
    dif = (eu["k"] - eu["d"]) - (r["k"] - r["d"])
    nivel = eu["nivel"] - r["nivel"]
    itens_ = valor(eu["itens"], cat) - valor(r["itens"], cat)
    pontos = (1 if dif >= 3 else -1 if dif <= -3 else 0) + (1 if nivel >= 2 else -1 if nivel <= -2 else 0) + \
        (1 if itens_ >= 1200 else -1 if itens_ <= -1200 else 0)
    if pontos <= -1:
        return f"{n} está na sua frente: " + ("não dispute sozinho, chame o time" if selva else "farme perto da torre e evite o 1x1")
    if pontos >= 1:
        return f"Você está na frente de {n}: " + ("invada com visão e dispute os objetivos" if selva else "pressione e use a vantagem para objetivos")
    return ""


def objetivos(eventos, t, modo):
    """Próximos objetivos épicos (tempos do patch 26.1 em diante). Só na partida normal."""
    if modo != "CLASSIC":
        return []
    ts = lambda tipo: [e["t"] for e in eventos if e["tipo"] == tipo]
    drag = [e for e in eventos if e["tipo"] == "DragonKill"]
    lado = [1 if (e.get("autor") or "") == "EU" or "(aliado)" in (e.get("autor") or "") else 2 for e in drag]
    alma = max(lado.count(1), lado.count(2)) >= 4
    l = [("Dragão Ancião" if alma else "Dragão", drag[-1]["t"] + (360 if alma else 300) if drag else 300)]
    if t < 885 and len(ts("HordeKill")) < 3:
        l.append(("Larvas do Vazio", 480))
    elif t < 1185 and not ts("HeraldKill"):
        l.append(("Arauto", 900))
    else:
        l.append(("Barão", ts("BaronKill")[-1] + 360 if ts("BaronKill") else 1200))
    l.sort(key=lambda x: x[1])
    return [{"nome": n, "em": max(0, round(q - t))} for n, q in l]


def plano(campeao, inimigos, deles, builds, cat, funcao="adc", certo=False):
    """Tudo que se decide antes de a partida começar."""
    rival = deles.get(funcao)
    b, origem = builds.pega(campeao, rival, funcao)
    b = b or generico(funcao)
    jog = [{"c": i, "itens": [], "k": 0, "d": 0, "a": 0} for i in inimigos if i]
    peso, _, p = leitura({"c": campeao, "itens": [], "k": 0, "d": 0, "a": 0}, jog, [], 0, 0, None, cat, funcao)
    ops, _ = itens(b, [], 500, peso, cat)
    perig = [i for i in inimigos if i in L["mergulho"]] + [i for i in inimigos if i in L["controle"] and i not in L["mergulho"]]
    rn = runas(b, p, cat)
    gratis = any(r["id"] == RUNA_BOTAS for r in rn["principais"] + rn["secundarias"]) if rn else False
    bota = botas(b, [1001], 0, 0, peso, p, 1, None, 0, False, cat)
    if bota:
        bota.update(falta=bota["preco"], pecas=[], motivo=("Calçados Mágicos dá a bota simples de graça. " if gratis else "Compre a bota simples cedo e complete depois do primeiro item. ")
                    + bota["motivo"].replace("Hora de completar: já tem item grande. ", "").replace("Hora de completar: já tem item grande", ""))
    return {"counters": counters(b, campeao, inimigos, cat),
            "feiticos": feiticos(b, p, cat, funcao), "runas": rn, "habilidades": b["habilidades"],
            "inicial": inicial(b, inimigos, cat, funcao),
            "opcoes": ops[:1] + ([bota] if bota else []) + ops[1:2], "etiquetas": etiquetas(p), "origem": origem, "lane": lane(campeao, funcao, deles, b, cat, certo),
            "perigosos": [dict(cat.cartao(i), motivo="Pode pular em você" if i in L["mergulho"] else "Controle forte") for i in perig[:3]]}
