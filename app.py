import streamlit as st
import pandas as pd
import plotly.express as px
from parser import carregar_extrato_mp
from drive_sync import ler_base_consolidada, salvar_base_consolidada, sincronizar_pdfs_do_drive

st.set_page_config(page_title="Finanças da Família", page_icon="💰", layout="wide")
st.title("💰 Controle Financeiro Familiar — Mercado Pago")

# Inicializa os dados na sessão a partir da Planilha Google
if "df_base" not in st.session_state:
    try:
        st.session_state.df_base = ler_base_consolidada()
    except Exception as e:
        st.session_state.df_base = pd.DataFrame()
        st.warning(f"Conecte sua Planilha Google ('Base_Consolidada_Familia') e o arquivo credentials.json. Detalhe: {e}")

# --- BARRA LATERAL ---
with st.sidebar:
    st.header("1. Sincronização Google Drive")
    if st.button("🔄 Sincronizar PDFs do Drive", use_container_width=True):
        with st.spinner("Lendo extratos em 01_Extratos_Brutos..."):
            try:
                df_sinc = sincronizar_pdfs_do_drive()
                st.session_state.df_base = df_sinc
                if df_sinc.empty:
                    st.warning("0 transações extraídas. Veja o diagnóstico abaixo:")
                    # Diagnóstico rápido das coordenadas do primeiro PDF
                    import pdfplumber, io
                    from googleapiclient.discovery import build
                    from googleapiclient.http import MediaIoBaseDownload
                    from drive_sync import get_credentials
                    svc = build("drive", "v3", credentials=get_credentials())
                    pasta = svc.files().list(q="name='01_Extratos_Brutos' and trashed=false").execute()["files"][0]["id"]
                    arq = svc.files().list(q=f"'{pasta}' in parents and trashed=false").execute()["files"][0]
                    fh = io.BytesIO()
                    dl = MediaIoBaseDownload(fh, svc.files().get_media(fileId=arq["id"]))
                    done = False
                    while not done:
                        _, done = dl.next_chunk()
                    fh.seek(0)
                    with pdfplumber.open(fh) as pdf:
                        palavras = pdf.pages[0].extract_words()[35:85]
                        st.code("\n".join([f"x={round(w['x0'])} | y={round(w['top'])} | {w['text']}" for w in palavras]))
                else:
                    st.success(f"Base atualizada! {len(df_sinc)} transações consolidadas.")
                    st.rerun()
            except Exception as e:
                st.error(f"Erro ao sincronizar: {e}")

    with st.expander("Ou enviar PDF manualmente"):
        up_files = st.file_uploader("Extratos MP (.pdf)", type=["pdf"], accept_multiple_files=True)
        if up_files and st.button("Processar e Salvar no Drive"):
            dfs = [carregar_extrato_mp(f) for f in up_files]
            df_up = pd.concat(dfs, ignore_index=True)
            df_atual = st.session_state.df_base
            df_combinado = pd.concat([df_atual, df_up], ignore_index=True).drop_duplicates(subset=["id_operacao"])
            salvar_base_consolidada(df_combinado)
            st.session_state.df_base = df_combinado
            st.success("Extratos importados!")

    st.divider()
    st.header("2. Filtros de Análise")

    df = st.session_state.df_base.copy()

    if not df.empty:
        incluir_internos = st.checkbox("Incluir movimentações internas / caixinhas", value=False)
        incluir_mikaela = st.checkbox("Incluir transferências familiares (Mikaela)", value=True)

        meses = sorted(df["mes_ano"].unique(), reverse=True)
        meses_sel = st.multiselect("Meses", meses, default=meses[:1])

        categorias = sorted(df["categoria"].unique())
        cats_sel = st.multiselect("Categorias", categorias, default=categorias)

# --- CORPO DO DASHBOARD ---
if not df.empty:
    # Aplica filtros
    df_visao = df[df["mes_ano"].isin(meses_sel) & df["categoria"].isin(cats_sel)].copy()

    if not incluir_internos:
        df_visao = df_visao[df_visao["tipo"].isin(["Receita", "Despesa"])]
    if not incluir_mikaela:
        df_visao = df_visao[df_visao["categoria"] != "Transferência Familiar (Mikaela)"]

    # KPIs
    receitas = df_visao[df_visao["valor"] > 0]["valor_abs"].sum()
    despesas = df_visao[df_visao["valor"] < 0]["valor_abs"].sum()
    saldo_periodo = receitas - despesas

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Entradas Reais", f"R$ {receitas:,.2f}")
    c2.metric("Saídas Reais", f"R$ {despesas:,.2f}")
    c3.metric("Balanço do Período", f"R$ {saldo_periodo:,.2f}", delta=f"{saldo_periodo:,.2f}")
    c4.metric("Qtd. Transações", len(df_visao))

    st.divider()

    # Gráficos
    col_g1, col_g2 = st.columns(2)

    with col_g1:
        st.subheader("Despesas por Categoria")
        df_despesas = df_visao[df_visao["valor"] < 0]
        if not df_despesas.empty:
            fig_pizza = px.pie(
                df_despesas,
                values="valor_abs",
                names="categoria",
                hole=0.45,
                color_discrete_sequence=px.colors.qualitative.Set2
            )
            fig_pizza.update_traces(textposition="inside", textinfo="percent+label")
            st.plotly_chart(fig_pizza, use_container_width=True)
        else:
            st.info("Nenhuma despesa no filtro selecionado.")

    with col_g2:
        st.subheader("Evolução Mensal (Receitas vs Despesas)")
        df_hist = df.copy()
        if not incluir_internos:
            df_hist = df_hist[df_hist["tipo"].isin(["Receita", "Despesa"])]
        if not incluir_mikaela:
            df_hist = df_hist[df_hist["categoria"] != "Transferência Familiar (Mikaela)"]

        df_hist["fluxo"] = df_hist["valor"].apply(lambda v: "Entradas" if v > 0 else "Saídas")
        df_mensal = df_hist.groupby(["mes_ano", "fluxo"])["valor_abs"].sum().reset_index()

        fig_barras = px.bar(
            df_mensal,
            x="mes_ano",
            y="valor_abs",
            color="fluxo",
            barmode="group",
            color_discrete_map={"Entradas": "#2ecc71", "Saídas": "#e74c3c"},
            labels={"mes_ano": "Mês", "valor_abs": "Valor (R$)", "fluxo": "Tipo"}
        )
        st.plotly_chart(fig_barras, use_container_width=True)

    # Ranking de maiores gastos por categoria
    st.subheader("Detalhamento por Categoria")
    resumo_cat = (
        df_visao[df_visao["valor"] < 0]
        .groupby("categoria")["valor_abs"]
        .agg(["sum", "count", "mean"])
        .reset_index()
        .sort_values("sum", ascending=False)
    )
    resumo_cat.columns = ["Categoria", "Total Gasto (R$)", "Qtd. Lançamentos", "Ticket Médio (R$)"]
    st.dataframe(
        resumo_cat.style.format({"Total Gasto (R$)": "R$ {:,.2f}", "Ticket Médio (R$)": "R$ {:,.2f}"}),
        use_container_width=True,
        hide_index=True
    )

    st.divider()

    # Editor de Transações com persistência no Google Sheets
    st.subheader("✏️ Revisão e Edição de Categorias")
    st.caption("Altere qualquer categoria diretamente na tabela abaixo e clique em salvar para atualizar o Google Sheets.")

    lista_categorias = sorted(list(set(df["categoria"].unique().tolist() + ["Outros", "Lazer", "Vestuário", "Casa & Manutenção"])))

    df_editado = st.data_editor(
        df_visao[["id_operacao", "data", "descricao", "categoria", "tipo", "valor"]],
        column_config={
            "id_operacao": st.column_config.TextColumn("ID Operação", disabled=True),
            "data": st.column_config.DateColumn("Data", format="DD/MM/YYYY", disabled=True),
            "descricao": st.column_config.TextColumn("Descrição", disabled=True),
            "categoria": st.column_config.SelectboxColumn("Categoria", options=lista_categorias, required=True),
            "tipo": st.column_config.TextColumn("Tipo", disabled=True),
            "valor": st.column_config.NumberColumn("Valor (R$)", format="R$ %.2f", disabled=True),
        },
        use_container_width=True,
        hide_index=True,
        key="editor_transacoes"
    )

    if st.button("💾 Salvar Alterações de Categoria no Google Drive"):
        # Atualiza a base completa com as edições feitas na visão filtrada
        mapa_edicoes = dict(zip(df_editado["id_operacao"], df_editado["categoria"]))
        st.session_state.df_base["categoria"] = st.session_state.df_base.apply(
            lambda r: mapa_edicoes.get(r["id_operacao"], r["categoria"]), axis=1
        )
        # Reclassifica o tipo caso tenha mudado de/para Movimentação Interna
        st.session_state.df_base["tipo"] = st.session_state.df_base.apply(
            lambda r: "Interno / Ajuste" if r["categoria"] in ["Movimentação Interna", "Estorno / Cancelado"]
            else ("Receita" if r["valor"] > 0 else "Despesa"),
            axis=1
        )
        salvar_base_consolidada(st.session_state.df_base)
        st.success("Alterações salvas na planilha Base_Consolidada_Familia!")
        st.rerun()
else:
    st.info("👈 Clique em **Sincronizar PDFs do Drive** na barra lateral para carregar os 11 extratos da sua pasta.")
          
