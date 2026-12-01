import io
import os
import gspread
import pandas as pd
import streamlit as st
from google.oauth2.service_account import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseDownload
from parser import carregar_extrato_mp

SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive"
]

COLUNAS_BASE = ["data", "descricao", "id_operacao", "categoria", "tipo", "valor", "valor_abs", "saldo", "mes_ano"]

def get_credentials():
    # Lê do cofre seguro do Streamlit Cloud se disponível; caso contrário, lê do arquivo local
    if "gcp_service_account" in st.secrets:
        info = dict(st.secrets["gcp_service_account"])
        return Credentials.from_service_account_info(info, scopes=SCOPES)
    elif os.path.exists("credentials.json"):
        return Credentials.from_service_account_file("credentials.json", scopes=SCOPES)
    else:
        raise FileNotFoundError("Credenciais do Google não encontradas nos Secrets nem em credentials.json.")

def conectar_planilha(nome_planilha="Base_Consolidada_Familia"):
    creds = get_credentials()
    cliente = gspread.authorize(creds)
    return cliente.open(nome_planilha).sheet1

def ler_base_consolidada() -> pd.DataFrame:
    aba = conectar_planilha()
    dados = aba.get_all_records()
    if not dados:
        return pd.DataFrame(columns=COLUNAS_BASE)
    df = pd.DataFrame(dados)
    df["id_operacao"] = df["id_operacao"].astype(str)
    df["data"] = pd.to_datetime(df["data"])
    df["valor"] = pd.to_numeric(df["valor"])
    df["valor_abs"] = pd.to_numeric(df["valor_abs"])
    return df

def salvar_base_consolidada(df: pd.DataFrame):
    aba = conectar_planilha()
    aba.clear()
    df_export = df[COLUNAS_BASE].copy()
    df_export["data"] = df_export["data"].dt.strftime("%Y-%m-%d")
    df_export["id_operacao"] = df_export["id_operacao"].astype(str)
    
    cabecalho = [df_export.columns.tolist()]
    linhas = df_export.fillna("").values.tolist()
    aba.update(cabecalho + linhas)

def sincronizar_pdfs_do_drive(nome_subpasta="01_Extratos_Brutos") -> pd.DataFrame:
    """Busca todos os PDFs na subpasta do Drive, extrai as transações e atualiza a planilha."""
    creds = get_credentials()
    drive_service = build("drive", "v3", credentials=creds)

    res_pastas = drive_service.files().list(
        q=f"name = '{nome_subpasta}' and mimeType = 'application/vnd.google-apps.folder' and trashed = false",
        fields="files(id, name)"
    ).execute()
    pastas = res_pastas.get("files", [])
    if not pastas:
        raise FileNotFoundError(f"Pasta '{nome_subpasta}' não encontrada ou não compartilhada com o e-mail de serviço.")

    pasta_id = pastas[0]["id"]

    res_arquivos = drive_service.files().list(
        q=f"'{pasta_id}' in parents and mimeType = 'application/pdf' and trashed = false",
        fields="files(id, name)"
    ).execute()
    arquivos_pdf = res_arquivos.get("files", [])

    dfs_novos = []
    for arq in arquivos_pdf:
        request = drive_service.files().get_media(fileId=arq["id"])
        fh = io.BytesIO()
        downloader = MediaIoBaseDownload(fh, request)
        done = False
        while not done:
            _, done = downloader.next_chunk()
        fh.seek(0)
        df_pdf = carregar_extrato_mp(fh)
        if not df_pdf.empty:
            dfs_novos.append(df_pdf)

    df_atual = ler_base_consolidada()

    if dfs_novos:
        df_extraido = pd.concat(dfs_novos, ignore_index=True)
        if not df_atual.empty:
            ids_existentes = set(df_atual["id_operacao"])
            df_realmente_novo = df_extraido[~df_extraido["id_operacao"].isin(ids_existentes)]
            df_final = pd.concat([df_atual, df_realmente_novo], ignore_index=True)
        else:
            df_final = df_extraido

        df_final = df_final.drop_duplicates(subset=["id_operacao"]).sort_values("data", ascending=False)
        salvar_base_consolidada(df_final)
        return df_final

    return df_atual
