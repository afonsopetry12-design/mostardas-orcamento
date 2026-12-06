import json
import re
from datetime import datetime, timezone, timedelta
import requests
from bs4 import BeautifulSoup

BASE_URL = "https://webapp1-mostardas.cidade360.cloud/pronimtb/"
FUSO_BR = timezone(timedelta(hours=-3))

SECRETARIAS_OFICIAIS = [
    "Gabinete do Prefeito",
    "Secretaria Municipal de Administração",
    "Secretaria Municipal de Finanças",
    "Secretaria Municipal de Educação",
    "Secretaria Municipal de Saúde",
    "Secretaria Municipal de Obras e Viação",
    "Secretaria Municipal de Assistência Social, Trabalho e Habitação",
    "Secretaria Municipal de Agricultura, Pecuária e Pesca",
    "Secretaria Municipal de Turismo, Cultura e Desporto",
    "Secretaria Municipal de Meio Ambiente e Urbanismo",
    "Encargos Gerais do Município",
]


def limpar_valor(texto: str) -> float:
    if not texto:
        return 0.0
    limpo = re.sub(r"[^\d,.-]", "", texto).replace(".", "").replace(",", ".")
    try:
        return round(float(limpo), 2)
    except ValueError:
        return 0.0


def normalizar_secretaria(nome_bruto: str) -> str:
    texto = (nome_bruto or "").lower()
    mapa = {
        "gabinete": "Gabinete do Prefeito",
        "administra": "Secretaria Municipal de Administração",
        "finan": "Secretaria Municipal de Finanças",
        "fazenda": "Secretaria Municipal de Finanças",
        "educa": "Secretaria Municipal de Educação",
        "saúde": "Secretaria Municipal de Saúde",
        "saude": "Secretaria Municipal de Saúde",
        "obras": "Secretaria Municipal de Obras e Viação",
        "viação": "Secretaria Municipal de Obras e Viação",
        "assist": "Secretaria Municipal de Assistência Social, Trabalho e Habitação",
        "habita": "Secretaria Municipal de Assistência Social, Trabalho e Habitação",
        "agricult": "Secretaria Municipal de Agricultura, Pecuária e Pesca",
        "pesca": "Secretaria Municipal de Agricultura, Pecuária e Pesca",
        "turismo": "Secretaria Municipal de Turismo, Cultura e Desporto",
        "cultura": "Secretaria Municipal de Turismo, Cultura e Desporto",
        "desporto": "Secretaria Municipal de Turismo, Cultura e Desporto",
        "meio ambiente": "Secretaria Municipal de Meio Ambiente e Urbanismo",
        "urbanismo": "Secretaria Municipal de Meio Ambiente e Urbanismo",
        "encargos": "Encargos Gerais do Município",
    }
    for chave, oficial in mapa.items():
        if chave in texto:
            return oficial
    return nome_bruto.strip() or "Encargos Gerais do Município"


def descobrir_links_portal(session: requests.Session) -> dict:
    resp = session.get(f"{BASE_URL}index.asp", timeout=30)
    resp.encoding = resp.apparent_encoding or "iso-8859-1"
    soup = BeautifulSoup(resp.text, "html.parser")

    links = {
        "execucao": f"{BASE_URL}index.asp?acao=3&item=2",
        "movimentacao": f"{BASE_URL}index.asp?acao=3&item=1",
    }

    for a in soup.find_all("a", href=True):
        titulo = a.get_text(" ", strip=True).lower()
        href = a["href"]
        if "acao=3" in href:
            url_completa = href if href.startswith("http") else f"{BASE_URL}{href.lstrip('/')}"
            if any(p in titulo for p in ["execução", "execucao", "fonte de recurso", "dotação", "dotacao"]):
                links["execucao"] = url_completa
            elif any(p in titulo for p in ["movimentação", "movimentacao", "empenho"]):
                links["movimentacao"] = url_completa

    return links


def extrair_tabelas(session: requests.Session, url: str, exercicio: int) -> list[list[str]]:
    resp = session.get(url, timeout=30)
    resp.encoding = resp.apparent_encoding or "iso-8859-1"
    soup = BeautifulSoup(resp.text, "html.parser")

    form = soup.find("form")
    if form:
        payload = {}
        for inp in form.find_all(["input", "select"]):
            nome = inp.get("name")
            if not nome:
                continue
            if inp.name == "select":
                opcoes = [o.get("value", "") for o in inp.find_all("option") if o.get("value")]
                payload[nome] = str(exercicio) if str(exercicio) in opcoes else (opcoes[0] if opcoes else "")
            else:
                payload[nome] = inp.get("value", "")

        action = form.get("action") or url
        post_url = action if action.startswith("http") else f"{BASE_URL}{action.lstrip('/')}"
        resp = session.post(post_url, data=payload, timeout=45)
        resp.encoding = resp.apparent_encoding or "iso-8859-1"
        soup = BeautifulSoup(resp.text, "html.parser")

    linhas_extraidas = []
    for tabela in soup.find_all("table"):
        linhas = tabela.find_all("tr")
        if len(linhas) < 3:
            continue
        for tr in linhas:
            colunas = [td.get_text(" ", strip=True) for td in tr.find_all(["td", "th"])]
            if len(colunas) >= 5:
                linhas_extraidas.append(colunas)

    return linhas_extraidas


def coletar():
    agora = datetime.now(FUSO_BR)
    exercicio = agora.year

    session = requests.Session()
    session.headers.update({
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36"
    })

    links = descobrir_links_portal(session)
    print("Endpoints identificados:", links)

    linhas_exec = extrair_tabelas(session, links["execucao"], exercicio)
    linhas_mov = extrair_tabelas(session, links["movimentacao"], exercicio)

    print(f"Linhas brutas lidas -> Execução: {len(linhas_exec)} | Movimentação: {len(linhas_mov)}")
    if linhas_exec:
        print("Amostra cabeçalho execução:", linhas_exec[0][:8])
    if linhas_mov:
        print("Amostra cabeçalho movimentação:", linhas_mov[0][:8])

    despesas_por_chave = {}
    for cols in linhas_mov:
        texto_linha = " | ".join(cols)
        if not re.search(r"\d{2}/\d{2}/\d{4}", texto_linha):
            continue
        data_match = re.search(r"\d{2}/\d{2}/\d{4}", texto_linha)
        nf_match = re.search(r"(?:NF|Nota)[:\s-]*(\d+)", texto_linha, re.IGNORECASE)
        valores = [limpar_valor(c) for c in cols if re.search(r"\d+,\d{2}", c)]
        if not valores:
            continue

        item_desp = {
            "data": data_match.group(0) if data_match else agora.strftime("%d/%m/%Y"),
            "credor": next((c for c in cols if len(c) > 6 and not re.search(r"^\d", c)), "Fornecedor"),
            "nf": f"NF {nf_match.group(1)}" if nf_match else "Empenho",
            "valor": valores[-1],
            "estagio": "Liquidado" if nf_match else "Empenhado",
        }
        chave = cols[0].strip()
        despesas_por_chave.setdefault(chave, []).append(item_desp)

    dotacoes = []
    for cols in linhas_exec:
        valores = [limpar_valor(c) for c in cols if re.search(r"\d+,\d{2}", c)]
        if len(valores) < 2:
            continue

        dot_atualizada = valores[0]
        empenhado = valores[1]
        reservado = 0.0
        reduzido = next((c for c in cols if re.fullmatch(r"\d{1,5}", c.strip())), "000")
        natureza = next((c for c in cols if re.search(r"\d\.\d\.\d{2}\.\d{2}", c)), "3.3.90.30 - Material de Consumo")
        recurso = next((c for c in cols if re.search(r"\b1\d{3}\b", c)), "1500 - Recursos não Vinculados")
        sec_bruta = next((c for c in cols if "secretaria" in c.lower() or "gabinete" in c.lower()), "")

        dotacoes.append({
            "secretaria": normalizar_secretaria(sec_bruta),
            "reduzido": reduzido,
            "recurso": recurso,
            "natureza": natureza,
            "dotacao_atualizada": dot_atualizada,
            "empenhado": empenhado,
            "reservado": reservado,
            "ultimas_despesas": despesas_por_chave.get(reduzido, [])[:10],
        })

    saida = {
        "municipio": "Prefeitura Municipal de Mostardas - RS",
        "exercicio": exercicio,
        "atualizado_em": agora.strftime("%d/%m/%Y %H:%M"),
        "secretarias": SECRETARIAS_OFICIAIS,
        "total_dotacoes": len(dotacoes),
        "dotacoes": dotacoes,
    }

    with open("dados.json", "w", encoding="utf-8") as f:
        json.dump(saida, f, ensure_ascii=False, indent=2)

    print(f"Arquivo dados.json salvo com {len(dotacoes)} dotações.")


if __name__ == "__main__":
    coletar()
