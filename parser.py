import re
import unicodedata
import pandas as pd
import pdfplumber

def normalizar_texto(texto: str) -> str:
    texto = str(texto).replace("\n", " ")
    texto = unicodedata.normalize("NFKD", texto).encode("ASCII", "ignore").decode("ASCII")
    return re.sub(r"\s+", " ", texto).strip().lower()

REGRAS_CATEGORIAS = [
    ("Estorno / Cancelado", ["cancelado", "reembolso de pix", "reembolso de transferencia"]),
    ("Movimentação Interna", [
        "dinheiro reservado", "dinheiro retirado", "geraldo abilio d assuncao",
        "venda de meli dolar", "rendimentos"
    ]),
    ("Transferência Familiar (Mikaela)", ["mikaela maciel"]),
    ("Receita de Aluguel", ["jr imoveis"]),
    ("Família (Magna)", ["magna ferreira", "magna de lima"]),
    ("Cartão de Crédito (Faturas)", ["cartao de credito", "itau unibanco"]),
    ("Impostos & Tributos", ["receita federal", "ministerio da fazenda", "detran", "tributos estaduais"]),
    ("Funcionários / Serviços", ["gabriela luiza ribeiro", "joao paulo gomes cabral", "elizete soares lima"]),
    ("Moradia & Contas Fixas", [
        "companhia energetica de pernambuco", "caixa economica federal habitacao",
        "distribuidora universal de glp", "claro s a", "tim s a",
        "renato agua", "lucicleide pereira", "maguilane de lima"
    ]),
    ("Saúde & Farmácia", [
        "raia drogasil", "drogaria sao paulo", "pague menos", "medicamentos",
        "dpsp", "stella carolina bello", "plasmove"
    ]),
    ("Educação & Concursos", [
        "vale do ipojuca", "yduqs", "fundacao getulio vargas",
        "instituto nacional de estudos e pesquisas", "kalunga"
    ]),
    ("Transporte & Veículo", [
        "uber", "combustivel", "combustiveis", "parking",
        "estacionamentos", "mobilicidade", "seguro do carro"
    ]),
    ("Pets", ["pet place"]),
    ("Alimentação & Delivery", [
        "ifood", "99 food", "gui lanches", "supermercado", "mercado ltda",
        "milano comercio", "padaria", "galo padeiro", "outback", "pizzeria",
        "wl cafe", "churrasco", "comedoria", "parma industria", "chocolate",
        "maralco", "ysan", "lanchonete"
    ]),
    ("Compras Online & Varejo", [
        "amazon servicos", "mercado livre", "compra de ", "shpp brasil",
        "magalupay", "vulcabras", "servicos esteticos"
    ])
]

def categorizar_transacao(descricao: str) -> str:
    desc_norm = normalizar_texto(descricao)
    for categoria, palavras_chave in REGRAS_CATEGORIAS:
        if any(chave in desc_norm for chave in palavras_chave):
            return categoria
    return "Outros"

def converter_valor_br(valor_str: str) -> float:
    limpo = str(valor_str).replace("R$", "").replace(" ", "").replace(".", "").replace(",", ".").strip()
    return float(limpo)

def carregar_extrato_mp(arquivo) -> pd.DataFrame:
    """Calibra automaticamente as posições X dos cabeçalhos da tabela em cada página do PDF."""
    registros = []

    with pdfplumber.open(arquivo) as pdf:
        for pagina in pdf.pages:
            palavras = pagina.extract_words(keep_blank_chars=False)
            if not palavras:
                continue

            # 1. Localiza dinamicamente a linha de cabeçalho da tabela (Data | Descrição | ID | Valor | Saldo)
            y_cabecalho = None
            x_desc, x_id, x_valor, x_saldo = 90, 210, 290, 355  # valores padrão de segurança

            for p in palavras:
                if p["text"] == "Descrição":
                    y_cabecalho = p["top"]
                    x_desc = p["x0"] - 5
                    break

            if y_cabecalho is not None:
                for p in palavras:
                    if abs(p["top"] - y_cabecalho) <= 4:
                        if p["text"] == "ID":
                            x_id = p["x0"] - 5
                        elif p["text"] == "Valor":
                            x_valor = p["x0"] - 10
                        elif p["text"] == "Saldo":
                            x_saldo = p["x0"] - 10
                y_inicio = y_cabecalho + 6
            else:
                y_inicio = 165

            # 2. Agrupa palavras abaixo do cabeçalho em linhas visuais
            linhas_visuais = []
            for p in sorted(palavras, key=lambda w: (round(w["top"] / 3), w["x0"])):
                if p["top"] <= y_inicio:
                    continue
                if not linhas_visuais or abs(p["top"] - linhas_visuais[-1]["top"]) > 3.5:
                    linhas_visuais.append({"top": p["top"], "itens": [p]})
                else:
                    linhas_visuais[-1]["itens"].append(p)

            # 3. Classifica cada palavra na coluna exata usando os limites calibrados
            linhas_estruturadas = []
            for lv in linhas_visuais:
                cols = {"data": [], "desc": [], "id": [], "valor": [], "saldo": []}
                for w in sorted(lv["itens"], key=lambda x: x["x0"]):
                    x = w["x0"]
                    txt = w["text"]
                    if x < x_desc:
                        cols["data"].append(txt)
                    elif x < x_id:
                        cols["desc"].append(txt)
                    elif x < x_valor:
                        cols["id"].append(txt)
                    elif x < x_saldo:
                        cols["valor"].append(txt)
                    else:
                        cols["saldo"].append(txt)

                data_str = " ".join(cols["data"]).strip()
                desc_str = " ".join(cols["desc"]).strip()
                id_str = re.sub(r"\D", "", "".join(cols["id"]))
                val_str = "".join(cols["valor"]).strip()
                sal_str = "".join(cols["saldo"]).strip()

                if re.match(r"^\d+/\d+$", data_str) or "Saldo final:" in desc_str or "Saldo final:" in data_str:
                    continue

                linhas_estruturadas.append({
                    "data": data_str,
                    "desc": desc_str,
                    "id": id_str,
                    "valor": val_str,
                    "saldo": sal_str
                })

            # 4. Reconstrói cada transação ancorada pelo ID da operação e Valor
            for idx, item in enumerate(linhas_estruturadas):
                if len(item["id"]) >= 10 and "R$" in item["valor"]:
                    data_encontrada = item["data"]
                    if not re.match(r"^\d{2}-\d{2}-\d{4}$", data_encontrada):
                        for offset in (-1, 1, -2):
                            viz = idx + offset
                            if 0 <= viz < len(linhas_estruturadas) and re.match(r"^\d{2}-\d{2}-\d{4}$", linhas_estruturadas[viz]["data"]):
                                data_encontrada = linhas_estruturadas[viz]["data"]
                                break

                    partes_desc = []
                    if idx - 1 >= 0 and not linhas_estruturadas[idx - 1]["id"] and linhas_estruturadas[idx - 1]["desc"]:
                        partes_desc.append(linhas_estruturadas[idx - 1]["desc"])
                    if item["desc"]:
                        partes_desc.append(item["desc"])
                    if idx + 1 < len(linhas_estruturadas) and not linhas_estruturadas[idx + 1]["id"] and linhas_estruturadas[idx + 1]["desc"]:
                        partes_desc.append(linhas_estruturadas[idx + 1]["desc"])

                    desc_completa = re.sub(r"\s+", " ", " ".join(partes_desc)).strip()

                    if re.match(r"^\d{2}-\d{2}-\d{4}$", data_encontrada):
                        try:
                            registros.append({
                                "data": pd.to_datetime(data_encontrada, format="%d-%m-%Y"),
                                "descricao": desc_completa,
                                "id_operacao": item["id"],
                                "valor": converter_valor_br(item["valor"]),
                                "saldo": converter_valor_br(item["saldo"]) if "R$" in item["saldo"] else 0.0
                            })
                        except Exception:
                            continue

    df = pd.DataFrame(registros)
    if df.empty:
        return df

    df["categoria"] = df["descricao"].apply(categorizar_transacao)
    df["valor_abs"] = df["valor"].abs()
    df["mes_ano"] = df["data"].dt.to_period("M").astype(str)

    def classificar_tipo(row):
        if row["categoria"] in ["Movimentação Interna", "Estorno / Cancelado"]:
            return "Interno / Ajuste"
        return "Receita" if row["valor"] > 0 else "Despesa"

    df["tipo"] = df.apply(classificar_tipo, axis=1)
    return df
