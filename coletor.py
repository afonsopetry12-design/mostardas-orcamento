import csv
import json
import os
import re
from datetime import datetime, timezone, timedelta
from playwright.sync_api import sync_playwright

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
    limpo = re.sub(r"[^\d,.-]", "", str(texto)).replace(".", "").replace(",", ".")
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


def ler_csv_360gov(caminho: str) -> list[dict]:
    dotacoes = []
    with open(caminho, "r", encoding="utf-8-sig", errors="replace") as f:
        amostra = f.read(2048)
        f.seek(0)
        delimitador = ";" if amostra.count(";") >= amostra.count(",") else ","
        leitor = csv.DictReader(f, delimiter=delimitador)
        for linha in leitor:
            chaves = {k.strip().lower(): (v or "").strip() for k, v in linha.items() if k}
            sec = next((v for k, v in chaves.items() if any(p in k for p in ["secret", "orgao", "órgão", "unidade"])), "")
            red = next((v for k, v in chaves.items() if any(p in k for p in ["reduz", "cod", "cód"])), "000")
            rec = next((v for k, v in chaves.items() if any(p in k for p in ["recurs", "fonte"])), "1500 - Livre")
            nat = next((v for k, v in chaves.items() if any(p in k for p in ["natur", "elem", "despesa"])), "3.3.90.30")
            atual = next((limpar_valor(v) for k, v in chaves.items() if any(p in k for p in ["atual", "dotac", "dotação"])), 0.0)
            emp = next((limpar_valor(v) for k, v in chaves.items() if "empenh" in k), 0.0)
            res = next((limpar_valor(v) for k, v in chaves.items() if any(p in k for p in ["reserv", "bloq"])), 0.0)

            if atual > 0 or emp > 0:
                dotacoes.append({
                    "secretaria": normalizar_secretaria(sec),
                    "reduzido": red,
                    "recurso": rec,
                    "natureza": nat,
                    "dotacao_atualizada": atual,
                    "empenhado": emp,
                    "reservado": res,
                    "ultimas_despesas": [],
                })
    return dotacoes


def extrair_tabelas_navegador() -> list[list[str]]:
    linhas_totais = []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()
        page.goto(BASE_URL, wait_until="networkidle", timeout=60000)
        page.wait_for_timeout(3000)

        # Seleciona Prefeitura Municipal caso apareça na tela inicial
        for frame in page.frames:
            try:
                pref = frame.locator("text=/Prefeitura/i").first
                if pref.is_visible(timeout=1500):
                    pref.click()
                    page.wait_for_timeout(2500)
                    break
            except Exception:
                pass

        # Tenta abrir a consulta de Despesas / Execução / Fonte de Recursos
        for termo in ["Execução da Despesa", "Fonte de Recursos", "Movimentação Diária", "Despesas"]:
            for frame in page.frames:
                try:
                    alvo = frame.locator(f"text=/{termo}/i").first
                    if alvo.is_visible(timeout=1500):
                        alvo.click()
                        page.wait_for_timeout(3000)
                        break
                except Exception:
                    pass

        # Clica em Pesquisar se houver botão de filtro
        for frame in page.frames:
            try:
                btn = frame.locator("input[value*='Pesquisar' i], button:has-text('Pesquisar')").first
                if btn.is_visible(timeout=1500):
                    btn.click()
                    page.wait_for_timeout(4000)
            except Exception:
                pass

        # Lê todas as tabelas visíveis em todos os frames
        for frame in page.frames:
            try:
                linhas = frame.eval_on_selector_all(
                    "table tr",
                    "trs => trs.map(tr => Array.from(tr.querySelectorAll('td, th')).map(c => c.innerText.trim()))"
                )
                for cols in linhas:
                    if len(cols) >= 4 and any(cols):
                        linhas_totais.append(cols)
            except Exception:
                pass

        browser.close()
    return linhas_totais


def coletar():
    agora = datetime.now(FUSO_BR)
    exercicio = agora.year
    dotacoes = []

    if os.path.exists("balancete.csv"):
        print("Lendo arquivo balancete.csv enviado manualmente...")
        dotacoes = ler_csv_360gov("balancete.csv")
    else:
        print("Abrindo navegador no Portal da Transparência...")
        linhas = extrair_tabelas_navegador()
        print(f"Total de linhas capturadas na tela: {len(linhas)}")
        for cols in linhas[:10]:
            print("Amostra:", cols[:7])

        for cols in linhas:
            valores = [limpar_valor(c) for c in cols if re.search(r"\d+,\d{2}", c)]
            if len(valores) < 2:
                continue
            reduzido = next((c for c in cols if re.fullmatch(r"\d{1,5}", c.strip())), "000")
            natureza = next((c for c in cols if re.search(r"\d\.\d\.\d{2}\.\d{2}", c)), "3.3.90.30 - Material de Consumo")
            recurso = next((c for c in cols if re.search(r"\b1\d{3}\b", c)), "1500 - Livre")
            sec_bruta = next((c for c in cols if any(p in c.lower() for p in ["secretaria", "gabinete", "encargos"])), "")

            dotacoes.append({
                "secretaria": normalizar_secretaria(sec_bruta),
                "reduzido": reduzido,
                "recurso": recurso,
                "natureza": natureza,
                "dotacao_atualizada": valores[0],
                "empenhado": valores[1],
                "reservado": 0.0,
                "ultimas_despesas": [],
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

    print(f"Salvo dados.json com {len(dotacoes)} dotações.")


if __name__ == "__main__":
    coletar()
