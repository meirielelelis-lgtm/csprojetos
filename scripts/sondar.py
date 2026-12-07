"""Diagnóstico temporário: mostra como as APIs respondem (Câmara: temas; Senado: matérias)."""
import json
import urllib.parse
import urllib.request


def get(url, accept="application/json"):
    try:
        req = urllib.request.Request(url, headers={"Accept": accept, "User-Agent": "painel-proposicoes/1.0"})
        with urllib.request.urlopen(req, timeout=60) as r:
            corpo = r.read().decode("utf-8", "replace")
            print(f"\n### {r.status} {url}\n{corpo[:3000]}")
            try:
                return json.loads(corpo)
            except Exception:
                return None
    except Exception as e:
        print(f"\n### ERRO {url}: {e}")


C = "https://dadosabertos.camara.leg.br/api/v2"
S = "https://legis.senado.leg.br/dadosabertos"
for pid in (2515534, 2204132):
    get(f"{C}/proposicoes/{pid}/temas")
get(f"{C}/proposicoes/2515534")
for sig, num, ano in (("PL", 2475, 2025), ("PL", 3025, 2019), ("PL", 466, 2015)):
    q = urllib.parse.urlencode({"sigla": sig, "numero": num, "ano": ano})
    r1 = get(f"{S}/processo?{q}")
    get(f"{S}/materia/pesquisa/lista?{q}")
    if isinstance(r1, list) and r1:
        i = r1[0].get("id") or r1[0].get("idProcesso")
        cod = r1[0].get("codigoMateria")
        if i:
            get(f"{S}/processo/{i}")
        if cod:
            get(f"{S}/materia/movimentacoes/{cod}")
            get(f"{S}/materia/situacaoatual/{cod}")
get(f"{S}/processo?siglaEnteIdentificador=CD&sigla=PL&numero=466&ano=2015")
get(f"{S}/processo?siglaCasaIdentificadora=CD&sigla=PL&numero=466&ano=2015")
