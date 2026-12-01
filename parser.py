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
        "dinheiro reservado", "dinheiro retirado", "reserva por gastos",
        "geraldo abilio d assuncao", "venda de meli dolar", "rendimentos"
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

def finalizar_dataframe(df: pd.DataFrame) -> pd.DataFrame:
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

def carregar_extrato_csv(arquivo) -> pd.DataFrame:
    """Lê o arquivo CSV nativo exportado pelo Mercado Pago."""
    if hasattr(arquivo, "seek"):
        arquivo.seek(0)
    df_raw = pd.read_csv(arquivo, sep=";", skiprows=3, dtype={"REFERENCE_ID": str})
    df_raw = df_raw.dropna(subset=["RELEASE_DATE", "REFERENCE_ID", "TRANSACTION_NET_AMOUNT"])

    df = pd.DataFrame({
        "data": pd.to_datetime(df_raw["RELEASE_DATE"].str.strip(), format="%d-%m-%Y"),
        "descricao": df_raw["TRANSACTION_TYPE"].astype(str).str.strip(),
        "id_operacao": df_raw["REFERENCE_ID"].astype(str).str.strip(),
        "valor": df_raw["TRANSACTION_NET_AMOUNT"].apply(converter_valor_br),
        "saldo": df_raw["PARTIAL_BALANCE"].apply(converter_valor_br)
    })
    return finalizar_dataframe(df)

def carregar_extrato_mp(arquivo, nome_arquivo: str = "") -> pd.DataFrame:
    """Ponto de entrada unificado: processa CSV (preferencial) ou PDF."""
    nome = (nome_arquivo or getattr(arquivo, "name", "")).lower()
    if nome.endswith(".csv"):
        return carregar_extrato_csv(arquivo)

    registros = []
    with pdfplumber.open(arquivo) as pdf:
        for pagina in pdf.pages:
            texto = pagina.extract_text() or ""
            for linha in texto.split("\n"):
                m = re.match(
                    r"^(\d{2}-\d{2}-\d{4})\s+(.+?)\s+(\d{10,16})\s+R\$\s*(-?[\d\.,]+)\s+R\$\s*(-?[\d\.,]+)$",
                    linha.strip()
                )
                if m:
                    data_str, desc, id_op, val_str, sal_str = m.groups()
                    registros.append({
                        "data": pd.to_datetime(data_str, format="%d-%m-%Y"),
                        "descricao": desc.strip(),
                        "id_operacao": id_op,
                        "valor": converter_valor_br(val_str),
                        "saldo": converter_valor_br(sal_str)
                    })
    return finalizar_dataframe(pd.DataFrame(registros))
