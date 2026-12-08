"""Gera o index.html do relatório de consumo das colhedoras.

Uso:
  python gerar/gerar_relatorio.py --pdf INDICADOR.pdf --monit MONIT1.csv MONIT2.csv [--frentes 1,2,3]

- Consumo (horas, diesel, L/h, toneladas, L/t): uma coluna do PDF
  "Indicador Consumo de Combustível — Colhedoras". Quando o PDF traz várias semanas lado a lado,
  usa a última (a mais recente); --coluna N escolhe outra (1 = primeira). O período do relatório é o dessa coluna.
- Motor ocioso, paradas, RPM, motivos, turnos e operadores: exportação do monit (CSV com ';').
- Comparação com a semana anterior: a coluna do PDF antes da usada (L/h, L/t, litros, horas, t); sem essa coluna,
  a página semana-*.html já gerada da semana anterior (consumo, ocioso e RPM);
  com --monit-anterior, também motor ocioso e tempo acima de 2.000 RPM.
- Requer pdftotext (poppler-utils).

Desenvolvido por João Vitor - CRV
"""
import argparse
import collections
import csv
import json
import os
import re
import shutil
import subprocess
from datetime import datetime, timedelta

AQUI = os.path.dirname(os.path.abspath(__file__))
CAP = 600          # cada leitura do monit vale no máximo 10 min
DESCONTO = 90      # segundos descontados de cada parada com motor ligado
META_LH, META_LT, META_OC = 34.0, 1.0, 0.10  # meta de L/h: 34,00 desde 03/11/2026 (antes 32,00)
MIN_H = 5 * 3600   # mínimo de motor ligado para entrar nos rankings (operador e RPM)
ROMANO = {"I": 1, "II": 2, "III": 3, "IV": 4, "V": 5, "VI": 6, "VII": 7, "VIII": 8, "IX": 9, "X": 10}
BANDAS = ["1 - 900 (lenta)", "901 - 1.500", "1.501 - 1.800", "1.801 - 1.900", "1.901 - 2.000", "2.001+"]
EXC = BANDAS[-1]  # excesso de RPM: acima de 2.000


def num(s):
    s = s.strip()
    if s in ("—", "-", ""):
        return None
    return float(s.replace(".", "").replace(",", "."))


def br(v, d):
    return f"{v:,.{d}f}".replace(",", "X").replace(".", ",").replace("X", ".")


# ---------------- PDF do indicador ----------------
def colunas(t, n):
    """Separa os números de uma linha em colunas de 5 valores (horas, diesel, L/h, t, L/t); o ✓/✗ de cada coluna é ignorado."""
    vals = [x for x in t if x not in ("✓", "✗")]
    return [vals[i:i + 5] for i in range(0, len(vals) - len(vals) % 5, 5)][:n]


def ler_pdf(caminho, frentes, coluna=None):
    txt = subprocess.run(["pdftotext", "-layout", caminho, "-"], capture_output=True, text=True, check=True).stdout
    per = re.findall(r"(\d{2}/\d{2}/\d{4}) a (\d{2}/\d{2}/\d{4}) · \d+ dias", txt)
    per = list(dict.fromkeys(per))  # o cabeçalho se repete em cada página
    if not per:
        raise SystemExit("Não achei o período da SEMANA no PDF.")
    k = (coluna - 1) if coluna else len(per) - 1
    if not 0 <= k < len(per):
        raise SystemExit(f"O PDF tem {len(per)} coluna(s) de período; --coluna {coluna} não existe.")
    ini, fim = per[k]
    n = len(per)
    atual = re.search(r"Atualizado em (\d{2}/\d{2}/\d{4} \d{2}:\d{2})", txt)
    grupos = collections.OrderedDict()
    totais = {}
    atual_fr = None
    for ln in txt.splitlines():
        s = ln.strip()
        m = re.match(r"^FRENTE ([IVX]+)\b", s)
        if m:
            atual_fr = ROMANO.get(m.group(1))
            continue
        if s.startswith("SEM FRENTE") or s.startswith("Total do bloco") or s.startswith("TOTAL GERAL"):
            atual_fr = None
            continue
        m = re.match(r"^Total FRENTE ([IVX]+)\s+ℓ/h\s+[\d,.]+\s+(.*)$", s)
        if m:
            f = ROMANO.get(m.group(1))
            if f in frentes:
                t = colunas(m.group(2).split(), n)[k]
                totais[f] = dict(horas=num(t[0]), litros=num(t[1]), lh=num(t[2]), ton=num(t[3]), lt=num(t[4]))
            continue
        m = re.match(r"^(\d{5})\s+ℓ/h\s+[\d,.]+\s+(.*)$", s)
        if m and atual_fr in frentes:
            t = colunas(m.group(2).split(), n)[k]
            grupos.setdefault(atual_fr, []).append(dict(
                frota=int(m.group(1)), horas=num(t[0]), litros=num(t[1]), lh=num(t[2]), ton=num(t[3]), lt=num(t[4])))
    falta = [f for f in frentes if f not in grupos]
    if falta:
        raise SystemExit(f"Frente(s) {falta} não encontrada(s) no PDF.")
    m1 = re.search(r"(\d{5}(?:,\s*\d{5})*):\s*vieram", txt)
    m2 = re.search(r"integrado só até (\d{2}/\d{2}/\d{4})", txt)
    totais["_k"] = k
    totais["_aviso"] = (f"Atenção (do indicador): {m1.group(1) if m1 else 'algumas frotas'} têm o abastecimento lançado à mão, "
                        f"integrado só até {m2.group(1)}; o diesel da semana depois dessa data pode estar incompleto.") if m2 else None
    return ini, fim, (atual.group(1) if atual else ""), grupos, totais


# ---------------- monit ----------------
def hm(h):
    """Horas decimais em horas:minutos (0,5 -> 0:30)."""
    m = round(h * 60)
    return f"{br(m // 60, 0)}:{m % 60:02d}"


def sem_null(v):
    """Operador vazio ou "null" (exportação do monit sem operador logado) vira vazio."""
    v = (v or "").strip()
    return "" if v.lower() in ("null", "none", "-") else v


def ler_monit(arquivos, frentes, ini, fim):
    d0 = datetime.strptime(ini, "%d/%m/%Y")
    d1 = datetime.strptime(fim, "%d/%m/%Y") + timedelta(days=1)
    nomes = {f"FRENTE {f}" for f in frentes}
    rows = collections.defaultdict(list)
    for arq in arquivos:
        with open(arq, encoding="utf-8", errors="replace") as fh:
            for r in csv.DictReader(fh, delimiter=";"):
                if r["Grupo"].strip() not in nomes:
                    continue
                # a exportação pode trazer transbordos da frente (ex.: 62250, 62254, 62256 em 30/11–06/12/2026)
                if (r.get("Tipo de Equipamento") or "COLHEDORA").strip().upper() != "COLHEDORA":
                    continue
                t = datetime.strptime(r["Data/Hora"], "%d/%m/%Y %H:%M:%S")
                if not (d0 <= t < d1):
                    continue
                try:
                    rpm = float(r["RPM Motor"].replace(",", "."))
                except ValueError:
                    rpm = 0
                rows[r["Equipamento"].strip()].append(dict(
                    t=t, est=r["Estado"].strip(), lig=r["Motor Ligado"] == "Sim" or rpm >= 700, rpm=rpm,
                    op=r["Operacao"].strip().title(), oper=sem_null(r["Operador"]).title() or "Sem Operador",
                    g=r["Grupo"].strip()))
    return rows, d1


def banda(r):
    return BANDAS[0] if r <= 900 else BANDAS[1] if r <= 1500 else BANDAS[2] if r <= 1800 else BANDAS[3] if r <= 1900 else BANDAS[4] if r <= 2000 else BANDAS[5]


def turno(t):
    return "A" if 7 <= t.hour < 15 else "B" if 15 <= t.hour < 23 else "C"


def nome_motivo(m):
    return m.replace("Manutencao", "Manutenção").replace("Refeicao", "Refeição")


def detalhe(ep_l, ep_o, ep_x, ep_m):
    """Por colhedora: operadores com motor ligado, ocioso e tempo acima de 2.000 RPM (para o clique nos rankings)."""
    det = collections.defaultdict(list)
    for (eq, op), lig in ep_l.items():
        if lig < 900:  # menos de 15 min de motor ligado na colhedora: não entra
            continue
        mot = sorted(ep_m[(eq, op)].items(), key=lambda m: -m[1])
        det[eq].append(dict(op=op, lig=lig / 3600, oc=ep_o[(eq, op)] / 3600, x=ep_x[(eq, op)] / 3600,
                            mot=[[nome_motivo(m), round(v / 3600, 4)] for m, v in mot if v > 0]))
    return {eq: sorted(L, key=lambda r: -r["lig"]) for eq, L in det.items()}


def rpm_frente_op(fo_b, fo_e):
    """Por frente: operadores com o tempo em cada faixa de RPM e as colhedoras (para o clique no gráfico por frente)."""
    out = collections.defaultdict(list)
    for (g, op), b in fo_b.items():
        lig = sum(b.values())
        if lig < 3600:  # menos de 1 h de motor ligado na frente: não entra
            continue
        maq = sorted(((eq, h) for eq, h in fo_e[(g, op)].items() if h >= 900), key=lambda m: -m[1])
        out[g.title()].append(dict(op=op, lig=round(lig / 3600, 4), b=[round(b[k] / 3600, 4) for k in BANDAS],
                                   maq=[eq for eq, _ in maq]))
    return {g: sorted(L, key=lambda r: -r["b"][-1] / r["lig"]) for g, L in out.items()}


def calcular(rows, fim_dt):
    F = {}
    lig_d = collections.defaultdict(float); oc_d = collections.defaultdict(float)
    rpm_b = collections.defaultdict(float); mot = collections.defaultdict(float); tur = collections.defaultdict(float)
    op_l = collections.defaultdict(float); op_o = collections.defaultdict(float); op_f = collections.defaultdict(set)
    fr_rpm = collections.defaultdict(lambda: collections.defaultdict(float))
    eq_rpm = collections.defaultdict(lambda: collections.defaultdict(float))
    op_rpm = collections.defaultdict(lambda: collections.defaultdict(float))
    ep_l = collections.defaultdict(float); ep_o = collections.defaultdict(float); ep_x = collections.defaultdict(float)
    ep_m = collections.defaultdict(lambda: collections.defaultdict(float))  # ocioso por colhedora, operador e motivo
    fo_b = collections.defaultdict(lambda: collections.defaultdict(float))  # RPM por frente e operador (faixas)
    fo_e = collections.defaultdict(lambda: collections.defaultdict(float))  # motor ligado por frente, operador e colhedora
    longas = {}
    tot = dict(paradas=0, paradas_90=0, oc_bruto=0.0)
    for eq, L in rows.items():
        L.sort(key=lambda x: x["t"])
        for i, x in enumerate(L):
            nt = L[i + 1]["t"] if i + 1 < len(L) else min(x["t"] + timedelta(seconds=60), fim_dt)
            x["d"] = max(0.0, min((nt - x["t"]).total_seconds(), CAP))
        lig = oc = 0.0; par = p10 = p30 = 0; h10 = 0.0
        for x in L:  # tempo de motor ligado (todas as leituras)
            if x["lig"]:
                lig += x["d"]; dia = x["t"].strftime("%d/%m"); lig_d[dia] += x["d"]
                rpm_b[banda(x["rpm"])] += x["d"]; fr_rpm[x["g"]][banda(x["rpm"])] += x["d"]
                eq_rpm[eq][banda(x["rpm"])] += x["d"]; op_rpm[x["oper"]][banda(x["rpm"])] += x["d"]
                op_l[x["oper"]] += x["d"]; op_f[x["oper"]].add(eq)
                ep_l[(eq, x["oper"])] += x["d"]
                fo_b[(x["g"], x["oper"])][banda(x["rpm"])] += x["d"]; fo_e[(x["g"], x["oper"])][eq] += x["d"]
                if x["rpm"] > 2000: ep_x[(eq, x["oper"])] += x["d"]
        i = 0
        while i < len(L):  # paradas com motor ligado
            if L[i]["est"] == "PARADA" and L[i]["lig"]:
                j = i; dur = 0.0
                while j < len(L) and L[j]["est"] == "PARADA" and L[j]["lig"]:
                    dur += L[j]["d"]; j += 1
                par += 1; tot["paradas"] += 1; tot["oc_bruto"] += dur
                if dur > 600: p10 += 1; h10 += dur
                if dur > 1800: p30 += 1
                if dur > DESCONTO:
                    tot["paradas_90"] += 1; k = (dur - DESCONTO) / dur
                    for s in L[i:j]:
                        v = s["d"] * k; oc += v
                        oc_d[s["t"].strftime("%d/%m")] += v; mot[s["op"]] += v; tur[turno(s["t"])] += v; op_o[s["oper"]] += v; ep_o[(eq, s["oper"])] += v; ep_m[(eq, s["oper"])][s["op"]] += v
                i = j
            else:
                i += 1
        F[eq] = dict(lig=lig, oc=oc, paradas=par, pct=oc / lig if lig else None)
        longas[eq] = dict(frota=eq, p10=p10, p30=p30, h10=h10 / 3600)
    dias = sorted(lig_d, key=lambda s: (s[3:], s[:2]))
    mt = sorted(mot.items(), key=lambda x: -x[1]); outros = sum(v for _, v in mt[7:])
    tl = sum(rpm_b.values()) or 1
    eq_g = {eq: L[0]["g"] for eq, L in rows.items() if L}

    def maquinas(o):
        """Máquinas e frentes em que o operador trabalhou, da que teve mais horas de motor ligado para a que teve menos."""
        m = [dict(eq=eq, fr=eq_g.get(eq, "").replace("FRENTE ", "F"), h=h / 3600, x=ep_x[(eq, op)] / 3600, o=ep_o[(eq, op)] / 3600)
             for (eq, op), h in ep_l.items() if op == o and h >= 900]
        return sorted(m, key=lambda r: -r["h"])

    ops = [dict(l=o, v=op_o[o] / op_l[o], lig=op_l[o] / 3600, oc=op_o[o] / 3600, maq=maquinas(o),
                fr=", ".join(sorted(op_f[o])) if len(op_f[o]) <= 3 else f"{len(op_f[o])} colhedoras")
           for o in op_l if op_l[o] >= MIN_H]
    ops.sort(key=lambda x: -x["v"])
    rtop = [dict(l=e, v=v[EXC] / sum(v.values())) for e, v in eq_rpm.items() if sum(v.values()) >= MIN_H]
    rtop.sort(key=lambda x: -x["v"])
    otop = [dict(l=o, v=v[EXC] / sum(v.values()), h=v[EXC] / 3600, lig=sum(v.values()) / 3600, maq=maquinas(o),
                 fr=", ".join(sorted(op_f[o])) if len(op_f[o]) <= 3 else f"{len(op_f[o])} colhedoras")
            for o, v in op_rpm.items() if sum(v.values()) >= MIN_H]
    otop.sort(key=lambda x: -x["v"])
    lg = sorted((v for v in longas.values() if v["p10"]), key=lambda x: (-x["p10"], -x["h10"]))
    return dict(
        F=F,
        oc_frota=sorted([dict(l=e, v=x["pct"]) for e, x in F.items() if x["pct"] is not None], key=lambda r: -r["v"]),
        oc_top=[dict(l=e, v=x["oc"] / 3600) for e, x in sorted(F.items(), key=lambda x: -x[1]["oc"])[:10]],
        oc_dia=[dict(l=d, v=oc_d[d] / lig_d[d]) for d in dias if lig_d[d]],
        rpm=[dict(l=b, v=rpm_b[b] / tl) for b in BANDAS],
        rpm_frente=[dict(l=g.title(), **{f"b{i}": fr_rpm[g][b] / (sum(fr_rpm[g].values()) or 1) for i, b in enumerate(BANDAS)})
                    for g in sorted(fr_rpm, key=lambda s: int(s.split()[-1]))],
        rpm_frente_op=rpm_frente_op(fo_b, fo_e),
        rpm_top=rtop[:10],
        rpm_op=otop[:10],
        det=detalhe(ep_l, ep_o, ep_x, ep_m),
        motivo=[dict(l=l, v=v / 3600) for l, v in mt[:7]] + ([dict(l="Outros", v=outros / 3600)] if outros else []),
        outros=[dict(l=nome_motivo(l), v=v / 3600) for l, v in mt[7:] if v > 0],
        oc_turno=[dict(l=t, v=tur[t] / 3600) for t in "ABC"],
        oc_op=ops[:10],
        op_maq={o: maquinas(o) for o in op_l if op_l[o] >= 900},  # clique em qualquer operador
        longas=lg[:8],
        tot=dict(lig=sum(x["lig"] for x in F.values()) / 3600, oc=sum(x["oc"] for x in F.values()) / 3600,
                 oc_bruto=tot["oc_bruto"] / 3600, paradas=tot["paradas"], paradas_90=tot["paradas_90"]))


def corrigir_horas(grupos, totais, correcoes):
    """Troca as horas de frotas com horímetro errado no PDF (--horas FROTA=H) e refaz o L/h da frota e o total da frente."""
    feitas = []
    for c in correcoes or []:
        frota, h = c.split("=")
        frota, h = int(frota), float(h.replace(",", "."))
        for f, L in grupos.items():
            for x in L:
                if x["frota"] != frota:
                    continue
                antes = x["horas"] or 0
                x["horas"] = h
                x["lh"] = x["litros"] / h if x["litros"] and h else None
                T = totais.get(f)
                if T:
                    T["horas"] = (T["horas"] or 0) - antes + h
                    T["lh"] = T["litros"] / T["horas"] if T["litros"] and T["horas"] else None
                feitas.append(f"{frota} de {br(antes, 1)} h para {br(h, 1)} h")
    return feitas


def soma_frentes(grupos, totais, frentes):
    """Totais por frente e do conjunto das frentes escolhidas (mesma regra da semana atual)."""
    fr = []
    for f in frentes:
        T = dict(totais.get(f) or dict(
            horas=sum(x["horas"] or 0 for x in grupos[f]), litros=sum(x["litros"] or 0 for x in grupos[f]),
            ton=sum(x["ton"] or 0 for x in grupos[f])))
        T.setdefault("lh", T["litros"] / T["horas"] if T["horas"] else None)
        T.setdefault("lt", T["litros"] / T["ton"] if T["ton"] else None)
        fr.append(dict(l=f"Frente {f}", **T))
    L = sum(x["litros"] or 0 for x in fr); H = sum(x["horas"] or 0 for x in fr); T = sum(x["ton"] or 0 for x in fr)
    return fr, dict(litros=L, horas=H, ton=T, lh=L / H if H else None, lt=L / T if T else None)


def anterior_da_pagina(pasta, ini):
    """Semana anterior tirada da página semana-*.html já gerada que termina na véspera de ini (quando o PDF não tem a coluna anterior)."""
    from datetime import timedelta
    d0 = datetime.strptime(ini, "%d/%m/%Y")
    alvo = f"_{(d0 - timedelta(days=1)).strftime('%Y-%m-%d')}.html"
    arqs = [f for f in os.listdir(pasta) if re.fullmatch(r"semana-\d{4}-\d{2}-\d{2}_\d{4}-\d{2}-\d{2}\.html", f) and f.endswith(alvo)]
    if not arqs:
        return None
    s = open(os.path.join(pasta, arqs[0]), encoding="utf-8").read()
    m = re.search(r"const D=(\{.*?\});\n", s, re.S)
    if not m:
        return None
    P = json.loads(m.group(1)); K = P["K"]
    i, f = arqs[0][7:17], arqs[0][18:28]
    return dict(periodo=f"{i[8:10]}/{i[5:7]} a {f[8:10]}/{f[5:7]}",
                K={k: K[k] for k in ["litros", "horas", "ton", "lh", "lt"]},
                frentes=[dict(l=x["l"], lh=x["lh"], lt=x["lt"]) for x in P["frentes"]],
                frota={str(x["frota"]): x["lh"] for g in P["tabela"] for x in g["linhas"]},
                horas_oc=K["horas_oc"], pct_oc=K["pct_oc"], rpm_exc=P["rpm"][-1]["v"],
                rpm_frente={r["l"]: r["b5"] for r in P["rpm_frente"]},
                oc={r["l"]: r["v"] for r in P["oc_frota"]})


def anterior(a, frentes, k, ini=None, pasta=None):
    """Semana anterior: a coluna do PDF antes da usada e, se houver, o monit dela.
    Sem coluna anterior no PDF, usa a página da semana anterior já gerada (se existir)."""
    if not k:
        return anterior_da_pagina(pasta, ini) if pasta and ini else None
    ini, fim, _, grupos, totais = ler_pdf(a.pdf, frentes, k)
    fr, K = soma_frentes(grupos, totais, frentes)
    ant = dict(periodo=f"{ini[:5]} a {fim[:5]}", K=K, frentes=[dict(l=x["l"], lh=x["lh"], lt=x["lt"]) for x in fr],
               frota={str(x["frota"]): x["lh"] for f in frentes for x in grupos[f]})
    if a.monit_anterior:
        rows, fim_dt = ler_monit(a.monit_anterior, frentes, ini, fim)
        M = calcular(rows, fim_dt); t = M["tot"]
        ant.update(horas_oc=t["oc"], pct_oc=t["oc"] / t["lig"] if t["lig"] else 0, rpm_exc=M["rpm"][-1]["v"],
                   rpm_frente={r["l"]: r["b5"] for r in M["rpm_frente"]},
                   oc={eq: x["pct"] for eq, x in M["F"].items() if x["pct"] is not None})
    return ant


def pagina_semana(ini, fim):
    """Nome do arquivo da semana: semana-AAAA-MM-DD_AAAA-MM-DD.html."""
    iso = lambda d: datetime.strptime(d, "%d/%m/%Y").strftime("%Y-%m-%d")
    return f"semana-{iso(ini)}_{iso(fim)}.html"


def atualizar_semanas(pasta):
    """Refaz semanas.js (lista de semanas para o seletor do topo) a partir das páginas semana-*.html; devolve a mais recente."""
    arqs = sorted(f for f in os.listdir(pasta) if re.fullmatch(r"semana-\d{4}-\d{2}-\d{2}_\d{4}-\d{2}-\d{2}\.html", f))
    br_ = lambda iso: f"{iso[8:10]}/{iso[5:7]}/{iso[:4]}"
    L = [dict(arq=f, ini=f[7:17], fim=f[18:28], rotulo=f"{br_(f[7:17])} a {br_(f[18:28])}") for f in arqs]
    with open(os.path.join(pasta, "semanas.js"), "w", encoding="utf-8") as fh:
        fh.write("// Gerado por gerar/gerar_relatorio.py: semanas disponíveis no seletor do topo (mais recente primeiro).\n")
        fh.write("window.SEMANAS = " + json.dumps(L[::-1], ensure_ascii=False, indent=1) + ";\n")
    return arqs[-1]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pdf", required=True)
    ap.add_argument("--monit", required=True, nargs="+")
    ap.add_argument("--frentes", default="1,2,3,5,6")
    ap.add_argument("--monit-anterior", nargs="+", help="monit da semana anterior, para comparar ocioso e RPM")
    ap.add_argument("--horas", nargs="+", metavar="FROTA=H",
                    help="corrige as horas de frotas com horímetro errado no PDF (ex.: 62513=60,3); L/h e total da frente são refeitos")
    ap.add_argument("--coluna", type=int, help="coluna de período do PDF (1 = primeira); padrão: a última")
    ap.add_argument("--saida", default=os.path.join(AQUI, "..", "index.html"),
                    help="página inicial; cada semana também vira semana-AAAA-MM-DD_AAAA-MM-DD.html na mesma pasta")
    a = ap.parse_args()
    frentes = [int(x) for x in a.frentes.split(",")]

    ini, fim, atualizado, grupos, totais = ler_pdf(a.pdf, frentes, a.coluna)
    corrigidas = corrigir_horas(grupos, totais, a.horas)
    rows, fim_dt = ler_monit(a.monit, frentes, ini, fim)
    M = calcular(rows, fim_dt)

    ant = anterior(a, frentes, totais["_k"], ini, os.path.dirname(os.path.abspath(a.saida)))
    tab, fr, sem, sem_monit = [], [], [], []
    for f in frentes:
        linhas = []
        for x in grupos[f]:
            m = M["F"].get(str(x["frota"]))
            if not m:
                sem.append(str(x["frota"]))
                sem_monit.append(dict(frota=x["frota"], frente=f, litros=x["litros"], horas=x["horas"], lh=x["lh"]))
            linhas.append(dict(x, pct=m["pct"] if m else None, paradas=m["paradas"] if m else None))
        T = totais.get(f) or dict(
            horas=sum(x["horas"] or 0 for x in grupos[f]), litros=sum(x["litros"] or 0 for x in grupos[f]),
            ton=sum(x["ton"] or 0 for x in grupos[f]))
        T.setdefault("lh", T["litros"] / T["horas"] if T["horas"] else None)
        T.setdefault("lt", T["litros"] / T["ton"] if T["ton"] else None)
        tab.append(dict(grupo=f"FRENTE {f}", linhas=linhas, tot=T))
        fr.append(dict(l=f"Frente {f}", **T))
    TL = sum(x["litros"] for x in fr); TH = sum(x["horas"] for x in fr); TT = sum(x["ton"] for x in fr)
    t = M["tot"]
    nf = ", ".join(map(str, frentes[:-1])) + (" e " if len(frentes) > 1 else "") + str(frentes[-1])
    D = dict(
        periodo=f"{ini} - {fim}", semana=pagina_semana(ini, fim),
        K=dict(litros=TL, frotas=sum(len(g["linhas"]) for g in tab), ton=TT, lt=TL / TT if TT else 0, meta=META_LT,
               horas=TH, lh=TL / TH if TH else 0, meta_lh=META_LH, horas_oc=t["oc"], horas_oc_bruto=t["oc_bruto"],
               paradas=t["paradas"], paradas_90=t["paradas_90"], pct_oc=t["oc"] / t["lig"] if t["lig"] else 0),
        tabela=tab, frentes=fr, meta_oc=META_OC, sem_monit=sem_monit, ant=ant,
        **{k: M[k] for k in ["oc_frota", "oc_top", "oc_dia", "rpm", "rpm_frente", "rpm_top", "rpm_op", "det", "motivo", "outros", "rpm_frente_op", "oc_turno", "oc_op", "longas", "op_maq"]},
        notas=[
            f"Litros, horas, toneladas, L/h e L/t: semana de {ini[:5]} a {fim} do Indicador de Consumo de Combustível — Colhedoras"
            + (f", atualizado em {atualizado}" if atualizado else "") + f". Frentes {nf}.",
            f"Motor ocioso, paradas, RPM, motivos, turnos e operadores: monit de {ini[:5]} a {fim}."
            + (f" Sem telemetria nesse período: {', '.join(sem)} ({'aparece' if len(sem) == 1 else 'aparecem'} na tabela só com os dados de consumo)." if sem else ""),
            *([totais["_aviso"]] if totais.get("_aviso") else []),
            *([f"Horas corrigidas manualmente (horímetro errado no indicador): {'; '.join(corrigidas)}. L/h da frota e da frente refeitos com essas horas."] if corrigidas else []),
            f"Motor ocioso descontando 90 s de cada parada: {br(t['paradas'], 0)} paradas com motor ligado; "
            f"{br(t['paradas'] - t['paradas_90'], 0)} duraram até 90 s e não contam. Sem o desconto seriam {hm(t['oc_bruto'])} h; "
            f"com o desconto, {hm(t['oc'])} h.",
        ])
    html = open(os.path.join(AQUI, "modelo.html"), encoding="utf-8").read()
    html = html.replace("__DADOS__", json.dumps(D, ensure_ascii=False)).replace("__FRENTES__", f"Frentes {nf}")
    pasta = os.path.dirname(os.path.abspath(a.saida))
    open(os.path.join(pasta, D["semana"]), "w", encoding="utf-8").write(html)
    inicial = atualizar_semanas(pasta)
    shutil.copyfile(os.path.join(pasta, inicial), a.saida)  # a página inicial é sempre a semana mais recente
    print(f"Semana salva em {D['semana']}; página inicial = {inicial}")
    print(f"Relatório gerado: {ini} a {fim} · frentes {nf} · {D['K']['frotas']} colhedoras · "
          f"{br(TL, 0)} L · {br(TT, 0)} t · {br(D['K']['lh'], 2)} L/h · ocioso {br(t['oc'], 1)} h ({br(D['K']['pct_oc'] * 100, 1)}%)")
    if sem:
        print("Sem monit:", ", ".join(sem))


if __name__ == "__main__":
    main()
