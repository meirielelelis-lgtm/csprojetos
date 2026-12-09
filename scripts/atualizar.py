#!/usr/bin/env python3
"""
Robô de atualização do painel de proposições.

Busca na API de Dados Abertos da Câmara dos Deputados as proposições de um
deputado (por padrão, Célio Studart) e grava o resultado em docs/dados.json,
que é o arquivo lido pela página.

Não precisa instalar nada: usa só a biblioteca padrão do Python.

Variáveis que podem ser ajustadas (no arquivo .github/workflows/atualizar.yml):
  DEPUTADO_ID   id do deputado na Câmara (Célio Studart = 204488)
  TIPOS         tipos de proposição, separados por vírgula (vazio = todos os tipos)
  ANO_INICIAL   primeiro ano a ser buscado
  COMPLETA=1    força a atualização completa de todas as proposições
"""
import datetime as dt
import json
import os
import re
import threading
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

API = os.environ.get("CAMARA_API", "https://dadosabertos.camara.leg.br/api/v2").rstrip("/")
ARQUIVOS = os.environ.get("CAMARA_ARQUIVOS", "https://dadosabertos.camara.leg.br/arquivos").rstrip("/")
SENADO = os.environ.get("SENADO_API", "https://legis.senado.leg.br/dadosabertos").rstrip("/")
DEPUTADO_ID = int(os.environ.get("DEPUTADO_ID", "204488"))
TIPOS = os.environ.get("TIPOS", "").replace(" ", "")
ANO_INICIAL = int(os.environ.get("ANO_INICIAL", "2015"))
AQUI = os.path.dirname(os.path.abspath(__file__))
SAIDA = os.environ.get("SAIDA", os.path.join(AQUI, "..", "docs", "dados.json"))
HISTORICO_GUARDADO = 8   # quantas tramitações recentes guardar por projeto
HISTORICO_OUTROS = 4     # e pelos demais tipos (requerimentos, emendas etc.)
PROJETOS = {"PL", "PLP", "PEC", "PDL", "PLV", "MPV"}
AUTORES_GUARDADOS = 30   # requerimentos de CPI podem ter centenas de assinaturas
TRABALHADORES = 4        # requisições simultâneas (não aumentar muito: a Câmara limita)


def log(*a):
    print(*a, flush=True)


FALHAS_PARA_DESISTIR = 8   # tentativas seguidas sem resposta de um site: considera fora do ar nesta rodada
_falhas = {}
_falhas_lock = threading.Lock()


class ForaDoAr(RuntimeError):
    pass


def fora_do_ar(host):
    return _falhas.get(host, 0) >= FALHAS_PARA_DESISTIR


def baixar(caminho_ou_url, params=None, tentativas=5, tempo=45):
    url = caminho_ou_url if caminho_ou_url.startswith("http") else API + caminho_ou_url
    if params:
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params, safe=",")
    host = urllib.parse.urlparse(url).netloc
    for i in range(tentativas):
        if fora_do_ar(host):
            raise ForaDoAr(f"{host} não está respondendo")
        try:
            req = urllib.request.Request(url, headers={
                "Accept": "application/json",
                "User-Agent": "painel-proposicoes/1.0 (GitHub Actions)",
            })
            with urllib.request.urlopen(req, timeout=tempo) as r:
                dados = json.load(r)
            with _falhas_lock:
                _falhas[host] = 0
            return dados
        except urllib.error.HTTPError as e:
            if e.code == 404:
                with _falhas_lock:
                    _falhas[host] = 0
                return None
            if e.code == 400:
                raise RuntimeError(f"Consulta recusada (HTTP 400): {url}")
            espera = 2 ** i + (10 if e.code == 429 else 0)
            log(f"  aviso: HTTP {e.code} em {url} (tentando de novo em {espera}s)")
        except Exception as e:  # rede instável, timeout etc.
            espera = 2 ** i
            log(f"  aviso: {e} em {url} (tentando de novo em {espera}s)")
        with _falhas_lock:
            _falhas[host] = _falhas.get(host, 0) + 1
            if _falhas[host] == FALHAS_PARA_DESISTIR:
                log(f"  {host} parece fora do ar: deixando de consultá-lo nesta rodada e mantendo os dados anteriores")
        time.sleep(espera)
    raise RuntimeError(f"Não foi possível acessar {url}")


def paginar(caminho, params):
    url = API + caminho + "?" + urllib.parse.urlencode(params, safe=",")
    itens = []
    while url:
        r = baixar(url)
        if not r:
            break
        itens += r.get("dados", [])
        url = next((l.get("href") for l in r.get("links", []) if l.get("rel") == "next"), None)
    return itens


def listar_ano(ano):
    params = {"idDeputadoAutor": DEPUTADO_ID, "ano": ano, "itens": 100, "ordem": "ASC", "ordenarPor": "id"}
    if TIPOS:
        params["siglaTipo"] = TIPOS
    return paginar("/proposicoes", params)


def ids_dos_arquivos(anos):
    """A busca por autor da API deixa de fora alguns tipos (emendas de plenário, pareceres,
    declarações de voto...). O arquivo diário de autores da Câmara traz todos.
    Devolve {id da proposição: ano}."""
    achados = {}
    for ano in anos:
        url = f"{ARQUIVOS}/proposicoesAutores/json/proposicoesAutores-{ano}.json"
        try:
            dados = (baixar(url, tentativas=3, tempo=300) or {}).get("dados") or []
        except Exception as e:
            log(f"  aviso: não consegui o arquivo de autores de {ano} ({e})")
            continue
        n = 0
        for r in dados:
            dep = r.get("idDeputadoAutor") or id_da_uri(r.get("uriAutor"))
            pid = r.get("idProposicao") or id_da_uri(r.get("uriProposicao"))
            try:
                dep, pid = int(dep), int(pid)
            except (TypeError, ValueError):
                continue
            if dep == DEPUTADO_ID:
                achados[pid] = ano
                n += 1
        log(f"  arquivo de autores {ano}: {len(dados)} linhas, {n} do deputado")
    return achados


def id_da_uri(uri):
    try:
        return int(str(uri).rstrip("/").split("/")[-1])
    except (ValueError, AttributeError):
        return None


def legislatura_do_ano(ano):
    # 56ª legislatura começou em 2019; cada uma dura 4 anos
    return 56 + (int(ano) - 2019) // 4


# ---------------------------------------------------------------- pautas
DIAS_PAUTA = 21
_dep_cache = {}


def partido_do_deputado(dep_id):
    if not dep_id:
        return ""
    if dep_id not in _dep_cache:
        try:
            us = ((baixar(f"/deputados/{dep_id}", tentativas=3) or {}).get("dados") or {}).get("ultimoStatus") or {}
            _dep_cache[dep_id] = us.get("siglaPartido") or ""
        except Exception:
            _dep_cache[dep_id] = ""
    return _dep_cache[dep_id]


def pautas_da_camara(proposicoes, agora, anteriores):
    """Proposições do deputado que estão na pauta de comissões ou do Plenário nos próximos dias.
    Devolve {id da proposição: [itens de pauta]} ou None se a agenda não puder ser lida."""
    hoje = (agora - dt.timedelta(hours=3)).date()          # horário de Brasília
    try:
        eventos = paginar("/eventos", {"dataInicio": hoje.isoformat(), "dataFim": (hoje + dt.timedelta(days=DIAS_PAUTA)).isoformat(),
                                       "itens": 100, "ordem": "ASC", "ordenarPor": "dataHoraInicio"})
    except Exception as e:
        log(f"  aviso: não consegui a agenda da Câmara ({e}); mantendo as pautas anteriores")
        return None
    delib = [e for e in eventos
             if not str(e.get("situacao") or "").lower().startswith("cancelad")
             and re.search(r"delibera", e.get("descricaoTipo") or "", re.I)
             and not re.search(r"n[ãa]o deliberativa", e.get("descricaoTipo") or "", re.I)]
    log(f"Conferindo a pauta de {len(delib)} reuniões e sessões deliberativas (de {len(eventos)} eventos)...")
    meus = {p["id"] for p in proposicoes}
    vinculados = {}
    for p in proposicoes:
        if p.get("principalId") and p["principalId"] != p["id"]:
            vinculados.setdefault(p["principalId"], []).append(p["id"])

    def ler(e):
        try:
            return e, (baixar(f"/eventos/{e['id']}/pauta", tentativas=4) or {}).get("dados") or [], True
        except Exception as ex:
            log(f"  aviso: falha na pauta do evento {e['id']} ({ex})")
            return e, [], False

    res, falhou = {}, set()
    with ThreadPoolExecutor(TRABALHADORES) as ex:
        for e, itens, ok in ex.map(ler, delib):
            if not ok:
                falhou.add(e["id"])
                continue
            orgaos = e.get("orgaos") or [{}]
            plen = any(o.get("sigla") == "PLEN" for o in orgaos)
            for it in itens:
                prop = it.get("proposicao_") or {}
                rel = it.get("proposicaoRelacionada_") or {}
                alvos = {}
                for cand in (prop.get("id"), rel.get("id")):
                    if cand in meus:
                        alvos[cand] = None
                    for meu in vinculados.get(cand, []):
                        alvos.setdefault(meu, it.get("titulo"))
                if not alvos:
                    continue
                relator = it.get("relator") or {}
                rel_txt = None
                if relator.get("nome"):
                    partido = relator.get("siglaPartido") or partido_do_deputado(relator.get("id"))
                    rel_txt = f"{relator['nome']} ({'/'.join(x for x in (partido, relator.get('siglaUf')) if x)})"
                for meu, via in alvos.items():
                    res.setdefault(meu, []).append({
                        "evento": e["id"],
                        "data": e.get("dataHoraInicio"),
                        "orgao": orgaos[0].get("sigla"),
                        "orgaoNome": orgaos[0].get("nome"),
                        "plenario": plen,
                        "tipoEvento": e.get("descricaoTipo"),
                        "situacaoEvento": e.get("situacao"),
                        "item": it.get("ordem"),
                        "titulo": it.get("titulo"),
                        "topico": it.get("topico"),
                        "regime": it.get("regime"),
                        "relator": rel_txt,
                        "parecer": corta(it.get("textoParecer"), 300),
                        "resultado": it.get("situacaoItem"),
                        "via": via,
                    })
    # reuniões cuja pauta não pôde ser lida: mantém o que já se sabia delas
    if falhou:
        for i, p in anteriores.items():
            for x in p.get("pautas") or []:
                if x.get("evento") in falhou:
                    res.setdefault(i, []).append(x)
    for v in res.values():
        v.sort(key=lambda x: (x.get("data") or "", x.get("item") or 0))
    return res


def mapa_de_partidos(ano_final):
    """id do deputado -> {legislatura: (partido, uf)}. Se a Câmara falhar, devolve o que conseguiu."""
    mapa = {}
    for leg in range(legislatura_do_ano(max(ANO_INICIAL, 2019)), legislatura_do_ano(ano_final) + 1):
        try:
            for d in paginar("/deputados", {"idLegislatura": leg, "itens": 100, "ordem": "ASC", "ordenarPor": "nome"}):
                mapa.setdefault(d["id"], {})[leg] = (d.get("siglaPartido") or "", d.get("siglaUf") or "")
        except Exception as e:
            log(f"  aviso: não consegui a lista de partidos da legislatura {leg} ({e})")
    return mapa


def partido_de(mapa, dep_id, ano):
    por_leg = mapa.get(dep_id)
    if not por_leg:
        return "", ""
    leg = legislatura_do_ano(ano)
    if leg in por_leg:
        return por_leg[leg]
    return por_leg[max(por_leg)]


def corta(texto, limite):
    texto = (texto or "").strip()
    return texto if len(texto) <= limite else texto[: limite - 3].rstrip() + "..."


def montar_basico(item, det):
    st = det.get("statusProposicao") or {}
    return {
        "id": item["id"],
        "tipo": item.get("siglaTipo") or det.get("siglaTipo"),
        "descricaoTipo": det.get("descricaoTipo"),
        "numero": item.get("numero") or det.get("numero"),
        "ano": item.get("ano") or det.get("ano"),
        "ementa": (det.get("ementa") or item.get("ementa") or "").strip(),
        "apresentacao": det.get("dataApresentacao"),
        "situacao": st.get("descricaoSituacao"),
        "tramitacao": st.get("descricaoTramitacao"),
        "orgao": st.get("siglaOrgao"),
        "regime": st.get("regime"),
        "apreciacao": st.get("apreciacao"),
        "despacho": corta(st.get("despacho"), 700),
        "dataStatus": st.get("dataHora"),
        "urlTeor": det.get("urlInteiroTeor"),
        "keywords": corta(det.get("keywords"), 300),
        "principalId": id_da_uri(det.get("uriPropPrincipal")) if det.get("uriPropPrincipal") else None,
    }


def montar_autores_historico(p, partidos_fn, anterior):
    pid = p["id"]
    autores_api = (baixar(f"/proposicoes/{pid}/autores") or {}).get("dados") or []
    autores_api = sorted(autores_api, key=lambda a: (a.get("ordemAssinatura") or 9999))
    antigos = {a.get("id"): a for a in (anterior or {}).get("autores", []) if a.get("id")}
    autores = []
    for a in autores_api[:AUTORES_GUARDADOS]:
        dep_id = id_da_uri(a.get("uri")) if "deputados" in str(a.get("uri")) else None
        partido, uf = partido_de(partidos_fn(), dep_id, p.get("ano") or 2019) if dep_id else ("", "")
        if dep_id and not partido and dep_id in antigos:
            partido, uf = antigos[dep_id].get("partido", ""), antigos[dep_id].get("uf", "")
        autores.append({"id": dep_id, "nome": a.get("nome"), "tipo": a.get("tipo"), "partido": partido, "uf": uf})

    tram = (baixar(f"/proposicoes/{pid}/tramitacoes") or {}).get("dados") or []
    tram = sorted(tram, key=lambda t: (t.get("dataHora") or "", t.get("sequencia") or 0), reverse=True)
    historico = [{
        "data": t.get("dataHora"),
        "orgao": t.get("siglaOrgao"),
        "tramitacao": t.get("descricaoTramitacao"),
        "situacao": t.get("descricaoSituacao"),
        "despacho": corta(t.get("despacho"), 500),
    } for t in tram[:(HISTORICO_GUARDADO if p.get("tipo") in PROJETOS else HISTORICO_OUTROS)]]
    return {
        "autoriaPrincipal": bool(autores) and autores[0].get("id") == DEPUTADO_ID,
        "autores": autores,
        "autoresTotal": len(autores_api),
        "historico": historico,
        "temas": temas_de(pid) or (temas_de(p["principalId"]) if p.get("principalId") else []),
    }


_temas_cache = {}
_temas_lock = threading.Lock()


def temas_de(pid):
    """Temas oficiais da Câmara. Emendas e pareceres costumam não ter: aí usamos os do projeto principal."""
    with _temas_lock:
        if pid in _temas_cache:
            return _temas_cache[pid]
    dados = (baixar(f"/proposicoes/{pid}/temas", tentativas=4) or {}).get("dados") or []
    temas = sorted({t.get("tema").strip() for t in dados if t.get("tema")})
    with _temas_lock:
        _temas_cache[pid] = temas
    return temas


# ---------------------------------------------------------------- Senado
TIPOS_SENADO = {"PL", "PLP", "PEC", "PDL", "MPV", "PLV"}


def foi_ao_senado(p):
    if p.get("tipo") not in TIPOS_SENADO:
        return False
    textos = [p.get("situacao"), p.get("tramitacao")]
    for h in p.get("historico") or []:
        textos += [h.get("situacao"), h.get("tramitacao")]
        if "senado" in (h.get("despacho") or "").lower() and "remessa" in (h.get("despacho") or "").lower():
            return True
    if "remessa ao senado" in (p.get("despacho") or "").lower():
        return True
    return bool(re.search(r"senado|norma jur|sanção|sancion|promulga", " ".join(t or "" for t in textos), re.I))


_sen_cache = {}
_sen_lock = threading.Lock()


def lista_senado(sigla, ano):
    """Processos do Senado de uma sigla e ano (guardado durante a rodada)."""
    chave = (sigla, ano)
    with _sen_lock:
        if chave in _sen_cache:
            return _sen_cache[chave]
    r = baixar(f"{SENADO}/processo", {"sigla": sigla, "ano": ano}, tentativas=4, tempo=180) or []
    r = [x for x in r if isinstance(x, dict) and str(x.get("identificacao") or "").startswith(f"{sigla} ") and str(x.get("identificacao")).endswith(f"/{ano}")]
    with _sen_lock:
        _sen_cache[chave] = r
    log(f"  Senado: {len(r)} processos {sigla} de {ano} carregados para busca de número")
    return r


def _data(txt):
    try:
        return dt.date.fromisoformat(str(txt)[:10])
    except ValueError:
        return None


def procurar_renumerado(p):
    """Projetos antigos ganham outro número no Senado (ex.: PL 466/2015 virou PL 2550/2026).
    Procura entre os processos vindos da Câmara que chegaram ao Senado perto da data da remessa
    e confere o número de origem que o Senado registra."""
    datas = [h.get("data") for h in p.get("historico") or []
             if "senado" in (h.get("despacho") or "").lower() and "remessa" in (h.get("despacho") or "").lower()]
    if re.search(r"senado", p.get("situacao") or "", re.I) and p.get("dataStatus"):
        datas.append(p["dataStatus"])
    datas = [d for d in map(_data, datas) if d]
    if not datas:
        return None
    ref = min(datas)
    alvo_num, alvo_ano = int(p["numero"]), int(p["ano"])
    for ano in sorted({ref.year, (ref + dt.timedelta(days=20)).year}):
        cands = []
        for x in lista_senado(p["tipo"], ano):
            d = _data(x.get("dataApresentacao"))
            if d and "câmara" in (x.get("autoria") or "").lower() and abs((d - ref).days) <= 20:
                cands.append((abs((d - ref).days), x))
        for _, x in sorted(cands, key=lambda c: c[0])[:15]:
            det = baixar(f"{SENADO}/processo/{x['id']}", tentativas=3) or {}
            ini = re.sub(r"\s+", "", str(det.get("identificacaoProcessoInicial") or "")).upper()
            if ini == f"{p['tipo']}{alvo_num}/{alvo_ano}".upper():
                return det
            for o in det.get("outrosNumeros") or []:
                try:
                    if (o.get("siglaEnteIdentificador") or o.get("casaIdentificadora")) == "CD" and o.get("sigla") == p["tipo"] \
                            and int(o.get("numero")) == alvo_num and int(o.get("ano")) == alvo_ano:
                        return det
                except (TypeError, ValueError):
                    pass
    return None


def consultar_senado(p, anterior=None):
    det, x = None, {}
    # 1) já se sabe qual é o processo no Senado
    if anterior and anterior.get("localizado") and anterior.get("id"):
        det = baixar(f"{SENADO}/processo/{anterior['id']}", tentativas=4)
    # 2) mesmo número da Câmara (regra desde 2019)
    if not det:
        lista = baixar(f"{SENADO}/processo", {"sigla": p["tipo"], "numero": p["numero"], "ano": p["ano"]}, tentativas=4) or []
        if not isinstance(lista, list):
            lista = []
        cands = [c for c in lista if "câmara" in (c.get("autoria") or "").lower() or c.get("objetivo") == "Revisora"]
        if cands:
            x = sorted(cands, key=lambda c: c.get("dataApresentacao") or "")[-1]
            det = baixar(f"{SENADO}/processo/{x['id']}", tentativas=4) or {}
    # 3) número novo no Senado
    if not det:
        det = procurar_renumerado(p)
    if not det:
        return {"localizado": False}
    informes = []
    for a in det.get("autuacoes") or []:
        for inf in a.get("informesLegislativos") or []:
            col = inf.get("colegiado") or {}
            ent = inf.get("enteAdministrativo") or {}
            informes.append({
                "data": inf.get("data"),
                "local": col.get("sigla") or ent.get("sigla"),
                "localNome": col.get("nome") or ent.get("nome"),
                "descricao": corta(inf.get("descricao"), 600),
            })
    informes.sort(key=lambda i: i.get("data") or "", reverse=True)
    autu = (det.get("autuacoes") or [{}])[0]
    sits = sorted(autu.get("situacoes") or [], key=lambda s_: s_.get("inicio") or "")
    sit = sits[-1] if sits else {}
    norma = det.get("normaGerada") or {}
    norma_txt = None
    if isinstance(norma, dict) and norma:
        norma_txt = norma.get("descricao") or norma.get("identificacao") or " ".join(
            str(norma.get(k)) for k in ("tipo", "sigla", "numero", "ano") if norma.get(k)) or None
    return {
        "localizado": True,
        "id": det.get("id") or x.get("id"),
        "codigoMateria": det.get("codigoMateria") or x.get("codigoMateria"),
        "identificacao": det.get("identificacao") or x.get("identificacao"),
        "situacao": det.get("situacaoAtual") or x.get("situacaoAtual"),
        "dataSituacao": det.get("dataSituacaoAtual") or x.get("dataSituacaoAtual"),
        "tramitando": (det.get("tramitando") or x.get("tramitando")) == "Sim",
        "colegiado": (sit.get("colegiado") or {}).get("nome"),
        "local": autu.get("nomeEnteControleAtual"),
        "chegada": x.get("dataApresentacao") or (det.get("documento") or {}).get("dataApresentacao"),
        "origem": det.get("identificacaoProcessoInicial"),
        "norma": norma_txt,
        "informes": informes[:15],
    }


def iso(t):
    return t.replace(microsecond=0).isoformat().replace("+00:00", "Z")


def gravar_verificacao(agora, ok, msg, total=None, mudou=False):
    """Arquivo pequeno que diz à página quando o robô conferiu pela última vez (não vai para o histórico)."""
    caminho = os.path.join(os.path.dirname(os.path.abspath(SAIDA)), "verificacao.json")
    with open(caminho, "w", encoding="utf-8") as f:
        json.dump({"verificadoEm": iso(agora), "ok": ok, "mensagem": msg, "total": total, "mudou": mudou}, f, ensure_ascii=False)


def main():
    agora = dt.datetime.now(dt.timezone.utc)
    anterior = {}
    if os.path.exists(SAIDA):
        with open(SAIDA, encoding="utf-8") as f:
            anterior = json.load(f)
    anteriores = {p["id"]: p for p in anterior.get("proposicoes", [])}
    ultima_completa = anterior.get("revisaoCompletaEm") or anterior.get("atualizadoEm") or "2000-01-01T00:00:00Z"
    try:
        dias_desde_completa = (agora - dt.datetime.fromisoformat(ultima_completa.replace("Z", "+00:00"))).days
    except ValueError:
        dias_desde_completa = 99
    completa = (
        os.environ.get("COMPLETA") == "1"
        or not anteriores
        or anterior.get("deputadoId") != DEPUTADO_ID
        or anterior.get("tipos") != TIPOS
        or dias_desde_completa >= 7          # uma vez por semana revisa autores e histórico de tudo
    )
    log(f"Deputado {DEPUTADO_ID} | tipos {TIPOS or 'todos'} | revisão {'COMPLETA' if completa else 'rápida'}")
    avisos = 0

    # 0) dados do deputado (se falhar, mantém os anteriores)
    try:
        dep = (baixar(f"/deputados/{DEPUTADO_ID}") or {}).get("dados") or {}
        us = dep.get("ultimoStatus") or {}
        gab = us.get("gabinete") or {}
        deputado = {
            "id": DEPUTADO_ID,
            "nome": us.get("nomeEleitoral") or us.get("nome") or dep.get("nomeCivil"),
            "partido": us.get("siglaPartido"),
            "uf": us.get("siglaUf"),
            "situacao": us.get("situacao"),
            "condicao": us.get("condicaoEleitoral"),
            "foto": us.get("urlFoto"),
            "gabinete": gab.get("sala"),
            "telefone": gab.get("telefone"),
            "email": us.get("email") or gab.get("email"),
        }
    except Exception as e:
        log(f"  aviso: não consegui os dados do deputado ({e}); mantendo os anteriores")
        deputado = anterior.get("deputado") or {"id": DEPUTADO_ID}
        avisos += 1

    # 1) lista de proposições, ano a ano (se um ano falhar, mantém o que já se sabia daquele ano)
    lista = {}
    for ano in range(ANO_INICIAL, agora.year + 1):
        try:
            itens = listar_ano(ano)
        except Exception as e:
            itens = [{"id": p["id"], "siglaTipo": p["tipo"], "numero": p["numero"], "ano": p["ano"], "ementa": p["ementa"]}
                     for p in anteriores.values() if p.get("ano") == ano]
            log(f"  aviso: falha ao listar {ano} ({e}); mantendo {len(itens)} proposições já conhecidas")
            avisos += 1
        for p in itens:
            lista[p["id"]] = p
    # 1b) tipos que a busca por autor não traz, pelo arquivo diário de autores
    if not TIPOS:
        anos_arq = range(max(ANO_INICIAL, 2019), agora.year + 1) if completa else [agora.year]
        extras_arq = ids_dos_arquivos(anos_arq)
        novos_arq = [i for i in extras_arq if i not in lista]
        for i in novos_arq:
            lista[i] = {"id": i, "ano": extras_arq[i], "_arquivo": True}
        log(f"  {len(novos_arq)} proposições a mais encontradas no arquivo de autores")
        # nas rodadas rápidas, os anos anteriores do arquivo não são baixados: mantém o que já se sabia
        for i, p in anteriores.items():
            if p.get("fonte") == "arquivo" and i not in lista:
                lista[i] = {"id": i, "siglaTipo": p.get("tipo"), "numero": p.get("numero"), "ano": p.get("ano"),
                            "ementa": p.get("ementa"), "_arquivo": True}

    if not lista:
        gravar_verificacao(agora, False, "A Câmara não respondeu.")
        sys.exit("Nenhuma proposição encontrada. Verifique DEPUTADO_ID e TIPOS, ou se a Câmara está fora do ar.")

    # 2) situação atual de cada proposição (1 consulta por proposição)
    def situacao(i):
        try:
            det = (baixar(f"/proposicoes/{i}", tentativas=4) or {}).get("dados")
            return i, (montar_basico(lista[i], det) if det else None)
        except Exception as e:
            log(f"  aviso: falha em {i} ({e}); mantendo dados anteriores")
            return i, None

    log(f"Conferindo a situação de {len(lista)} proposições...")
    basicos = {}
    with ThreadPoolExecutor(TRABALHADORES) as ex:
        for i, b in ex.map(situacao, list(lista)):
            if b:
                basicos[i] = b
            else:
                avisos += 1

    # 3) autores e histórico só para as novas ou que se mexeram (ou todas, na revisão semanal)
    precisa = [i for i, b in basicos.items()
               if completa or i not in anteriores
               or anteriores[i].get("dataStatus") != b.get("dataStatus")
               or anteriores[i].get("situacao") != b.get("situacao")
               or "temas" not in anteriores[i]]
    log(f"Buscando autores e histórico de {len(precisa)} proposições...")
    cache = {}
    def partidos_fn():
        if "m" not in cache:
            cache["m"] = mapa_de_partidos(agora.year)
        return cache["m"]
    if precisa:
        partidos_fn()  # carrega antes das threads

    def extras(i):
        try:
            return i, montar_autores_historico(basicos[i], partidos_fn, anteriores.get(i))
        except Exception as e:
            log(f"  aviso: falha nos autores/histórico de {i} ({e})")
            return i, None

    novos_extras = {}
    with ThreadPoolExecutor(TRABALHADORES) as ex:
        for i, x in ex.map(extras, precisa):
            if x:
                novos_extras[i] = x
            else:
                avisos += 1

    # 4) junta tudo
    proposicoes = []
    for i in lista:
        ant = anteriores.get(i)
        if i in basicos:
            p = dict(basicos[i])
            if lista[i].get("_arquivo"):
                p["fonte"] = "arquivo"
            ex_ = novos_extras.get(i) or ({k: ant.get(k) for k in ("autoriaPrincipal", "autores", "autoresTotal", "historico", "temas")} if ant else None)
            if ex_ is None:
                ex_ = {"autoriaPrincipal": True, "autores": [], "historico": []}
            p.update(ex_)
            proposicoes.append(p)
        elif ant:
            proposicoes.append(ant)
    proposicoes.sort(key=lambda p: (p.get("dataStatus") or "", p["id"]), reverse=True)

    # 5) projetos que já foram ao Senado: situação e tramitação lá (consultado em toda rodada)
    no_senado = [p for p in proposicoes if foi_ao_senado(p)]
    log(f"Consultando o Senado para {len(no_senado)} projetos...")

    def senado(p):
        try:
            return p["id"], consultar_senado(p, (anteriores.get(p["id"]) or {}).get("senado"))
        except Exception as e:
            log(f"  aviso: falha ao consultar o Senado para {p['tipo']} {p['numero']}/{p['ano']} ({e})")
            return p["id"], None

    with ThreadPoolExecutor(3) as ex:
        resultados = dict(ex.map(senado, no_senado))
    for p in proposicoes:
        if p["id"] in resultados:
            r = resultados[p["id"]]
            if r is None:
                r = (anteriores.get(p["id"]) or {}).get("senado")
            if r is not None:
                p["senado"] = r
        else:
            p.pop("senado", None)
    log(f"  {sum(1 for p in proposicoes if (p.get('senado') or {}).get('localizado'))} localizados no Senado")

    # 6) pautas de comissões e do Plenário (consultado em toda rodada)
    pautas = pautas_da_camara(proposicoes, agora, anteriores)
    hoje_txt = (agora - dt.timedelta(hours=3)).date().isoformat()
    for p in proposicoes:
        if pautas is None:
            antigas = [x for x in (anteriores.get(p["id"]) or {}).get("pautas") or [] if (x.get("data") or "")[:10] >= hoje_txt]
            novas = antigas
        else:
            novas = pautas.get(p["id"], [])
        if novas:
            p["pautas"] = novas
        else:
            p.pop("pautas", None)
    log(f"  {sum(1 for p in proposicoes if p.get('pautas'))} proposições em pauta")

    conteudo = {"deputado": deputado, "proposicoes": proposicoes}
    antigo = {"deputado": anterior.get("deputado"), "proposicoes": anterior.get("proposicoes")}
    mudou = conteudo != antigo
    camara_host = urllib.parse.urlparse(API).netloc
    senado_host = urllib.parse.urlparse(SENADO).netloc
    if fora_do_ar(camara_host):
        msg = "O site de dados da Câmara não respondeu nesta rodada; os dados mostrados são da última consulta que funcionou."
        avisos = max(avisos, 99)
    elif fora_do_ar(senado_host):
        msg = "O site de dados do Senado não respondeu nesta rodada; a parte do Senado mostra a última consulta que funcionou."
        avisos = max(avisos, 99)
    else:
        msg = "Conferido com sucesso." if not avisos else f"Conferido, mas a Câmara falhou em {avisos} consulta(s); esses itens mantêm os dados anteriores."
    gravar_verificacao(agora, avisos <= 5, msg, len(proposicoes), mudou)

    if not mudou and not completa:
        log("Nenhuma mudança desde a última atualização.")
        return

    saida = {
        "atualizadoEm": iso(agora) if mudou else anterior.get("atualizadoEm", iso(agora)),
        "revisaoCompletaEm": iso(agora) if completa and not avisos else anterior.get("revisaoCompletaEm"),
        "deputadoId": DEPUTADO_ID,
        "tipos": TIPOS,
        "fonte": "API de Dados Abertos da Câmara dos Deputados (dadosabertos.camara.leg.br)",
        **conteudo,
    }
    os.makedirs(os.path.dirname(os.path.abspath(SAIDA)), exist_ok=True)
    with open(SAIDA, "w", encoding="utf-8") as f:
        json.dump(saida, f, ensure_ascii=False, separators=(",", ":"))
    log(f"Pronto: {len(proposicoes)} proposições gravadas ({'com mudanças' if mudou else 'revisão semanal sem mudanças'}).")


if __name__ == "__main__":
    main()
