import re
import unicodedata
import pandas as pd
import pdfplumber

def normalizar_texto(texto: str) -> str:
    """Remove acentos, quebras de linha e coloca em minúsculo para facilitar o match."""
    texto = str(texto).replace("\n", " ")
    texto = unicodedata.normalize("NFKD", texto).encode("ASCII", "ignore").decode("ASCII")
    return re.sub(r"\s+", " ", texto).strip().lower()

# Regras ordenadas por prioridade (do mais específico para o mais genérico)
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
    limpo = valor_str.replace("R$", "").replace(".", "").replace(",", ".").strip()
    return float(limpo)

def carregar_extrato_mp(arquivo) -> pd.DataFrame:
    """Lê o PDF do Extrato de Conta do Mercado Pago e retorna um DataFrame estruturado."""
    registros = []
    # Regex para capturar: DD-MM-AAAA | Descrição | ID numérico | R$ (-)X.XXX,XX | R$ X.XXX,XX
    padrao_linha = re.compile(
        r"^(\d{2}-\d{2}-\d{4})\s+(.+?)\s+(\d{10,15})\s+R\$\s*(-?[\d\.,]+)\s+R\$\s*(-?[\d\.,]+)$"
    )

    with pdfplumber.open(arquivo) as pdf:
        buffer_linha = ""
        for pagina in pdf.pages:
            texto = pagina.extract_text() or ""
            for linha in texto.split("\n"):
                linha = linha.strip()
                # Ignora cabeçalhos e rodapés do PDF
                if not linha or linha.startswith(("EXTRATO DE CONTA", "CPF/CNPJ", "Periodo:", "Saidas:", "DETALHE DOS MOVIMENTOS", "Data Descrição", "Saldo final:")):
                    continue
                if re.match(r"^\d+/\d+$", linha):
                    continue

                # Acumula linhas quebradas até encontrar o padrão completo com Data + ID + Valor + Saldo
                buffer_linha = f"{buffer_linha} {linha}".strip()
                match = padrao_linha.match(buffer_linha)
                if match:
                    data_str, desc, id_op, valor_str, saldo_str = match.groups()
                    registros.append({
                        "data": pd.to_datetime(data_str, format="%d-%m-%Y"),
                        "descricao": re.sub(r"\s+", " ", desc).strip(),
                        "id_operacao": id_op,
                        "valor": converter_valor_br(valor_str),
                        "saldo": converter_valor_br(saldo_str)
                    })
                    buffer_linha = ""

    df = pd.DataFrame(registros)
    if df.empty:
        return df

    df["categoria"] = df["descricao"].apply(categorizar_transacao)
    df["valor_abs"] = df["valor"].abs()
    df["mes_ano"] = df["data"].dt.to_period("M").astype(str)

    # Define o tipo contábil separando o que é fluxo real de movimentação interna
    def classificar_tipo(row):
        if row["categoria"] in ["Movimentação Interna", "Estorno / Cancelado"]:
            return "Interno / Ajuste"
        return "Receita" if row["valor"] > 0 else "Despesa"

    df["tipo"] = df.apply(classificar_tipo, axis=1)
    return df
              
