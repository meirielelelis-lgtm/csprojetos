"""Diagnóstico temporário: estrutura do /processo/{id} do Senado."""
import json
import urllib.request

S = "https://legis.senado.leg.br/dadosabertos"


def get(url):
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "painel-proposicoes/1.0"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


def resumo(o, prefixo="", nivel=0):
    if nivel > 4:
        return
    if isinstance(o, dict):
        for k, v in o.items():
            if isinstance(v, (dict, list)):
                tam = len(v)
                print(f"{prefixo}{k}: {type(v).__name__}({tam})")
                resumo(v if isinstance(v, dict) else (v[0] if v else {}), prefixo + "  ", nivel + 1)
            else:
                print(f"{prefixo}{k} = {str(v)[:90]!r}")


for sig, num, ano in (("PL", 2475, 2025), ("PL", 6494, 2019), ("PEC", 14, 2021), ("PL", 2136, 2020)):
    lista = get(f"{S}/processo?sigla={sig}&numero={num}&ano={ano}")
    print(f"\n==== {sig} {num}/{ano}: {len(lista)} resultado(s)")
    for it in lista:
        print("  ", {k: it.get(k) for k in ("id", "identificacao", "autoria", "objetivo", "situacaoAtual", "tramitando", "casaIdentificadora")})
    alvo = next((x for x in lista if "Câmara" in (x.get("autoria") or "")), lista[0] if lista else None)
    if not alvo:
        continue
    det = get(f"{S}/processo/{alvo['id']}")
    resumo(det)
    autu = det.get("autuacoes") or []
    for a in autu[:1]:
        for k in ("informesLegislativos", "situacoes", "movimentacoes", "despachos"):
            v = a.get(k)
            if isinstance(v, list) and v:
                print(f"\n  -- {k}: {len(v)} itens; últimos 2:")
                for x in v[-2:]:
                    print("    ", json.dumps(x, ensure_ascii=False)[:700])
