"""Diagnóstico temporário: onde o Senado guarda o número de origem na Câmara."""
import json
import urllib.request

S = "https://legis.senado.leg.br/dadosabertos"


def get(url):
    try:
        req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "painel-proposicoes/1.0"})
        with urllib.request.urlopen(req, timeout=60) as r:
            corpo = r.read().decode("utf-8", "replace")
            print(f"\n### {r.status} {url} ({len(corpo)} bytes)")
            return json.loads(corpo)
    except Exception as e:
        print(f"\n### ERRO {url}: {e}")


def acha(o, alvo, caminho=""):
    if isinstance(o, dict):
        for k, v in o.items():
            acha(v, alvo, f"{caminho}.{k}")
    elif isinstance(o, list):
        for i, v in enumerate(o):
            acha(v, alvo, f"{caminho}[{i}]")
    elif alvo in str(o):
        print(f"  {caminho} = {str(o)[:300]!r}")


lista = get(f"{S}/processo?sigla=PL&numero=2550&ano=2026")
print(json.dumps(lista, ensure_ascii=False)[:2500])
for it in lista or []:
    det = get(f"{S}/processo/{it['id']}")
    print("chaves topo:", list(det.keys()))
    print("-- ocorrências de '466':"); acha(det, "466")
    print("-- ocorrências de '2015':"); acha(det, "2015")
    for k in ("documento", "identificacaoExterna", "outrosNumeros", "processosRelacionados", "origem", "casaIniciadora", "documentoOrigem"):
        if k in det:
            print(k, "=", json.dumps(det[k], ensure_ascii=False)[:800])
for q in ("siglaCasaIniciadora=CD&numeroCasaIniciadora=466&anoCasaIniciadora=2015",
          "numeroNaCasaIniciadora=466&anoNaCasaIniciadora=2015",
          "identificacaoCasaIniciadora=PL%20466/2015",
          "termo=466/2015", "palavraChave=466/2015",
          "sigla=PL&numero=466&ano=2015&casa=CD"):
    r = get(f"{S}/processo?{q}")
    if isinstance(r, list):
        print("  ->", len(r), [x.get("identificacao") for x in r[:5]])
