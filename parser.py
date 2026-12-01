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
    limpo = str(valor_str).replace("R$", "").replace(".", "").replace(",", ".").strip()
    return float(limpo)

def carregar_extrato_mp(arquivo) -> pd.DataFrame:
    """Lê os PDFs do Mercado Pago extraindo as tabelas estruturadas (ou texto como fallback)."""
    registros = []

    with pdfplumber.open(arquivo) as pdf:
        # 1ª Tentativa: Extração tabular direta (5 colunas: Data, Descrição, ID, Valor, Saldo)
        for pagina in pdf.pages:
            tabelas = pagina.extract_tables() or []
            for tabela in tabelas:
                for linha in tabela:
                    if not linha or len(linha) < 5:
                        continue
                    data_cel = str(linha[0] or "").strip()
                    if re.match(r"^\d{2}-\d{2}-\d{4}$", data_cel):
                        desc_cel = re.sub(r"\s+", " ", str(linha[1] or "")).strip()
                        id_cel = re.sub(r"\D", "", str(linha[2] or ""))
                        valor_cel = str(linha[3] or "").strip()
                        saldo_cel = str(linha[4] or "").strip()
                        try:
                            registros.append({
                                "data": pd.to_datetime(data_cel, format="%d-%m-%Y"),
                                "descricao": desc_cel,
                                "id_operacao": id_cel,
                                "valor": converter_valor_br(valor_cel),
                                "saldo": converter_valor_br(saldo_cel)
                            })
                        except Exception:
                            continue

        # 2ª Tentativa (Fallback): Caso o PDF não tenha bordas de tabela detectáveis, usa texto corrido
        if not registros:
            arquivo.seek(0)
            texto_linhas = []
            for pagina in pdf.pages:
                t = pagina.extract_text(layout=False) or ""
                texto_linhas.extend(t.split("\n"))
            bloco = " ".join(texto_linhas)
            padrao = re.compile(
                r"(\d{2}-\d{2}-\d{4})\s+(.*?)\s+(\d{10,16})\s+R\$\s*(-?[\d\.,]+)\s+R\$\s*(-?[\d\.,]+)"
            )
            for m in padrao.finditer(bloco):
                data_str, desc, id_op, val_str, sal_str = m.groups()
                registros.append({
                    "data": pd.to_datetime(data_str, format="%d-%m-%Y"),
                    "descricao": re.sub(r"\s+", " ", desc).strip(),
                    "id_operacao": id_op,
                    "valor": converter_valor_br(val_str),
                    "saldo": converter_valor_br(sal_str)
                })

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
