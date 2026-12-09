"""Diagnóstico temporário: formato dos eventos e pautas da Câmara."""
import datetime as dt
import json
import urllib.request

C = "https://dadosabertos.camara.leg.br/api/v2"


def get(url):
    try:
        req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "painel-proposicoes/1.0"})
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.load(r)
    except Exception as e:
        print("ERRO", url, e)
        return {}


hoje = dt.date.today()
fim = hoje + dt.timedelta(days=14)
evs = []
url = f"{C}/eventos?dataInicio={hoje}&dataFim={fim}&itens=100&ordem=ASC&ordenarPor=dataHoraInicio"
while url:
    r = get(url)
    evs += r.get("dados", [])
    url = next((l["href"] for l in r.get("links", []) if l.get("rel") == "next"), None)
print("eventos:", len(evs))
from collections import Counter
print(Counter(e.get("descricaoTipo") for e in evs).most_common(20))
print(Counter(e.get("situacao") for e in evs).most_common())
print(json.dumps(evs[:2], ensure_ascii=False)[:1500])
mostrados = 0
for e in evs:
    if mostrados >= 3:
        break
    pauta = get(f"{C}/eventos/{e['id']}/pauta").get("dados") or []
    if pauta:
        mostrados += 1
        siglas = [o.get("sigla") for o in e.get("orgaos") or []]
        print(f"\n### evento {e['id']} {e.get('dataHoraInicio')} {e.get('descricaoTipo')} {siglas} itens={len(pauta)}")
        print(json.dumps(pauta[:2], ensure_ascii=False)[:2500])
plen = [e for e in evs if any(o.get("sigla") == "PLEN" for o in e.get("orgaos") or [])]
print("\neventos PLEN:", [(e["id"], e.get("dataHoraInicio"), e.get("descricaoTipo"), e.get("situacao")) for e in plen][:10])
for e in plen[:2]:
    pauta = get(f"{C}/eventos/{e['id']}/pauta").get("dados") or []
    print("pauta PLEN", e["id"], len(pauta), json.dumps(pauta[:1], ensure_ascii=False)[:1200])
