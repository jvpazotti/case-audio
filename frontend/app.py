"""
Streamlit frontend — Sistema de Transcrição de Áudio
"""

import os
import time
from datetime import datetime

import requests
import streamlit as st

BACKEND_URL = os.getenv("BACKEND_URL", "http://localhost:8000")

ACCEPTED_FORMATS = ["wav", "mp3", "m4a", "ogg", "flac", "webm", "mp4"]

STATUS_LABEL = {
    "pending": "⏳ Aguardando",
    "processing": "🔄 Processando",
    "completed": "✅ Concluído",
    "failed": "❌ Falhou",
}

CONFIDENCE_EMOJI = {
    "high": "🟢",
    "medium": "🟡",
    "low": "🔴",
}

st.set_page_config(
    page_title="Transcrição de Áudio",
    page_icon="",
    layout="wide",
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _fmt_dt(iso: str) -> str:
    try:
        dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
        return dt.strftime("%d/%m/%Y %H:%M:%S")
    except Exception:
        return iso


def _fmt_duration(secs) -> str:
    if secs is None:
        return "—"
    m, s = divmod(int(secs), 60)
    return f"{m:02d}:{s:02d}"


def _fmt_ts(secs: float) -> str:
    m, s = divmod(int(secs), 60)
    return f"{m:02d}:{s:02d}"


def _confidence_emoji(avg_logprob) -> str:
    if avg_logprob is None:
        return ""
    if avg_logprob > -0.3:
        return CONFIDENCE_EMOJI["high"]
    if avg_logprob > -0.6:
        return CONFIDENCE_EMOJI["medium"]
    return CONFIDENCE_EMOJI["low"]


def _get(path: str, **kwargs):
    return requests.get(f"{BACKEND_URL}{path}", timeout=10, **kwargs)


def _post(path: str, **kwargs):
    return requests.post(f"{BACKEND_URL}{path}", timeout=30, **kwargs)


def _backend_ok() -> bool:
    try:
        r = requests.get(f"{BACKEND_URL}/health", timeout=3)
        return r.status_code == 200
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Pages
# ---------------------------------------------------------------------------

def page_upload():
    st.header("Nova Transcrição")

    uploaded = st.file_uploader(
        "Selecione um arquivo de áudio",
        type=ACCEPTED_FORMATS,
        help=f"Formatos aceitos: {', '.join(ACCEPTED_FORMATS)}",
    )

    if uploaded:
        col1, col2, col3 = st.columns(3)
        col1.metric("Arquivo", uploaded.name)
        col2.metric("Tamanho", f"{uploaded.size / 1024 / 1024:.2f} MB")
        col3.metric("Tipo", uploaded.type or "desconhecido")

        if st.button("Iniciar Transcrição", type="primary"):
            with st.spinner("Enviando arquivo..."):
                try:
                    resp = _post(
                        "/transcriptions",
                        files={"file": (uploaded.name, uploaded.getvalue(), uploaded.type)},
                    )
                    if resp.status_code == 202:
                        tid = resp.json()["id"]
                        st.session_state["active_id"] = tid
                        st.session_state.pop("upload_done", None)
                        st.success(f"Transcrição iniciada — ID: `{tid}`")
                        st.rerun()
                    elif resp.status_code == 400:
                        st.error(f"Formato não suportado: {resp.json().get('detail')}")
                    elif resp.status_code == 413:
                        st.error(f"Arquivo muito grande: {resp.json().get('detail')}")
                    else:
                        st.error(f"Erro inesperado ({resp.status_code}): {resp.text}")
                except requests.exceptions.ConnectionError:
                    st.error("Não foi possível conectar ao backend.")

    # Active transcription status
    if "active_id" in st.session_state:
        _show_active(st.session_state["active_id"])


def _show_active(tid: str):
    st.divider()
    st.subheader("Status da Transcrição Atual")

    try:
        resp = _get(f"/transcriptions/{tid}")
    except requests.exceptions.ConnectionError:
        st.error("Perdeu conexão com o backend.")
        return

    if resp.status_code == 404:
        st.warning("Transcrição não encontrada.")
        del st.session_state["active_id"]
        return

    data = resp.json()
    status = data["status"]

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Status", STATUS_LABEL.get(status, status))
    c2.metric("Arquivo", data["filename"])
    c3.metric("Idioma", (data.get("language") or "—").upper())
    c4.metric("Duração", _fmt_duration(data.get("duration")))

    if status in ("pending", "processing"):
        pct = 30 if status == "pending" else 65
        st.progress(pct)
        st.info("Aguardando conclusão… A página atualiza automaticamente a cada 3 segundos.")
        time.sleep(3)
        st.rerun()

    elif status == "completed":
        lang = data.get("language", "")
        prob = data.get("language_probability") or 0
        if lang:
            st.info(f"Idioma detectado: **{lang.upper()}** (confiança: {prob:.0%})")

        tab_tr, tab_sum, tab_ts = st.tabs(["Transcrição", "Resumo", "Timestamps"])

        with tab_tr:
            st.text_area(
                "Texto completo",
                value=data.get("transcription_text") or "",
                height=300,
                disabled=True,
                key="active_text",
            )
            st.download_button(
                "Baixar transcrição (.txt)",
                data=(data.get("transcription_text") or "").encode(),
                file_name=f"{data['filename']}_transcript.txt",
                mime="text/plain",
            )

        with tab_sum:
            summary = data.get("summary") or "_Resumo não disponível._"
            st.markdown(summary)
            st.download_button(
                "Baixar resumo (.txt)",
                data=summary.encode(),
                file_name=f"{data['filename']}_summary.txt",
                mime="text/plain",
            )

        with tab_ts:
            segs = data.get("segments") or []
            if segs:
                st.caption("🟢 Alta confiança  🟡 Média  🔴 Baixa")
                for seg in segs:
                    emoji = _confidence_emoji(seg.get("avg_logprob"))
                    ts = f"`[{_fmt_ts(seg['start'])} → {_fmt_ts(seg['end'])}]`"
                    st.markdown(f"{ts} {emoji} {seg['text']}")
            else:
                st.info("Nenhum segmento disponível.")

        if st.button("Nova Transcrição"):
            del st.session_state["active_id"]
            st.rerun()

    elif status == "failed":
        st.error(f"Falha: {data.get('error_message') or 'Erro desconhecido'}")
        if st.button("🔄 Tentar com outro arquivo"):
            del st.session_state["active_id"]
            st.rerun()


def page_history():
    st.header("Histórico de Transcrições")

    col_title, col_ps = st.columns([4, 1])
    with col_ps:
        page_size = st.selectbox("Por página", [5, 10, 20, 50], index=1)

    if "hist_page" not in st.session_state:
        st.session_state["hist_page"] = 1

    try:
        resp = _get(
            "/transcriptions",
            params={"page": st.session_state["hist_page"], "page_size": page_size},
        )
    except requests.exceptions.ConnectionError:
        st.error("Não foi possível conectar ao backend.")
        return

    if resp.status_code != 200:
        st.error(f"Erro ao carregar histórico ({resp.status_code})")
        return

    data = resp.json()
    items = data["items"]
    total = data["total"]
    total_pages = data["total_pages"]

    with col_title:
        st.write(f"**{total}** no total")

    if not items:
        st.info("Nenhuma transcrição encontrada. Faça o upload de um áudio para começar.")
        return

    for item in items:
        label = (
            f"{STATUS_LABEL.get(item['status'], item['status'])}  |  "
            f"**{item['filename']}**  |  "
            f"{_fmt_dt(item['created_at'])}  |  "
            f"Duração: {_fmt_duration(item.get('duration'))}"
        )
        with st.expander(label):
            if item["status"] == "completed":
                lang = item.get("language", "")
                prob = item.get("language_probability") or 0
                if lang:
                    st.caption(f"Idioma: {lang.upper()} ({prob:.0%}) — ID: `{item['id']}`")

                col_t, col_s = st.columns(2)
                with col_t:
                    st.markdown("**Transcrição**")
                    st.text_area(
                        "Texto",
                        value=item.get("transcription_text") or "",
                        height=200,
                        disabled=True,
                        label_visibility="collapsed",
                        key=f"hist_text_{item['id']}",
                    )
                with col_s:
                    st.markdown("**Resumo**")
                    st.markdown(item.get("summary") or "_Sem resumo._")

                segs = item.get("segments") or []
                if segs:
                    show_ts = st.checkbox("Ver timestamps", key=f"ts_{item['id']}")
                    if show_ts:
                        for seg in segs:
                            emoji = _confidence_emoji(seg.get("avg_logprob"))
                            ts = f"`[{_fmt_ts(seg['start'])} → {_fmt_ts(seg['end'])}]`"
                            st.markdown(f"{ts} {emoji} {seg['text']}")

                col_dl1, col_dl2, _ = st.columns([1, 1, 2])
                with col_dl1:
                    st.download_button(
                        "Transcrição",
                        data=(item.get("transcription_text") or "").encode(),
                        file_name=f"{item['filename']}_transcript.txt",
                        mime="text/plain",
                        key=f"dl_tr_{item['id']}",
                    )
                with col_dl2:
                    st.download_button(
                        "Resumo",
                        data=(item.get("summary") or "").encode(),
                        file_name=f"{item['filename']}_summary.txt",
                        mime="text/plain",
                        key=f"dl_sum_{item['id']}",
                    )

            elif item["status"] == "failed":
                st.error(f"Erro: {item.get('error_message') or 'desconhecido'}")
                st.caption(f"ID: `{item['id']}`")

            elif item["status"] in ("pending", "processing"):
                st.info(f"Ainda em processamento. Verifique em instantes.")
                if st.button("Abrir na aba de upload", key=f"open_{item['id']}"):
                    st.session_state["active_id"] = item["id"]
                    st.session_state["nav"] = "Nova Transcrição"
                    st.rerun()

    # Pagination controls
    st.divider()
    p_col1, p_col2, p_col3 = st.columns([1, 3, 1])
    with p_col1:
        if st.button("← Anterior", disabled=st.session_state["hist_page"] <= 1):
            st.session_state["hist_page"] -= 1
            st.rerun()
    with p_col2:
        st.markdown(
            f"<p style='text-align:center'>Página {st.session_state['hist_page']} de {total_pages}</p>",
            unsafe_allow_html=True,
        )
    with p_col3:
        if st.button("Próxima →", disabled=st.session_state["hist_page"] >= total_pages):
            st.session_state["hist_page"] += 1
            st.rerun()


# ---------------------------------------------------------------------------
# App shell
# ---------------------------------------------------------------------------

def main():
    st.title("Sistema de Transcrição de Áudio")

    if not _backend_ok():
        st.error(
            "Backend não disponível em `http://localhost:8000`. "
            "Certifique-se de que a API está rodando."
        )
        st.stop()

    default_nav = st.session_state.get("nav", "Nova Transcrição")
    nav = st.sidebar.radio(
        "Navegação",
        ["Nova Transcrição", "Histórico"],
        index=0 if default_nav == "Nova Transcrição" else 1,
    )
    # Clear forced nav after use
    st.session_state.pop("nav", None)

    st.sidebar.divider()
    st.sidebar.caption(f"Backend: `{BACKEND_URL}`")

    if nav == "Nova Transcrição":
        page_upload()
    else:
        page_history()


if __name__ == "__main__":
    main()
